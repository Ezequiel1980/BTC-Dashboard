"""
ranking.py — ¿qué ballenas aciertan sus entradas, y vale la pena seguirlas?

Se mide con los fills que el tracker ya guarda (precio, tamaño, dirección de cada operación), sin API extra.

QUÉ SE MIDE
-----------
Para cada ENTRADA (Open Long / Open Short, agrupadas por wallet, moneda, dirección y tramo de 15 minutos)
se mira qué hizo el precio H horas después (4 y 24) y se le RESTA lo que habría rendido entrar a ciegas en
esa moneda y dirección en cualquier momento de la ventana:

    ventaja = dirección × (retorno_posterior − deriva_de_la_moneda)

Sin esa resta, en un mercado que baja todo el que está corto "acierta" y el ranking premia a quien tuvo la
tendencia a favor, no a quien eligió bien el momento (la tasa base: un acierto del 75% puede ser lo que da el azar).

FUERA DE MUESTRA
----------------
Las wallets se eligen del leaderboard POR haber ganado. Medirlas en el período en que ganaron es medir el
filtro. Por eso el ranking sólo cuenta las entradas POSTERIORES al día en que se empezó a seguir a cada una
(`added_at`); lo anterior se muestra aparte como "histórico (sesgado)" y no ordena nada.

SOBRE LA SUERTE
---------------
- Los días son la unidad (las entradas de un mismo día no son independientes): media de la ventaja diaria
  y error estándar entre días. El puntaje es el LÍMITE INFERIOR (media − 1,28·error): una ballena con pocas
  entradas no puede subir al tope por una racha.
- Con 40+ ballenas, alguna sale primera por azar. Por eso: "significativa" exige p < 0,05 / nº de ballenas
  (Bonferroni), y la PRUEBA DE PERSISTENCIA mira si las mejores de la primera mitad de la ventana siguen
  teniendo ventaja en la segunda. Eso, y no el ranking, es lo que dice si seguirlas sirve.
"""

from __future__ import annotations

import json
import logging
import math
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

logger = logging.getLogger(__name__)

BUCKET_MS = 15 * 60 * 1000
BUCKETS_POR_HORA = 4
HORIZONTES_H = (4, 24)
HORIZONTE_PUNTAJE = 24
MIN_DIAS = 8                 # días con entradas medibles para entrar al ranking
Z_LIMITE = 1.28              # límite inferior al 90% (una cola)
BPS = 1e4


# --- Carga ------------------------------------------------------------------

# El filtro de "perpetuos" (sin spot ni pares @/): compartido con retencion.py, que guarda las MISMAS sumas para los días ya archivados.
PERP = "dir NOT IN ('Buy', 'Sell') AND coin NOT LIKE '@%' AND coin NOT LIKE '%/%'"


def _corte_agregados(conn: sqlite3.Connection) -> int:
    """Frontera de la retención (epoch ms): antes de ella mandan las tablas rhwt_agg_*, desde ella rhwt_fills. 0 = retención sin usar: todo sale de rhwt_fills."""
    try:
        r = conn.execute("SELECT corte FROM rhwt_agg_meta WHERE id = 1").fetchone()
    except sqlite3.OperationalError:       # base sin las tablas nuevas
        return 0
    return int(r[0]) if r and r[0] else 0


