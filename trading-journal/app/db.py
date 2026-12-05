"""
SQLite propia de este servicio — no comparte archivo con ningún otro módulo
del repo (mismo aislamiento que el resto).

Mismo formato de timestamp que los módulos hermanos: `'%Y-%m-%d %H:%M:%S'`,
NUNCA `isoformat()` con "T" — hay un incidente documentado en
`hyperliquid-monitor/app/collector.py` sobre por qué mezclar formatos rompe
comparaciones de texto contra `datetime('now', ...)` en SQLite.

LA DECISIÓN DE DISEÑO DE ACÁ
----------------------------
Dos tablas separadas para una misma operación:

  journal_trades  — lo que dice el exchange. Se reescribe entero en cada sync
                    y NUNCA se edita desde la UI.
  journal_notes   — lo que escribió el que operó. No lo toca el sync jamás.

Podrían ser una sola tabla con más columnas, y sería un error: un resync
pisaría las notas, y un bug de la UI podría ensuciar el P&L. Separadas, el
P&L que se muestra es siempre el del exchange, y las notas sobreviven a
cualquier reimportación del historial.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Optional

from .plan import EXCHANGE_BOT

SCHEMA = """
-- Cuentas conectadas. Esta tabla sólo guarda a qué exchange pertenece cada
-- operación y cómo fue el último sync; las credenciales están en
-- journal_credenciales o en variables de entorno.
CREATE TABLE IF NOT EXISTS journal_accounts (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    exchange      TEXT NOT NULL,
    label         TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    last_sync_at  TEXT,
    last_error    TEXT,
    UNIQUE (exchange, label)
);

