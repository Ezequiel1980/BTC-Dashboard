#!/usr/bin/env python3
"""
gestion_salidas_v4.py — Fase 20: ¿mover el stop a break-even con costos tras 4 cierres de 15m en ganancia mejora al bot?

Implementa el preregistro de docs/INVESTIGACION_ESTRATEGIAS.md (Fase 20, commit anterior a la primera corrida). NO toca el bot: reproduce las
señales del Setup A contra velas de 5 minutos, con la misma mecánica y los mismos costos que la Fase 8 (`gestion_salidas_test.py`, que se importa sin
modificar), y compara B0 (la actual) contra V4.

    python3 gestion_salidas_v4.py <bot_decisiones.jsonl> [<mas_archivos.jsonl|.gz> ...]

V4: tras llenarse la orden, cuenta velas de 15m COMPLETAS (apertura posterior a la vela de 5m del llenado) que CIERRAN en ganancia; con 4 seguidas, y si el
cierre ya está más allá del nivel, el stop pasa a entrada ± 7,5 pb (2 maker + 5,5 taker). Rige desde la vela de 5m siguiente a la que completó la racha.
"""

from __future__ import annotations

import gzip
import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Sequence

import gestion_salidas_test as G

RACHA = 4                                              # cierres de 15m seguidos en ganancia
PASO_15M = 900
BE_FRACCION = (G.COSTO_ENTRADA_PB + G.COSTO_SALIDA_PB) / 1e4        # 0,00075: entrada maker + salida taker
EDAD_MIN_H = G.HORIZONTE_H + G.VENTANA_ENTRADA_H                      # 76 h: sin horizonte truncado
SEMILLA = 20261119
REGLAS = ("B0", "V4")
# Fase 20b: la misma regla con velas de 5 minutos. `TF_REGLA` = duración (s) de la vela que se cuenta.
TF_REGLA = {"V4": 900, "V4_5m": 300}
# Fase 20c: break-even por EXCURSIÓN a favor (en R), rótulo "K<valor>": p. ej. "K1.5" arma cuando el precio llegó a +1,5R.
KGRID = (0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0, 2.5)


def k_de(regla: str):
    """El umbral en R de una regla "K<valor>", o None si no lo es."""
    if regla.startswith("K") and len(regla) > 1:
        try:
            return float(regla[1:])
        except ValueError:
            return None
    return None


