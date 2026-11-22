#!/usr/bin/env python3
"""
iman_relevancia.py — ¿El imán debería usar la noción de "relevancia" que ahora usa la pared cercana?

PRE-REGISTRO (escrito ANTES de correr nada; no se cambia después de ver resultados)
-----------------------------------------------------------------------------------
Pregunta: el imán actual pondera TODOS los pools por gravedad (peso = notional / (1 + d/2%)²). La pared
cercana, desde el 2026-11-22, sólo considera zonas RELEVANTES (ventana de 0,5%, >= 35% de la mayor zona de
±5%). ¿Un imán calculado sólo con zonas relevantes anticipa mejor hacia dónde va el precio?

Predictores (todos en [-1, 1], positivo = tira hacia arriba), reconstruidos HORA A HORA con lo que el modelo
sabía en ese momento (pools vivos en t = nacidos <= t y no muertos <= t):
  A20    gravedad sobre todos los pools hasta ±20%  (el imán de producción v1)
  A60    lo mismo hasta ±60%                         (el imán de producción v2, desde 2026-11-22)
  A5     lo mismo hasta ±5%                          (control: aísla el recorte de rango del filtro de relevancia)
  B5     gravedad sólo sobre zonas relevantes de ±5% (la noción nueva)
  NAIVE  (shorts - longs) / total dentro de ±5%, sin ponderar (piso de comparación)
  Bnear  signo de la zona relevante más cercana      (+1 arriba, -1 abajo)
  Dnear  signo de la zona más cercana con >= 1% de la mayor (el "pool pegado al precio" que NO queremos)

Resultado: retorno logarítmico futuro a 4 h, 24 h y 72 h (precio de cierre de la vela de 1 h).
Estadístico: correlación de Spearman entre predictor y retorno futuro, por símbolo, promediada entre los 12
símbolos (ρ̄). Es insensible a la deriva del mercado (la ventana es de caída: una tasa de acierto de signo
saldría sesgada y se compararía contra una tasa base que cambia con el símbolo).

CONTRASTES PRIMARIOS (4): (B5 − A5) y (Bnear − Dnear), cada uno a 24 h y a 72 h. Son los que aíslan la
relevancia: B5 vs A5 comparan el mismo rango con y sin el filtro; Bnear vs Dnear, "cercano relevante" contra
"cercano a secas". El resto (21 combinaciones en total) es exploratorio y se reporta completo.

NULO: desplazamiento circular del predictor (mismo desplazamiento para todos los símbolos, para conservar la
correlación entre ellos), todos los desplazamientos posibles de >= 48 h (enumeración exacta, sin azar). IC de
las diferencias: bootstrap por bloques de 72 h, común a todos los símbolos. Corrección de Holm sobre los 4
contrastes primarios.

REGLA DE DECISIÓN (fijada antes): el imán adopta la noción de relevancia SÓLO SI, en AMBOS horizontes, la
diferencia es > 0, su IC95 excluye 0, B5 tiene ρ̄ > 0 con p < 0,05 contra el nulo y el signo de la diferencia se
mantiene en las dos mitades de la ventana. En cualquier otro caso NO se cambia nada. Se reporta además la
diferencia mínima detectable (≈ 2,8 × desvío del nulo): si es mayor que cualquier efecto plausible, el
resultado "sin diferencia" significa "no se pudo distinguir", no "son iguales".

PUERTA DE FIDELIDAD (antes de mirar predicción): el A20 reconstruido tiene que parecerse al imán que la
bitácora registró en vivo (iman_bitacora.jsonl, columna 1h) en las mismas horas.

LIMITES CONOCIDOS: la salida del modelo trae los pools muertos de los últimos 21 días (BARRIDOS_VENTANA_H=504)
y el modelo arranca hace 28 días, así que se usan las horas de los últimos 21 días y hay un arranque en frío de
7 días (pools nacidos antes del arranque no se conocen). Son ~18-20 días de mercado: potencia baja.

    python investigacion/iman_relevancia.py --datos <carpeta con liq_pools_eventos_*.json e iman_bitacora.jsonl>
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

HORIZONTES_H = (4, 24, 72)
PREDICTORES = ("A20", "A60", "A5", "B5", "NAIVE", "Bnear", "Dnear")
D0 = 0.02                 # distancia de referencia de la gravedad (igual que el imán de producción)
ANCHO_ZONA = 0.005        # ventana de una zona, como fracción del precio (igual que paredRelevante)
BIN = 0.0004              # grano del histograma de zonas (≈ una fila del mapa de 1h)
FRAC_RELEVANTE = 0.35     # igual que FRAC_RELEVANTE del front
FRAC_CUALQUIERA = 0.01    # "cualquier zona con algo": el control Dnear
BANDA = 0.05
VENTANA_BARRIDOS_H = 504  # lo que guarda el modelo de pools muertos
DESPLAZAMIENTO_MIN_H = 48
BLOQUE_H = 72
N_BOOT = 2000
SEMILLA = 20261122


# ───────────────────────────── datos ─────────────────────────────

def _ts(s: str) -> int:
    return int(datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp() * 1000)


def cargar_pools(ruta: Path) -> Dict:
    """Arrays de todos los pools con su ventana de vida (vivos y muertos), como en `_pools_con_vida` del render."""
    d = json.loads(ruta.read_text(encoding="utf-8"))
    pr, sh, nt, nace, muere = [], [], [], [], []
    for p in d.get("pools") or []:
        pr.append(p["precio"]); sh.append(p["lado"] == "short"); nt.append(p["notional_usd"])
        nace.append(p.get("nacido_en") or 0); muere.append(np.inf)
    for p in d.get("barridos") or []:
        m = _ts(p["t"])
        pr.append(p["precio"]); sh.append(p["lado"] == "short"); nt.append(p["notional_usd"])
        nace.append(m - (p.get("velas_vivo") or 0) * 300_000); muere.append(m)
    return {
        "symbol": d["symbol"], "generado_at": d["generado_at"], "desde": d["desde"], "precio": d["precio"],
        "pr": np.array(pr, float), "short": np.array(sh, bool), "nt": np.array(nt, float),
        "nace": np.array(nace, float), "muere": np.array(muere, float),
    }


def bajar_velas_1h(symbol: str, desde_ms: int, hasta_ms: int, cache: Path) -> pd.Series:
    """Cierres de 1 h indexados por la APERTURA de la vela. Con caché en disco (el estudio es reproducible)."""
    ruta = cache / f"velas1h_{symbol}.json"
    if ruta.exists():
        filas = json.loads(ruta.read_text())
    else:
        import requests
        filas, t = [], desde_ms
        while t < hasta_ms:
            r = requests.get("https://fapi.binance.com/fapi/v1/klines",
                             params={"symbol": symbol, "interval": "1h", "startTime": t, "limit": 1500}, timeout=30)
            r.raise_for_status()
            lote = r.json()
            if not lote:
                break
            filas += [[int(x[0]), float(x[4])] for x in lote]
            t = int(lote[-1][0]) + 3_600_000
            time.sleep(0.2)
        ruta.write_text(json.dumps(filas))
    return pd.Series({int(a): float(c) for a, c in filas}).sort_index()


# ───────────────────────────── predictores ─────────────────────────────

def _zonas_lado(h: np.ndarray, ventana: int, maximo: int = 40) -> List[Tuple[float, int]]:
    """Zonas de un lado, de mayor a menor, sin pisarse. h = liquidez por bin, indexada desde el precio hacia afuera.
    Devuelve [(liquidez, bin_del_borde_cercano)]."""
    h = h.copy()
    out = []
    for _ in range(maximo):
        w = np.convolve(h, np.ones(ventana), mode="full")[ventana - 1:ventana - 1 + len(h)]
        i = int(np.argmax(w))
        if w[i] <= 0:
            break
        seg = h[i:i + ventana]
        borde = i + int(np.argmax(seg > 0))
        out.append((float(w[i]), borde))
        h[i:i + ventana] = 0.0
    return out


def predictores_en(pools: Dict, t_ms: int, p: float) -> Dict[str, float]:
    vivo = (pools["nace"] <= t_ms) & (pools["muere"] > t_ms)
    pr, sh, nt = pools["pr"][vivo], pools["short"][vivo], pools["nt"][vivo]
    ok = np.where(sh, pr > p, pr < p)          # misma regla de vida que el resto: un long sólo existe bajo el precio
    pr, sh, nt = pr[ok], sh[ok], nt[ok]
    d = np.abs(pr - p) / p
    w = nt / (1.0 + d / D0) ** 2

    def score(mask) -> float:
        up, dn = w[mask & sh].sum(), w[mask & ~sh].sum()
        tot = up + dn
        return float((up - dn) / tot) if tot > 0 else math.nan

    res = {"A20": score(d <= 0.20), "A60": score(d <= 0.60), "A5": score(d <= BANDA)}
    m5 = d <= BANDA
    up, dn = nt[m5 & sh].sum(), nt[m5 & ~sh].sum()
    res["NAIVE"] = float((up - dn) / (up + dn)) if up + dn > 0 else math.nan

    # zonas de ±5%: bins desde el precio hacia afuera, por lado
    nb = int(BANDA / BIN) + 1
    ventana = max(1, int(round(ANCHO_ZONA / BIN)))
    zonas = []                                  # (liquidez, d_borde, es_short)
    for es_short in (True, False):
        m = m5 & (sh == es_short)
        k = np.floor(d[m] / BIN).astype(int)
        h = np.bincount(np.clip(k, 0, nb - 1), weights=nt[m], minlength=nb).astype(float)
        for liq, borde in _zonas_lado(h, ventana):
            zonas.append((liq, (borde * BIN + BIN / 2), es_short))
    if not zonas:
        res.update({"B5": math.nan, "Bnear": math.nan, "Dnear": math.nan})
        return res
    ref = max(z[0] for z in zonas)

    def gravedad(lista):
        up = sum(z[0] / (1 + z[1] / D0) ** 2 for z in lista if z[2])
        dn = sum(z[0] / (1 + z[1] / D0) ** 2 for z in lista if not z[2])
        return (up - dn) / (up + dn) if up + dn > 0 else math.nan

    rel = [z for z in zonas if z[0] >= FRAC_RELEVANTE * ref]
    cua = [z for z in zonas if z[0] >= FRAC_CUALQUIERA * ref]
    res["B5"] = float(gravedad(rel))
    res["Bnear"] = 1.0 if min(rel, key=lambda z: z[1])[2] else -1.0
    res["Dnear"] = 1.0 if min(cua, key=lambda z: z[1])[2] else -1.0
    return res


def construir_matrices(datos: Path, horas_atras: int = 21 * 24) -> Dict:
    cache = datos
    simbolos = sorted(p.name[len("liq_pools_eventos_"):-5] for p in datos.glob("liq_pools_eventos_*.json"))
    pools = {s: cargar_pools(datos / f"liq_pools_eventos_{s}.json") for s in simbolos}
    gen = min(_ts(v["generado_at"]) for v in pools.values())
    t0 = ((gen - horas_atras * 3_600_000) // 3_600_000 + 1) * 3_600_000
    tf = (gen // 3_600_000) * 3_600_000 - max(HORIZONTES_H) * 3_600_000
    ts = np.arange(t0, tf + 1, 3_600_000)
    K = len(ts)
    S = {pn: np.full((len(simbolos), K), np.nan) for pn in PREDICTORES}
    F = {h: np.full((len(simbolos), K), np.nan) for h in HORIZONTES_H}
    for i, s in enumerate(simbolos):
        velas = bajar_velas_1h(s, int(t0) - 7_200_000, gen + 3_600_000, cache)
        cierre = lambda t: velas.get(int(t) - 3_600_000, np.nan)     # cierre de la vela que TERMINA en t
        for k, t in enumerate(ts):
            p = cierre(t)
            if not np.isfinite(p):
                continue
            for pn, v in predictores_en(pools[s], int(t), p).items():
                S[pn][i, k] = v
            for h in HORIZONTES_H:
                q = cierre(t + h * 3_600_000)
                if np.isfinite(q):
                    F[h][i, k] = math.log(q / p)
        print(f"  {s}: listo", flush=True)
    return {"simbolos": simbolos, "ts": ts, "S": S, "F": F, "generado": {s: pools[s]["generado_at"] for s in simbolos}}


# ───────────────────────────── estadística ─────────────────────────────

def rho_medio(score: np.ndarray, fwd: np.ndarray, cols: Optional[np.ndarray] = None) -> float:
    """Spearman por símbolo (sobre los pares válidos) promediado entre símbolos."""
    rs = []
    for i in range(score.shape[0]):
        a, b = score[i], fwd[i]
        if cols is not None:
            a, b = a[cols], b[cols]
        m = np.isfinite(a) & np.isfinite(b)
        if m.sum() < 30 or np.nanstd(a[m]) == 0:
            continue
        rs.append(pd.Series(a[m]).corr(pd.Series(b[m]), method="spearman"))
    return float(np.mean(rs)) if rs else math.nan


def nulo_desplazamiento(score: np.ndarray, fwd: np.ndarray) -> np.ndarray:
    """ρ̄ con el predictor desplazado circularmente (todos los símbolos igual), todos los desplazamientos >= 48 h."""
    K = score.shape[1]
    return np.array([rho_medio(np.roll(score, s, axis=1), fwd) for s in range(DESPLAZAMIENTO_MIN_H, K - DESPLAZAMIENTO_MIN_H)])


def p_nulo(obs: float, nulo: np.ndarray) -> float:
    nulo = nulo[np.isfinite(nulo)]
    return float((1 + np.sum(np.abs(nulo) >= abs(obs))) / (1 + len(nulo)))


def bootstrap_bloques(sa: np.ndarray, sb: np.ndarray, fwd: np.ndarray, rng) -> Tuple[float, float]:
    """IC95 de ρ̄(sb) − ρ̄(sa): remuestrea BLOQUES de tiempo (común a todos los símbolos)."""
    K = sa.shape[1]
    nb = max(1, K // BLOQUE_H)
    difs = []
    for _ in range(N_BOOT):
        inicios = rng.integers(0, max(1, K - BLOQUE_H), size=nb)
        cols = np.concatenate([np.arange(s, s + BLOQUE_H) for s in inicios])
        difs.append(rho_medio(sb, fwd, cols) - rho_medio(sa, fwd, cols))
    difs = np.array([x for x in difs if np.isfinite(x)])
    return float(np.percentile(difs, 2.5)), float(np.percentile(difs, 97.5))


def holm(ps: List[float]) -> List[float]:
    orden = np.argsort(ps)
    aj = [0.0] * len(ps)
    previo = 0.0
    for rango, i in enumerate(orden):
        v = min(1.0, (len(ps) - rango) * ps[i])
        previo = max(previo, v)
        aj[i] = previo
    return aj


def fidelidad(datos: Path, M: Dict, simbolos: List[str]) -> Dict:
    """El A20 reconstruido contra el imán que la bitácora registró en vivo (columna 1h) en la misma hora."""
    filas = []
    with open(datos / "iman_bitacora.jsonl", encoding="utf-8") as fh:
        for l in fh:
            try:
                r = json.loads(l)
            except ValueError:
                continue
            if r.get("iman_v") or "1h" not in r or r["symbol"] not in simbolos:
                continue
            filas.append((r["symbol"], _ts(r["at"]), r["1h"]["score"]))
    df = pd.DataFrame(filas, columns=["s", "t", "score"])
    df["hora"] = (df["t"] // 3_600_000) * 3_600_000
    df = df[(df["t"] - df["hora"]) < 6 * 60_000]          # la lectura de los primeros minutos de cada hora
    df = df.groupby(["s", "hora"], as_index=False)["score"].first()
    ts = {int(t): k for k, t in enumerate(M["ts"])}
    a, b = [], []
    for s, hora, sc in df.itertuples(index=False):
        k = ts.get(int(hora))
        if k is not None and np.isfinite(M["S"]["A20"][simbolos.index(s), k]):
            a.append(M["S"]["A20"][simbolos.index(s), k]); b.append(sc)
    a, b = np.array(a), np.array(b)
    return {"n": int(len(a)), "correlacion": float(np.corrcoef(a, b)[0, 1]) if len(a) > 5 else None,
            "diferencia_abs_media": float(np.mean(np.abs(a - b))) if len(a) else None,
            "sesgo_medio": float(np.mean(a - b)) if len(a) else None}


def analizar(M: Dict, datos: Path) -> Dict:
    rng = np.random.default_rng(SEMILLA)
    simbolos, S, F = M["simbolos"], M["S"], M["F"]
    K = len(M["ts"])
    mitad = np.arange(K) < K // 2
    out = {"simbolos": simbolos, "horas": int(K), "desde": datetime.fromtimestamp(M["ts"][0] / 1000, timezone.utc).isoformat(),
           "hasta": datetime.fromtimestamp(M["ts"][-1] / 1000, timezone.utc).isoformat(), "generado": M["generado"],
           "fidelidad_vs_bitacora": fidelidad(datos, M, simbolos), "predictores": {}, "contrastes": [], "nulo_sd": {}}
    for pn in PREDICTORES:
        pos = float(np.nanmean(S[pn] > 0))
        out["predictores"][pn] = {"fraccion_positivo": round(pos, 4), "validos": int(np.isfinite(S[pn]).sum()), "por_horizonte": {}}
        for h in HORIZONTES_H:
            obs = rho_medio(S[pn], F[h])
            nulo = nulo_desplazamiento(S[pn], F[h])
            out["predictores"][pn]["por_horizonte"][str(h)] = {
                "rho_medio": round(obs, 4), "p_nulo": round(p_nulo(obs, nulo), 4), "nulo_sd": round(float(np.nanstd(nulo)), 4),
                "mitad1": round(rho_medio(S[pn], F[h], np.where(mitad)[0]), 4), "mitad2": round(rho_medio(S[pn], F[h], np.where(~mitad)[0]), 4),
                "por_simbolo": {s: round(rho_medio(S[pn][i:i + 1], F[h][i:i + 1]), 3) for i, s in enumerate(simbolos)},
            }
    # contrastes (primarios = 24 h y 72 h de los dos pares; el resto, exploratorio)
    pares = (("B5", "A5"), ("Bnear", "Dnear"), ("B5", "A20"), ("B5", "NAIVE"))
    for nuevo, base in pares:
        for h in HORIZONTES_H:
            # sólo las observaciones donde AMBOS predictores existen
            comun = np.isfinite(S[nuevo]) & np.isfinite(S[base])
            sn, sb = np.where(comun, S[nuevo], np.nan), np.where(comun, S[base], np.nan)
            dif = rho_medio(sn, F[h]) - rho_medio(sb, F[h])
            nul = np.array([rho_medio(np.roll(sn, s, axis=1), F[h]) - rho_medio(np.roll(sb, s, axis=1), F[h])
                            for s in range(DESPLAZAMIENTO_MIN_H, K - DESPLAZAMIENTO_MIN_H)])
            lo, hi = bootstrap_bloques(sb, sn, F[h], rng)
            d1 = rho_medio(sn, F[h], np.where(mitad)[0]) - rho_medio(sb, F[h], np.where(mitad)[0])
            d2 = rho_medio(sn, F[h], np.where(~mitad)[0]) - rho_medio(sb, F[h], np.where(~mitad)[0])
            out["contrastes"].append({
                "nuevo": nuevo, "base": base, "horizonte_h": h, "primario": (nuevo, base) in pares[:2] and h in (24, 72),
                "diferencia_rho": round(dif, 4), "ic95_bloques": [round(lo, 4), round(hi, 4)], "p_nulo": round(p_nulo(dif, nul), 4),
                "diferencia_minima_detectable": round(2.8 * float(np.nanstd(nul)), 4),
                "mitad1": round(d1, 4), "mitad2": round(d2, 4),
            })
    prim = [c for c in out["contrastes"] if c["primario"]]
    for c, a in zip(prim, holm([c["p_nulo"] for c in prim])):
        c["p_holm"] = round(a, 4)
    # regla de decisión pre-registrada
    def cumple(par):
        cs = [c for c in prim if (c["nuevo"], c["base"]) == par]
        return all(c["diferencia_rho"] > 0 and c["ic95_bloques"][0] > 0 and c["mitad1"] > 0 and c["mitad2"] > 0 for c in cs) and len(cs) == 2
    b5 = [out["predictores"]["B5"]["por_horizonte"][str(h)] for h in (24, 72)]
    out["decision"] = {
        "B5_vs_A5_cumple": cumple(("B5", "A5")), "Bnear_vs_Dnear_cumple": cumple(("Bnear", "Dnear")),
        "B5_rho_positivo_y_p<0.05": all(x["rho_medio"] > 0 and x["p_nulo"] < 0.05 for x in b5),
    }
    out["decision"]["adoptar_relevancia_en_el_iman"] = bool(out["decision"]["B5_vs_A5_cumple"] and out["decision"]["B5_rho_positivo_y_p<0.05"])
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--datos", required=True, type=Path)
    ap.add_argument("--salida", type=Path, default=RAIZ / "investigacion" / "iman_relevancia_resultado.json")
    a = ap.parse_args(argv)
    try:
        from validacion import registrar_intento
        registrar_intento("iman_relevancia", "7 predictores x 3 horizontes (4,24,72h); 4 contrastes primarios", n_configs=21,
                          fuente="iman_relevancia.py", params={"frac_relevante": FRAC_RELEVANTE, "ancho_zona": ANCHO_ZONA})
    except Exception as e:  # noqa: BLE001
        print("no se pudo registrar el intento:", e)
    M = construir_matrices(a.datos)
    res = analizar(M, a.datos)
    a.salida.write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: res[k] for k in ("horas", "desde", "hasta", "fidelidad_vs_bitacora", "decision")}, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
