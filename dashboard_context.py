#!/usr/bin/env python3
"""
dashboard_context.py - Le da al bot de OpenClaw acceso al dashboard sin web_fetch.

Por qué existe: `web_fetch` tiene un guard anti-SSRF DURO contra IPs privadas,
sin ninguna llave de configuración para desactivarlo (verificado contra el
schema real de OpenClaw 2026.7.1, no es un permiso que faltó activar). El bot
nunca va a poder pedirle el dashboard a 172.29.28.8 por su cuenta.

La salida: OpenClaw carga AGENTS.md/SOUL.md/USER.md/TOOLS.md al arrancar CADA
sesión, sin que el modelo llame ninguna herramienta (confirmado: el bot citó
URLs puestas en TOOLS.md sin haber hecho ningún fetch). Si el dato vive ahí
adentro, el modelo lo tiene disponible directo.

Este script lee los 4 JSON DIRECTO DEL DISCO (mismos paths que healthcheck.py,
no por HTTP — no depende de que nginx esté arriba) y reescribe una sección de
TOOLS.md entre marcadores, dejando el resto del archivo intacto. Sesión nueva
(/new) = dato fresco. Sesión vieja = dato de cuando arrancó esa sesión, que es
exactamente cómo funciona ya el resto de la persona (AGENTS.md también se
carga una sola vez por sesión).

Corre por cron cada 5 min — más seguido que el healthcheck porque acá lo que
importa es qué tan vieja puede estar la respuesta a una pregunta del usuario,
no la detección de una falla.
"""

import json
import logging
import os
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

HOME = Path(os.path.expanduser("~"))
TOOLS_MD_PATH = HOME / ".openclaw" / "workspace" / "TOOLS.md"

LIQ_LEVELS_PATH = HOME / "liq-collector" / "liq_levels.json"
CYCLE_DATA_PATH = HOME / "btc-cycle-collector" / "data.json"
INFORME_DATA_PATH = HOME / "informe-collector" / "data.json"
WHALE_STATE_PATH = HOME / "whale-collector" / "whale_state.json"

# Este no tiene un JSON en disco como los de arriba: hyperliquid-paper-trader
# lo calcula al vuelo contra su SQLite, igual que hace hyperliquid-monitor con
# el retorno forward. Se pide por HTTP a su puerto de loopback (no por nginx,
# para no depender de que esté arriba) con timeout corto: si el servicio está
# caído, el resumen del dashboard no tiene por qué colgarse esperándolo.
PAPER_TRADER_SUMMARY_URL = "http://127.0.0.1:8089/api/summary"
PAPER_TRADER_SIGNIF_URL = "http://127.0.0.1:8089/api/significance"
HTTP_TIMEOUT_S = 3

MARKER_START = "<!-- DASHBOARD_CONTEXT:START (autogenerado, no editar a mano — lo pisa dashboard_context.py) -->"
MARKER_END = "<!-- DASHBOARD_CONTEXT:END -->"

# Tope de antigüedad para no mostrar un dato viejo como si fuera de ahora si
# el cron de este mismo script se atrasó por algún motivo.
MAX_AGE_MIN = 20


def read_json_safe(path: Path) -> Optional[dict]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def read_http_json_safe(url: str, timeout: float = HTTP_TIMEOUT_S) -> Optional[dict]:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return None


def age_minutes(iso_ts: Optional[str]) -> Optional[float]:
    if not iso_ts:
        return None
    try:
        dt = datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
        if not dt.tzinfo:
            dt = dt.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - dt).total_seconds() / 60
    except Exception:
        return None


def fmt_usd(n) -> str:
    return f"${n:,.0f}" if isinstance(n, (int, float)) else "—"