def simular(senal: Dict, velas: Sequence[Sequence[float]], regla: str, *, mult_costo: float = 1.0) -> Dict:
    """
    Igual que `gestion_salidas_test.simular` salvo el disparo del break-even. B0 es la regla de hoy (se verifica en los tests que da
    exactamente lo mismo que la original). `velas`: [t_apertura_s, open, high, low, close] de 5 minutos, ordenadas.
    """
    kfac = k_de(regla)
    if regla != "B0" and regla not in TF_REGLA and kfac is None:
        raise ValueError(regla)
    tf = TF_REGLA.get(regla, PASO_15M)
    s = 1 if senal["side"] == "long" else -1
    e, tg = senal["entry"], senal["target"]
    if (tg - e) * s <= 0 or e <= 0:
        return {"llenado": False, "r": 0.0, "motivo": "señal inválida"}

    d = max(abs(e - senal["stop"]) / e, G.PISO_STOP)
    if abs(tg - e) / (e * d) < G.RR_MIN:
        return {"llenado": False, "r": 0.0, "motivo": "R:R < 3 tras el piso"}
    riesgo = e * d
    stop = e - s * riesgo

    i = 0
    while i < len(velas) and velas[i][0] < senal["ts"]:
        i += 1
    tope_fill = senal["ts"] + G.VENTANA_ENTRADA_H * 3600
    idx = None
    while i < len(velas) and velas[i][0] < tope_fill:
        _, _, hi, lo, _ = velas[i]
        if (lo <= e) if s == 1 else (hi >= e):
            idx = i
            break
        i += 1
    if idx is None:
        return {"llenado": False, "r": 0.0, "motivo": "no se llenó"}

    nivel_be = e * (1 + s * BE_FRACCION)
    disparo = e + s * kfac * riesgo if kfac is not None else None
    alcanzado = False
    mfe = 0.0                                              # máxima excursión a favor, en R, antes de la vela de salida
    t_fill = velas[idx][0]
    stop_act = stop
    racha = 0
    armado = False
    t_armado = None
    bruto = 0.0
    salidas = 0.0
    frac_stop = 0.0
    motivo = "horizonte"
    fin = min(len(velas), idx + G.HORIZONTE_H * 3600 // G.PASO_S)
    j_salida = fin - 1

    def sale(precio: float, frac: float) -> None:
        nonlocal bruto, salidas
        bruto += frac * s * (precio - e) / riesgo
        salidas += frac

    for j in range(idx, fin):
        t, _, hi, lo, cl = velas[j]
        if (lo <= stop_act) if s == 1 else (hi >= stop_act):
            motivo = "break-even" if armado else "stop"
            frac_stop = 1.0
            sale(stop_act, 1.0)
            j_salida = j
            break
        ext = hi if s == 1 else lo
        if (ext >= tg) if s == 1 else (ext <= tg):
            motivo = "objetivo"
            mfe = max(mfe, s * (tg - e) / riesgo)
            sale(tg, 1.0)
            j_salida = j
            break
        mfe = max(mfe, s * (ext - e) / riesgo)
        if kfac is not None and not armado:
            # se alcanzó el umbral; se arma en el primer cierre que ya esté más allá del nivel (igual criterio que V4: no se coloca un stop del lado equivocado)
            if not alcanzado and ((ext >= disparo) if s == 1 else (ext <= disparo)):
                alcanzado = True
            if alcanzado and ((cl >= nivel_be) if s == 1 else (cl <= nivel_be)):
                armado = True
                t_armado = t + G.PASO_S
                stop_act = nivel_be                       # rige desde la vela de 5m siguiente
        # ¿se completó una vela de la temporalidad de la regla? (de 15m: la última de 5m de cada :00/:15/:30/:45, la que empieza en el minuto 10 de
        # su cuarto de hora; de 5m: todas)
        if regla in TF_REGLA and not armado and t % tf == tf - G.PASO_S:
            abre_15m = t - (tf - G.PASO_S)
            if abre_15m > t_fill:                         # no cuenta la vela donde se llenó la orden
                en_ganancia = (cl > e) if s == 1 else (cl < e)
                racha = racha + 1 if en_ganancia else 0
                if racha >= RACHA and ((cl >= nivel_be) if s == 1 else (cl <= nivel_be)):
                    armado = True
                    t_armado = t + G.PASO_S
                    stop_act = nivel_be                   # rige desde la vela de 5m siguiente (el for sigue en j + 1)
            else:
                racha = 0
    else:
        sale(velas[fin - 1][4], 1.0)

    costo_pb = mult_costo * (G.COSTO_ENTRADA_PB + G.COSTO_SALIDA_PB * salidas)
    r = bruto - (costo_pb / 1e4) / d
    return {"llenado": True, "r": r, "motivo": motivo, "armado": armado, "t_armado": t_armado,
            "t_fill": t_fill, "t_salida": velas[j_salida][0], "riesgo_pct": d,
            "mfe_R": mfe, "horas": (velas[j_salida][0] - t_fill) / 3600}


# --- Datos -----------------------------------------------------------------

def leer_decisiones(rutas: Sequence[Path]) -> List[Dict]:
    """Une el log actual y sus archivos diarios (.jsonl o .jsonl.gz) y quita duplicados."""
    vistos, filas = set(), []
    for ruta in rutas:
        abrir = gzip.open if str(ruta).endswith(".gz") else open
        with abrir(ruta, "rt", encoding="utf-8") as fh:
            for linea in fh:
                if not linea.strip():
                    continue
                f = json.loads(linea)
                clave = (f.get("ts"), f.get("symbol"), f.get("side"), f.get("setup"), f.get("entry"), f.get("stop"), f.get("rr"))
                if clave in vistos:
                    continue
                vistos.add(clave)
                filas.append(f)
    return filas


def evaluar(res: Dict[str, List[float]], res_x2: List[float], dias: List[str], regla: str = "V4") -> Dict:
    """Las cinco condiciones del preregistro, para `regla` contra B0."""
    n = len(dias)
    base, r = res["B0"], res[regla]
    por_dia: Dict[str, float] = defaultdict(float)
    for x, b, d in zip(r, base, dias):
        por_dia[d] += x - b
    c = G.contraste_dias(por_dia, n, n_perm=10000, semilla=SEMILLA)
    mediana = sorted(set(dias))[len(set(dias)) // 2]
    ma = [x - b for x, b, d in zip(r, base, dias) if d < mediana]
    mb = [x - b for x, b, d in zip(r, base, dias) if d >= mediana]
    m1 = sum(ma) / len(ma) if ma else 0.0
    m2 = sum(mb) / len(mb) if mb else 0.0
    r_medio = sum(r) / n if n else 0.0
    cond = {
        "1_dif>=+0.15R": c["media"] >= 0.15,
        "2_p<0.01": c["p"] < 0.01,
        "3_r_medio>0": r_medio > 0,
        "4_ambas_mitades": m1 > 0 and m2 > 0,
        "5_r_medio>0_con_costo_x2": (sum(res_x2) / n if n else 0.0) > 0,
    }
    return {"r_medio_B0": sum(base) / n if n else 0.0, "r_medio_V4": r_medio, "r_medio_V4_costo_x2": sum(res_x2) / n if n else 0.0,
            "dif_media": c["media"], "p": c["p"], "n_dias": c["n_dias"], "mitad_1": m1, "mitad_2": m2,
            "condiciones": cond, "pasa": all(cond.values())}


def descriptivo(filas: List[Dict]) -> Dict:
    """Lo que NO decide pero se publica entero: qué se salva y qué se corta."""
    def media(xs):
        return sum(xs) / len(xs) if xs else 0.0
    salvados = [f for f in filas if f["B0"]["llenado"] and f["B0"]["motivo"] == "stop" and f["V4"]["motivo"] == "break-even"]
    cortados = [f for f in filas if f["B0"]["llenado"] and f["B0"]["motivo"] == "objetivo" and f["V4"]["motivo"] == "break-even"]
    otros_cambios = [f for f in filas if f["B0"]["llenado"] and f["V4"]["llenado"] and abs(f["V4"]["r"] - f["B0"]["r"]) > 1e-9
                     and f not in salvados and f not in cortados]
    armaron = [f for f in filas if f["V4"].get("armado")]
    por_motivo = defaultdict(list)
    for f in filas:
        if f["V4"]["llenado"]:
            por_motivo[f["V4"]["motivo"]].append(f["V4"]["r"])
    por_motivo_b0 = defaultdict(list)
    for f in filas:
        if f["B0"]["llenado"]:
            por_motivo_b0[f["B0"]["motivo"]].append(f["B0"]["r"])
    return {
        "operadas": sum(1 for f in filas if f["B0"]["llenado"]),
        "armaron_break_even": len(armaron),
        "stops_de_B0_salvados": {"n": len(salvados), "ganancia_media_R": media([f["V4"]["r"] - f["B0"]["r"] for f in salvados])},
        "ganadores_de_B0_cortados": {"n": len(cortados), "perdida_media_R": media([f["V4"]["r"] - f["B0"]["r"] for f in cortados])},
        "otros_cambios": {"n": len(otros_cambios), "media_R": media([f["V4"]["r"] - f["B0"]["r"] for f in otros_cambios])},
        "R_por_salida_V4": {k: {"n": len(v), "media": media(v)} for k, v in sorted(por_motivo.items())},
        "R_por_salida_B0": {k: {"n": len(v), "media": media(v)} for k, v in sorted(por_motivo_b0.items())},
    }


def main(argv: List[str]) -> int:
    # opciones: --regla V4|V4_5m (la regla bajo prueba; sus resultados van bajo la clave "V4") y --corte <epoch> (fija el universo de señales)
    args, regla, corte_fijo, i = [], "V4", None, 1
    while i < len(argv):
        if argv[i] == "--regla":
            regla, i = argv[i + 1], i + 2
        elif argv[i] == "--corte":
            corte_fijo, i = int(argv[i + 1]), i + 2
        else:
            args.append(argv[i])
            i += 1
    if regla not in TF_REGLA:
        raise SystemExit(f"regla desconocida: {regla} (usar {', '.join(TF_REGLA)})")
    rutas = [Path(a).expanduser() for a in (args or ["~/liq-collector/bot_decisiones.jsonl"])]
    filas = leer_decisiones(rutas)
    cache = Path(__file__).parent / "investigacion" / "cache"
    ahora = int(datetime.now(timezone.utc).timestamp())
    corte = corte_fijo if corte_fijo is not None else ahora - EDAD_MIN_H * 3600

    reporte: Dict = {"regla": regla, "semilla": SEMILLA, "corte_edad_h": EDAD_MIN_H, "corte_epoch": corte, "filas_decisiones": len(filas)}
    for nombre, simbolos in (("PRINCIPAL (BTC+ETH)", ["BTCUSDT", "ETHUSDT"]), ("ROBUSTEZ (resto, no decide)", None)):
        if simbolos is None:
            simbolos = sorted({f["symbol"] for f in filas} - {"BTCUSDT", "ETHUSDT"})
        senales = [sg for sg in G.extraer_senales(filas, simbolos) if sg["ts"] <= corte]
        if not senales:
            continue
        por_simbolo = defaultdict(list)
        for sg in senales:
            por_simbolo[sg["symbol"]].append(sg)
        res = {r: [] for r in REGLAS}
        res_x2: List[float] = []
        dias: List[str] = []
        detalle: List[Dict] = []
        for sym, lista in sorted(por_simbolo.items()):
            ini = min(x["ts"] for x in lista)
            fin = min(ahora, max(x["ts"] for x in lista) + (G.HORIZONTE_H + G.VENTANA_ENTRADA_H + 1) * 3600)
            velas = G.bajar_velas(sym, ini - 600, fin, cache)
            for sg in lista:
                dia = datetime.fromtimestamp(sg["ts"], timezone.utc).strftime("%Y-%m-%d")
                dias.append(dia)
                out = {"B0": simular(sg, velas, "B0"), "V4": simular(sg, velas, regla)}
                for r in REGLAS:
                    res[r].append(out[r]["r"])
                res_x2.append(simular(sg, velas, regla, mult_costo=2.0)["r"])
                detalle.append({"symbol": sym, "ts": sg["ts"], "side": sg["side"], "dia": dia, **out})
        ev = evaluar(res, res_x2, dias)
        desc = descriptivo(detalle)
        por_sym = {}
        for sym in sorted(por_simbolo):
            fs = [f for f in detalle if f["symbol"] == sym]
            por_sym[sym] = {"n": len(fs), "R_B0": sum(f["B0"]["r"] for f in fs) / len(fs), "R_V4": sum(f["V4"]["r"] for f in fs) / len(fs)}
        reporte[nombre] = {"n_senales": len(dias), "dias_distintos": len(set(dias)), "desde": min(dias), "hasta": max(dias),
                           "evaluacion": ev, "descriptivo": desc, "por_simbolo": por_sym, "detalle": detalle}

        print(f"\n=== {nombre}: {len(dias)} señales en {len(set(dias))} días ({min(dias)} a {max(dias)}) ===")
        print(f"R medio por señal (0 si no operó):  B0 {ev['r_medio_B0']:+.3f}   V4 {ev['r_medio_V4']:+.3f}   V4 con costo x2 {ev['r_medio_V4_costo_x2']:+.3f}")
        print(f"Diferencia V4 - B0: {ev['dif_media']:+.3f}R   p = {ev['p']:.4f}   mitad 1 {ev['mitad_1']:+.3f}   mitad 2 {ev['mitad_2']:+.3f}")
        for k, v in ev["condiciones"].items():
            print(f"   {'SI' if v else 'no'}  {k}")
        print(f"   => {'PASA las cinco' if ev['pasa'] else 'NO pasa'}")
        print(f"Operadas {desc['operadas']} · armaron break-even {desc['armaron_break_even']} · "
              f"stops salvados {desc['stops_de_B0_salvados']['n']} ({desc['stops_de_B0_salvados']['ganancia_media_R']:+.2f}R c/u) · "
              f"ganadores cortados {desc['ganadores_de_B0_cortados']['n']} ({desc['ganadores_de_B0_cortados']['perdida_media_R']:+.2f}R c/u) · "
              f"otros cambios {desc['otros_cambios']['n']} ({desc['otros_cambios']['media_R']:+.2f}R)")
        print("Salidas B0:", {k: f"{v['n']} ({v['media']:+.2f}R)" for k, v in desc["R_por_salida_B0"].items()})
        print("Salidas V4:", {k: f"{v['n']} ({v['media']:+.2f}R)" for k, v in desc["R_por_salida_V4"].items()})
        print("Por símbolo:", {k: f"n={v['n']} B0 {v['R_B0']:+.3f} V4 {v['R_V4']:+.3f}" for k, v in por_sym.items()})

    destino = Path(__file__).parent / "investigacion" / ("gestion_salidas_v4_resultado.json" if regla == "V4" else f"gestion_salidas_{regla.lower()}_resultado.json")
    destino.write_text(json.dumps(reporte, indent=2, default=float, ensure_ascii=False), encoding="utf-8")
    print(f"\nGuardado en {destino}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
