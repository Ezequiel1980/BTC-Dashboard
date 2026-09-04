"""
SQLite: posiciones simuladas de paper trading.

Mismo formato de timestamp que hyperliquid-monitor (`YYYY-MM-DD HH:MM:SS`
UTC, NO ISO8601) y mismo motivo: comparar contra `datetime('now', ...)` con
ISO8601 ordena mal como texto y corrompe cualquier filtro por fecha sin
ningún síntoma visible. Acá no hay ninguna consulta así todavía, pero se deja
el mismo formato desde el día 1 para no meter una inconsistencia si se agrega
una después.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS positions (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    coin              TEXT    NOT NULL,
    direction         TEXT    NOT NULL,   -- 'long' | 'short'
    entry_ts          TEXT    NOT NULL,
    entry_price       REAL    NOT NULL,
    entry_score       REAL    NOT NULL,
    entry_n_samples   INTEGER NOT NULL,
    entry_confidence  TEXT    NOT NULL,   -- 'provisional' | 'ok'
    notional_usd      REAL    NOT NULL,
    exit_ts           TEXT,
    exit_price        REAL,
    pnl_usd           REAL,
    pnl_pct           REAL,
    status            TEXT    NOT NULL DEFAULT 'open',  -- open | closed | expired_missing_price
    close_reason      TEXT,

    UNIQUE(coin, entry_ts)
);

CREATE INDEX IF NOT EXISTS idx_pos_status      ON positions(status);
CREATE INDEX IF NOT EXISTS idx_pos_coin_status ON positions(coin, status);

CREATE TABLE IF NOT EXISTS runs (
    ts      TEXT PRIMARY KEY,
    ok      INTEGER NOT NULL,
    opened  INTEGER NOT NULL DEFAULT 0,
    closed  INTEGER NOT NULL DEFAULT 0,
    error   TEXT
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
        # WAL: el scheduler escribe mientras FastAPI lee. Sin esto, un ciclo
        # largo bloquea el dashboard entero.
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

    def open_position(
        self,
        *,
        coin: str,
        direction: str,
        entry_ts: str,
        entry_price: float,
        entry_score: float,
        entry_n_samples: int,
        entry_confidence: str,
        notional_usd: float,
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO positions (coin, direction, entry_ts, entry_price, entry_score, "
                "entry_n_samples, entry_confidence, notional_usd, status) "
                "VALUES (?,?,?,?,?,?,?,?, 'open')",
                (
                    coin, direction, entry_ts, entry_price, entry_score,
                    entry_n_samples, entry_confidence, notional_usd,
                ),
            )

    def close_position(
        self,
        position_id: int,
        *,
        exit_ts: str | None,
        exit_price: float | None,
        pnl_usd: float | None,
        pnl_pct: float | None,
        status: str,
        close_reason: str | None,
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE positions SET exit_ts=?, exit_price=?, pnl_usd=?, pnl_pct=?, "
                "status=?, close_reason=? WHERE id=?",
                (exit_ts, exit_price, pnl_usd, pnl_pct, status, close_reason, position_id),
            )

    def record_run(self, ts: str, ok: bool, opened: int, closed: int, error: str | None) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO runs (ts, ok, opened, closed, error) VALUES (?,?,?,?,?)",
                (ts, 1 if ok else 0, opened, closed, error),
            )

    # ── Lectura ──────────────────────────────────────────────────────────────

    def open_positions(self) -> list[dict]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM positions WHERE status='open' ORDER BY entry_ts").fetchall()
        return [dict(r) for r in rows]

    def recent_positions(self, status: Optional[str] = None, limit: int = 200) -> list[dict]:
        with self.connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM positions WHERE status=? ORDER BY entry_ts DESC LIMIT ?",
                    (status, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM positions ORDER BY entry_ts DESC LIMIT ?", (limit,)
                ).fetchall()
        return [dict(r) for r in rows]

    def counts(self) -> dict:
        with self.connect() as conn:
            rows = conn.execute("SELECT status, COUNT(*) AS n FROM positions GROUP BY status").fetchall()
        return {r["status"]: r["n"] for r in rows}

    def summary(self) -> dict:
        """
        Agregado para el dashboard y el resumen del bot. Sólo 'closed' entra
        en el PnL: 'expired_missing_price' no tiene un resultado real que
        promediar (el colector estuvo caído justo en el horizonte), y 'open'
        todavía no terminó — mezclarlos ensuciaría el número con algo que no
        es una medición real de la estrategia.
        """
        with self.connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n_closed, "
                "       COALESCE(SUM(pnl_usd), 0) AS total_pnl_usd, "
                "       AVG(pnl_pct) AS avg_pnl_pct, "
                "       SUM(CASE WHEN pnl_pct > 0 THEN 1 ELSE 0 END) AS n_wins "
                "FROM positions WHERE status='closed'"
            ).fetchone()
            n_open = conn.execute("SELECT COUNT(*) AS n FROM positions WHERE status='open'").fetchone()["n"]
            n_expired = conn.execute(
                "SELECT COUNT(*) AS n FROM positions WHERE status='expired_missing_price'"
            ).fetchone()["n"]
        n_closed = row["n_closed"] or 0
        return {
            "n_open": n_open,
            "n_closed": n_closed,
            "n_expired_missing_price": n_expired,
            "total_pnl_usd": row["total_pnl_usd"],
            "avg_pnl_pct": row["avg_pnl_pct"] if n_closed else None,
            "win_rate_pct": (100.0 * row["n_wins"] / n_closed) if n_closed else None,
        }

    def recent_runs(self, limit: int = 24) -> list[dict]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM runs ORDER BY ts DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]