def build_summary() -> str:
    """
    Texto plano, corto a propósito: esto entra en el contexto de un modelo de
    7B con ventana de 16k tokens en CADA sesión nueva — no es el lugar para
    volcar los 4 JSON enteros. Sólo lo que hace falta para responder
    "¿cómo viene el precio/el mercado?", que es la pregunta real que se probó.
    """
    lines = [f"_Generado: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}_", ""]

    liq = read_json_safe(LIQ_LEVELS_PATH)
    cycle = read_json_safe(CYCLE_DATA_PATH)
    informe = read_json_safe(INFORME_DATA_PATH)
    whale = read_json_safe(WHALE_STATE_PATH)

    # Precio: preferí liq_levels (actualiza cada 15 min) y avisá si viene de
    # otra fuente más vieja — mejor que fallar en silencio si esa falta.
    price, price_src, price_age = None, None, None
    if liq and liq.get("price"):
        price, price_src, price_age = liq["price"], "liq-collector", age_minutes(liq.get("timestamp"))
    elif cycle and (cycle.get("market") or {}).get("price"):
        price = cycle["market"]["price"]
        price_src, price_age = "cycle-collector", age_minutes(cycle.get("updatedAt"))

    if price:
        stale = " (STALE, revisar)" if price_age is not None and price_age > MAX_AGE_MIN else ""
        lines.append(f"**BTC/USDT: {fmt_usd(price)}** (fuente: {price_src}, hace {price_age:.0f} min{stale})" if price_age is not None else f"**BTC/USDT: {fmt_usd(price)}**")
    else:
        lines.append("**BTC/USDT: sin dato** (los 3 collectors de precio fallaron)")

    if informe and informe.get("regime"):
        r = informe["regime"]
        lines.append(f"Régimen (informe diario): {r.get('regime', '—')} — {r.get('bearish_layers', '?')}/{r.get('known_layers', '?')} capas duras bajistas")

    if cycle:
        m = cycle.get("market") or {}
        oc = cycle.get("onchain") or {}
        if m.get("chg24h") is not None:
            lines.append(f"Variación 24h: {m['chg24h']:+.2f}%")
        if m.get("mayer") is not None:
            lines.append(f"Mayer Multiple: {m['mayer']:.3f} (<0.8 suelo, >2.4 techo)")
        if oc.get("nupl") is not None:
            lines.append(f"NUPL: {oc['nupl']:.3f}")
        gex = cycle.get("gex") or {}
        if gex.get("net_gex_usd") is not None:
            side = "largos" if gex["net_gex_usd"] >= 0 else "cortos"
            lines.append(f"Gamma Exposure (Deribit, sin calibrar): dealers netos {side} gamma en todo el chain")
        fng = cycle.get("fng") or (informe.get("fng") if informe else None)
        if fng and fng.get("value") is not None:
            lines.append(f"Fear & Greed: {fng['value']} ({fng.get('label', '')})")

    if informe and informe.get("etf_flows"):
        etf = informe["etf_flows"]
        net = etf.get("daily_net_inflow_usd")
        if net is not None:
            lines.append(f"ETF spot BTC, flujo diario: {'+' if net >= 0 else ''}${net/1e6:.1f}M")

    if liq:
        zones = (liq.get("metadata") or {}).get("concentration_zones") or {}
        for side, label in (("up", "posible short squeeze"), ("down", "posible cascada de longs")):
            z = (zones.get(side) or [None])[0]
            if z and len(z.get("leverages", [])) >= 2:
                lines.append(
                    f"Zona de concentración ({label}): ${z['price_low']:,.0f}-${z['price_high']:,.0f} "
                    f"({z['distance_pct']:+.1f}%), {z['total_volume']:.0f} BTC en {len(z['leverages'])} apalancamientos"
                )

    if whale:
        for name, m in (whale.get("markets") or {}).items():
            if not m.get("synced"):
                lines.append(f"Ballenas {name}: book desconectado ahora mismo, sin dato de paredes")

    paper = read_http_json_safe(PAPER_TRADER_SUMMARY_URL)
    if paper is None:
        lines.append("Paper trading (Hyperliquid): servicio no disponible ahora mismo")
    elif paper.get("n_open", 0) == 0 and paper.get("n_closed", 0) == 0:
        lines.append("Paper trading (Hyperliquid): sin posiciones simuladas todavía (recién arrancó)")
    else:
        pnl = paper.get("total_pnl_usd")
        win = paper.get("win_rate_pct")
        unreal = paper.get("open_unrealized_pnl_usd")
        # El signo va ANTES del "$" ("-$5.00", no "$-5.00"), por eso no alcanza
        # con anteponer '+' cuando el número ya trae su propio '-'.
        pnl_txt = f"{'-' if pnl < 0 else '+'}${abs(pnl):.2f}" if pnl is not None else "—"
        win_txt = f"{win:.0f}%" if win is not None else "sin cerradas todavía"
        unreal_txt = f", no realizado ahora mismo {'-' if unreal < 0 else '+'}${abs(unreal):.2f}" if unreal is not None else ""
        lines.append(
            f"Paper trading (Hyperliquid, SIMULADO, sin dinero real): {paper.get('n_open', 0)} abiertas, "
            f"{paper.get('n_closed', 0)} cerradas, PnL realizado {pnl_txt}{unreal_txt}, win rate {win_txt}"
        )

        # El PnL crudo sin este contexto se lee como "la estrategia funciona",
        # cuando con pocos días lo que domina es hacia dónde fue el mercado.
        rel = paper.get("avg_market_relative_pnl_pct")
        if rel is not None:
            lines.append(
                f"  Descontando el movimiento del mercado: {rel:+.2f}% promedio "
                f"(esto es lo que dice si la señal aportó algo, el PnL crudo mezcla señal y deriva)"
            )

        sig = read_http_json_safe(PAPER_TRADER_SIGNIF_URL)
        if sig:
            r = sig.get("market_relative") or {}
            v = r.get("verdict")
            if v == "sin_muestra":
                lines.append(
                    f"  ¿La señal sirve? Todavía no se puede afirmar nada: "
                    f"{r.get('n_cycles', 0)} ciclos independientes de los {r.get('min_cycles', 30)} necesarios."
                )
            elif v == "sin_evidencia":
                lines.append(
                    "  ¿La señal sirve? Medido contra la tasa base: SIN EVIDENCIA — "
                    "indistinguible de asignar los scores al azar."
                )
            elif v == "significativo":
                lines.append(
                    f"  ¿La señal sirve? Resultado significativo (p={r.get('p_value'):.3f}) "
                    f"sobre {r.get('n_cycles')} ciclos, ya descontada la deriva del mercado."
                )

    lines.append("")
    lines.append(
        "Esto es un resumen — para el detalle completo, el dashboard sigue en http://172.29.28.8/ "
        "aunque no puedas fetchearlo vos (Ezequiel puede abrirlo)."
    )
    return "\n".join(lines)


def update_tools_md() -> None:
    if not TOOLS_MD_PATH.exists():
        logger.error(f"{TOOLS_MD_PATH} no existe, no se puede actualizar")
        return

    content = TOOLS_MD_PATH.read_text(encoding="utf-8")
    block = f"{MARKER_START}\n\n## Liquidation Terminal — estado actual\n\n{build_summary()}\n\n{MARKER_END}"

    if MARKER_START in content and MARKER_END in content:
        pre = content.split(MARKER_START)[0]
        post = content.split(MARKER_END)[1]
        new_content = pre + block + post
    else:
        # Primera corrida: se agrega al final, después de todo lo demás.
        new_content = content.rstrip() + "\n\n" + block + "\n"

    tmp = TOOLS_MD_PATH.with_suffix(".tmp")
    tmp.write_text(new_content, encoding="utf-8")
    os.replace(tmp, TOOLS_MD_PATH)
    logger.info(f"TOOLS.md actualizado ({len(new_content)} chars)")


if __name__ == "__main__":
    update_tools_md()
