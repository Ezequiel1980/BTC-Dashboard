"""
retencion.py — acota el crecimiento de `rhwt_fills` SIN cambiar ningún resultado del ranking.

POR QUÉ HACE FALTA
La tabla de fills crece ~30-45 MB por día (2,2 GB a los 74 días) y casi todo es historia vieja que nadie vuelve a leer fill por fill: el ranking sólo usa SUMAS
por tramo de 15 minutos (ver `ranking.cargar`). Esas sumas se pueden guardar y los fills crudos, archivar.

QUÉ HACE, DÍA POR DÍA (cada día UTC anterior al corte, en su propia transacción chica: el polling de fills no se bloquea)
  1. ARCHIVA el día completo (todas las columnas) en <archive_dir>/fills/AAAA-MM-DD.jsonl.gz, lo relee y verifica. Sin archivo verificado no se toca nada.
  2. En UNA transacción: suma los agregados del día (rhwt_agg_*), borra esos fills y adelanta el corte (rhwt_agg_meta). Los agregados se INSERTAN (no se
     suman en silencio): si alguna clave ya existiera es que el día se procesó dos veces y se aborta todo.
Quedan los últimos `dias_crudos` días de fills crudos (para /api/fills, las alertas y su deduplicación).

LO QUE GARANTIZA
  * El ranking sale IGUAL: las tablas agregadas guardan las mismas sumas que calculaba el SQL de `ranking.cargar` (mismos filtros), y un tramo de 15 minutos nunca
    queda partido por el corte (el corte es medianoche UTC). Con corte = 0 (retención apagada) `cargar` es exactamente el de antes.
  * Nada se cuenta dos veces: `cargar` sólo lee fills crudos DESDE el corte. Un fill anterior al corte que reaparezca (p. ej. si se reinicia el cursor de una wallet)
    se archiva (se fusiona con el archivo de su día, sin repetir) y se borra, pero NO se vuelve a sumar: por definición su día ya está agregado.
"""
from __future__ import annotations

import gzip
import json
import logging
import os
import time
from pathlib import Path
from typing import Dict, List, Optional

from .db import Database
from .ranking import BUCKET_MS, PERP

logger = logging.getLogger(__name__)

DIA_MS = 86_400_000
CLAVE_FILL = ("tx_hash", "wallet", "coin")


def _dia(ms: int) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(ms / 1000))


def _guardar_dia(carpeta: Path, dia: str, filas: List[dict]) -> int:
    """
    Escribe `filas` en <carpeta>/<dia>.jsonl.gz. Si ya hay un archivo de ese día se FUSIONA (sin repetir fills) en vez de pisarlo. Se relee y se verifica la cantidad
    antes de dejarlo en su lugar (temporal + rename). Devuelve cuántas filas quedan en el archivo.
    """
    carpeta.mkdir(parents=True, exist_ok=True)
    final = carpeta / f"{dia}.jsonl.gz"
    previas: List[dict] = []
    if final.exists():
        with gzip.open(final, "rt", encoding="utf-8") as f:
            previas = [json.loads(l) for l in f if l.strip()]
    vistas = {tuple(r[c] for c in CLAVE_FILL) for r in previas}
    todas = previas + [r for r in filas if tuple(r[c] for c in CLAVE_FILL) not in vistas]
    todas.sort(key=lambda r: (r["fill_time"], r["id"] if r.get("id") is not None else 0))
    tmp = carpeta / f"{dia}.jsonl.gz.tmp"
    with open(tmp, "wb") as crudo:
        with gzip.GzipFile(fileobj=crudo, mode="wb", mtime=0) as gz:
            for r in todas:
                gz.write((json.dumps(r, separators=(",", ":")) + "\n").encode("utf-8"))
        crudo.flush()
        os.fsync(crudo.fileno())
    with gzip.open(tmp, "rb") as f:
        leidas = sum(1 for _ in f)
    if leidas != len(todas):
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"archivo de {dia} incompleto: {leidas} de {len(todas)} filas")
    os.replace(tmp, final)
    return len(todas)


def _filas(conn, desde: Optional[int], hasta: int) -> List[dict]:
    cur = conn.execute("SELECT * FROM rhwt_fills WHERE fill_time < ?" + ("" if desde is None else " AND fill_time >= ?") + " ORDER BY fill_time, id",
                       (hasta,) if desde is None else (hasta, desde))
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, tuple(r))) for r in cur]


def _agregar_dia(conn, desde: int, hasta: int) -> None:
    """Las MISMAS sumas (y filtros) que `ranking.cargar`, para ese día, INSERTADAS en las tablas agregadas."""
    q = f"fill_time / {BUCKET_MS}"
    rango = "fill_time >= ? AND fill_time < ?"
    p = (desde, hasta)
    conn.execute(f"INSERT INTO rhwt_agg_precios (coin, b, sum_pxsz, sum_sz) SELECT coin, {q}, SUM(px * sz), SUM(sz) FROM rhwt_fills "
                 f"WHERE {PERP} AND sz > 0 AND {rango} GROUP BY coin, {q}", p)
    conn.execute(f"INSERT INTO rhwt_agg_entradas (wallet, coin, dir, b, sum_pxsz, sum_sz) SELECT wallet, coin, dir, {q}, SUM(px * sz), SUM(sz) FROM rhwt_fills "
                 f"WHERE dir IN ('Open Long', 'Open Short') AND sz > 0 AND {rango} GROUP BY wallet, coin, dir, {q}", p)
    conn.execute(f"INSERT INTO rhwt_agg_cierres (wallet, coin, b, sum_pnl) SELECT wallet, coin, {q}, SUM(closed_pnl) FROM rhwt_fills "
                 f"WHERE dir LIKE 'Close%' AND {rango} GROUP BY wallet, coin, {q}", p)
    # los totales por wallet SÍ se acumulan entre días (una fila por wallet, de toda la historia)
    conn.execute(f"INSERT INTO rhwt_agg_resultado (wallet, sum_pnl, sum_fee) SELECT wallet, SUM(COALESCE(closed_pnl, 0)), SUM(COALESCE(fee, 0)) FROM rhwt_fills "
                 f"WHERE {PERP} AND {rango} GROUP BY wallet "
                 f"ON CONFLICT(wallet) DO UPDATE SET sum_pnl = sum_pnl + excluded.sum_pnl, sum_fee = sum_fee + excluded.sum_fee", p)


