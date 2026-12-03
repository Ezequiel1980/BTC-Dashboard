"""
SQLite propia de este servicio — no comparte archivo con ningún otro módulo
del repo (mismo aislamiento que el resto).

Mismo formato de timestamp que los módulos hermanos: `'%Y-%m-%d %H:%M:%S'`,
NUNCA `isoformat()` con "T" — hay un incidente documentado en
`hyperliquid-monitor/app/collector.py` sobre por qué mezclar formatos rompe
comparaciones de texto contra `datetime('now', ...)` en SQLite.
"""

from __future__ import annotations

import gzip
import json
import logging
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional

logger = logging.getLogger(__name__)

SCHEMA = """
-- Wallets seleccionadas del leaderboard oficial. Se re-sincroniza en cada
-- refresh: las que salen del top N se desactivan (tracking_active=0), nunca
-- se borran (conservan su historial de fills ya capturado).
CREATE TABLE IF NOT EXISTS rhwt_tracked_wallets (
    address          TEXT PRIMARY KEY,
    rank             INTEGER,
    pnl_alltime      REAL,
    account_value    REAL,
    -- Turnover mensual (volumen del mes / account_value) y el estilo que se
    -- deriva de él — 'high_frequency' (probable bot/market maker, excluido
    -- del polling de fills) o 'normal'. Ver leaderboard.classify_trading_style
    -- para el criterio y la calibración con datos reales.
    month_turnover   REAL,
    trading_style    TEXT,
    tracking_active  INTEGER NOT NULL DEFAULT 1,
    -- Cursor de polling: último `fill_time` (epoch ms) ya procesado para esta
    -- wallet. NULL = todavía no se le pidió nada, arrancar sin `startTime`
    -- (trae historial completo la primera vez) o con una ventana chica —
    -- ver collector.py.
    last_fill_time   INTEGER,
    added_at         TEXT NOT NULL,
    deactivated_at   TEXT,
    -- Wallet FIJA: nunca se desactiva por salir del top del leaderboard. La selección por cuotas rota las wallets, y rotar
    -- destruye justo lo que se quiere medir (si el desempeño de entradas posteriores a `added_at` persiste): una wallet
    -- que sale deja de acumular días. Las fijas conservan su `added_at` y su cursor de fills.
    pinned           INTEGER NOT NULL DEFAULT 0,
    -- MUESTRA AMPLIADA (sólo posiciones): wallets grandes que se siguen únicamente para el mapa de liquidación real de Hyperliquid.
    -- Quedan con tracking_active=0, así que NINGUNA consulta de fills, alertas, ranking ni consenso las ve: sólo las lee el ciclo de
    -- posiciones (wallets_muestra) y /api/muestra-posiciones.
    solo_posiciones  INTEGER NOT NULL DEFAULT 0,
    -- Muestra de sólo BTC (cuentas grandes más allá de la muestra completa): del libro de estas wallets sólo se guarda la posición de BTC.
    -- tiene_btc: la última vez que se miró tenía BTC abierto (se siguen mirando en cada ciclo); las demás se revisan por turnos
    -- (btc_revisada_at, las de fecha más vieja primero) para no gastar un pedido por ciclo en quien no opera BTC.
    solo_btc         INTEGER NOT NULL DEFAULT 0,
    tiene_btc        INTEGER NOT NULL DEFAULT 0,
    btc_revisada_at  TEXT
);

-- Fills ya vistos. UNIQUE por (tx_hash, wallet, coin): un mismo fill nunca
-- se procesa/alerta dos veces, incluso si el polling solapa ventanas.
CREATE TABLE IF NOT EXISTS rhwt_fills (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    wallet          TEXT NOT NULL REFERENCES rhwt_tracked_wallets(address),
    coin            TEXT NOT NULL,
    side            TEXT NOT NULL,   -- 'B' (compra) | 'A' (venta), tal como lo da Hyperliquid
    sz              REAL NOT NULL,
    px              REAL NOT NULL,
    dir             TEXT,            -- 'Open Long' | 'Close Short' | etc., tal como lo da Hyperliquid
    closed_pnl      REAL,
    start_position  REAL,
    fee             REAL,
    fill_time       INTEGER NOT NULL,  -- epoch ms, tal como lo da Hyperliquid
    tx_hash         TEXT NOT NULL,
    is_large        INTEGER NOT NULL DEFAULT 0,
    is_bias_flip    INTEGER NOT NULL DEFAULT 0,
    notional_usd    REAL,
    received_at     TEXT NOT NULL,

    UNIQUE(tx_hash, wallet, coin)
);

CREATE INDEX IF NOT EXISTS idx_fills_wallet_time ON rhwt_fills(wallet, fill_time);

-- AGREGADOS DEL RANKING (ver retencion.py). Las mismas sumas por tramo de 15 minutos que calcula ranking.cargar sobre rhwt_fills, para los días que ya
-- se archivaron y se borraron de rhwt_fills. rhwt_agg_meta.corte (epoch ms, medianoche UTC) es la frontera: antes de ella manda esto, desde ella manda rhwt_fills.
CREATE TABLE IF NOT EXISTS rhwt_agg_meta (id INTEGER PRIMARY KEY CHECK (id = 1), corte INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS rhwt_agg_precios (coin TEXT NOT NULL, b INTEGER NOT NULL, sum_pxsz REAL NOT NULL, sum_sz REAL NOT NULL, PRIMARY KEY (coin, b));
CREATE TABLE IF NOT EXISTS rhwt_agg_entradas (wallet TEXT NOT NULL, coin TEXT NOT NULL, dir TEXT NOT NULL, b INTEGER NOT NULL, sum_pxsz REAL NOT NULL, sum_sz REAL NOT NULL, PRIMARY KEY (wallet, coin, dir, b));
CREATE TABLE IF NOT EXISTS rhwt_agg_cierres (wallet TEXT NOT NULL, coin TEXT NOT NULL, b INTEGER NOT NULL, sum_pnl REAL, PRIMARY KEY (wallet, coin, b));
CREATE TABLE IF NOT EXISTS rhwt_agg_resultado (wallet TEXT PRIMARY KEY, sum_pnl REAL NOT NULL, sum_fee REAL NOT NULL);

-- Bitácora de alertas enviadas — para debug/health, el dedup real ya lo
-- garantiza el UNIQUE de rhwt_fills (sólo se evalúa alerta sobre un fill
-- recién insertado, nunca sobre uno ya visto).
CREATE TABLE IF NOT EXISTS rhwt_alerts (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    wallet        TEXT NOT NULL,
    coin          TEXT NOT NULL,
    tx_hash       TEXT NOT NULL,
    reason        TEXT NOT NULL,   -- 'large' | 'bias_flip' | 'large+bias_flip'
    notional_usd  REAL,
    sent_ok       INTEGER NOT NULL,
    sent_at       TEXT NOT NULL
);

-- Snapshot de las posiciones abiertas de cada wallet, con timestamp: mismo
-- criterio que hyperliquid-monitor (serie histórica, no "estado actual"),
-- para poder ver más adelante cómo rotó el posicionamiento en el tiempo.
CREATE TABLE IF NOT EXISTS rhwt_positions (
    snapshot_at        TEXT NOT NULL,
    wallet             TEXT NOT NULL,
    coin               TEXT NOT NULL,
    szi                REAL NOT NULL,   -- tamaño CON SIGNO: negativo = corto
    position_value_usd REAL,            -- notional, siempre positivo
    entry_px           REAL,
    unrealized_pnl     REAL,
    leverage           REAL,
    liquidation_px     REAL,
    cum_funding        REAL,            -- crudo de la API (negativo = cobró)

    PRIMARY KEY (snapshot_at, wallet, coin)
);

CREATE INDEX IF NOT EXISTS idx_positions_snapshot ON rhwt_positions(snapshot_at);

-- Resumen por wallet de cada snapshot. Mucho más chico que el detalle de
-- posiciones, así que sobrevive a la purga y sirve de serie histórica larga.
CREATE TABLE IF NOT EXISTS rhwt_wallet_snapshots (
    snapshot_at         TEXT NOT NULL,
    wallet              TEXT NOT NULL,
    perps_account_value REAL,
    long_usd            REAL,
    short_usd           REAL,
    n_positions         INTEGER,
    unrealized_pnl      REAL,
    funding_collected   REAL,           -- signo YA invertido: positivo = cobró
    book_style          TEXT,           -- 'flat' | 'carry' | 'directional'

    PRIMARY KEY (snapshot_at, wallet)
);

-- Una fila por corrida. La clave es un id propio y NO `ts`: los jobs de fills (cada 2 min), posiciones (15) y
-- ranking (1 h) arrancan juntos en el segundo 0 de varios minutos, y con `ts` como clave el INSERT OR REPLACE
-- dejaba sólo a uno (se perdían ~48 de 720 corridas de fills por día en /api/health).
CREATE TABLE IF NOT EXISTS rhwt_runs (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    ts      TEXT NOT NULL,
    job     TEXT NOT NULL,   -- 'leaderboard_refresh' | 'fills_poll' | 'positions_poll'
    ok      INTEGER NOT NULL,
    detail  TEXT,
    error   TEXT
);
CREATE INDEX IF NOT EXISTS idx_runs_ts ON rhwt_runs(ts);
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
            self._migrate_add_trading_style(conn)
            self._migrate_add_pinned(conn)
            self._migrate_add_solo_posiciones(conn)
            self._migrate_add_solo_btc(conn)
            self._migrate_runs_con_id(conn)
            conn.executescript(SCHEMA)

    @staticmethod
    def _migrate_add_trading_style(conn: sqlite3.Connection) -> None:
        """`month_turnover`/`trading_style` son columnas nuevas — `ALTER TABLE
        ADD COLUMN` es no destructivo, no hace falta recrear nada (a
        diferencia de un cambio de constraint)."""
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(rhwt_tracked_wallets)")}
        if not cols or "trading_style" in cols:
            return  # tabla nueva (la crea SCHEMA con la columna ya incluida) o ya migrada
        conn.execute("ALTER TABLE rhwt_tracked_wallets ADD COLUMN month_turnover REAL")
        conn.execute("ALTER TABLE rhwt_tracked_wallets ADD COLUMN trading_style TEXT")

    @staticmethod
    def _migrate_add_pinned(conn: sqlite3.Connection) -> None:
        """`pinned` es una columna nueva: ADD COLUMN no destructivo. Todas las existentes quedan en 0 (no fijas)."""
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(rhwt_tracked_wallets)")}
        if not cols or "pinned" in cols:
            return  # tabla nueva (SCHEMA ya la trae) o ya migrada
        conn.execute("ALTER TABLE rhwt_tracked_wallets ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0")

    @staticmethod
    def _migrate_add_solo_posiciones(conn: sqlite3.Connection) -> None:
        """`solo_posiciones` es una columna nueva: ADD COLUMN no destructivo. Todas las existentes quedan en 0 (siguen como antes)."""
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(rhwt_tracked_wallets)")}
        if not cols or "solo_posiciones" in cols:
            return  # tabla nueva (SCHEMA ya la trae) o ya migrada
        conn.execute("ALTER TABLE rhwt_tracked_wallets ADD COLUMN solo_posiciones INTEGER NOT NULL DEFAULT 0")

    @staticmethod
    def _migrate_add_solo_btc(conn: sqlite3.Connection) -> None:
        """`solo_btc`, `tiene_btc` y `btc_revisada_at` son columnas nuevas: ADD COLUMN no destructivo; todas las existentes quedan como antes."""
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(rhwt_tracked_wallets)")}
        if not cols or "solo_btc" in cols:
            return  # tabla nueva (SCHEMA ya las trae) o ya migrada
        conn.execute("ALTER TABLE rhwt_tracked_wallets ADD COLUMN solo_btc INTEGER NOT NULL DEFAULT 0")
        conn.execute("ALTER TABLE rhwt_tracked_wallets ADD COLUMN tiene_btc INTEGER NOT NULL DEFAULT 0")
        conn.execute("ALTER TABLE rhwt_tracked_wallets ADD COLUMN btc_revisada_at TEXT")

    @staticmethod
    def _migrate_runs_con_id(conn: sqlite3.Connection) -> None:
        """`rhwt_runs` tenía `ts` como clave primaria: dos corridas en el mismo segundo se pisaban. Cambiar una clave
        obliga a recrear la tabla; se hace en UNA transacción y sin perder ninguna fila."""
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(rhwt_runs)")}
        if not cols or "id" in cols:
            return  # tabla nueva (la crea SCHEMA) o ya migrada
        conn.execute("BEGIN")
        conn.execute("ALTER TABLE rhwt_runs RENAME TO rhwt_runs_viejo")
        conn.execute(
            "CREATE TABLE rhwt_runs (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, job TEXT NOT NULL, "
            "ok INTEGER NOT NULL, detail TEXT, error TEXT)")
        conn.execute("INSERT INTO rhwt_runs (ts, job, ok, detail, error) "
                     "SELECT ts, job, ok, detail, error FROM rhwt_runs_viejo ORDER BY ts")
        conn.execute("DROP TABLE rhwt_runs_viejo")

    # ── Wallets trackeadas ───────────────────────────────────────────────────

    def sync_tracked_wallets(self, wallets: list[dict], now_ts: str) -> dict:
        """`wallets`: [{address, rank, pnl_alltime, account_value,
        month_turnover, trading_style}]. Las que ya no vienen en la lista se
        desactivan; las que sí, se upsertean sin pisar su `last_fill_time`
        (el cursor de polling sigue donde estaba)."""
        with self.connect() as conn:
            existing_active = {
                r["address"] for r in conn.execute(
                    "SELECT address FROM rhwt_tracked_wallets WHERE tracking_active=1 AND pinned=0"
                )
            }
            incoming = {w["address"] for w in wallets}
            to_deactivate = existing_active - incoming
            for addr in to_deactivate:
                conn.execute(
                    "UPDATE rhwt_tracked_wallets SET tracking_active=0, deactivated_at=? WHERE address=?",
                    (now_ts, addr),
                )
            for w in wallets:
                conn.execute(
                    "INSERT INTO rhwt_tracked_wallets "
                    "(address, rank, pnl_alltime, account_value, month_turnover, trading_style, tracking_active, added_at) "
                    "VALUES (?,?,?,?,?,?,1,?) "
                    "ON CONFLICT(address) DO UPDATE SET rank=excluded.rank, pnl_alltime=excluded.pnl_alltime, "
                    "account_value=excluded.account_value, month_turnover=excluded.month_turnover, "
                    "trading_style=excluded.trading_style, tracking_active=1, deactivated_at=NULL, "
                    # Si venía de la muestra de sólo-posiciones, recién ahora se la SIGUE: el ranking sólo cuenta entradas posteriores a
                    # `added_at` (medir antes sería medir con sesgo de selección), así que se reinicia a este momento.
                    "added_at=CASE WHEN rhwt_tracked_wallets.solo_posiciones=1 AND rhwt_tracked_wallets.last_fill_time IS NULL "
                    "THEN excluded.added_at ELSE rhwt_tracked_wallets.added_at END, "
                    "solo_posiciones=0",
                    (
                        w["address"], w["rank"], w["pnl_alltime"], w["account_value"],
                        w.get("month_turnover"), w.get("trading_style"), now_ts,
                    ),
                )
            # Las fijas vuelven a estar activas aunque el leaderboard ya no las traiga. Su cursor `last_fill_time` y su
            # `added_at` NO se tocan: el próximo sondeo recupera los fills del hueco y la ventana fuera de muestra sigue igual.
            conn.execute(
                "UPDATE rhwt_tracked_wallets SET tracking_active=1, deactivated_at=NULL "
                "WHERE pinned=1 AND tracking_active=0"
            )
        return {"active": len(wallets), "deactivated": len(to_deactivate)}

    def sync_muestra(self, wallets: list[dict], now_ts: str) -> dict:
        """
        La muestra ampliada (sólo posiciones). `wallets`: [{address, rank, pnl_alltime, account_value, month_turnover, trading_style}].
        Entran con tracking_active=0 + solo_posiciones=1; las que dejan de venir en la lista salen de la muestra (nunca se borran: conservan sus
        snapshots). NUNCA toca una wallet que ya está activa (curada o fija): esa sigue siendo lo que era.
        """
        with self.connect() as conn:
            activas = {r["address"] for r in conn.execute("SELECT address FROM rhwt_tracked_wallets WHERE tracking_active=1")}
            nuevas = [w for w in wallets if w["address"] not in activas]
            vienen = {w["address"] for w in nuevas}
            actuales = {r["address"] for r in conn.execute("SELECT address FROM rhwt_tracked_wallets WHERE solo_posiciones=1")}
            salen = actuales - vienen
            for addr in salen:
                conn.execute("UPDATE rhwt_tracked_wallets SET solo_posiciones=0, solo_btc=0, deactivated_at=COALESCE(deactivated_at, ?) WHERE address=?", (now_ts, addr))
            for w in nuevas:
                conn.execute(
                    "INSERT INTO rhwt_tracked_wallets "
                    "(address, rank, pnl_alltime, account_value, month_turnover, trading_style, tracking_active, added_at, solo_posiciones, solo_btc) "
                    "VALUES (?,?,?,?,?,?,0,?,1,?) "
                    "ON CONFLICT(address) DO UPDATE SET rank=excluded.rank, pnl_alltime=excluded.pnl_alltime, "
                    "account_value=excluded.account_value, month_turnover=excluded.month_turnover, "
                    "trading_style=excluded.trading_style, solo_posiciones=1, solo_btc=excluded.solo_btc "
                    "WHERE rhwt_tracked_wallets.tracking_active=0",
                    (w["address"], w["rank"], w.get("pnl_alltime"), w["account_value"], w.get("month_turnover"),
                     w.get("trading_style"), now_ts, 1 if w.get("solo_btc") else 0),
                )
        return {"en_muestra": len(nuevas), "salieron": len(salen)}

    def wallets_muestra(self) -> list[dict]:
        """Las wallets de la muestra ampliada COMPLETA (todas sus monedas) que hoy se sondean sólo por posiciones."""
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM rhwt_tracked_wallets WHERE solo_posiciones=1 AND solo_btc=0 AND tracking_active=0 ORDER BY rank").fetchall()
        return [dict(r) for r in rows]

    def wallets_muestra_btc(self, max_revisar: int) -> list[dict]:
        """
        La muestra de sólo BTC que toca mirar en este ciclo: TODAS las que tenían BTC abierto la última vez, más hasta `max_revisar` de
        las demás (las que hace más que no se miran, o nunca, primero). Así el ciclo no crece con el tamaño de la muestra.
        """
        with self.connect() as conn:
            con = conn.execute(
                "SELECT * FROM rhwt_tracked_wallets WHERE solo_posiciones=1 AND solo_btc=1 AND tracking_active=0 AND tiene_btc=1 ORDER BY rank").fetchall()
            sin = conn.execute(
                "SELECT * FROM rhwt_tracked_wallets WHERE solo_posiciones=1 AND solo_btc=1 AND tracking_active=0 AND tiene_btc=0 "
                "ORDER BY (btc_revisada_at IS NOT NULL), btc_revisada_at, rank LIMIT ?", (max(0, int(max_revisar)),)).fetchall()
        return [dict(r) for r in con] + [dict(r) for r in sin]

    def marcar_btc(self, address: str, tiene_btc: bool, ts: str) -> None:
        """Anota el resultado de mirar a una wallet de la muestra de sólo BTC."""
        with self.connect() as conn:
            conn.execute("UPDATE rhwt_tracked_wallets SET tiene_btc=?, btc_revisada_at=? WHERE address=?", (1 if tiene_btc else 0, ts, address))

    def wallets_para_posiciones(self, max_revisar_btc: Optional[int] = None) -> list[dict]:
        """
        Las del polling de siempre MÁS la muestra ampliada: el ciclo de posiciones es el único que las junta. La de sólo BTC entra únicamente si se
        pasa `max_revisar_btc` (None = apagada: esas wallets no se sondean, aunque sigan en la base).
        """
        extra = [] if max_revisar_btc is None else self.wallets_muestra_btc(max_revisar_btc)
        return self.active_wallets_for_polling() + self.wallets_muestra() + extra

    def set_pinned(self, addresses: list[str], now_ts: str) -> dict:
        """Fija wallets: quedan activas y no se desactivan al salir del top. Si la dirección no estaba trackeada se agrega
        (sin datos del leaderboard: rank NULL); si estaba, conserva `added_at`, `last_fill_time` y todo lo demás.
        Devuelve cuántas se agregaron nuevas y cuántas se reactivaron."""
        nuevas = reactivadas = 0
        with self.connect() as conn:
            for addr in addresses:
                fila = conn.execute(
                    "SELECT tracking_active FROM rhwt_tracked_wallets WHERE address=?", (addr,)).fetchone()
                if fila is None:
                    conn.execute(
                        "INSERT INTO rhwt_tracked_wallets (address, tracking_active, added_at, pinned) VALUES (?,1,?,1)",
                        (addr, now_ts))
                    nuevas += 1
                else:
                    if not fila["tracking_active"]:
                        reactivadas += 1
                    conn.execute(
                        "UPDATE rhwt_tracked_wallets SET pinned=1, tracking_active=1, deactivated_at=NULL, "
                        "added_at=CASE WHEN solo_posiciones=1 AND last_fill_time IS NULL THEN ? ELSE added_at END, solo_posiciones=0 WHERE address=?",
                        (now_ts, addr))
        return {"nuevas": nuevas, "reactivadas": reactivadas}

    def pin_all_active(self) -> list[str]:
        """Fija TODAS las wallets activas ahora. Devuelve sus direcciones."""
        with self.connect() as conn:
            dirs = [r["address"] for r in conn.execute(
                "SELECT address FROM rhwt_tracked_wallets WHERE tracking_active=1 AND pinned=0")]
            conn.execute("UPDATE rhwt_tracked_wallets SET pinned=1 WHERE tracking_active=1")
        return dirs

    def active_wallets(self) -> list[dict]:
        """TODAS las trackeadas, incluidas las de alta frecuencia — para
        transparencia (`/api/wallets`), nunca ocultarlas del todo."""
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM rhwt_tracked_wallets WHERE tracking_active=1 ORDER BY rank"
            ).fetchall()
        return [dict(r) for r in rows]

    def active_wallets_for_polling(self) -> list[dict]:
        """Excluye las clasificadas como `high_frequency`: sus miles de
        fills de spread no son la señal que interesa seguir, y pollearlas
        igual sería consumir recursos por datos que nunca van a alertar.
        `trading_style IS NULL` (wallets de antes de esta clasificación, o
        con turnover no calculable) se sigue pollenando — nunca excluir por
        un dato ausente."""
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM rhwt_tracked_wallets "
                "WHERE tracking_active=1 AND (trading_style IS NULL OR trading_style != 'high_frequency') "
                "ORDER BY rank"
            ).fetchall()
        return [dict(r) for r in rows]

    def set_last_fill_time(self, address: str, fill_time: int) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE rhwt_tracked_wallets SET last_fill_time=? WHERE address=? AND (last_fill_time IS NULL OR last_fill_time < ?)",
                (fill_time, address, fill_time),
            )

    def counts(self) -> dict:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) n, SUM(tracking_active) active, "
                "SUM(CASE WHEN tracking_active=1 AND trading_style='high_frequency' THEN 1 ELSE 0 END) high_frequency "
                "FROM rhwt_tracked_wallets WHERE solo_posiciones=0 OR last_fill_time IS NOT NULL"
            ).fetchone()
        return {"total": row["n"] or 0, "active": row["active"] or 0, "high_frequency_excluded": row["high_frequency"] or 0}

    def contar_muestra(self) -> int:
        """Cuántas wallets hay hoy en la muestra ampliada (aparte de counts(): su forma no cambia)."""
        with self.connect() as conn:
            return conn.execute("SELECT COUNT(*) n FROM rhwt_tracked_wallets WHERE solo_posiciones=1").fetchone()["n"] or 0

    # ── Fills ────────────────────────────────────────────────────────────────

    def insert_fills_bulk(self, rows: list[dict]) -> set[tuple]:
        """
        Inserta muchos fills en UNA sola conexión/transacción — necesario en
        la práctica: se midió en vivo que al menos una wallet del top N
        (market maker algorítmico) genera cientos de fills por ciclo de
        polling, y abrir una conexión SQLite por fill individual ahí sería
        un cuello de botella real, no teórico.

        Devuelve el set de `(tx_hash, wallet, coin)` que SÍ se insertaron de
        nuevo (para saber sobre cuáles evaluar alerta) — los que ya existían
        se descartan en silencio vía `INSERT OR IGNORE`, sin que `executemany`
        distinga cuáles fueron cuáles, así que se resuelve con un `SELECT`
        de control antes y después del insert.
        """
        if not rows:
            return set()
        cols = list(rows[0].keys())
        keys = [(r["tx_hash"], r["wallet"], r["coin"]) for r in rows]
        # SQLite no soporta bien un IN de row-values portable entre versiones
        # — se filtra sólo por tx_hash (columna indexada de forma implícita
        # por el UNIQUE) y se afina la tripleta exacta en Python, más simple
        # y sin depender de una sintaxis SQL menos estándar.
        tx_hashes = list({r["tx_hash"] for r in rows})
        with self.connect() as conn:
            placeholders = ",".join("?" * len(tx_hashes))
            before = {
                (r["tx_hash"], r["wallet"], r["coin"])
                for r in conn.execute(
                    f"SELECT tx_hash, wallet, coin FROM rhwt_fills WHERE tx_hash IN ({placeholders})",
                    tx_hashes,
                )
            }
            conn.executemany(
                f"INSERT OR IGNORE INTO rhwt_fills ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                [[r[c] for c in cols] for r in rows],
            )
        return {k for k in keys if k not in before}

    def recent_fills(
        self,
        limit: int = 50,
        wallet: Optional[str] = None,
        only_flagged: bool = False,
    ) -> list[dict]:
        # SIN FILTRO: no se ordena toda la tabla. `/api/health` pedía los últimos 5 fills cada minuto y el panel los últimos 100:
        # con `ORDER BY fill_time DESC` y ningún índice por fill_time, SQLite recorría y ordenaba 4,2 millones de filas (1,5 a 9 s
        # cada vez, medido el 15/11/2026). Los fills entran en orden de llegada, así que los más recientes por fill_time están entre
        # los últimos por `id` (la clave primaria, que se recorre de atrás hacia adelante sin ordenar nada): se toma esa ventana y se
        # ordena sólo ella. La ventana (>= 2.000 filas, 40 veces el límite) cubre horas de actividad; un fill llega a lo sumo minutos
        # después de ocurrir, así que nunca queda fuera de la ventana uno de los más recientes.
        if not wallet and not only_flagged:
            ventana = max(limit * 40, 2000)
            with self.connect() as conn:
                rows = conn.execute(
                    "SELECT * FROM (SELECT * FROM rhwt_fills ORDER BY id DESC LIMIT ?) ORDER BY fill_time DESC LIMIT ?",
                    (ventana, limit),
                ).fetchall()
            return [dict(r) for r in rows]

        query = "SELECT * FROM rhwt_fills WHERE 1=1"
        params: list = []
        if wallet:
            query += " AND wallet = ?"
            params.append(wallet.lower())
        if only_flagged:
            query += " AND (is_large = 1 OR is_bias_flip = 1)"
        query += " ORDER BY fill_time DESC LIMIT ?"
        params.append(limit)
        with self.connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]

    # ── Posiciones / consenso ────────────────────────────────────────────────

    def save_wallet_positions(
        self, snapshot_at: str, wallet: str, perps_account_value: float,
        book_style: str, summary: dict, positions: list[dict],
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO rhwt_wallet_snapshots "
                "(snapshot_at, wallet, perps_account_value, long_usd, short_usd, n_positions, "
                " unrealized_pnl, funding_collected, book_style) VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    snapshot_at, wallet, perps_account_value, summary["long_usd"], summary["short_usd"],
                    summary["n_positions"], summary["unrealized_pnl"], summary["funding_collected"], book_style,
                ),
            )
            if positions:
                conn.executemany(
                    "INSERT OR REPLACE INTO rhwt_positions "
                    "(snapshot_at, wallet, coin, szi, position_value_usd, entry_px, unrealized_pnl, "
                    " leverage, liquidation_px, cum_funding) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    [
                        (
                            snapshot_at, wallet, p["coin"], p["szi"], p["position_value_usd"],
                            p["entry_px"], p["unrealized_pnl"], p["leverage"], p["liquidation_px"],
                            p["cum_funding"],
                        )
                        for p in positions
                    ],
                )

    def latest_positions_snapshot_at(self) -> Optional[str]:
        """
        El snapshot de posiciones más reciente que está COMPLETO. Un ciclo va guardando wallet por wallet y recién al final escribe su registro de
        corrida (`positions_poll`, con el mismo `ts` que el snapshot): mientras no esté ese registro el ciclo sigue a medias y mostrarlo daría una lista
        parcial (con ~200 wallets y pausas, un ciclo dura 1-2 minutos cada 15). Si todavía no hay ningún ciclo con registro (base vieja o recién creada)
        se cae al más reciente, que es lo que se hacía antes.
        """
        with self.connect() as conn:
            row = conn.execute(
                "SELECT MAX(s.snapshot_at) ts FROM rhwt_wallet_snapshots s "
                "WHERE EXISTS (SELECT 1 FROM rhwt_runs r WHERE r.job='positions_poll' AND r.ts = s.snapshot_at)"
            ).fetchone()
            if not row or not row["ts"]:
                row = conn.execute("SELECT MAX(snapshot_at) ts FROM rhwt_wallet_snapshots").fetchone()
        return row["ts"] if row and row["ts"] else None

    def wallet_books_at(self, snapshot_at: str) -> list[dict]:
        """Libros completos (resumen + posiciones) de un snapshot, en la forma
        que espera `positions.aggregate_consensus`."""
        with self.connect() as conn:
            # El consenso es de las wallets que SE SIGUEN: la muestra de sólo-posiciones no entra (cambiaría lo que el consenso significa).
            summaries = conn.execute(
                "SELECT * FROM rhwt_wallet_snapshots WHERE snapshot_at = ? AND wallet NOT IN "
                "(SELECT address FROM rhwt_tracked_wallets WHERE solo_posiciones=1)", (snapshot_at,)
            ).fetchall()
            positions = conn.execute(
                "SELECT * FROM rhwt_positions WHERE snapshot_at = ? AND wallet NOT IN "
                "(SELECT address FROM rhwt_tracked_wallets WHERE solo_posiciones=1)", (snapshot_at,)
            ).fetchall()

        by_wallet: dict[str, list[dict]] = {}
        for p in positions:
            by_wallet.setdefault(p["wallet"], []).append(dict(p))
        return [
            {
                "wallet": s["wallet"],
                "book_style": s["book_style"],
                "perps_account_value": s["perps_account_value"],
                "long_usd": s["long_usd"],
                "short_usd": s["short_usd"],
                "n_positions": s["n_positions"],
                "unrealized_pnl": s["unrealized_pnl"],
                "funding_collected": s["funding_collected"],
                "positions": by_wallet.get(s["wallet"], []),
            }
            for s in summaries
        ]

    def whale_positions(self, incluir_muestra: bool = False) -> dict:
        """
        Las ballenas que operan (no market makers) con sus posiciones abiertas, del último snapshot.
        Ordenadas por exposición. Las que no tienen nada abierto no se listan.
        """
        snapshot_at = self.latest_positions_snapshot_at()
        if not snapshot_at:
            return {"snapshot_at": None, "wallets": []}
        # Las que se siguen (como siempre) y, sólo si se pide, la muestra ampliada de sólo-posiciones.
        cond = "(t.tracking_active = 1 AND (t.trading_style IS NULL OR t.trading_style != 'high_frequency'))"
        if incluir_muestra:
            cond = f"({cond} OR t.solo_posiciones = 1)"
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT s.wallet, s.perps_account_value, s.long_usd, s.short_usd, s.n_positions, "
                "       s.unrealized_pnl, s.book_style, t.rank, t.pnl_alltime, t.solo_posiciones "
                "FROM rhwt_wallet_snapshots s "
                "JOIN rhwt_tracked_wallets t ON t.address = s.wallet "
                f"WHERE s.snapshot_at = ? AND {cond} "
                "  AND s.n_positions > 0",
                (snapshot_at,),
            ).fetchall()
            pos = conn.execute(
                "SELECT * FROM rhwt_positions WHERE snapshot_at = ? ORDER BY position_value_usd DESC",
                (snapshot_at,),
            ).fetchall()
        por_wallet: dict[str, list[dict]] = {}
        for p in pos:
            por_wallet.setdefault(p["wallet"], []).append({
                k: p[k] for k in ("coin", "szi", "position_value_usd", "entry_px", "unrealized_pnl",
                                  "leverage", "liquidation_px")})
        out = []
        for r in rows:
            d = dict(r)
            muestra = d.pop("solo_posiciones", 0)
            if incluir_muestra:
                d["origen"] = "muestra" if muestra else "curada"       # sin pedirlo, la forma de /api/positions no cambia
            d["positions"] = por_wallet.get(r["wallet"], [])
            out.append(d)
        out.sort(key=lambda w: (w["long_usd"] or 0) + (w["short_usd"] or 0), reverse=True)
        return {"snapshot_at": snapshot_at, "wallets": out}

    def prune_old_positions(self, retention_days: int, archive_dir: Optional[str] = None) -> int:
        """El detalle de posiciones crece rápido (30 wallets x ~25 posiciones
        por snapshot); los resúmenes por wallet son chicos y NO se purgan.

        Con `archive_dir`, ANTES de borrar cada día vencido se guarda entero en
        `<archive_dir>/positions/AAAA-MM-DD.jsonl.gz` y se borra SÓLO lo que
        quedó archivado y verificado: la API no devuelve el historial de
        posiciones, así que el archivo es la única copia. Si el archivo no se
        puede escribir o no se puede releer completo, ese día NO se borra y se
        reintenta en la corrida siguiente (cada 15 min).

        Se archivan DÍAS COMPLETOS (un archivo por día, escrito una sola vez):
        con ventana deslizante habría una escritura diminuta cada 15 min. Por
        eso, con archivo, el detalle vive entre `retention_days` y
        `retention_days + 1` días.
        """
        if not archive_dir:
            with self.connect() as conn:
                cur = conn.execute(
                    "DELETE FROM rhwt_positions WHERE snapshot_at < datetime('now', ?)",
                    (f"-{int(retention_days)} days",),
                )
                return cur.rowcount or 0

        borradas = 0
        with self.connect() as conn:
            dias = [r[0] for r in conn.execute(
                "SELECT DISTINCT date(snapshot_at) FROM rhwt_positions "
                "WHERE date(snapshot_at) < date('now', ?) ORDER BY 1",
                (f"-{int(retention_days)} days",),
            ).fetchall()]
            for dia in dias:
                try:
                    n = self._archivar_dia_de_posiciones(conn, dia, Path(archive_dir) / "positions")
                except Exception:  # noqa: BLE001 — sin archivo seguro no se borra nada
                    logger.exception("no se pudo archivar las posiciones de %s: NO se borran", dia)
                    continue
                cur = conn.execute("DELETE FROM rhwt_positions WHERE date(snapshot_at) = ?", (dia,))
                if (cur.rowcount or 0) != n:
                    logger.error("posiciones de %s: se archivaron %d y se borraron %s", dia, n, cur.rowcount)
                borradas += cur.rowcount or 0
        return borradas

    @staticmethod
    def _archivar_dia_de_posiciones(conn, dia: str, carpeta: Path) -> int:
        """Escribe el día completo en un .jsonl.gz, lo relee y devuelve cuántas filas guardó.
        Se escribe a un temporal y se renombra: un archivo a medias nunca tiene el nombre final."""
        carpeta.mkdir(parents=True, exist_ok=True)
        final = carpeta / f"{dia}.jsonl.gz"
        tmp = carpeta / f"{dia}.jsonl.gz.tmp"
        cur = conn.execute(
            "SELECT * FROM rhwt_positions WHERE date(snapshot_at) = ? ORDER BY snapshot_at, wallet, coin", (dia,))
        cols = [d[0] for d in cur.description]
        n = 0
        with open(tmp, "wb") as crudo:
            with gzip.GzipFile(fileobj=crudo, mode="wb", mtime=0) as gz:
                for fila in cur:
                    gz.write((json.dumps(dict(zip(cols, tuple(fila))), separators=(",", ":")) + "\n").encode("utf-8"))
                    n += 1
            crudo.flush()
            os.fsync(crudo.fileno())
        with gzip.open(tmp, "rb") as f:          # verificación: se relee entero antes de dar nada por archivado
            leidas = sum(1 for _ in f)
        if leidas != n:
            tmp.unlink(missing_ok=True)
            raise RuntimeError(f"archivo de {dia} incompleto: {leidas} de {n} filas")
        os.replace(tmp, final)
        return n

    # ── Alertas ──────────────────────────────────────────────────────────────

    def recent_alerts(self, limit: int = 50) -> list[dict]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM rhwt_alerts ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]

    def insert_alert(self, **fields) -> None:
        cols = list(fields.keys())
        with self.connect() as conn:
            conn.execute(
                f"INSERT INTO rhwt_alerts ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                [fields[c] for c in cols],
            )

    # ── Runs ─────────────────────────────────────────────────────────────────

    def record_run(self, ts: str, job: str, ok: bool, detail: Optional[str], error: Optional[str]) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO rhwt_runs (ts, job, ok, detail, error) VALUES (?,?,?,?,?)",
                (ts, job, 1 if ok else 0, detail, error),
            )

    def recent_runs(self, limit: int = 20) -> list[dict]:
        with self.connect() as conn:
            rows = conn.execute("SELECT ts, job, ok, detail, error FROM rhwt_runs ORDER BY ts DESC, id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]