def cargar(conn: sqlite3.Connection, direcciones: Sequence[str]) -> Dict:
    """
    Las cuatro tablas que necesita el cálculo, agregadas en SQL (son millones de fills). Con retención activa se leen los fills crudos DESDE el corte y, para lo
    anterior, los agregados que guardó retencion.py (mismas sumas, mismos filtros): el resultado es el mismo que si todos los fills siguieran en la tabla.
    Un fill crudo anterior al corte se IGNORA aunque exista (ya está sumado en los agregados): así nunca se cuenta dos veces.
    """
    q = f"fill_time / {BUCKET_MS}"
    perp = PERP
    corte = _corte_agregados(conn)
    desde = " AND fill_time >= ?" if corte else ""
    pd = [corte] if corte else []
    precios = conn.execute(
        f"SELECT coin, {q} b, SUM(px * sz) / SUM(sz) FROM rhwt_fills WHERE {perp} AND sz > 0{desde} GROUP BY coin, b", pd
    ).fetchall()
    marcas = ",".join("?" * len(direcciones))
    entradas = conn.execute(
        f"SELECT wallet, coin, dir, {q} b, SUM(px * sz), SUM(sz) FROM rhwt_fills "
        f"WHERE wallet IN ({marcas}) AND dir IN ('Open Long', 'Open Short') AND sz > 0{desde} GROUP BY wallet, coin, dir, b",
        list(direcciones) + pd).fetchall()
    cierres = conn.execute(
        f"SELECT wallet, coin, {q} b, SUM(closed_pnl) FROM rhwt_fills "
        f"WHERE wallet IN ({marcas}) AND dir LIKE 'Close%'{desde} GROUP BY wallet, coin, b",
        list(direcciones) + pd).fetchall()
    resultado = conn.execute(
        f"SELECT wallet, SUM(COALESCE(closed_pnl, 0)), SUM(COALESCE(fee, 0)) FROM rhwt_fills "
        f"WHERE wallet IN ({marcas}) AND {perp}{desde} GROUP BY wallet", list(direcciones) + pd).fetchall()
    if corte:
        # Los tramos de 15 min nunca quedan partidos por el corte (es medianoche UTC): lo viejo y lo nuevo son claves distintas y sólo se unen y se ordenan como
        # las ordenaría el GROUP BY. Los totales por wallet sí se suman (agregado + crudo).
        precios = sorted(
            [tuple(r) for r in conn.execute("SELECT coin, b, sum_pxsz / sum_sz FROM rhwt_agg_precios WHERE sum_sz > 0")] + [tuple(r) for r in precios],
            key=lambda r: (r[0], r[1]))
        entradas = sorted(
            [tuple(r) for r in conn.execute(
                f"SELECT wallet, coin, dir, b, sum_pxsz, sum_sz FROM rhwt_agg_entradas WHERE wallet IN ({marcas})", list(direcciones))] + [tuple(r) for r in entradas],
            key=lambda r: (r[0], r[1], r[2], r[3]))
        cierres = sorted(
            [tuple(r) for r in conn.execute(
                f"SELECT wallet, coin, b, sum_pnl FROM rhwt_agg_cierres WHERE wallet IN ({marcas})", list(direcciones))] + [tuple(r) for r in cierres],
            key=lambda r: (r[0], r[1], r[2]))
        total: Dict[str, List[float]] = {}
        for w, p, f in conn.execute(f"SELECT wallet, sum_pnl, sum_fee FROM rhwt_agg_resultado WHERE wallet IN ({marcas})", list(direcciones)):
            total[w] = [p, f]
        for w, p, f in resultado:
            acum = total.setdefault(w, [0.0, 0.0])
            acum[0] += p or 0.0
            acum[1] += f or 0.0
        resultado = [(w, p, f) for w, (p, f) in sorted(total.items())]
    inicio: Dict[str, int] = {}
    try:        # desde cuándo se la sigue: lo anterior es historial de una wallet ya elegida por haber ganado
        for addr, added in conn.execute(
                f"SELECT address, added_at FROM rhwt_tracked_wallets WHERE address IN ({marcas})", list(direcciones)):
            inicio[addr] = int(datetime.strptime(added, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).timestamp() * 1000)
    except (sqlite3.OperationalError, ValueError, TypeError):
        pass
    return {"precios": precios, "entradas": entradas, "cierres": cierres, "resultado": resultado, "inicio": inicio}


# --- Precios ----------------------------------------------------------------

