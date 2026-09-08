"""
Pruebas de decodificación de logs — sin red, sin RPC. Construyen un log
sintético con `eth_abi.encode` (la misma codificación que usaría el RPC real)
y verifican que `_decode_log` lo lea de vuelta correcto.

    python3 test_onchain.py

El caso de Pons importa en especial: en Fase 0 se verificó contra un log REAL
de la chain que el `pairToken` decodificado coincide con la dirección
oficial de NVDA — esta prueba fija esa misma forma de decodificar para que
un cambio futuro no la rompa en silencio.
"""

import sys

from eth_abi.abi import encode as abi_encode
from web3 import Web3

from app.collectors.onchain import (
    _blocks_for_window,
    _decode_log,
    _event_signature,
    _summarize_transfers,
    _token_field,
)
from app.config import ERC20_TRANSFER_EVENT_ABI, LAUNCHPADS

fails = []


def check(name, cond, detail=""):
    print(("  ok    " if cond else "  FALLA ") + name + ("" if cond else "  " + detail))
    if not cond:
        fails.append(name)


def addr_topic(addr: str) -> str:
    """Un address como topic indexado: 32 bytes, el address en los últimos 20."""
    return "0x" + addr[2:].lower().rjust(64, "0")


def _fake_addr(hexdigit: str) -> str:
    """Dirección de prueba válida (40 hex chars), armada por código para no
    repetir a mano el error de contar mal los dígitos."""
    return Web3.to_checksum_address("0x" + (hexdigit * 40))


NVDA = Web3.to_checksum_address("0xd0601CE157Db5bdC3162BbaC2a2C8aF5320D9EEC")
CURVE = _fake_addr("1")
DEPLOYER = _fake_addr("2")
TOKEN = _fake_addr("3")

# ── event_signature: exacta, la usa el cálculo de topic0 ────────────────────
print("_event_signature")

pons_sig = _event_signature(LAUNCHPADS["pons"]["event_abi"])
check(
    "Pons: firma canónica exacta",
    pons_sig == "TokenLaunched(address,address,address,address,uint256,uint256)",
    "(%s)" % pons_sig,
)
pons_topic0 = "0x" + Web3.keccak(text=pons_sig).hex()
check(
    "Pons: topic0 coincide con el verificado en Fase 0 contra logs reales",
    pons_topic0 == "0x8d4aad4953d0ca700d468f3753aa14432d1b35b43ec6409f051fb6aa43a89607",
    "(%s)" % pons_topic0,
)

flap_sig = _event_signature(LAUNCHPADS["flap"]["event_abi"])
check(
    "Flap: firma canónica exacta",
    flap_sig == "TokenCreated(uint256,address,uint256,address,string,string,string)",
    "(%s)" % flap_sig,
)
flap_topic0 = "0x" + Web3.keccak(text=flap_sig).hex()
check(
    "Flap: topic0 coincide con el verificado en Fase 0 contra logs reales",
    flap_topic0 == "0x504e7f360b2e5fe33cbaaae4c593bc55305328341bf79009e43e0e3b7f699603",
    "(%s)" % flap_topic0,
)

# ── _decode_log: Pons (3 indexed address + 3 non-indexed en data) ──────────
print("\n_decode_log — Pons")

data = abi_encode(["address", "uint256", "uint256"], [NVDA, 42, 10**18])
log = {
    "topics": [pons_topic0, addr_topic(TOKEN), addr_topic(CURVE), addr_topic(DEPLOYER)],
    "data": "0x" + data.hex(),
}
decoded = _decode_log(LAUNCHPADS["pons"]["event_abi"], log)

check("token decodifica al address correcto", decoded["token"].lower() == TOKEN.lower())
check("curve decodifica al address correcto", decoded["curve"].lower() == CURVE.lower())
check("deployer decodifica al address correcto", decoded["deployer"].lower() == DEPLOYER.lower())
check(
    "pairToken (no indexado) decodifica EXACTO a NVDA — el mismo hallazgo de Fase 0",
    decoded["pairToken"].lower() == NVDA.lower(),
    "(%s)" % decoded["pairToken"],
)
check("launchConfigId decodifica el uint256", decoded["launchConfigId"] == 42)
check("graduationThreshold decodifica el uint256", decoded["graduationThreshold"] == 10**18)
check("_token_field identifica 'token' como el campo del address del token",
      _token_field(LAUNCHPADS["pons"]) == "token")

# ── _decode_log: Flap (todo no-indexado, incluye strings dinámicos) ────────
print("\n_decode_log — Flap")

data = abi_encode(
    ["uint256", "address", "uint256", "address", "string", "string", "string"],
    [1757337600, DEPLOYER, 7, TOKEN, "Radar Test Token", "RADAR", '{"note":"test"}'],
)
log = {"topics": [flap_topic0], "data": "0x" + data.hex()}
decoded = _decode_log(LAUNCHPADS["flap"]["event_abi"], log)

check("ts decodifica el uint256", decoded["ts"] == 1757337600)
check("creator decodifica al address correcto", decoded["creator"].lower() == DEPLOYER.lower())
check("nonce decodifica el uint256", decoded["nonce"] == 7)
check("token decodifica al address correcto", decoded["token"].lower() == TOKEN.lower())
check("name decodifica el string", decoded["name"] == "Radar Test Token")
check("symbol decodifica el string", decoded["symbol"] == "RADAR")
check("meta decodifica el string (json embebido, sin parsear acá)", decoded["meta"] == '{"note":"test"}')

# ── ERC-20 Transfer: firma y topic0 estándar ────────────────────────────────
print("\nERC-20 Transfer (universal)")
transfer_topic0 = "0x" + Web3.keccak(text=_event_signature(ERC20_TRANSFER_EVENT_ABI)).hex()
check(
    "topic0 coincide con el hash estándar bien conocido de Transfer",
    transfer_topic0 == "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef",
    "(%s)" % transfer_topic0,
)

# ── _summarize_transfers ─────────────────────────────────────────────────────
print("\n_summarize_transfers")

A, B, C = "0xaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "0xbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", "0xcccccccccccccccccccccccccccccccccccccccc"
ZERO = "0x0000000000000000000000000000000000000000"


def transfer_log(frm, to):
    return {"topics": [transfer_topic0, addr_topic(frm), addr_topic(to)], "data": "0x" + abi_encode(["uint256"], [1]).hex()}


logs = [
    transfer_log(ZERO, A),  # mint / compra inicial
    transfer_log(ZERO, B),  # mint / compra inicial
    transfer_log(A, C),     # A le manda a C
    transfer_log(A, A),     # auto-transferencia: no debería contar como "comprador"
]
holders, buyers, tx_count = _summarize_transfers(logs)

check("cuenta las 4 transacciones de la ventana", tx_count == 4, "(%d)" % tx_count)
check("holders: direcciones distintas vistas (ZERO, A, B, C) = 4", holders == 4, "(%d)" % holders)
check("buyers: A, B, C reciben algo real -> 3 (excluye la auto-transferencia)",
      buyers == {A.lower(), B.lower(), C.lower()}, "(%s)" % buyers)

# ── _blocks_for_window: sanity ───────────────────────────────────────────────
print("\n_blocks_for_window")
check("15 minutos a ~100ms/bloque da un rango del orden de miles de bloques",
      8000 < _blocks_for_window(15) < 15000, "(%d)" % _blocks_for_window(15))
check("crece con la ventana", _blocks_for_window(360) > _blocks_for_window(15))

print()
if fails:
    print("%d PRUEBA(S) FALLARON: %s" % (len(fails), fails))
    sys.exit(1)
print("todas las pruebas pasaron")
