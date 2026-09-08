"""
SQLite propia de Radar RHC — nunca comparte archivo con hyperliquid-monitor,
hyperliquid-paper-trader ni con nada del stack de OpenClaw. Aislamiento total,
igual que el resto de los servicios de este repo.

Mismo formato de timestamp que los otros servicios (`YYYY-MM-DD HH:MM:SS`
UTC, NO ISO8601) por el mismo motivo ya documentado ahí: comparar contra
`datetime('now', ...)` con ISO8601 ordena mal como texto en SQLite.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional

SCHEMA = """
-- Un registro por token descubierto. `is_verified_launch` es simple en esta
-- fase: True si vino de uno de los factories de LAUNCHPADS (config.py), o
-- sea que si el collector lo capturó es porque ya pasó ese filtro — no hay
-- todavía una heurística adicional tipo el sufijo "1e18" de Long.xyz (no
-- soportado aún, ver docs/radar_rhc_discovery.md).
CREATE TABLE IF NOT EXISTS rhc_tokens (
    token_address     TEXT PRIMARY KEY,
    symbol            TEXT,
    name              TEXT,
    quote_token       TEXT,              -- dirección del Stock Token, si se conoce
    quote_symbol      TEXT,              -- resuelto contra el registro de Stock Tokens
    launchpad         TEXT NOT NULL,     -- 'pons' | 'flap' | ...
    pair_address      TEXT,              -- curva (Pons) o pool, según el launchpad
    deployer          TEXT,
    created_block     INTEGER NOT NULL,
    created_at        TEXT NOT NULL,
    is_verified_launch INTEGER NOT NULL DEFAULT 1,
    tracking_active   INTEGER NOT NULL DEFAULT 1,
    retired_at        TEXT,
    retired_reason    TEXT
);

CREATE INDEX IF NOT EXISTS idx_tokens_launchpad ON rhc_tokens(launchpad);
CREATE INDEX IF NOT EXISTS idx_tokens_created    ON rhc_tokens(created_at);
CREATE INDEX IF NOT EXISTS idx_tokens_active     ON rhc_tokens(tracking_active);

-- Series temporales. `liquidity_quote`/`volume_quote_window` quedan NULL
-- hasta resolver cómo leer cada pool (ver docs/radar_rhc_discovery.md) — NUNCA
-- 0, que se leería como "el pool no tiene nada" en vez de "no se pudo medir".
CREATE TABLE IF NOT EXISTS rhc_snapshots (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    token_address       TEXT NOT NULL REFERENCES rhc_tokens(token_address),
    liquidity_quote     REAL,
    holder_count        INTEGER,
    tx_count_window     INTEGER,
    volume_quote_window REAL,
    unique_buyers_window INTEGER,
    snapshot_at         TEXT NOT NULL,

    UNIQUE(token_address, snapshot_at)
);

CREATE INDEX IF NOT EXISTS idx_snap_token_ts ON rhc_snapshots(token_address, snapshot_at);

-- Resumen diario para snapshots viejos (>30 días) — regla de retención del
-- spec. Se llena en la tarea de compactación (Fase 2, pendiente de activar
-- hasta que haya datos con esa antigüedad; no tiene sentido antes).
CREATE TABLE IF NOT EXISTS rhc_snapshots_daily (
    token_address    TEXT NOT NULL REFERENCES rhc_tokens(token_address),
    day              TEXT NOT NULL,   -- YYYY-MM-DD
    liquidity_quote_avg REAL,
    holder_count_max    INTEGER,
    tx_count_sum        INTEGER,
    volume_quote_sum    REAL,
    unique_buyers_max    INTEGER,

    PRIMARY KEY (token_address, day)
);

