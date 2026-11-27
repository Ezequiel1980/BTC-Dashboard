#!/usr/bin/env python3
"""
marcar_virtuales_duplicadas.py — marca (no borra) las virtuales que repiten un episodio ya registrado.

Aplica a los datos históricos la MISMA regla que ahora usa `ordenes.registrar_virtual`: una virtual por
(símbolo, setup, lado) mientras la anterior siga viva. Recorre las virtuales por hora de apertura; si al abrirse
había otra del mismo grupo sin cerrar/cancelar, queda marcada con `duplicada_de` = id de la primera.
`execution.variantes.tabla()` ignora las marcadas.

Uso (LIQ_DATA_DIR apunta a los datos; por defecto ~/liq-collector):
    python3 marcar_virtuales_duplicadas.py            # sólo informa
    python3 marcar_virtuales_duplicadas.py --aplicar  # escribe (hace backup .bak-duplicadas-<fecha>)
"""
import argparse
import json
import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from execution import bloqueo  # noqa: E402

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
TRADES = DATA_DIR / "bot_trades.json"


def calcular(trades):
    """Devuelve {indice: order_link_id_de_la_primera} de las duplicadas."""
    virt = [(i, t) for i, t in enumerate(trades) if t.get("modo") == "VIRTUAL" or t.get("virtual")]
    virt.sort(key=lambda it: it[1].get("abierto_at") or "")
    vivas = {}                                   # grupo -> (id, cerrado_at o None)
    dup = {}
    for i, t in virt:
        g = (t.get("symbol"), t.get("setup"), t.get("side"))
        previa = vivas.get(g)
        if previa and (previa[1] is None or previa[1] > (t.get("abierto_at") or "")):
            dup[i] = previa[0]
            continue
        vivas[g] = (t.get("order_link_id"), t.get("cerrado_at"))
    return dup


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--aplicar", action="store_true")
    a = ap.parse_args()
    with bloqueo.exclusivo():
        d = json.loads(TRADES.read_text(encoding="utf-8"))
        trades = d.get("trades") or []
        dup = {i: o for i, o in calcular(trades).items() if not trades[i].get("duplicada_de")}
        nv = sum(1 for t in trades if t.get("modo") == "VIRTUAL" or t.get("virtual"))
        ya = sum(1 for t in trades if t.get("duplicada_de"))
        print(f"virtuales: {nv}; ya marcadas: {ya}; duplicadas a marcar: {len(dup)}; cuentan: {nv - ya - len(dup)}")
        for i, o in sorted(dup.items(), key=lambda it: trades[it[0]].get("abierto_at") or ""):
            t = trades[i]
            print(f"  {t.get('abierto_at')} {t.get('symbol')} {t.get('side')} {t.get('setup')} "
                  f"entry {t.get('entry')} -> dup de {o}")
        if a.aplicar and dup:
            shutil.copy2(TRADES, str(TRADES) + f".bak-duplicadas-{datetime.now(timezone.utc):%Y%m%d%H%M%S}")
            for i, o in dup.items():
                trades[i]["duplicada_de"] = o
            tmp = TRADES.with_suffix(".tmp")
            tmp.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, TRADES)
            print("marcadas.")


if __name__ == "__main__":
    main()
