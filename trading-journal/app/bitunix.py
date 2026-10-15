"""
Cliente de Bitunix: sólo lectura, sólo historial de posiciones.

Este módulo NO sabe operar y no tiene por qué: las credenciales que espera son
de lectura. Si alguna vez se le pasa una key con permiso de trading, igual no
hay un solo endpoint de escritura acá.

FIRMA (documentación oficial, leída el 2026-10-14)
--------------------------------------------------
    digest = SHA256(nonce + timestamp + api_key + query_params + body)
    sign   = SHA256(digest + secret_key)

donde `query_params` son los pares clave+valor CONCATENADOS, ordenados por
clave ascendente y sin separadores (no es una query string: no lleva ni `=`
ni `&`), y `body` es el JSON sin espacios (vacío en los GET).

Las dos vueltas de SHA256 son el error típico de implementación: la primera NO
lleva el secret y la segunda SÍ. Firmar en una sola pasada con el secret
adentro devuelve 401 sin decir por qué.
"""

from __future__ import annotations

import hashlib
import logging
import secrets
from datetime import datetime, timezone
from typing import Any, Optional

import httpx

from .config import BITUNIX_BASE_URL, HISTORY_POSITIONS_PATH, PAGE_LIMIT

logger = logging.getLogger(__name__)

EXCHANGE = "BITUNIX"


class BitunixError(RuntimeError):
    pass


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sign_request(api_key: str, secret_key: str, nonce: str, timestamp: str,
                 params: Optional[dict] = None, body: str = "") -> str:
    """Firma de un request. Expuesta aparte para poder testearla sin red."""
    query = "".join(f"{k}{params[k]}" for k in sorted(params or {}))
    digest = _sha256(f"{nonce}{timestamp}{api_key}{query}{body}")
    return _sha256(f"{digest}{secret_key}")


class BitunixClient:
    def __init__(self, api_key: str, secret_key: str, base_url: str = BITUNIX_BASE_URL,
                 timeout: float = 20.0):
        self.api_key = api_key
        self.secret_key = secret_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def _headers(self, params: dict) -> dict:
        nonce = secrets.token_hex(16)  # 32 caracteres, como pide la doc
        timestamp = str(int(datetime.now(tz=timezone.utc).timestamp() * 1000))
        return {
            "api-key": self.api_key,
            "nonce": nonce,
            "timestamp": timestamp,
            "sign": sign_request(self.api_key, self.secret_key, nonce, timestamp, params),
            "language": "en-US",
            "Content-Type": "application/json",
        }

    def _get(self, path: str, params: dict) -> Any:
        url = f"{self.base_url}{path}"
        # Los valores se mandan como texto: la firma se calcula sobre el texto,
        # y un int formateado distinto (notación científica, por ejemplo) daría
        # una firma que no corresponde a lo que viaja en la URL.
        params = {k: str(v) for k, v in params.items() if v is not None}

        with httpx.Client(timeout=self.timeout) as client:
            r = client.get(url, params=params, headers=self._headers(params))

        if r.status_code != 200:
            raise BitunixError(f"HTTP {r.status_code}: {r.text[:200]}")

        payload = r.json()
        # Bitunix devuelve 200 con code != 0 cuando el error es de negocio
        # (firma inválida, permisos, parámetros). Tratarlo como éxito dejaría
        # sincronizando listas vacías en silencio para siempre.
        if str(payload.get("code")) not in ("0", "00000"):
            raise BitunixError(f"code={payload.get('code')} msg={payload.get('msg')}")
        return payload.get("data")

    def history_positions(self, start_ms: Optional[int] = None,
                          end_ms: Optional[int] = None,
                          max_pages: int = 50) -> list[dict]:
        """
        Todas las posiciones cerradas del rango, paginando con `skip`.

        El tope de páginas es una cota dura, no una preferencia: sin él, un
        endpoint que ignorara `skip` daría un loop infinito trayendo siempre la
        misma página.
        """
        out: list[dict] = []
        skip = 0

        for _ in range(max_pages):
            data = self._get(HISTORY_POSITIONS_PATH, {
                "startTime": start_ms,
                "endTime": end_ms,
                "skip": skip,
                "limit": PAGE_LIMIT,
            })

            page = (data or {}).get("positionList") or []
            if not page:
                break

            out.extend(page)
            if len(page) < PAGE_LIMIT:
                break
            skip += len(page)

        return out