-- Menciones sociales. `available` explícito: la ausencia de dato social
-- nunca bloquea el pipeline (spec, Fase 3), pero tampoco se puede confundir
-- con "0 menciones reales".
CREATE TABLE IF NOT EXISTS rhc_social (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    token_address     TEXT NOT NULL REFERENCES rhc_tokens(token_address),
    provider          TEXT NOT NULL,
    window_start      TEXT NOT NULL,
    window_end        TEXT NOT NULL,
    mention_count_raw INTEGER,
    acceleration      REAL,             -- derivada normalizada, no el conteo crudo
    available         INTEGER NOT NULL DEFAULT 1,
    captured_at       TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_social_token_ts ON rhc_social(token_address, captured_at);

-- Score compuesto por ciclo, con las sub-señales desagregadas — el spec pide
-- explícitamente poder reconstruir de dónde salió cada punto.
CREATE TABLE IF NOT EXISTS rhc_scores (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    token_address         TEXT NOT NULL REFERENCES rhc_tokens(token_address),
    score                 REAL,              -- NULL si maturity='null', ver scoring.py
    maturity              TEXT NOT NULL,     -- 'null' | 'provisional' | 'stable'
    sub_liquidity_delta   REAL,
    sub_holders_delta     REAL,
    sub_buyer_ratio       REAL,
    sub_social_accel      REAL,
    sub_pool_depth        REAL,
    social_available      INTEGER NOT NULL DEFAULT 1,
    concentration_risk    INTEGER NOT NULL DEFAULT 0,
    liquidity_thin        INTEGER NOT NULL DEFAULT 0,
    unverified_launch     INTEGER NOT NULL DEFAULT 0,
    wash_suspect          INTEGER NOT NULL DEFAULT 0,
    computed_at           TEXT NOT NULL,

    UNIQUE(token_address, computed_at)
);

CREATE INDEX IF NOT EXISTS idx_scores_token_ts ON rhc_scores(token_address, computed_at);

CREATE TABLE IF NOT EXISTS rhc_alerts (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    token_address  TEXT NOT NULL REFERENCES rhc_tokens(token_address),
    score          REAL NOT NULL,
    triggered_at   TEXT NOT NULL,
    sent_at        TEXT,
    cooldown_until TEXT
);

CREATE INDEX IF NOT EXISTS idx_alerts_token ON rhc_alerts(token_address, triggered_at);

-- Cursor de bloques por factory: lo que hace que un reinicio no pierda
-- posiciones ni duplique tokens (criterio de aceptación del spec).
CREATE TABLE IF NOT EXISTS rhc_cursors (
    launchpad          TEXT PRIMARY KEY,
    last_processed_block INTEGER NOT NULL,
    updated_at         TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rhc_runs (
    ts         TEXT PRIMARY KEY,
    job        TEXT NOT NULL,   -- 'discovery' | 'snapshot'
    ok         INTEGER NOT NULL,
    detail     TEXT,
    error      TEXT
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

    # ── Cursores ─────────────────────────────────────────────────────────────

    def get_cursor(self, launchpad: str) -> Optional[int]:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT last_processed_block FROM rhc_cursors WHERE launchpad=?", (launchpad,)
            ).fetchone()
        return row["last_processed_block"] if row else None

    def set_cursor(self, launchpad: str, block: int, now_ts: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO rhc_cursors (launchpad, last_processed_block, updated_at) VALUES (?,?,?) "
                "ON CONFLICT(launchpad) DO UPDATE SET last_processed_block=excluded.last_processed_block, "
                "updated_at=excluded.updated_at",
                (launchpad, block, now_ts),
            )

    # ── Tokens ───────────────────────────────────────────────────────────────

    def upsert_token(self, **fields) -> bool:
        """True si insertó una fila NUEVA (o sea, es un token recién visto)."""
        cols = list(fields.keys())
        with self.connect() as conn:
            cur = conn.execute(
                f"INSERT OR IGNORE INTO rhc_tokens ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                [fields[c] for c in cols],
            )
            return cur.rowcount > 0

    def update_token_quote(self, token_address: str, quote_token: str | None, quote_symbol: str | None) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE rhc_tokens SET quote_token=?, quote_symbol=? WHERE token_address=?",
                (quote_token, quote_symbol, token_address),
            )

    def active_tokens(self) -> list[dict]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM rhc_tokens WHERE tracking_active=1").fetchall()
        return [dict(r) for r in rows]

    def retire_token(self, token_address: str, now_ts: str, reason: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE rhc_tokens SET tracking_active=0, retired_at=?, retired_reason=? WHERE token_address=?",
                (now_ts, reason, token_address),
            )

    def counts(self) -> dict:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) n, SUM(tracking_active) active FROM rhc_tokens"
            ).fetchone()
        return {"total": row["n"] or 0, "active": row["active"] or 0}

    def recent_tokens(self, limit: int = 50) -> list[dict]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM rhc_tokens ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]

    # ── Snapshots ────────────────────────────────────────────────────────────

    def insert_snapshot(self, **fields) -> None:
        cols = list(fields.keys())
        with self.connect() as conn:
            conn.execute(
                f"INSERT OR REPLACE INTO rhc_snapshots ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                [fields[c] for c in cols],
            )

    def latest_snapshot_at(self, token_address: str) -> Optional[str]:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT MAX(snapshot_at) AS ts FROM rhc_snapshots WHERE token_address=?", (token_address,)
            ).fetchone()
        return row["ts"] if row and row["ts"] else None

    # ── Runs ─────────────────────────────────────────────────────────────────

    def record_run(self, ts: str, job: str, ok: bool, detail: str | None, error: str | None) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO rhc_runs (ts, job, ok, detail, error) VALUES (?,?,?,?,?)",
                (ts, job, 1 if ok else 0, detail, error),
            )

    def recent_runs(self, limit: int = 20) -> list[dict]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM rhc_runs ORDER BY ts DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]
