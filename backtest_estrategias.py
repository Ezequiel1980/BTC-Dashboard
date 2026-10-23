#!/usr/bin/env python3
"""
Mide las estrategias de `estrategias.py` con la disciplina que las hace
creíbles, no con la que las hace ver bien.

LAS TRES COSAS QUE SEPARAN ESTO DE "BUSCAR HASTA QUE DÉ POSITIVO"
-----------------------------------------------------------------
1. PARTICIÓN. Los primeros dos tercios de la muestra son para mirar; el
   último tercio no se toca hasta el final. Una estrategia que funciona
   dentro y falla fuera no funciona: lo que funcionaba era la memoria del
   período.

2. COMISIONES. Se descuentan siempre. Medido en la cuenta el 23/10, un stop
   que salió EXACTAMENTE en su precio costó 1,19R: 1,00 de precio y 0,19 de
   comisiones. Una expectativa de +0,1R teórica es plata perdida.

3. TASA BASE. Entrar al azar con la misma gestión también produce un
   número. Si una idea no le gana, no hay idea — hay un esqueleto de stop y
   objetivo que habría dado lo mismo con cualquier excusa para entrar.

EL PROBLEMA DE PROBAR VARIAS A LA VEZ
-------------------------------------
Con seis estrategias y un corte de significancia del 5%, la probabilidad de
que AL MENOS UNA dé "significativa" por puro azar es del 26%, no del 5%. El
informe lo dice y ajusta el umbral por Bonferroni: con seis pruebas, el
corte pasa de 0,05 a 0,0083. No es pedantería — es la diferencia entre
"encontré algo" y "probé hasta que salió".

Uso:
    python3 backtest_estrategias.py
    python3 backtest_estrategias.py --tf 15m --symbols BTCUSDT
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import random
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parent))

import signal_scorecard as S          # noqa: E402
from estrategias import CATALOGO      # noqa: E402
from signals import estructura as est  # noqa: E402
from signals import ventanas          # noqa: E402

logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))

# LAS COMISIONES SE CALCULAN POR TRADE, NO COMO UN R FIJO.
#
# La primera versión descontaba 0,19R a todas por igual. Está mal como
# modelo: la comisión en R no es constante, depende de cuán ancho sea el
# stop.
#
#     comisión_en_R = (tasa_entrada + tasa_salida) / distancia_del_stop_en_%
#
# Verificado contra el LTC del 23/10: stop a 0,340%, entrada límite (maker
# 0,020%) y salida por stop (taker 0,055%) dan 0,221R. Lo que cobró el
# exchange fueron 0,19-0,22R. El modelo es el correcto y el número fijo era
# una coincidencia del caso que se midió.
#
# De acá salen las DOS palancas reales, y las dos son de diseño, no de
# suerte: un stop más ancho reparte el mismo peaje sobre más R, y entrar y
# salir con órdenes límite paga maker en vez de taker — casi tres veces
# menos.
FEE_MAKER = float(os.environ.get("BOT_FEE_MAKER", "0.0002"))
FEE_TAKER = float(os.environ.get("BOT_FEE_TAKER", "0.00055"))


def comision_r(señal: Dict, salida: str) -> float:
    """
    Lo que cuesta ESTA operación, en R.

    `salida` es "objetivo" o "stop": el objetivo se cobra como límite
    descansando en el libro (maker) y el stop como ejecución a mercado
    (taker). Es la diferencia entre una salida planificada y una forzada, y
    cobrarlas igual subestima el costo de perder.
    """
    dist = abs(señal["entry"] - señal["stop"]) / señal["entry"]
    if dist <= 0:
        return 0.0
    fee_in = FEE_MAKER if señal.get("tipo") == "limit" else FEE_TAKER
    fee_out = FEE_MAKER if salida == "objetivo" else FEE_TAKER
    return (fee_in + fee_out) / dist

# Velas que ve la estrategia en cada paso. Igual que en backtest_cs: en vivo
# el bot pide un número limitado, así que darle toda la historia mediría algo
# que el bot real no puede ver (y además sería O(n²)).
VENTANA = 150

# Cuántas velas se le dan a cada señal para resolverse, y cuántas para que
# la entrada se llene antes de vencer.
VELAS_RESOLVER = 60
VELAS_VALIDEZ = 8

# Fracción de la muestra que se usa para mirar. El resto no se toca.
CORTE_DENTRO = 2 / 3


def cargar(symbol: str, tf: str) -> List[Dict]:
    for nombre in (f"historia_velas_{symbol}_{tf}.json",
                   f"velas_cache_{symbol}_{tf}.json"):
        ruta = DATA_DIR / nombre
        if ruta.exists():
            try:
                return est.desde_klines(json.loads(ruta.read_text(encoding="utf-8")))
            except Exception as e:  # noqa: BLE001
                logger.warning(f"{ruta.name}: {e}")
    return []


def resolver(señal: Dict, futuras: Sequence[Dict]) -> Optional[Dict]:
    """
    Qué le pasó a la señal. None si no se resolvió en la ventana.

    El empate stop/objetivo dentro de una vela cuenta como STOP. No es
    neutral y es a propósito: el sesgo opuesto inventa ganancias que
    podrían no haber existido, y de los dos errores ése es el que lleva a
    operar algo que no funciona.
    """
    entrada, stop, objetivo = señal["entry"], señal["stop"], señal["objetivo"]
    largo = señal["side"] == "long"
    riesgo = abs(entrada - stop)
    if riesgo <= 0:
        return None

    llenada = señal.get("tipo") == "market"
    for i, v in enumerate(futuras):
        # EL OBJETIVO NO CUENTA EN LA VELA QUE LLENÓ LA ENTRADA.
        #
        # Una entrada límite se llena cuando el precio retrocede hasta
        # ella; si esa misma vela también toca el objetivo, contarla como
        # ganada asume un orden —primero la entrada, después el objetivo—
        # que los datos de vela no permiten saber, y el error siempre cae
        # a favor. Medido en `frontera.py`: spike_iniciacion pasaba de
        # 68,6% de acierto a 87,3% sólo por esto.
        recien_llenada = False
        if not llenada:
            if v["low"] <= entrada <= v["high"]:
                llenada = True
                recien_llenada = True
            elif i >= VELAS_VALIDEZ:
                return {"estado": "vencida", "r": None}
            else:
                continue

        toca_stop = v["low"] <= stop <= v["high"]
        toca_obj = v["low"] <= objetivo <= v["high"] and not recien_llenada
        if toca_stop:
            c = comision_r(señal, "stop")
            return {"estado": "stop", "r": -1.0, "comision_r": round(c, 3),
                    "r_neto": round(-1.0 - c, 3)}
        if toca_obj:
            g = (objetivo - entrada) if largo else (entrada - objetivo)
            c = comision_r(señal, "objetivo")
            return {"estado": "objetivo", "r": round(g / riesgo, 3),
                    "comision_r": round(c, 3),
                    "r_neto": round(g / riesgo - c, 3)}
    return None


def correr(nombre: str, fn, velas: Sequence[Dict], symbol: str,
           solo_ny: bool = False, rng=None) -> List[Dict]:
    """Recorre las velas preguntándole a la estrategia en cada paso."""
    out: List[Dict] = []
    ultimo_cierre = -10**9
    for i in range(VENTANA, len(velas) - VELAS_RESOLVER):
        # Una operación por vez por símbolo: sin esto, una estrategia que
        # dispara en diez velas seguidas cuenta diez veces la misma idea y
        # el n efectivo del scorecard se infla.
        if i < ultimo_cierre:
            continue

        ahora = datetime.fromtimestamp(velas[i]["t"] / 1000, tz=timezone.utc)
        if solo_ny and not ventanas.ventana_ny(ahora)["abierta"]:
            continue

        ventana = velas[i + 1 - VENTANA:i + 1]
        try:
            señal = fn(ventana, rng=rng) if nombre == "aleatoria" else fn(ventana)
        except TypeError:
            señal = fn(ventana)
        if not señal:
            continue

        r = resolver(señal, velas[i + 1:i + 1 + VELAS_RESOLVER])
        if not r:
            continue
        out.append({"estrategia": nombre, "symbol": symbol,
                    "side": señal["side"], "t": velas[i]["t"], **r})
        if r.get("r") is not None:
            ultimo_cierre = i + VELAS_VALIDEZ
    return out


def estadisticas(ops: List[Dict]) -> Dict:
    resueltas = [o for o in ops if o.get("r") is not None]
    vencidas = len(ops) - len(resueltas)
    if not resueltas:
        return {"n": 0, "vencidas": vencidas}

    rs = [o["r"] for o in resueltas]
    netos = [o["r_neto"] for o in resueltas]
    com_media = sum(o["comision_r"] for o in resueltas) / len(resueltas)
    exp = S.expectativa_r(netos)
    aciertos = sum(1 for r in rs if r > 0)

    ganancias = sum(r for r in netos if r > 0)
    perdidas = -sum(r for r in netos if r < 0)

    # Drawdown sobre la curva de R acumulada.
    acum, pico, dd = 0.0, 0.0, 0.0
    for r in netos:
        acum += r
        pico = max(pico, acum)
        dd = min(dd, acum - pico)

    # EL R MEDIO DE LAS GANADORAS, y la tasa de acierto que haría falta para
    # empatar con él. Es el número que convierte "pierde" en algo
    # accionable: dice si el problema es acertar poco o ganar poco cuando se
    # acierta. Una estrategia con 68% de acierto que igual pierde no tiene
    # un problema de puntería — tiene el objetivo demasiado cerca.
    ganadoras = [r for r in rs if r > 0]
    r_medio_gana = (sum(ganadoras) / len(ganadoras)) if ganadoras else 0.0
    # p·G − (1−p)·1 = comisión  →  p = (1 + comisión) / (1 + G)
    necesaria = ((1 + com_media) / (1 + r_medio_gana) * 100
                 if r_medio_gana > -1 else None)

    return {
        "n": len(rs),
        "vencidas": vencidas,
        "r_medio_ganadora": round(r_medio_gana, 2),
        "comision_r": round(com_media, 3),
        "acierto_necesario": round(necesaria, 1) if necesaria else None,
        "acierto_pct": round(100 * aciertos / len(rs), 1),
        "exp_bruta": round(sum(rs) / len(rs), 3),
        "exp_neta": exp.get("media"),
        "ic95": exp.get("ic95"),
        "p_valor": S.test_binomial(aciertos, len(rs), 0.5),
        "profit_factor": round(ganancias / perdidas, 2) if perdidas else None,
        "drawdown_r": round(dd, 2),
        "total_r": round(sum(netos), 2),
    }


def ic_txt(ic) -> str:
    return f"[{ic[0]:+.2f}, {ic[1]:+.2f}]" if ic else "—"


def fmt(e: Dict) -> str:
    if not e.get("n"):
        return f"  n=0  (vencidas {e.get('vencidas', 0)})"
    ic = e.get("ic95")
    # Bruta Y neta: la diferencia entre las dos es la comisión, y verla al
    # lado hace evidente cuánto de la pérdida es la idea y cuánto es el
    # peaje. Con 0,19R por operación, una idea apenas positiva en bruto
    # igual pierde.
    return (f"  n={e['n']:<4} acierto {e['acierto_pct']:>5.1f}%  "
            f"bruta {e['exp_bruta']:+.3f}R  neta {e['exp_neta']:+.3f}R  "
            f"IC95 {ic_txt(ic):<18} PF {str(e['profit_factor']):<5} "
            f"com {e['comision_r']:.3f}R  DD {e['drawdown_r']:>6.1f}R")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default="BTCUSDT,ETHUSDT")
    ap.add_argument("--tf", default="15m")
    ap.add_argument("--semilla", type=int, default=7)
    a = ap.parse_args()

    symbols = [s.strip().upper() for s in a.symbols.split(",") if s.strip()]
    rng = random.Random(a.semilla)

    datos = {s: cargar(s, a.tf) for s in symbols}
    datos = {s: v for s, v in datos.items() if len(v) > VENTANA + VELAS_RESOLVER}
    if not datos:
        print("sin velas: correr historia_velas.py primero")
        return 1

    n_velas = min(len(v) for v in datos.values())
    dias = min((v[-1]["t"] - v[0]["t"]) / 86_400_000 for v in datos.values())
    corte = int(n_velas * CORTE_DENTRO)
    t_corte = min(v[corte]["t"] for v in datos.values())

    print(f"\nESTRATEGIAS · {', '.join(symbols)} · {a.tf} · {dias:.0f} días")
    print(f"comisiones POR TRADE: maker {FEE_MAKER*100:.3f}% / taker "
          f"{FEE_TAKER*100:.3f}% sobre la distancia del stop · "
          f"empate stop/objetivo = stop")
    print(f"corte dentro/fuera: "
          f"{datetime.fromtimestamp(t_corte / 1000, tz=timezone.utc):%Y-%m-%d}")

    resultados = {}
    for nombre, fn in CATALOGO.items():
        todas: List[Dict] = []
        for sym, velas in datos.items():
            todas += correr(nombre, fn, velas, sym,
                            solo_ny=(nombre == "apertura_rango"), rng=rng)
        dentro = [o for o in todas if o["t"] < t_corte]
        fuera = [o for o in todas if o["t"] >= t_corte]
        resultados[nombre] = {"dentro": estadisticas(dentro),
                              "fuera": estadisticas(fuera),
                              "todo": estadisticas(todas)}

    base = resultados.get("aleatoria", {}).get("todo", {})
    print(f"\n{'─' * 100}")
    for nombre, r in resultados.items():
        etiqueta = nombre if nombre != "aleatoria" else "aleatoria (TASA BASE)"
        print(f"\n{etiqueta}")
        print(f"   dentro {fmt(r['dentro'])}")
        print(f"   fuera  {fmt(r['fuera'])}")
        t = r["todo"]
        if t.get("n") and t.get("acierto_necesario"):
            print(f"          gana {t['r_medio_ganadora']}R cuando acierta · "
                  f"acierta {t['acierto_pct']}% y necesitaría "
                  f"{t['acierto_necesario']}% para empatar")

    # El veredicto, con el umbral ajustado por la cantidad de pruebas.
    n_pruebas = len([k for k in CATALOGO if k != "aleatoria"])
    umbral = 0.05 / n_pruebas
    print(f"\n{'─' * 100}")
    print(f"\nVEREDICTO  (umbral Bonferroni para {n_pruebas} pruebas: "
          f"p < {umbral:.4f})")
    if base.get("n"):
        print(f"  tasa base (entrar al azar): {base['exp_neta']:+.3f}R neta "
              f"con n={base['n']}")

    hubo = False
    for nombre, r in resultados.items():
        if nombre == "aleatoria":
            continue
        f = r["fuera"]
        if not f.get("n"):
            print(f"  {nombre}: sin operaciones fuera de muestra")
            continue
        ic = f.get("ic95")
        supera_base = (base.get("exp_neta") is not None
                       and f["exp_neta"] > base["exp_neta"])
        positiva = ic and ic[0] > 0
        p = f.get("p_valor")
        significativa = p is not None and p < umbral
        if positiva and supera_base:
            hubo = True
            print(f"  {nombre}: CANDIDATA — fuera de muestra {f['exp_neta']:+.3f}R, "
                  f"IC95 por encima de cero, supera la tasa base"
                  f"{'' if significativa else ' (p no pasa Bonferroni)'}")
        else:
            motivos = []
            if ic and ic[1] < 0:
                # Distinto de "cruza cero": acá el intervalo entero está
                # abajo. No es falta de evidencia, es evidencia en contra.
                motivos.append(f"su IC95 está ENTERO en negativo {ic_txt(ic)}")
            elif not positiva:
                motivos.append(f"su IC95 cruza cero {ic_txt(ic)}")
            if not supera_base:
                motivos.append("no supera la tasa base")
            print(f"  {nombre}: {', '.join(motivos)}")

    if not hubo:
        print("\n  NINGUNA pasa. Con esta muestra no hay una estrategia que se "
              "pueda defender;\n  el resultado honesto es ése y no el de la "
              "que mejor quedó dentro de muestra.")
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