def corte_actual(db: Database) -> int:
    with db.connect() as conn:
        r = conn.execute("SELECT corte FROM rhwt_agg_meta WHERE id = 1").fetchone()
    return int(r[0]) if r else 0


def retener(db: Database, dias_crudos: int, archive_dir: str, ahora_ms: Optional[int] = None, simular: bool = False) -> Dict:
    """
    Deja `dias_crudos` días de fills crudos y pasa lo anterior a agregados + archivo. `simular=True` no escribe nada: sólo cuenta qué haría.
    Devuelve {"ok", "dias", "filas", "tardios", "corte"}. Un día que falla se deja como estaba (no se borra) y se reintenta en la próxima corrida.
    """
    if dias_crudos < 1 or not archive_dir:
        return {"ok": False, "motivo": "retención apagada o sin carpeta de archivo", "dias": 0, "filas": 0, "tardios": 0}
    ahora_ms = ahora_ms if ahora_ms is not None else int(time.time() * 1000)
    corte_nuevo = ((ahora_ms - dias_crudos * DIA_MS) // DIA_MS) * DIA_MS
    carpeta = Path(archive_dir) / "fills"
    res: Dict = {"ok": True, "dias": 0, "filas": 0, "tardios": 0, "corte": corte_actual(db), "errores": []}

    if not simular:
        with db.connect() as conn:     # el índice por hora: sin él cada día recorrería toda la tabla (una sola vez; se crea fuera de cualquier transacción de datos)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_fills_time ON rhwt_fills(fill_time)")
    corte_previo = res["corte"]
    with db.connect() as conn:
        minimo = conn.execute("SELECT MIN(fill_time) FROM rhwt_fills").fetchone()[0]
    if minimo is None and not corte_previo:
        return res

    # 1) fills anteriores al corte que NO deberían estar (reaparecieron): se archivan y se borran, sin volver a sumarlos
    if corte_previo:
        with db.connect() as conn:
            tardios = _filas(conn, None, corte_previo)
        if tardios:
            res["tardios"] = len(tardios)
            logger.warning("retención: %d fill(s) anteriores al corte %s reaparecieron; se archivan y se borran SIN sumarlos (ya estaban agregados)", len(tardios), _dia(corte_previo))
            if not simular:
                por_dia: Dict[str, List[dict]] = {}
                for r in tardios:
                    por_dia.setdefault(_dia(r["fill_time"]), []).append(r)
                for dia, filas in por_dia.items():
                    _guardar_dia(carpeta, dia, filas)
                with db.connect() as conn:
                    cur = conn.execute("DELETE FROM rhwt_fills WHERE fill_time < ?", (corte_previo,))
                    if (cur.rowcount or 0) != len(tardios):
                        raise RuntimeError(f"fills tardíos: se archivaron {len(tardios)} y se borraron {cur.rowcount}")

    # 2) los días que faltan, de a uno
    inicio = corte_previo or (minimo // DIA_MS) * DIA_MS
    for dia_ini in range(inicio, corte_nuevo, DIA_MS):
        dia_fin = dia_ini + DIA_MS
        try:
            with db.connect() as conn:
                filas = _filas(conn, dia_ini, dia_fin)
            if simular:
                res["dias"] += 1
                res["filas"] += len(filas)
                continue
            if filas:
                _guardar_dia(carpeta, _dia(dia_ini), filas)                      # 1) archivar y verificar
            with db.connect() as conn:                                           # 2) UNA transacción: sumar, borrar, adelantar el corte
                if filas:
                    _agregar_dia(conn, dia_ini, dia_fin)
                    cur = conn.execute("DELETE FROM rhwt_fills WHERE fill_time >= ? AND fill_time < ?", (dia_ini, dia_fin))
                    if (cur.rowcount or 0) != len(filas):
                        raise RuntimeError(f"{_dia(dia_ini)}: se archivaron {len(filas)} y se borraron {cur.rowcount}")
                conn.execute("INSERT INTO rhwt_agg_meta (id, corte) VALUES (1, ?) ON CONFLICT(id) DO UPDATE SET corte = excluded.corte", (dia_fin,))
            res["dias"] += 1
            res["filas"] += len(filas)
            res["corte"] = dia_fin
        except Exception as e:                                                  # noqa: BLE001  un día que falla se deja como estaba; no se sigue (el corte tiene que ser contiguo)
            logger.exception("retención: falló el día %s; se detiene (se reintenta en la próxima corrida)", _dia(dia_ini))
            res["ok"] = False
            res["errores"].append(f"{_dia(dia_ini)}: {e}")
            break
    return res