-- Operaciones cerradas, tal como las devuelve el exchange. Read-only para la
-- UI: cualquier PATCH toca journal_notes, nunca esta tabla.
CREATE TABLE IF NOT EXISTS journal_trades (
    id            TEXT PRIMARY KEY,          -- "<exchange>:<position_id>"
    account_id    INTEGER NOT NULL REFERENCES journal_accounts(id),
    exchange      TEXT NOT NULL,
    position_id   TEXT NOT NULL,
    symbol        TEXT NOT NULL,
    side          TEXT NOT NULL,             -- LONG | SHORT
    leverage      INTEGER,
    margin_mode   TEXT,
    qty           REAL,
    entry_price   REAL,
    close_price   REAL,
    realized_pnl  REAL,                      -- sin fees ni funding
    fee           REAL,
    funding       REAL,
    net_pnl       REAL,                      -- = realizedPNL: YA trae comisiones (ver bitunix.net_pnl)
    gross_pnl     REAL,                      -- antes de comisiones, reconstruido (ver bitunix.gross_pnl)
    liq_qty       REAL,
    opened_at     TEXT NOT NULL,             -- UTC '%Y-%m-%d %H:%M:%S'
    closed_at     TEXT NOT NULL,
    duration_sec  INTEGER,
    synced_at     TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_journal_trades_closed ON journal_trades(closed_at DESC);
CREATE INDEX IF NOT EXISTS idx_journal_trades_symbol ON journal_trades(symbol);
CREATE INDEX IF NOT EXISTS idx_journal_trades_account ON journal_trades(account_id);

-- Lo que agrega el que operó. Una fila por operación revisada; su ausencia
-- ES el estado "pendiente de revisar", así no hay un flag que pueda quedar
-- desincronizado del contenido.
CREATE TABLE IF NOT EXISTS journal_notes (
    trade_id    TEXT PRIMARY KEY REFERENCES journal_trades(id) ON DELETE CASCADE,
    notes       TEXT,
    confidence  INTEGER,                     -- 1..5, NULL = sin valor
    mindset     TEXT,
    strategy    TEXT,
    -- El PLAN con el que se entró. Son datos que el exchange no tiene: sin
    -- esto no hay forma de saber si una operación respetó su propio stop, ni
    -- de distinguir una pérdida planificada de una que se dejó correr.
    stop_planeado    REAL,
    target_planeado  REAL,
    setup            TEXT,
    checklist_btc    INTEGER,                -- 1 = se revisó BTC antes de entrar
    sin_stop         INTEGER,                -- 1 = se entró SIN stop definido
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS journal_tags (
    trade_id  TEXT NOT NULL REFERENCES journal_trades(id) ON DELETE CASCADE,
    tag       TEXT NOT NULL,
    PRIMARY KEY (trade_id, tag)
);

CREATE INDEX IF NOT EXISTS idx_journal_tags_tag ON journal_tags(tag);

-- Qué avisos ya se mandaron. Va en la base y no en memoria: el contenedor se
-- reinicia, y sin esto cada reinicio volvería a avisar de todo el historial.
CREATE TABLE IF NOT EXISTS journal_avisos (
    trade_id  TEXT NOT NULL,
    alerta    TEXT NOT NULL,
    enviado_at TEXT NOT NULL,
    PRIMARY KEY (trade_id, alerta)
);

-- Credenciales cargadas desde la UI.
--
-- Las de variables de entorno NO están acá y siguen funcionando igual: las
-- dos fuentes conviven y `settings` las junta. Esta tabla es para que
-- agregar una cuenta no requiera entrar por SSH a editar un .env.
--
-- `api_key` y `secret_key` van CIFRADAS, con la clave maestra fuera de la
-- base (ver secretos.py). `api_key_mask` es lo único legible, y es lo único
-- que sale del servidor: cuatro caracteres de cada punta, para poder
-- distinguir dos cuentas sin mostrar ninguna.
CREATE TABLE IF NOT EXISTS journal_credenciales (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    exchange      TEXT NOT NULL DEFAULT 'BITUNIX',
    label         TEXT NOT NULL,
    api_key_enc   TEXT NOT NULL,
    secret_enc    TEXT NOT NULL,
    api_key_mask  TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    UNIQUE (exchange, label)
);
"""


class Database:
    def __init__(self, path: str):
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            conn.executescript(SCHEMA)
            self._migrate(conn)

    @staticmethod
    def _migrate(conn: sqlite3.Connection) -> None:
        """Columnas agregadas después de la primera versión. ALTER TABLE ADD
        COLUMN es idempotente acá porque se chequea antes: una base vieja se
        actualiza sola al arrancar, sin perder las anotaciones."""
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(journal_trades)")}
        if "gross_pnl" not in cols:
            conn.execute("ALTER TABLE journal_trades ADD COLUMN gross_pnl REAL")
        # Comisiones separadas por rol real (ver bitunix.clasificar_fee).
        for col in ("fee_maker", "fee_taker"):
            if col not in cols:
                conn.execute(f"ALTER TABLE journal_trades ADD COLUMN {col} REAL")
        # Trades del LIQ-Bot (ver bot_import.py): su riesgo y R propios, y el plan con el que entró.
        for col, tipo in (("risk_usd", "REAL"), ("r_neto", "REAL"), ("plan_stop", "REAL"),
                          ("plan_target", "REAL"), ("bot_setup", "TEXT"), ("bot_meta", "TEXT")):
            if col not in cols:
                conn.execute(f"ALTER TABLE journal_trades ADD COLUMN {col} {tipo}")

        ncols = {r["name"] for r in conn.execute("PRAGMA table_info(journal_notes)")}
        for col, tipo in (
            ("stop_planeado", "REAL"),
            ("target_planeado", "REAL"),
            ("setup", "TEXT"),
            ("checklist_btc", "INTEGER"),
            ("sin_stop", "INTEGER"),
        ):
            if col not in ncols:
                conn.execute(f"ALTER TABLE journal_notes ADD COLUMN {col} {tipo}")

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        # WAL: el sync escribe mientras la UI lee, y sin esto la lectura se
        # bloquea cada vez que entra una tanda de operaciones nuevas.
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    # ── cuentas ────────────────────────────────────────────────────────────

    def ensure_account(self, exchange: str, label: str) -> int:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT id FROM journal_accounts WHERE exchange = ? AND label = ?",
                (exchange, label),
            ).fetchone()
            if row:
                return int(row["id"])
            cur = conn.execute(
                "INSERT INTO journal_accounts (exchange, label, created_at) "
                "VALUES (?, ?, datetime('now'))",
                (exchange, label),
            )
            return int(cur.lastrowid)

    # ── credenciales cargadas desde la UI ──────────────────────────────────

    def credenciales(self) -> list[dict]:
        """Las filas crudas, con los campos cifrados. No sale de la app."""
        with self.connect() as conn:
            return [dict(r) for r in conn.execute(
                "SELECT * FROM journal_credenciales ORDER BY id"
            ).fetchall()]

    def agregar_credencial(self, exchange: str, label: str, api_key_enc: str,
                           secret_enc: str, api_key_mask: str) -> int:
        with self.connect() as conn:
            cur = conn.execute(
                "INSERT INTO journal_credenciales "
                "(exchange, label, api_key_enc, secret_enc, api_key_mask, "
                " created_at) VALUES (?, ?, ?, ?, ?, datetime('now'))",
                (exchange, label, api_key_enc, secret_enc, api_key_mask),
            )
            return int(cur.lastrowid)

    def borrar_credencial(self, cred_id: int) -> bool:
        """
        Borra la credencial. NO borra la cuenta ni sus operaciones.

        Es a propósito: el historial ya sincronizado es del journal, no de
        la clave con la que se bajó. Borrar una clave vencida no puede
        llevarse puestas tres semanas de operaciones anotadas.
        """
        with self.connect() as conn:
            cur = conn.execute(
                "DELETE FROM journal_credenciales WHERE id = ?", (cred_id,))
            return cur.rowcount > 0

    def borrar_cuenta(self, account_id: int) -> Optional[dict]:
        """
        Borra la cuenta ENTERA: operaciones, notas, etiquetas, avisos y la
        credencial cargada desde la UI con la misma etiqueta.

        Es lo contrario de `borrar_credencial`, que deja el historial. Acá el
        que llama ya decidió que el historial se va (la UI lo confirma).
        Devuelve lo que se llevó, o None si la cuenta no existe.
        """
        with self.connect() as conn:
            cuenta = conn.execute(
                "SELECT id, exchange, label FROM journal_accounts WHERE id = ?",
                (account_id,)).fetchone()
            if not cuenta:
                return None
            ids = "SELECT id FROM journal_trades WHERE account_id = ?"
            # Explícito aunque haya ON DELETE CASCADE: no depende de que
            # foreign_keys esté activo en esta conexión.
            conn.execute(f"DELETE FROM journal_notes WHERE trade_id IN ({ids})", (account_id,))
            conn.execute(f"DELETE FROM journal_tags WHERE trade_id IN ({ids})", (account_id,))
            conn.execute(f"DELETE FROM journal_avisos WHERE trade_id IN ({ids})", (account_id,))
            trades = conn.execute(
                "DELETE FROM journal_trades WHERE account_id = ?", (account_id,)).rowcount
            creds = conn.execute(
                "DELETE FROM journal_credenciales WHERE exchange = ? AND label = ?",
                (cuenta["exchange"], cuenta["label"])).rowcount
            conn.execute("DELETE FROM journal_accounts WHERE id = ?", (account_id,))
            return {"label": cuenta["label"], "trades": trades, "credenciales": creds}

    def mark_sync(self, account_id: int, error: Optional[str] = None) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE journal_accounts SET last_sync_at = datetime('now'), last_error = ? "
                "WHERE id = ?",
                (error, account_id),
            )

    def accounts(self) -> list[dict]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT a.*,
                       (SELECT COUNT(*) FROM journal_trades t WHERE t.account_id = a.id) AS trades,
                       (SELECT MAX(closed_at) FROM journal_trades t WHERE t.account_id = a.id) AS last_trade_at
                  FROM journal_accounts a
                 ORDER BY a.id
                """
            ).fetchall()
            return [dict(r) for r in rows]

    # ── operaciones ────────────────────────────────────────────────────────

    def upsert_trades(self, trades: list[dict]) -> int:
        """Inserta o actualiza. Devuelve cuántas filas eran nuevas.

        El UPSERT pisa los campos del exchange a propósito: una posición puede
        seguir cambiando mientras tenga cierres parciales. Nunca toca
        journal_notes, que es de otra tabla justamente por esto.
        """
        if not trades:
            return 0

        with self.connect() as conn:
            before = conn.execute("SELECT COUNT(*) AS n FROM journal_trades").fetchone()["n"]
            conn.executemany(
                """
                INSERT INTO journal_trades (
                    id, account_id, exchange, position_id, symbol, side, leverage,
                    margin_mode, qty, entry_price, close_price, realized_pnl, fee,
                    funding, net_pnl, gross_pnl, fee_maker, fee_taker, liq_qty,
                    opened_at, closed_at, duration_sec, synced_at
                ) VALUES (
                    :id, :account_id, :exchange, :position_id, :symbol, :side, :leverage,
                    :margin_mode, :qty, :entry_price, :close_price, :realized_pnl, :fee,
                    :funding, :net_pnl, :gross_pnl, :fee_maker, :fee_taker, :liq_qty,
                    :opened_at, :closed_at, :duration_sec, datetime('now')
                )
                ON CONFLICT(id) DO UPDATE SET
                    symbol       = excluded.symbol,
                    side         = excluded.side,
                    leverage     = excluded.leverage,
                    margin_mode  = excluded.margin_mode,
                    qty          = excluded.qty,
                    entry_price  = excluded.entry_price,
                    close_price  = excluded.close_price,
                    realized_pnl = excluded.realized_pnl,
                    fee          = excluded.fee,
                    funding      = excluded.funding,
                    net_pnl      = excluded.net_pnl,
                    gross_pnl    = excluded.gross_pnl,
                    -- COALESCE: si una corrida no pudo desglosar las fees, no
                    -- se pisa el desglose que ya estaba guardado.
                    fee_maker    = COALESCE(excluded.fee_maker, journal_trades.fee_maker),
                    fee_taker    = COALESCE(excluded.fee_taker, journal_trades.fee_taker),
                    liq_qty      = excluded.liq_qty,
                    opened_at    = excluded.opened_at,
                    closed_at    = excluded.closed_at,
                    duration_sec = excluded.duration_sec,
                    synced_at    = datetime('now')
                """,
                trades,
            )
            after = conn.execute("SELECT COUNT(*) AS n FROM journal_trades").fetchone()["n"]
            return after - before

    def latest_closed_at(self, account_id: int) -> Optional[str]:
        """Cursor del sync incremental: hasta dónde ya se trajo historial."""
        with self.connect() as conn:
            row = conn.execute(
                "SELECT MAX(closed_at) AS m FROM journal_trades WHERE account_id = ?",
                (account_id,),
            ).fetchone()
            return row["m"] if row and row["m"] else None

    def upsert_bot_trades(self, trades: list[dict]) -> int:
        """Inserta o actualiza trades del bot. Devuelve cuántos eran nuevos.

        Aparte de upsert_trades a propósito: el camino de Bitunix queda intacto. Nunca toca journal_notes."""
        if not trades:
            return 0
        with self.connect() as conn:
            before = conn.execute("SELECT COUNT(*) AS n FROM journal_trades").fetchone()["n"]
            conn.executemany(
                """
                INSERT INTO journal_trades (
                    id, account_id, exchange, position_id, symbol, side, leverage,
                    margin_mode, qty, entry_price, close_price, realized_pnl, fee,
                    funding, net_pnl, gross_pnl, fee_maker, fee_taker, liq_qty,
                    opened_at, closed_at, duration_sec, synced_at,
                    risk_usd, r_neto, plan_stop, plan_target, bot_setup, bot_meta
                ) VALUES (
                    :id, :account_id, :exchange, :position_id, :symbol, :side, :leverage,
                    :margin_mode, :qty, :entry_price, :close_price, :realized_pnl, :fee,
                    :funding, :net_pnl, :gross_pnl, :fee_maker, :fee_taker, :liq_qty,
                    :opened_at, :closed_at, :duration_sec, datetime('now'),
                    :risk_usd, :r_neto, :plan_stop, :plan_target, :bot_setup, :bot_meta
                )
                ON CONFLICT(id) DO UPDATE SET
                    symbol = excluded.symbol, side = excluded.side, leverage = excluded.leverage,
                    qty = excluded.qty, entry_price = excluded.entry_price, close_price = excluded.close_price,
                    realized_pnl = excluded.realized_pnl, net_pnl = excluded.net_pnl,
                    opened_at = excluded.opened_at, closed_at = excluded.closed_at,
                    duration_sec = excluded.duration_sec, synced_at = datetime('now'),
                    risk_usd = excluded.risk_usd, r_neto = excluded.r_neto, plan_stop = excluded.plan_stop,
                    plan_target = excluded.plan_target, bot_setup = excluded.bot_setup, bot_meta = excluded.bot_meta
                """,
                trades,
            )
            after = conn.execute("SELECT COUNT(*) AS n FROM journal_trades").fetchone()["n"]
            return after - before

    def marcar_avisados(self, trade_ids: list[str], alerta: str) -> None:
        """Deja estos trades como "ya avisados" sin mandar nada."""
        if not trade_ids:
            return
        with self.connect() as conn:
            conn.executemany(
                "INSERT OR IGNORE INTO journal_avisos (trade_id, alerta, enviado_at) VALUES (?, ?, datetime('now'))",
                [(i, alerta) for i in trade_ids],
            )

    def trades(self, **filters: Any) -> list[dict]:
        """Operaciones con sus anotaciones. Los filtros son los de la UI."""
        where: list[str] = []
        params: dict[str, Any] = {}

        if filters.get("account_id"):
            where.append("t.account_id = :account_id")
            params["account_id"] = filters["account_id"]
        else:
            # Sin cuenta elegida, los trades del bot NO entran: las estadísticas y la disciplina del Journal son las de
            # operar a mano, y mezclarles el R y los resultados del bot las falsearía. Se ven eligiendo su cuenta.
            where.append("t.exchange != :exchange_bot")
            params["exchange_bot"] = EXCHANGE_BOT
        if filters.get("symbol"):
            where.append("t.symbol LIKE :symbol")
            params["symbol"] = f"%{filters['symbol']}%"
        if filters.get("side") in ("LONG", "SHORT"):
            where.append("t.side = :side")
            params["side"] = filters["side"]
        if filters.get("since"):
            where.append("t.closed_at >= :since")
            params["since"] = filters["since"]
        if filters.get("until"):
            where.append("t.closed_at <= :until")
            params["until"] = filters["until"]
        if filters.get("outcome") == "win":
            where.append("t.net_pnl > 0")
        elif filters.get("outcome") == "loss":
            where.append("t.net_pnl < 0")
        elif filters.get("outcome") == "breakeven":
            where.append("t.net_pnl = 0")
        if filters.get("status") == "reviewed":
            where.append("n.trade_id IS NOT NULL")
        elif filters.get("status") == "pending":
            where.append("n.trade_id IS NULL")
        if filters.get("strategy"):
            where.append("n.strategy = :strategy")
            params["strategy"] = filters["strategy"]
        if filters.get("mindset"):
            where.append("n.mindset = :mindset")
            params["mindset"] = filters["mindset"]
        if filters.get("setup"):
            where.append("COALESCE(n.setup, t.bot_setup) = :setup")
            params["setup"] = filters["setup"]
        if filters.get("confidence"):
            where.append("n.confidence = :confidence")
            params["confidence"] = filters["confidence"]

        # Etiquetas: se exigen TODAS las pedidas, no cualquiera. Es lo que dice
        # la UI ("las selecciones múltiples de etiquetas requieren todas").
        tags = [t for t in (filters.get("tags") or []) if t]
        if tags:
            placeholders = ", ".join(f":tag{i}" for i in range(len(tags)))
            for i, tag in enumerate(tags):
                params[f"tag{i}"] = tag
            params["ntags"] = len(tags)
            where.append(
                f"(SELECT COUNT(*) FROM journal_tags g "
                f"  WHERE g.trade_id = t.id AND g.tag IN ({placeholders})) = :ntags"
            )

        sql = """
            SELECT t.*,
                   n.notes, n.confidence, n.mindset, n.strategy,
                   COALESCE(n.stop_planeado, t.plan_stop) AS stop_planeado,
                   COALESCE(n.target_planeado, t.plan_target) AS target_planeado,
                   COALESCE(n.setup, t.bot_setup) AS setup, n.checklist_btc,
                   n.sin_stop, n.updated_at AS reviewed_at,
                   (SELECT GROUP_CONCAT(tag, '|') FROM journal_tags g WHERE g.trade_id = t.id) AS tags
              FROM journal_trades t
              LEFT JOIN journal_notes n ON n.trade_id = t.id
        """
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY t.closed_at DESC"
        if filters.get("limit"):
            sql += " LIMIT :limit"
            params["limit"] = filters["limit"]

        with self.connect() as conn:
            rows = conn.execute(sql, params).fetchall()

        out = []
        for r in rows:
            d = dict(r)
            d["tags"] = d["tags"].split("|") if d.get("tags") else []
            d["reviewed"] = d.get("reviewed_at") is not None
            out.append(d)
        return out

    # ── anotaciones ────────────────────────────────────────────────────────

    def save_note(self, trade_id: str, payload: dict) -> Optional[dict]:
        """Guarda la anotación. Si queda TODO vacío, borra la fila y la
        operación vuelve a estar pendiente — es lo que promete la UI."""
        fields = ("notes", "confidence", "mindset", "strategy",
                  "stop_planeado", "target_planeado", "setup", "checklist_btc",
                  "sin_stop")
        values = {k: payload.get(k) for k in fields}
        tags = [t.strip() for t in (payload.get("tags") or []) if t and t.strip()]

        empty = not tags and all(
            v is None or (isinstance(v, str) and not v.strip()) for v in values.values()
        )

        with self.connect() as conn:
            if conn.execute(
                "SELECT 1 FROM journal_trades WHERE id = ?", (trade_id,)
            ).fetchone() is None:
                return None

            if empty:
                conn.execute("DELETE FROM journal_notes WHERE trade_id = ?", (trade_id,))
                conn.execute("DELETE FROM journal_tags WHERE trade_id = ?", (trade_id,))
            else:
                conn.execute(
                    """
                    INSERT INTO journal_notes (
                        trade_id, notes, confidence, mindset, strategy,
                        stop_planeado, target_planeado, setup, checklist_btc,
                        sin_stop, updated_at
                    )
                    VALUES (
                        :trade_id, :notes, :confidence, :mindset, :strategy,
                        :stop_planeado, :target_planeado, :setup, :checklist_btc,
                        :sin_stop, datetime('now')
                    )
                    ON CONFLICT(trade_id) DO UPDATE SET
                        notes           = excluded.notes,
                        confidence      = excluded.confidence,
                        mindset         = excluded.mindset,
                        strategy        = excluded.strategy,
                        stop_planeado   = excluded.stop_planeado,
                        target_planeado = excluded.target_planeado,
                        setup           = excluded.setup,
                        checklist_btc   = excluded.checklist_btc,
                        sin_stop        = excluded.sin_stop,
                        updated_at      = datetime('now')
                    """,
                    {"trade_id": trade_id, **values},
                )
                conn.execute("DELETE FROM journal_tags WHERE trade_id = ?", (trade_id,))
                if tags:
                    conn.executemany(
                        "INSERT OR IGNORE INTO journal_tags (trade_id, tag) VALUES (?, ?)",
                        [(trade_id, t) for t in tags],
                    )

        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT t.*, n.notes, n.confidence, n.mindset, n.strategy,
                       COALESCE(n.stop_planeado, t.plan_stop) AS stop_planeado,
                       COALESCE(n.target_planeado, t.plan_target) AS target_planeado,
                       COALESCE(n.setup, t.bot_setup) AS setup, n.checklist_btc,
                       n.sin_stop, n.updated_at AS reviewed_at,
                       (SELECT GROUP_CONCAT(tag, '|') FROM journal_tags g WHERE g.trade_id = t.id) AS tags
                  FROM journal_trades t
                  LEFT JOIN journal_notes n ON n.trade_id = t.id
                 WHERE t.id = ?
                """,
                (trade_id,),
            ).fetchone()
        d = dict(row)
        d["tags"] = d["tags"].split("|") if d.get("tags") else []
        d["reviewed"] = d.get("reviewed_at") is not None
        return d

    # ── avisos ─────────────────────────────────────────────────────────────

    def ya_avisado(self, trade_id: str, alerta: str) -> bool:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM journal_avisos WHERE trade_id = ? AND alerta = ?",
                (trade_id, alerta),
            ).fetchone()
            return row is not None

    def marcar_avisado(self, trade_id: str, alerta: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO journal_avisos (trade_id, alerta, enviado_at) "
                "VALUES (?, ?, datetime('now'))",
                (trade_id, alerta),
            )

    def marcar_avisado_todo(self, alerta: str) -> int:
        """Marca TODO el historial como ya avisado, sin mandar nada.

        Es lo que se corre al conectar las alertas por primera vez: sin esto, el
        primer ciclo dispararía un aviso por cada pérdida vieja."""
        with self.connect() as conn:
            cur = conn.execute(
                "INSERT OR IGNORE INTO journal_avisos (trade_id, alerta, enviado_at) "
                "SELECT id, ?, datetime('now') FROM journal_trades",
                (alerta,),
            )
            return cur.rowcount

    def marcar_sin_stop(self, hasta: Optional[str] = None) -> int:
        """Marca operaciones como tomadas sin stop. No pisa las que ya tienen
        un stop cargado: si hay stop, no puede ser que no lo hubiera."""
        where = f"WHERE n.stop_planeado IS NULL AND t.exchange != '{EXCHANGE_BOT}'"
        params: list = []
        if hasta:
            where += " AND t.closed_at <= ?"
            params.append(f"{hasta} 23:59:59")

        with self.connect() as conn:
            # Las que todavía no tienen fila de anotación.
            cur1 = conn.execute(
                f"""
                INSERT INTO journal_notes (trade_id, sin_stop, updated_at)
                SELECT t.id, 1, datetime('now')
                  FROM journal_trades t
                  LEFT JOIN journal_notes n ON n.trade_id = t.id
                 {where} AND n.trade_id IS NULL
                """,
                params,
            )
            # Las que ya tienen anotación pero sin declarar nada del stop.
            cur2 = conn.execute(
                f"""
                UPDATE journal_notes
                   SET sin_stop = 1, updated_at = datetime('now')
                 WHERE trade_id IN (
                       SELECT t.id FROM journal_trades t
                         JOIN journal_notes n ON n.trade_id = t.id
                        {where} AND (n.sin_stop IS NULL OR n.sin_stop = 0)
                 )
                """,
                params,
            )
            return cur1.rowcount + cur2.rowcount

    def distinct_values(self) -> dict:
        """Valores ya usados, para poblar los selectores sin inventar nada."""
        with self.connect() as conn:
            def col(name: str) -> list[str]:
                rows = conn.execute(
                    f"SELECT DISTINCT {name} AS v FROM journal_notes "
                    f"WHERE {name} IS NOT NULL AND TRIM({name}) <> '' ORDER BY v"
                ).fetchall()
                return [r["v"] for r in rows]

            tags = [
                r["tag"]
                for r in conn.execute(
                    "SELECT DISTINCT tag FROM journal_tags ORDER BY tag"
                ).fetchall()
            ]
            symbols = [
                r["symbol"]
                for r in conn.execute(
                    "SELECT DISTINCT symbol FROM journal_trades ORDER BY symbol"
                ).fetchall()
            ]
            # Las cuatro consultas van DENTRO del with: `col` usa `conn`, y
            # armando el dict afuera la conexión ya estaba cerrada.
            return {
                "strategies": col("strategy"),
                "mindsets": col("mindset"),
                "setups": sorted(set(col("setup")) | {r["v"] for r in conn.execute(
                    "SELECT DISTINCT bot_setup AS v FROM journal_trades "
                    "WHERE bot_setup IS NOT NULL AND TRIM(bot_setup) <> ''").fetchall()}),
                "tags": tags,
                "symbols": symbols,
            }
