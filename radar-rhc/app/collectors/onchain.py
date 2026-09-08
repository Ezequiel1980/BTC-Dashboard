"""
Descubrimiento e ingesta on-chain: escucha los factories verificados (ver
config.py y docs/radar_rhc_discovery.md) y hace seguimiento de cada token
detectado.

Se usa `eth_getLogs` con polling de rangos de bloques, NUNCA websockets
persistentes (spec) — así el servicio sobrevive a reconexiones sin perder
estado, y el cursor por factory en SQLite hace que un reinicio retome
exactamente donde quedó, sin gaps ni duplicados (UNIQUE en rhc_tokens y en
rhc_snapshots hacen del reintento una operación idempotente).
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

import httpx
from eth_abi.abi import decode as abi_decode
from web3 import Web3

from ..config import ERC20_TRANSFER_EVENT_ABI, LAUNCHPADS, settings
from ..db import Database
from ..rpc import RhcRpcClient, RpcError
from ..stock_tokens import StockTokenRegistry

logger = logging.getLogger(__name__)

TS_FORMAT = "%Y-%m-%d %H:%M:%S"

# Primer arranque, sin cursor todavía: no tiene sentido barrer desde el
# génesis de la chain (57M+ bloques, meses de lanzamientos — esto es un radar
# de narrativas EMERGENTES, no una herramienta de backfill histórico). Se
# arranca mirando un tramo reciente y de ahí en más el cursor avanza solo.
#
# Medido en vivo (2026-09-08): Pons solo puede traer 1000+ lanzamientos en
# apenas 30 minutos (~1 cada 1-2 segundos) — un catch-up inicial tan largo,
# bajo un RPC público que además está limitando en serio bajo esa misma
# carga, puede tardar varios minutos en el primer ciclo. Se achica a ~5 min
# para que el servicio llegue a un estado poblado rápido; los ciclos
# siguientes (cada 5 min sobre bloques nuevos únicamente) son livianos de
# cualquier forma, este valor sólo afecta el arranque en frío.
INITIAL_LOOKBACK_BLOCKS = 3_000  # ~5 min a ~100ms/bloque


def _now_ts() -> str:
    return datetime.now(timezone.utc).strftime(TS_FORMAT)


def _decode_log(event_abi: dict, log: dict) -> dict:
    """
    Decodifica un log crudo con un fragmento de ABI de un solo evento.

    web3.py exige un ABI "completo" de contrato para `contract.events`; acá
    alcanza con decodificar a mano los indexed (van en `topics[1:]`, cada uno
    ocupa un topic entero de 32 bytes) y el resto con `eth_abi` sobre `data`
    — no hace falta instanciar un Contract completo para un solo evento.
    """
    indexed = [i for i in event_abi["inputs"] if i["indexed"]]
    non_indexed = [i for i in event_abi["inputs"] if not i["indexed"]]

    out: dict = {}
    for i, inp in enumerate(indexed):
        topic = log["topics"][i + 1]
        if inp["type"] == "address":
            out[inp["name"]] = Web3.to_checksum_address("0x" + topic[-40:])
        else:
            out[inp["name"]] = int(topic, 16)

    if non_indexed:
        types = [i["type"] for i in non_indexed]
        values = abi_decode(types, bytes.fromhex(log["data"][2:]))
        for inp, val in zip(non_indexed, values):
            out[inp["name"]] = Web3.to_checksum_address(val) if inp["type"] == "address" else val

    return out


# Selectors ERC-20 estándar: primeros 4 bytes de keccak256("symbol()") y
# keccak256("name()"). Universales, no dependen de ningún launchpad — el
# evento de Pons no trae symbol/name (sólo direcciones), así que hace falta
# pedírselos al propio contrato del token.
_SELECTOR_SYMBOL = "0x" + Web3.keccak(text="symbol()").hex()[:8]
_SELECTOR_NAME = "0x" + Web3.keccak(text="name()").hex()[:8]


def _decode_abi_string(hex_result: str | None) -> str | None:
    """
    Decodifica el resultado crudo de un eth_call a symbol()/name(). La
    mayoría de los ERC-20 devuelven `string` (ABI dinámico); un puñado de
    contratos viejos devuelven `bytes32` fijo en su lugar. Se prueba `string`
    primero y se cae a `bytes32` sólo si falla — nunca se lanza una excepción
    hacia el llamador por un token con metadata rara, se devuelve None.
    """
    if not hex_result or hex_result == "0x":
        return None
    raw = bytes.fromhex(hex_result[2:])
    try:
        (value,) = abi_decode(["string"], raw)
        return value or None
    except Exception:  # noqa: BLE001
        try:
            return raw.rstrip(b"\x00").decode("utf-8") or None
        except Exception:  # noqa: BLE001
            return None


def _fetch_symbols_and_names(
    rpc: RhcRpcClient, client: httpx.Client, token_addresses: list[str]
) -> dict[str, tuple[str | None, str | None]]:
    """{address: (symbol, name)} para una lista de tokens, en batch."""
    if not token_addresses:
        return {}
    calls: list[tuple[str, str]] = []
    for addr in token_addresses:
        calls.append((addr, _SELECTOR_SYMBOL))
        calls.append((addr, _SELECTOR_NAME))

    results = rpc.eth_call_batch(client, calls)
    out: dict[str, tuple[str | None, str | None]] = {}
    for i, addr in enumerate(token_addresses):
        symbol = _decode_abi_string(results.get(i * 2))
        name = _decode_abi_string(results.get(i * 2 + 1))
        out[addr] = (symbol, name)
    return out


def _get_logs_paginated(
    rpc: RhcRpcClient, client: httpx.Client, address: str, topics: list, from_block: int, to_block: int
) -> list[dict]:
    """Pagina eth_getLogs en tramos chicos — un rango grande sobre una chain
    de bloques de ~100ms puede devolver demasiados logs de una."""
    logs: list[dict] = []
    start = from_block
    while start <= to_block:
        end = min(start + settings.blocks_per_page - 1, to_block)
        try:
            page = rpc.get_logs(client, address, topics, start, end)
            logs.extend(page)
        except RpcError as e:
            # Fallo silencioso a nivel página: se registra y se sigue con el
            # resto del rango en vez de perder todo el ciclo por un tramo.
            logger.error("eth_getLogs falló para %s en [%d, %d]: %s", address, start, end, e)
        start = end + 1
    return logs


def discover_new_tokens(db: Database, registry: StockTokenRegistry, rpc: RhcRpcClient | None = None) -> dict:
    """Un ciclo de descubrimiento sobre todos los launchpads soportados.
    Nunca levanta excepción hacia el scheduler: cualquier fallo por
    launchpad queda registrado y el resto sigue."""
    rpc = rpc or RhcRpcClient()
    now = _now_ts()
    found_total = 0
    errors: dict[str, str] = {}

    with httpx.Client() as client:
        registry.refresh(client)

        try:
            head = rpc.block_number(client)
        except RpcError as e:
            logger.error("no se pudo obtener el bloque actual: %s", e)
            db.record_run(now, "discovery", ok=False, detail=None, error=str(e))
            return {"ok": False, "error": str(e)}

        for lp_key, lp in LAUNCHPADS.items():
            try:
                cursor = db.get_cursor(lp_key)
                from_block = (cursor + 1) if cursor is not None else max(0, head - INITIAL_LOOKBACK_BLOCKS)
                if from_block > head:
                    continue

                topic0 = "0x" + Web3.keccak(text=_event_signature(lp["event_abi"])).hex()
                raw_logs = _get_logs_paginated(rpc, client, lp["address"], [topic0], from_block, head)

                # Timestamps de TODOS los bloques involucrados en un puñado de
                # llamadas batcheadas, no una por log — medido en vivo: un
                # solo ciclo de Pons puede traer 1500+ logs, y una llamada
                # secuencial por log hubiera tardado varios minutos (ver
                # docstring de get_block_timestamps_batch).
                block_nums = [int(log["blockNumber"], 16) for log in raw_logs]
                block_ts_by_num = rpc.get_block_timestamps_batch(client, block_nums) if block_nums else {}

                decoded_logs = [(_decode_log(lp["event_abi"], log), log) for log in raw_logs]

                # El evento de Pons NO trae symbol/name (sólo direcciones) —
                # hay que pedírselos al contrato del token. El de Flap sí los
                # trae, así que no se gastan calls de más ahí.
                missing_meta = [
                    Web3.to_checksum_address(decoded[_token_field(lp)])
                    for decoded, _ in decoded_logs
                    if not decoded.get("symbol")
                ]
                fetched_meta = _fetch_symbols_and_names(rpc, client, missing_meta) if missing_meta else {}

                new_here = 0
                for decoded, log in decoded_logs:
                    token_addr = decoded[_token_field(lp)].lower()
                    checksum_addr = Web3.to_checksum_address(token_addr)

                    block_num = int(log["blockNumber"], 16)
                    block_ts = block_ts_by_num.get(block_num)

                    quote_addr = decoded.get("pairToken") if lp.get("quote_token_in_event", True) else None
                    quote_info = registry.lookup(quote_addr) if quote_addr else None

                    symbol = decoded.get("symbol")
                    name = decoded.get("name")
                    if not symbol and checksum_addr in fetched_meta:
                        symbol, name = fetched_meta[checksum_addr]

                    inserted = db.upsert_token(
                        token_address=token_addr,
                        symbol=symbol,
                        name=name,
                        quote_token=quote_addr,
                        quote_symbol=quote_info["symbol"] if quote_info else None,
                        launchpad=lp_key,
                        pair_address=decoded.get("curve"),
                        deployer=decoded.get("deployer") or decoded.get("creator"),
                        created_block=block_num,
                        created_at=(
                            datetime.fromtimestamp(block_ts, tz=timezone.utc).strftime(TS_FORMAT)
                            if block_ts is not None
                            else now
                        ),
                        is_verified_launch=1,
                        tracking_active=1,
                    )
                    if inserted:
                        new_here += 1

                found_total += new_here
                db.set_cursor(lp_key, head, now)
                logger.info("%s: %d tokens nuevos (bloques %d..%d)", lp_key, new_here, from_block, head)
            except Exception as e:  # noqa: BLE001 — un launchpad roto no tira el ciclo entero
                logger.exception("descubrimiento de %s falló", lp_key)
                errors[lp_key] = str(e)

    ok = not errors
    db.record_run(now, "discovery", ok=ok, detail=f"{found_total} nuevos", error=str(errors) if errors else None)
    return {"ok": ok, "new_tokens": found_total, "errors": errors}


def _event_signature(event_abi: dict) -> str:
    types = ",".join(i["type"] for i in event_abi["inputs"])
    return f"{event_abi['name']}({types})"


def _token_field(lp: dict) -> str:
    for k, v in lp["field_map"].items():
        if v == "token_address":
            return k
    return "token"


def sync_snapshots(db: Database, rpc: RhcRpcClient | None = None) -> dict:
    """
    Snapshot de holders/tx/compradores únicos vía el evento ERC-20 `Transfer`
    estándar — universal, no depende del ABI de ninguna curva ni pool (ver
    docs/radar_rhc_discovery.md). `liquidity_quote`/`volume_quote_window`
    quedan en NULL: leerlos bien requiere resolver el PoolManager de Uniswap
    v4 (Pons gradúa ahí) y el ABI de la curva de Pons antes de graduar —
    gap documentado, no inventado.

    Cadencia diferenciada (spec): cada `snapshot_interval_min` durante las
    primeras `snapshot_young_max_hours` horas de vida, después cada
    `snapshot_interval_old_min`.
    """
    rpc = rpc or RhcRpcClient()
    now_dt = datetime.now(timezone.utc)
    now = now_dt.strftime(TS_FORMAT)
    topic0 = "0x" + Web3.keccak(text=_event_signature(ERC20_TRANSFER_EVENT_ABI)).hex()

    done = skipped = retired = 0
    errors: dict[str, str] = {}

    with httpx.Client() as client:
        try:
            head = rpc.block_number(client)
        except RpcError as e:
            db.record_run(now, "snapshot", ok=False, detail=None, error=str(e))
            return {"ok": False, "error": str(e)}

        for tok in db.active_tokens():
            addr = tok["token_address"]
            try:
                created_at = datetime.strptime(tok["created_at"], TS_FORMAT).replace(tzinfo=timezone.utc)
                age = now_dt - created_at

                if age > timedelta(days=settings.retire_after_days):
                    # El spec pide "edad + score bajo sostenido"; el score
                    # llega en Fase 4. Por ahora sólo se aplica el criterio
                    # de edad — queda explícito acá, no escondido.
                    db.retire_token(addr, now, "edad > retire_after_days (criterio de score pendiente de Fase 4)")
                    retired += 1
                    continue

                due_every = (
                    settings.snapshot_interval_min
                    if age <= timedelta(hours=settings.snapshot_young_max_hours)
                    else settings.snapshot_interval_old_min
                )
                last = db.latest_snapshot_at(addr)
                if last:
                    last_dt = datetime.strptime(last, TS_FORMAT).replace(tzinfo=timezone.utc)
                    if now_dt - last_dt < timedelta(minutes=due_every - 1):  # -1: margen contra jitter del scheduler
                        skipped += 1
                        continue

                window_start_block = max(tok["created_block"], head - _blocks_for_window(due_every))
                logs = _get_logs_paginated(
                    rpc, client, addr, [topic0], window_start_block, head
                )

                holders, buyers, tx_count = _summarize_transfers(logs)

                db.insert_snapshot(
                    token_address=addr,
                    liquidity_quote=None,
                    holder_count=holders,
                    tx_count_window=tx_count,
                    volume_quote_window=None,
                    unique_buyers_window=len(buyers),
                    snapshot_at=now,
                )
                done += 1
            except Exception as e:  # noqa: BLE001
                logger.exception("snapshot de %s falló", addr)
                errors[addr] = str(e)

    ok = not errors
    db.record_run(
        now, "snapshot", ok=ok,
        detail=f"{done} hechos, {skipped} todavía no vencían, {retired} retirados",
        error=str(errors) if errors else None,
    )
    return {"ok": ok, "done": done, "skipped": skipped, "retired": retired, "errors": errors}


def _blocks_for_window(minutes: int) -> int:
    # ~100ms/bloque, con margen generoso (x1.5) por si el bloque real derapa.
    return int(minutes * 60 * 10 * 1.5)


def _summarize_transfers(logs: list[dict]) -> tuple[int, set[str], int]:
    """
    Aproximación deliberada, no el dato exacto:

    - `holder_count` real (cuántas direcciones tienen balance > 0 HOY)
      necesitaría sumar deltas de balance por dirección desde el origen del
      token, no sólo la ventana de la consulta. Acá se devuelve la cantidad
      de direcciones DISTINTAS que participaron de algún transfer dentro de
      la ventana — una cota razonable pero no el conteo exacto.
    - `unique_buyers` cuenta destinatarios (`to`) únicos en transfers que no
      son auto-transferencias, sin distinguir todavía compra real de un DEX
      contra cualquier otro tipo de transferencia. Afinar esta distinción es
      parte de Fase 4 (ratio compradores/tx, anti-wash-trading), no de esta
      fase de ingesta.

    Documentado como aproximación a propósito, no presentado como el dato
    final.
    """
    addresses: set[str] = set()
    buyers: set[str] = set()
    for log in logs:
        frm = "0x" + log["topics"][1][-40:]
        to = "0x" + log["topics"][2][-40:]
        addresses.add(frm)
        addresses.add(to)
        if frm.lower() != to.lower():
            buyers.add(to)
    return len(addresses), buyers, len(logs)