def series_de_precios(filas: Sequence[Tuple]) -> Dict[str, Tuple[np.ndarray, np.ndarray]]:
    por_moneda: Dict[str, List[Tuple[int, float]]] = {}
    for coin, b, px in filas:
        if px and px > 0:                          # el feed a veces manda precio 0
            por_moneda.setdefault(coin, []).append((int(b), float(px)))
    out = {}
    for coin, v in por_moneda.items():
        v.sort()
        out[coin] = (np.array([x[0] for x in v]), np.array([x[1] for x in v]))
    return out


def precios_despues(serie: Tuple[np.ndarray, np.ndarray], objetivos: np.ndarray, tolerancia: int) -> np.ndarray:
    """Último precio observado en o antes del tramo objetivo; NaN si el dato más cercano está a más de
    `tolerancia` tramos (o si el objetivo todavía no llegó)."""
    b, p = serie
    idx = np.searchsorted(b, objetivos, side="right") - 1
    ok = (idx >= 0) & (objetivos <= b[-1] + tolerancia)
    idx = np.clip(idx, 0, len(b) - 1)
    ok &= (objetivos - b[idx]) <= tolerancia
    return np.where(ok, p[idx], np.nan)


def deriva(serie: Tuple[np.ndarray, np.ndarray], horas: int) -> float:
    """Retorno medio a `horas` entrando en CUALQUIER tramo con precio: la tasa base de esa moneda."""
    b, p = serie
    h = horas * BUCKETS_POR_HORA
    despues = precios_despues(serie, b + h, tolerancia=max(2, h // 4))
    r = despues / p - 1.0
    r = r[~np.isnan(r)]
    return float(r.mean()) if len(r) else 0.0


# --- Cálculo ----------------------------------------------------------------

def _p_dos_colas(t: float) -> float:
    return math.erfc(abs(t) / math.sqrt(2))


def _stats_dias(dias: Dict[int, float]) -> Optional[Dict]:
    v = np.array(list(dias.values()))
    n = len(v)
    if n < 2:
        return None
    se = float(v.std(ddof=1) / math.sqrt(n))
    media = float(v.mean())
    return {"n": n, "media": media, "se": se, "t": media / se if se > 0 else 0.0}


def _spearman(a: np.ndarray, b: np.ndarray) -> Optional[float]:
    if len(a) < 5:
        return None
    ra, rb = np.argsort(np.argsort(a)), np.argsort(np.argsort(b))
    if ra.std() == 0 or rb.std() == 0:
        return None
    return float(np.corrcoef(ra, rb)[0, 1])


def _evaluar(datos: Dict, series: Dict, derivas: Dict, oos: bool) -> Tuple[Dict[str, Dict], List[int]]:
    """
    Estadísticas por wallet. Con `oos=True` sólo cuentan las entradas POSTERIORES al día en que se empezó a
    seguirla (`datos["inicio"]`): antes de eso la wallet fue elegida justamente porque le fue bien, y medirla
    ahí es medir el filtro, no su habilidad.
    """
    inicio = datos.get("inicio") or {}
    ventajas: Dict[str, Dict[int, Dict[int, List[Tuple[float, float]]]]] = {}
    notional_total: Dict[str, float] = {}
    n_entradas: Dict[str, int] = {}
    todos_los_dias: List[int] = []
    por_wallet_coin: Dict[Tuple[str, str], List[Tuple[int, int, float, float]]] = {}
    for wallet, coin, dir_, b, notional, sz in datos["entradas"]:
        if coin not in series or not sz or sz <= 0 or not notional or notional <= 0:
            continue
        if oos and int(b) * BUCKET_MS < inicio.get(wallet, 0):
            continue
        por_wallet_coin.setdefault((wallet, coin), []).append(
            (int(b), 1 if dir_ == "Open Long" else -1, float(notional), float(notional) / float(sz)))
    for (wallet, coin), filas in por_wallet_coin.items():
        b = np.array([f[0] for f in filas])
        d = np.array([f[1] for f in filas])
        n = np.array([f[2] for f in filas])
        px = np.array([f[3] for f in filas])
        for h in HORIZONTES_H:
            hb = h * BUCKETS_POR_HORA
            despues = precios_despues(series[coin], b + hb, tolerancia=max(2, hb // 4))
            ventaja = d * ((despues / px - 1.0) - derivas[(coin, h)])
            for bi, ni, vi in zip(b, n, ventaja):
                if np.isnan(vi):
                    continue
                dia = int(bi * BUCKET_MS // 86_400_000)
                ventajas.setdefault(wallet, {}).setdefault(h, {}).setdefault(dia, []).append((float(ni), float(vi)))
        notional_total[wallet] = notional_total.get(wallet, 0.0) + float(n.sum())
        n_entradas[wallet] = n_entradas.get(wallet, 0) + len(b)
        todos_los_dias.extend(int(x * BUCKET_MS // 86_400_000) for x in b)

    corte = int(np.median(todos_los_dias)) if todos_los_dias else 0

    def por_dia(wallet: str, h: int, filtro=None) -> Dict[int, float]:
        out = {}
        for dia, v in ventajas.get(wallet, {}).get(h, {}).items():
            if filtro and not filtro(dia):
                continue
            w = sum(x[0] for x in v)
            if w > 0:
                out[dia] = sum(x[0] * x[1] for x in v) / w
        return out

    out: Dict[str, Dict] = {}
    for wallet in ventajas:
        fila: Dict = {"entradas": n_entradas.get(wallet, 0), "notional_entradas": notional_total.get(wallet, 0.0)}
        for h in HORIZONTES_H:
            s = _stats_dias(por_dia(wallet, h))
            fila[f"dias_{h}h"] = s["n"] if s else 0
            fila[f"ventaja_{h}h_bps"] = round(s["media"] * BPS, 1) if s else None
            if h == HORIZONTE_PUNTAJE and s:
                fila["t"] = round(s["t"], 2)
                fila["puntaje_bps"] = round((s["media"] - Z_LIMITE * s["se"]) * BPS, 1)
                fila["p"] = _p_dos_colas(s["t"])
        fila["_h1"] = _stats_dias(por_dia(wallet, HORIZONTE_PUNTAJE, lambda d: d <= corte))
        fila["_h2"] = _stats_dias(por_dia(wallet, HORIZONTE_PUNTAJE, lambda d: d > corte))
        fila["h1_bps"] = round(fila["_h1"]["media"] * BPS, 1) if fila["_h1"] else None
        fila["h2_bps"] = round(fila["_h2"]["media"] * BPS, 1) if fila["_h2"] else None
        out[wallet] = fila
    return out, todos_los_dias


def calcular(datos: Dict, ahora: Optional[datetime] = None) -> Dict:
    ahora = ahora or datetime.now(timezone.utc)
    series = series_de_precios(datos["precios"])
    derivas = {(c, h): deriva(s, h) for c, s in series.items() for h in HORIZONTES_H}
    oos, dias_oos = _evaluar(datos, series, derivas, oos=True)
    hist, dias_hist = _evaluar(datos, series, derivas, oos=False)

    cierres_por_wallet: Dict[str, List[float]] = {}
    for wallet, _coin, _b, pnl in datos["cierres"]:
        if pnl:
            cierres_por_wallet.setdefault(wallet, []).append(float(pnl))
    neto = {w: (float(p or 0) - float(f or 0)) for w, p, f in datos["resultado"]}

    filas: List[Dict] = []
    for wallet in sorted(set(hist) | set(neto)):
        fila: Dict = {"wallet": wallet, "pnl_neto": neto.get(wallet)}
        cs = cierres_por_wallet.get(wallet, [])
        fila["n_cierres"] = len(cs)
        fila["acierto_cierres_pct"] = round(100 * sum(1 for x in cs if x > 0) / len(cs), 1) if cs else None
        h, o = hist.get(wallet, {}), oos.get(wallet, {})
        fila["entradas"] = h.get("entradas", 0)
        fila["notional_entradas"] = h.get("notional_entradas", 0.0)
        fila["hist_24h_bps"] = h.get("ventaja_24h_bps")
        fila["hist_dias"] = h.get("dias_24h", 0)
        for k in ("ventaja_4h_bps", "ventaja_24h_bps", "t", "puntaje_bps", "h1_bps", "h2_bps"):
            fila[k] = o.get(k)
        fila["dias_24h"] = o.get("dias_24h", 0)
        fila["_h1"], fila["_h2"] = o.get("_h1"), o.get("_h2")
        fila["_p"] = o.get("p")
        fila["ranking"] = fila["dias_24h"] >= MIN_DIAS and fila["puntaje_bps"] is not None
        filas.append(fila)

    rankeadas = [f for f in filas if f["ranking"]]
    n_rank = max(len(rankeadas), 1)
    for f in rankeadas:
        f["significativa"] = bool(f["_p"] < 0.05 / n_rank and f["ventaja_24h_bps"] > 0)
    rankeadas.sort(key=lambda f: f["puntaje_bps"], reverse=True)
    for i, f in enumerate(rankeadas, 1):
        f["posicion"] = i
    persistencia = _persistencia(rankeadas)
    observacion = sorted((f for f in filas if not f["ranking"]),
                         key=lambda f: -(f["hist_24h_bps"] if f["hist_24h_bps"] is not None else -1e9))
    for f in filas:
        for k in ("_h1", "_h2", "_p"):
            f.pop(k, None)

    dias = sorted(set(dias_hist))
    return {
        "calculado_at": ahora.strftime("%Y-%m-%d %H:%M:%S"),
        "ventana": {"dias": (dias[-1] - dias[0] + 1) if dias else 0,
                    "desde": _fecha(dias[0]) if dias else None, "hasta": _fecha(dias[-1]) if dias else None},
        "horizonte_puntaje_h": HORIZONTE_PUNTAJE,
        "min_dias": MIN_DIAS,
        "wallets": rankeadas,
        "en_observacion": observacion,
        "persistencia": persistencia,
    }


def _fecha(dia: int) -> str:
    return datetime.fromtimestamp(dia * 86400, timezone.utc).strftime("%Y-%m-%d")


def _persistencia(rankeadas: List[Dict]) -> Dict:
    """
    ¿Las que fueron las mejores en la 1ª mitad de la ventana siguen teniendo ventaja en la 2ª?
    Se ordena SÓLO con la 1ª mitad y se mide en la 2ª. Si fuera habilidad, el top de la 1ª mitad debería
    rendir bien en la 2ª y la correlación entre mitades ser positiva; si fuera suerte, el top se desinfla.
    """
    ok = [f for f in rankeadas if f["_h1"] and f["_h2"] and f["_h1"]["n"] >= 4 and f["_h2"]["n"] >= 4]
    if len(ok) < 6:
        return {"disponible": False, "motivo": "pocas ballenas con datos en las dos mitades", "n": len(ok)}
    lb1 = [f["_h1"]["media"] - Z_LIMITE * f["_h1"]["se"] for f in ok]
    h2 = np.array([f["_h2"]["media"] for f in ok])
    orden = np.argsort(lb1)[::-1]
    k = max(3, len(ok) // 4)
    top = orden[:k]
    corr = _spearman(np.array([f["_h1"]["media"] for f in ok]), h2)
    return {
        "disponible": True, "n": len(ok), "top_k": int(k),
        "top_h2_bps": round(float(h2[top].mean()) * BPS, 1),
        "todas_h2_bps": round(float(h2.mean()) * BPS, 1),
        "correlacion_mitades": None if corr is None else round(corr, 2),
    }


# --- Cache en disco ---------------------------------------------------------

def guardar(resultado: Dict, ruta: Path) -> None:
    tmp = ruta.with_suffix(".tmp")
    tmp.write_text(json.dumps(resultado, ensure_ascii=False), encoding="utf-8")
    tmp.replace(ruta)


def leer(ruta: Path) -> Optional[Dict]:
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
