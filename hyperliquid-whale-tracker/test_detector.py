"""
Pruebas de detector.py — puro, sin DB ni red.
    python3 test_detector.py
"""

import sys

from app.detector import classify_fill, is_bias_flip, is_large, notional_usd

fails = []


def check(name, cond, detail=""):
    print(("  ok    " if cond else "  FALLA ") + name + ("" if cond else "  " + detail))
    if not cond:
        fails.append(name)


print("notional_usd")
check("tamaño por precio, sin importar el signo de sz", notional_usd(-10.5, 100.0) == 1050.0)

print("\nis_large")
check("supera el piso absoluto -> True", is_large(600_000, 50_000_000, 500_000, 0.05))
check("no supera ninguno de los dos pisos -> False", not is_large(10_000, 50_000_000, 500_000, 0.05))
check(
    "no supera el absoluto pero sí el % de una cuenta chica -> True",
    is_large(60_000, 1_000_000, 500_000, 0.05),  # 60k = 6% de 1M, supera el 5%
)
check(
    "sin account_value (None) -> sólo se evalúa el piso absoluto",
    not is_large(60_000, None, 500_000, 0.05) and is_large(600_000, None, 500_000, 0.05),
)
check("account_value=0 no divide por cero", not is_large(1, 0, 500_000, 0.05))

print("\nis_bias_flip")
check("abrir desde cero NO es un flip (no hay sesgo previo)", not is_bias_flip(0, 100, "B"))
check(
    "vender más de lo que se tenía largo -> pasa a corto -> flip",
    is_bias_flip(start_position=100, sz=150, side="A"),
)
check(
    "comprar más de lo que se tenía corto -> pasa a largo -> flip",
    is_bias_flip(start_position=-100, sz=150, side="B"),
)
check(
    "reducir una posición larga sin cruzar cero -> NO es flip",
    not is_bias_flip(start_position=100, sz=30, side="A"),
)
check(
    "cerrar EXACTO a cero -> NO es flip (no queda sesgo del otro lado)",
    not is_bias_flip(start_position=100, sz=100, side="A"),
)

print("\nclassify_fill")

fill_grande = {"sz": "10", "px": "100000", "side": "A", "startPosition": "5"}
r = classify_fill(fill_grande, account_value=50_000_000, min_notional_usd=500_000, min_notional_pct_of_account=0.05)
check("fill grande: notional correcto", r["notional_usd"] == 1_000_000)
check("fill grande: is_large True", r["is_large"] is True)
check("fill grande: should_alert True", r["should_alert"] is True)

fill_chico_sin_flip = {"sz": "0.01", "px": "100", "side": "B", "startPosition": "5"}
r2 = classify_fill(fill_chico_sin_flip, account_value=50_000_000, min_notional_usd=500_000, min_notional_pct_of_account=0.05)
check("fill chico sin flip: should_alert False", r2["should_alert"] is False)

fill_flip_chico = {"sz": "20", "px": "10", "side": "A", "startPosition": "5"}  # 5 -> -15, flip, notional=200 (chico)
r3 = classify_fill(fill_flip_chico, account_value=50_000_000, min_notional_usd=500_000, min_notional_pct_of_account=0.05)
check("fill chico pero con flip: should_alert True igual (el flip solo ya alcanza)", r3["should_alert"] is True)
check("fill chico con flip: is_large False (no llega al umbral de tamaño)", r3["is_large"] is False)

print()
if fails:
    print("%d PRUEBA(S) FALLARON: %s" % (len(fails), fails))
    sys.exit(1)
print("todas las pruebas pasaron")
