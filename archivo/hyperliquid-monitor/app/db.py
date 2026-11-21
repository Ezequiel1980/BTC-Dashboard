"""
SQLite: snapshots timestamped, no "estado actual".

La diferencia importa: el objetivo declarado es poder backtestear después, y
para eso hace falta la serie completa tal como se vio en cada momento, no la
última foto. Nada de esta tabla se sobreescribe — cada corrida agrega filas.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

SCHEMA = """
CREATE TABLE IF NOT EXISTS snapshots (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    ts                TEXT    NOT NULL,   -- ISO8601 UTC del ciclo de recolección
    coin              TEXT    NOT NULL,

    -- Crudo de la API, sin transformar (para poder recalcular scores después
    -- con otra fórmula sin volver a pedir nada).
    funding_hourly    REAL,               -- tasa por hora (nativa de HL)
    open_interest     REAL,               -- en unidades del activo
    open_interest_usd REAL,
    mark_px           REAL,
    oracle_px         REAL,
    mid_px            REAL,
    premium           REAL,
    day_ntl_vlm       REAL,               -- 24h rolling, USD
    hour_ntl_vlm      REAL,               -- de la vela 1h cerrada, USD
    hour_trades       INTEGER,

    -- Derivados. NULL cuando no hay historia suficiente: un 0 acá se leería
    -- como "sin divergencia", que es una afirmación que todavía no podemos
    -- hacer. Ver scoring.py.
    vol_ratio         REAL,
    vol_anomaly       INTEGER,
    funding_z         REAL,
    oi_z              REAL,
    divergence_score  REAL,
    n_samples         INTEGER NOT NULL DEFAULT 0,

    UNIQUE(ts, coin)
);

CREATE INDEX IF NOT EXISTS idx_snap_coin_ts ON snapshots(coin, ts);
CREATE INDEX IF NOT EXISTS idx_snap_ts      ON snapshots(ts);

-- Funding del mismo activo en otros exchanges. Tabla aparte porque su
-- cardinalidad es distinta (N activos x M venues) y porque es una señal
-- COMPLEMENTARIA, no la que pide el score principal (ver README).
CREATE TABLE IF NOT EXISTS venue_funding (
    ts             TEXT NOT NULL,
    coin           TEXT NOT NULL,
    venue          TEXT NOT NULL,
    raw_rate       REAL,
    interval_hours REAL,
    funding_hourly REAL,               -- normalizado, comparable entre venues
    PRIMARY KEY (ts, coin, venue)
);

CREATE INDEX IF NOT EXISTS idx_venue_coin_ts ON venue_funding(coin, ts);

-- Bitácora de corridas: sirve para distinguir "no hay datos porque el
-- colector nunca corrió" de "corrió y la API no devolvió nada", que en el
-- dashboard se ven igual.
CREATE TABLE IF NOT EXISTS runs (
    ts           TEXT PRIMARY KEY,
    ok           INTEGER NOT NULL,
    assets       INTEGER NOT NULL DEFAULT 0,
    candles      INTEGER NOT NULL DEFAULT 0,
    duration_s   REAL,
    error        TEXT
);
"""


class Database:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        # WAL: el colector escribe mientras FastAPI lee. Sin esto, una
        # recolección larga bloquea el dashboard entero.
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init(self) -> None:
        with self.connect() as conn:
            conn.executescript(SCHEMA)

    # ── Escritura ────────────────────────────────────────────────────────────

    def insert_snapshots(self, rows: list[dict]) -> int:
        if not rows:
            return 0
        cols = [
            "ts", "coin", "funding_hourly", "open_interest", "open_interest_usd",
            "mark_px", "oracle_px", "mid_px", "premium", "day_ntl_vlm",
            "hour_ntl_vlm", "hour_trades", "vol_ratio", "vol_anomaly",
            "funding_z", "oi_z", "divergence_score", "n_samples",
        ]
        sql = (
            f"INSERT OR REPLACE INTO snapshots ({','.join(cols)}) "
            f"VALUES ({','.join('?' * len(cols))})"
        )
        with self.connect() as conn:
            conn.executemany(sql, [[r.get(c) for c in cols] for r in rows])
        return len(rows)

    def insert_venue_funding(self, rows: list[dict]) -> int:
        if not rows:
            return 0
        with self.connect() as conn:
            conn.executemany(
                "INSERT OR REPLACE INTO venue_funding "
                "(ts, coin, venue, raw_rate, interval_hours, funding_hourly) "
                "VALUES (?,?,?,?,?,?)",
                [
                    (r["ts"], r["coin"], r["venue"], r["raw_rate"], r["interval_hours"], r["funding_hourly"])
                    for r in rows
                ],
            )
        return len(rows)

    def record_run(self, ts: str, ok: bool, assets: int, candles: int, duration_s: float, error: str | None) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO runs (ts, ok, assets, candles, duration_s, error) VALUES (?,?,?,?,?,?)",
                (ts, 1 if ok else 0, assets, candles, duration_s, error),
            )

    # ── Lectura ──────────────────────────────────────────────────────────────

    def history_for_scoring(self, lookback_hours: int) -> dict[str, list[sqlite3.Row]]:
        """Series por activo para calcular los z-scores, más viejo primero."""
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT coin, ts, funding_hourly, open_interest "
                "FROM snapshots "
                "WHERE ts >= datetime('now', ?) "
                "ORDER BY coin, ts",
                (f"-{int(lookback_hours)} hours",),
            ).fetchall()
        out: dict[str, list[sqlite3.Row]] = {}
        for r in rows:
            out.setdefault(r["coin"], []).append(r)
        return out

    def latest_ts(self) -> str | None:
        with self.connect() as conn:
            row = conn.execute("SELECT MAX(ts) AS ts FROM snapshots").fetchone()
        return row["ts"] if row and row["ts"] else None

    def latest_snapshot(self) -> list[dict]:
        ts = self.latest_ts()
        if not ts:
            return []
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM snapshots WHERE ts = ? ORDER BY coin", (ts,)).fetchall()
        return [dict(r) for r in rows]

    def series(self, coin: str, hours: int) -> list[dict]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT ts, funding_hourly, open_interest, open_interest_usd, mark_px, "
                "       day_ntl_vlm, hour_ntl_vlm, vol_ratio, funding_z, oi_z, "
                "       divergence_score, n_samples "
                "FROM snapshots WHERE coin = ? AND ts >= datetime('now', ?) ORDER BY ts",
                (coin, f"-{int(hours)} hours"),
            ).fetchall()
        return [dict(r) for r in rows]

    def venue_spread(self, ts: str) -> dict[str, list[dict]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT coin, venue, funding_hourly FROM venue_funding WHERE ts = ?", (ts,)
            ).fetchall()
        out: dict[str, list[dict]] = {}
        for r in rows:
            out.setdefault(r["coin"], []).append({"venue": r["venue"], "funding_hourly": r["funding_hourly"]})
        return out

    def recent_runs(self, limit: int = 24) -> list[dict]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM runs ORDER BY ts DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def stats(self) -> dict:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n, COUNT(DISTINCT coin) AS coins, "
                "       COUNT(DISTINCT ts) AS cycles, MIN(ts) AS first_ts, MAX(ts) AS last_ts "
                "FROM snapshots"
            ).fetchone()
        return dict(row) if row else {}