# ── normalización ──────────────────────────────────────────────────────────

def _f(value: Any) -> float:
    """Bitunix manda los números como string. Un campo ausente es 0, no None:
    sumar None en las métricas rompería la vista entera por una posición rara."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def net_pnl(realized: float, fee: float, funding: float) -> float:
    """
    P&L neto de una posición: es `realizedPNL` tal cual.

    LA DOC DE BITUNIX ES FALSA ACÁ. Dice textual que `realizedPNL` es "Realized
    PnL (exclude funding fee and transaction fee)". No es cierto: ya los
    incluye. Verificado el 2026-10-14 contra la pantalla de detalle de una
    posición real (BTCUSDT LONG 20x, id 1556447936081263179):

        Beneficio/Pérdida Realizada           -27.46487726   <- lo que da la API
          Pérdidas y ganancias de posiciones   -9.43008
          Comisiones de negociación            18.03479726
          Tarifas de financiación               0

        -9.43008 - 18.03479726 = -27.46487726

    Siguiendo la doc, este módulo restaba las comisiones por segunda vez y esa
    operación figuraba como -45.50 en vez de -27.46. Lo detectó Ezequiel
    comparando contra el exchange.

    `fee` y `funding` se siguen guardando porque permiten reconstruir el bruto
    (ver gross_pnl) y porque saber cuánto se fue en comisiones es media
    conclusión de un journal.
    """
    return realized


def gross_pnl(realized: float, fee: float, funding: float) -> float:
    """
    P&L ANTES de comisiones — la línea "Pérdidas y ganancias de posiciones
    cerradas" de la pantalla de detalle. La API no la manda, se reconstruye.

    Comprobado con el mismo caso: -27.46487726 + 18.03479726 - 0 = -9.43008.

    El término del funding NO está confirmado con un caso real: la operación
    que sirvió de verificación tenía funding 0. Si aparece una diferencia en
    posiciones con funding distinto de cero, es acá.
    """
    return realized + abs(fee) - funding


# La doc dice que `side` viene como LONG/SHORT. La API real devuelve BUY/SELL
# (verificado con una cuenta en vivo el 2026-10-14: 25 BUY y 24 SELL sobre 49
# posiciones, ni una sola LONG/SHORT). Se normaliza acá y se aceptan las dos
# formas, por si el día de mañana la respuesta cambia a lo que promete la doc.
SIDE_MAP = {"BUY": "LONG", "LONG": "LONG", "SELL": "SHORT", "SHORT": "SHORT"}


def normalize_side(raw_side: Any) -> str:
    return SIDE_MAP.get(str(raw_side or "").upper(), "")


def _ts(ms: Any) -> str:
    """Epoch ms -> '%Y-%m-%d %H:%M:%S' UTC, el formato de toda la base."""
    return datetime.fromtimestamp(int(ms) / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def normalize_position(raw: dict, account_id: int) -> dict:
    """Una posición cruda de Bitunix -> una fila de journal_trades."""
    position_id = str(raw.get("positionId"))
    realized = _f(raw.get("realizedPNL"))
    fee = _f(raw.get("fee"))
    funding = _f(raw.get("funding"))

    opened_ms = int(raw.get("ctime") or 0)
    closed_ms = int(raw.get("mtime") or opened_ms)

    return {
        "id": f"{EXCHANGE}:{position_id}",
        "account_id": account_id,
        "exchange": EXCHANGE,
        "position_id": position_id,
        "symbol": raw.get("symbol") or "",
        "side": normalize_side(raw.get("side")),
        "leverage": int(raw.get("leverage") or 0) or None,
        "margin_mode": raw.get("marginMode"),
        "qty": _f(raw.get("maxQty")),
        "entry_price": _f(raw.get("entryPrice")),
        "close_price": _f(raw.get("closePrice")),
        "realized_pnl": realized,
        "fee": fee,
        "funding": funding,
        "net_pnl": net_pnl(realized, fee, funding),
        "gross_pnl": gross_pnl(realized, fee, funding),
        "liq_qty": _f(raw.get("liqQty")),
        "opened_at": _ts(opened_ms),
        "closed_at": _ts(closed_ms),
        "duration_sec": max(0, (closed_ms - opened_ms) // 1000),
    }
