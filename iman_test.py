#!/usr/bin/env python3
"""
iman_test.py — ¿La liquidez atrae al precio, o sólo marca dónde ya estuvo?

LA PREGUNTA
-----------
La tesis del mapa es que el precio se mueve a buscar liquidaciones. Suena
obvio y puede ser cierto, pero el número que la respaldaría —"el 50% de los
pools se toca antes de 24h"— no demuestra nada por sí solo: un nivel
CUALQUIERA a esa misma distancia también se toca muy seguido, porque el
precio se mueve igual sin que haya nadie liquidándose ahí.

EL NULO CORRECTO, Y POR QUÉ NO ES EL OBVIO
------------------------------------------
Lo primero que uno quiere comparar es "pool contra nivel vacío a la misma
distancia, al mismo tiempo, del mismo lado". Esa comparación es degenerada:
si están a la misma distancia y del mismo lado, el precio los toca a los dos
en el mismo instante o a ninguno. Es el MISMO evento. No hay dos caminos de
precio para comparar.

Así que la comparación tiene que ser ENTRE observaciones, no dentro de una:

    Se agrupan los pools por distancia al nacer. Dentro de cada grupo —donde
    la distancia ya no varía— se compara la tasa de toque de los pools de
    mucho notional contra los de poco.

Si la liquidez atrae, a igual distancia los pools grandes se tocan más. Si
el notional no cambia nada, la tesis se cae: el mapa estaría describiendo
dónde estuvo el precio, no prediciendo a dónde va.

CENSURA
-------
Un pool nacido hace dos horas no tuvo 24 horas para que lo toquen, y contarlo
como "no tocado" hunde la tasa de los pools recientes. Se excluyen los
nacidos después de (ahora − horizonte).

    python3 iman_test.py BTCUSDT ETHUSDT
"""

from __future__ import annotations

import json
import math
import os
import sys
from bisect import bisect_left
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))

# El modelo trabaja en slices de 5 minutos: 8064 por 28 días.
MIN_POR_VELA = 5

# Horizonte de la pregunta. 24h es el que ya usa el modelo para su
# "pct_tocados_antes_24h", así que los números son comparables.
HORIZONTE_H = float(os.environ.get("IMAN_HORIZONTE_H", "24"))

# Bordes de los grupos de distancia, en %. Más finos cerca del precio porque
# es donde se concentran los pools y donde la tasa de toque cambia rápido.
BORDES = [0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0, 9.0, 13.0, 20.0]


def _ts(s: str) -> int:
    return int(datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ")
               .replace(tzinfo=timezone.utc).timestamp() * 1000)


def _precio_en(precios: List[Tuple[int, float]], t: int) -> Optional[float]:
    """El precio vigente en t, del muestreo de 4h que trae el modelo."""
    if not precios:
        return None
    i = bisect_left(precios, (t, -math.inf))
    if i == 0:
        return precios[0][1]
    if i >= len(precios):
        return precios[-1][1]
    # El anterior: el precio que regía cuando nació el pool.
    return precios[i - 1][1]


def _grupo(d: float) -> Optional[int]:
    """En qué grupo de distancia cae un |distancia_pct|."""
    for i, borde in enumerate(BORDES):
        if d < borde:
            return i
    return None


def _wilson(k: int, n: int) -> Tuple[float, float]:
    """IC 95% de una proporción por Wilson, que no se rompe con n chico."""
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    z = 1.96
    d = 1 + z * z / n
    centro = (p + z * z / (2 * n)) / d
    margen = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (round(centro - margen, 4), round(centro + margen, 4))


def observaciones(d: Dict) -> List[Dict]:
    """
    Cada pool nacido en la ventana, con su distancia AL NACER y si lo tocaron.

    La distancia que trae el archivo para los pools vivos es contra el precio
    de HOY, no contra el de cuando nacieron. Usarla mezclaría las dos cosas
    —un pool lejano hoy pudo nacer pegado al precio— así que se recalcula
    contra el precio que regía en su fecha de nacimiento.
    """
    # `precios_4h` ya viene como pares [t_ms, precio].
    precios = sorted((int(t), float(p)) for t, p in (d.get("precios_4h") or []))

    ahora = _ts(d["generado_at"])
    corte = ahora - int(HORIZONTE_H * 3600 * 1000)
    horizonte_velas = HORIZONTE_H * 60 / MIN_POR_VELA

    out: List[Dict] = []

    def agregar(nacido: int, precio_pool: float, notional: float,
                tocado: Optional[bool]) -> None:
        if nacido > corte or not precio_pool:
            return
        ref = _precio_en(precios, nacido)
        if not ref:
            return
        dist = abs(precio_pool - ref) / ref * 100
        g = _grupo(dist)
        if g is None or notional <= 0:
            return
        out.append({"grupo": g, "notional": notional, "tocado": bool(tocado),
                    # El día de nacimiento, para poder normalizar el notional
                    # contra lo que era normal ESE día. Ver `medir`.
                    "dia": nacido // 86_400_000})

    # Vivos: nunca los tocaron.
    for p in d.get("pools") or []:
        agregar(p.get("nacido_en"), p.get("precio"),
                p.get("notional_usd") or 0.0, False)

    # Barridos: tocados, pero sólo cuenta si fue DENTRO del horizonte.
    for b in d.get("barridos") or []:
        velas = b.get("velas_vivo")
        if velas is None:
            continue
        nacido = _ts(b["t"]) - int(velas * MIN_POR_VELA * 60 * 1000)
        agregar(nacido, b.get("precio"), b.get("notional_usd") or 0.0,
                velas <= horizonte_velas)

    return out


def medir(obs: List[Dict], relativo: bool = False) -> Dict:
    """
    Tasa de toque de los pools grandes contra los chicos, a igual distancia.

    El corte entre grande y chico es la MEDIANA DEL PROPIO GRUPO, no un valor
    fijo: el notional típico de un pool a 0,5% no tiene nada que ver con el de
    uno a 15%, y un umbral común haría que "grande" signifique cosas distintas
    en cada fila.

    EL CONFUSOR QUE OBLIGA AL MODO `relativo`
    -----------------------------------------
    En un día volátil los pools nacen más grandes —hay más OI moviéndose— y
    además el precio recorre más, así que toca más niveles. Eso solo ya
    produce "los grandes se tocan más" sin que la liquidez atraiga nada.

    Con `relativo=True` el notional de cada pool se divide por la mediana de
    los pools nacidos ESE MISMO DÍA. Así "grande" pasa a significar "grande
    para su día" y la comparación deja de mezclar días tranquilos con días
    movidos. Si el efecto sobrevive, no era la volatilidad.
    """
    if relativo:
        por_dia: Dict[int, List[float]] = {}
        for o in obs:
            por_dia.setdefault(o["dia"], []).append(o["notional"])
        mediana_dia = {d: sorted(v)[len(v) // 2] for d, v in por_dia.items()}
        obs = [{**o, "notional": o["notional"] / mediana_dia[o["dia"]]}
               for o in obs if mediana_dia.get(o["dia"])]

    filas = []
    for g in range(len(BORDES)):
        grupo = [o for o in obs if o["grupo"] == g]
        if len(grupo) < 40:
            continue
        vols = sorted(o["notional"] for o in grupo)
        mediana = vols[len(vols) // 2]

        grandes = [o for o in grupo if o["notional"] > mediana]
        chicos = [o for o in grupo if o["notional"] <= mediana]
        if len(grandes) < 20 or len(chicos) < 20:
            continue

        kg = sum(1 for o in grandes if o["tocado"])
        kc = sum(1 for o in chicos if o["tocado"])
        pg, pc = kg / len(grandes), kc / len(chicos)

        filas.append({
            "hasta_pct": BORDES[g],
            "n": len(grupo),
            "grandes_n": len(grandes), "grandes_tasa": round(pg, 4),
            "grandes_ic": _wilson(kg, len(grandes)),
            "chicos_n": len(chicos), "chicos_tasa": round(pc, 4),
            "chicos_ic": _wilson(kc, len(chicos)),
            "diferencia": round(pg - pc, 4),
        })

    return {"filas": filas, "n_total": len(obs)}


def quintiles(obs: List[Dict], banda: float) -> List[Dict]:
    """
    Tasa de toque por quintil de notional dentro de una banda de distancia.

    Es más convincente que el corte en dos: un artefacto puede inventar una
    diferencia entre dos grupos, pero que la tasa suba escalón por escalón a
    medida que sube el notional —dosis y respuesta— ya pide una explicación
    que el azar no da.
    """
    if banda not in BORDES:
        return []
    g = BORDES.index(banda)

    por_dia: Dict[int, List[float]] = {}
    for o in obs:
        por_dia.setdefault(o["dia"], []).append(o["notional"])
    mediana_dia = {d: sorted(v)[len(v) // 2] for d, v in por_dia.items()}

    grupo = [{**o, "rel": o["notional"] / mediana_dia[o["dia"]]}
             for o in obs if o["grupo"] == g and mediana_dia.get(o["dia"])]
    if len(grupo) < 100:
        return []

    grupo.sort(key=lambda o: o["rel"])
    q = len(grupo) // 5
    out = []
    for i in range(5):
        tramo = grupo[i * q:(i + 1) * q] if i < 4 else grupo[4 * q:]
        k = sum(1 for o in tramo if o["tocado"])
        out.append({"quintil": i + 1, "n": len(tramo),
                    "tasa": round(k / len(tramo), 4),
                    "ic95": _wilson(k, len(tramo))})
    return out


def correr(symbol: str) -> Optional[Dict]:
    ruta = DATA_DIR / f"liq_pools_eventos_{symbol}.json"
    if not ruta.exists():
        print(f"{symbol}: falta {ruta.name}")
        return None

    d = json.loads(ruta.read_text(encoding="utf-8"))
    obs = observaciones(d)

    print(f"\n{'=' * 78}")
    print(f"{symbol} — ¿se tocan más los pools grandes, a igual distancia?")
    print(f"ventana {d.get('dias')}d · horizonte {HORIZONTE_H:g}h · "
          f"{len(obs)} pools con horizonte completo")
    print(f"{'=' * 78}")

    salida = {}
    for etiqueta, rel in (("notional CRUDO", False),
                          ("notional RELATIVO al día (sin volatilidad)", True)):
        r = medir(obs, relativo=rel)
        salida["relativo" if rel else "crudo"] = r
        print(f"\n  {etiqueta}")
        print(f"  {'distancia':>10} {'n':>7} {'grandes':>9} {'chicos':>9} "
              f"{'dif':>8}")
        for f in r["filas"]:
            sig = ""
            # Si los intervalos no se solapan, la diferencia no es ruido.
            if f["grandes_ic"][0] > f["chicos_ic"][1]:
                sig = "  <- grandes MAS"
            elif f["chicos_ic"][0] > f["grandes_ic"][1]:
                sig = "  <- chicos MAS"
            print(f"  {'<' + str(f['hasta_pct']) + '%':>10} {f['n']:>7} "
                  f"{f['grandes_tasa']:>9.1%} {f['chicos_tasa']:>9.1%} "
                  f"{f['diferencia']:>+8.1%}{sig}")

    for banda in (2.0, 3.0):
        qs = quintiles(obs, banda)
        if not qs:
            continue
        print(f"\n  dosis y respuesta en la banda <{banda}%")
        for q in qs:
            print(f"    Q{q['quintil']}  n={q['n']:>6}  tasa {q['tasa']:>6.1%}"
                  f"   IC95 [{q['ic95'][0]:.3f}, {q['ic95'][1]:.3f}]")
        salida[f"quintiles_{banda}"] = qs

    return salida


def main() -> int:
    symbols = sys.argv[1:] or ["BTCUSDT"]
    for s in symbols:
        correr(s.upper())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
