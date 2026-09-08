"""
Pruebas del test de permutación.
    python3 test_significance.py

Esta es la prueba MÁS importante del servicio. Un test estadístico roto no
falla ruidosamente: devuelve un p-valor con pinta de serio y miente, casi
siempre en la dirección cómoda ("sí, tu estrategia funciona"). Por eso acá no
se comprueba que "corra", sino sus tres propiedades:

  1. CALIBRACIÓN  — con ruido puro NO debe encontrar señal.
  2. POTENCIA     — con una señal plantada SÍ debe encontrarla.
  3. CONTROL DEL CONFOUND — con todas las entradas del mismo lado y una deriva
     fuerte de mercado (el escenario exacto que ensució los datos reales) NO
     debe reportar significancia.

Sin (1) el test es un generador de falsos hallazgos. Sin (2) es un sello de
"nunca hay nada" y tampoco sirve. (3) es la razón de ser del módulo.
"""

import random
import statistics
import sys

from app.significance import MIN_CYCLES_FOR_VERDICT, permutation_test

fails = []


def check(name, cond, detail=""):
    print(("  ok    " if cond else "  FALLA ") + name + ("" if cond else "  " + detail))
    if not cond:
        fails.append(name)


N_CYCLES = 40          # > MIN_CYCLES_FOR_VERDICT, para que haya veredicto
UNIVERSE = 12          # activos candidatos por ciclo
PERMS = 150            # bajo a propósito: acá importa la propiedad, no la resolución


def noise_cycles(rng, n_cycles=N_CYCLES):
    """Scores y retornos independientes: no hay ninguna relación que encontrar."""
    return [
        [{"score": rng.uniform(-1, 1), "ret": rng.gauss(0, 2)} for _ in range(UNIVERSE)]
        for _ in range(n_cycles)
    ]


# ── 1. CALIBRACIÓN ───────────────────────────────────────────────────────────
# Con ruido puro, un test bien calibrado rechaza al 5% de las veces (el nivel
# nominal). Se mide la tasa real de falsos positivos sobre muchas corridas
# independientes: una sola corrida no dice nada, porque incluso un test
# perfecto da p<0.05 una de cada veinte veces.
print("1. calibración (ruido puro, no debe encontrar señal)")

TRIALS = 60
positives = 0
p_values = []
for i in range(TRIALS):
    rng = random.Random(1000 + i)
    res = permutation_test(noise_cycles(rng), threshold=0.6, n_permutations=PERMS, seed=500 + i)
    if res["p_value"] is not None:
        p_values.append(res["p_value"])
        if res["p_value"] < 0.05:
            positives += 1

rate = positives / len(p_values) if p_values else 1.0
# Cota generosa (0.20 contra un nominal de 0.05) para que no sea intermitente
# por azar de muestreo con 60 corridas, pero suficientemente ajustada para
# agarrar un test roto, que daría tasas del 40-100%.
check(
    "tasa de falsos positivos cercana al 5%% nominal (medida: %.0f%%)" % (100 * rate),
    rate <= 0.20,
    "(%d de %d corridas con p<0.05)" % (positives, len(p_values)),
)
check(
    "el p-valor medio con ruido queda alto (medido: %.2f)" % statistics.mean(p_values),
    statistics.mean(p_values) > 0.30,
)

res_noise = permutation_test(noise_cycles(random.Random(7)), threshold=0.6, n_permutations=PERMS)
check("con ruido el veredicto no es 'significativo'", res_noise["verdict"] != "significativo",
      "(%s, p=%.3f)" % (res_noise["verdict"], res_noise["p_value"]))
check("la media del nulo ronda cero", abs(res_noise["null_mean_pct"]) < 0.5,
      "(%.3f)" % res_noise["null_mean_pct"])


# ── 2. POTENCIA ──────────────────────────────────────────────────────────────
# Señal plantada: el retorno es proporcional a MENOS el score, así que la
# estrategia contraria gana sistemáticamente. Un test que no detecte esto es
# inútil, por más bien calibrado que esté.
print("\n2. potencia (señal plantada, debe encontrarla)")

rng = random.Random(42)
signal = []
for _ in range(N_CYCLES):
    cycle = []
    for _ in range(UNIVERSE):
        s = rng.uniform(-1, 1)
        cycle.append({"score": s, "ret": -s * 1.5 + rng.gauss(0, 1.0)})
    signal.append(cycle)

res_sig = permutation_test(signal, threshold=0.6, n_permutations=PERMS)
check("detecta la señal plantada", res_sig["verdict"] == "significativo",
      "(%s, p=%.4f)" % (res_sig["verdict"], res_sig["p_value"]))
check("el retorno observado es claramente positivo", res_sig["observed_mean_pct"] > 0.5,
      "(%.3f)" % res_sig["observed_mean_pct"])
check("y se despega de la media del nulo",
      res_sig["observed_mean_pct"] - res_sig["null_mean_pct"] > 0.5,
      "(obs %.3f vs nulo %.3f)" % (res_sig["observed_mean_pct"], res_sig["null_mean_pct"]))


# ── 3. CONTROL DEL CONFOUND ──────────────────────────────────────────────────
# El escenario real que ensució los datos: casi todas las entradas del mismo
# lado (short) y el mercado cayendo. La estrategia "gana" mucho, pero NO por
# elegir bien: gana por estar parada del lado correcto de una deriva. El test
# tiene que verlo, porque al permutar dentro del ciclo la deriva se conserva.
print("\n3. control del confound (todo short + mercado cayendo, NO debe dar significativo)")

rng = random.Random(99)
confounded = []
for _ in range(N_CYCLES):
    cycle = []
    drift = rng.gauss(-2.0, 0.4)  # el mercado entero baja ese ciclo
    for _ in range(UNIVERSE):
        # Scores sesgados a positivo: los que superan 0.6 son todos shorts,
        # igual que en los datos reales (82% short entre los líquidos).
        s = rng.uniform(-0.4, 1.0)
        cycle.append({"score": s, "ret": drift + rng.gauss(0, 0.8)})
    confounded.append(cycle)

res_conf = permutation_test(confounded, threshold=0.6, n_permutations=PERMS)
check("el retorno observado es fuertemente positivo (la deriva 'funciona')",
      res_conf["observed_mean_pct"] > 1.0, "(%.3f)" % res_conf["observed_mean_pct"])
check("PERO no lo reporta como significativo (es deriva, no selección)",
      res_conf["verdict"] != "significativo",
      "(%s, p=%.3f, obs %.3f)" % (res_conf["verdict"], res_conf["p_value"], res_conf["observed_mean_pct"]))
check("el nulo reproduce esa misma ganancia, delatando que no vino del score",
      abs(res_conf["null_mean_pct"] - res_conf["observed_mean_pct"]) < 0.5,
      "(obs %.3f vs nulo %.3f)" % (res_conf["observed_mean_pct"], res_conf["null_mean_pct"]))


# ── 4. Muestra insuficiente: "sin muestra" != "sin evidencia" ────────────────
print("\n4. muestra insuficiente")

few = noise_cycles(random.Random(3), n_cycles=MIN_CYCLES_FOR_VERDICT - 10)
res_few = permutation_test(few, threshold=0.6, n_permutations=PERMS)
check("con pocos ciclos el veredicto es 'sin_muestra', no 'sin_evidencia'",
      res_few["verdict"] == "sin_muestra", "(%s)" % res_few["verdict"])
check("y explica cuántos ciclos faltan", "ciclos" in (res_few["reason"] or ""))

res_empty = permutation_test([[{"score": 0.1, "ret": 1.0}]], threshold=0.6, n_permutations=PERMS)
check("sin ninguna entrada sobre el umbral no rompe", res_empty["verdict"] == "sin_muestra")
check("y no inventa un p-valor", res_empty["p_value"] is None)


# ── 5. Determinismo ──────────────────────────────────────────────────────────
print("\n5. determinismo")
a = permutation_test(signal, threshold=0.6, n_permutations=PERMS)
b = permutation_test(signal, threshold=0.6, n_permutations=PERMS)
check("mismos datos -> mismo p-valor (no invita a refrescar hasta que dé lindo)",
      a["p_value"] == b["p_value"], "(%.4f vs %.4f)" % (a["p_value"], b["p_value"]))
check("el p-valor nunca es exactamente 0 (corrección +1)", a["p_value"] > 0)
check("n_cycles cuenta ciclos, no trades", a["n_cycles"] <= N_CYCLES < a["n_trades"],
      "(ciclos %d, trades %d)" % (a["n_cycles"], a["n_trades"]))

print()
if fails:
    print("%d PRUEBA(S) FALLARON: %s" % (len(fails), fails))
    sys.exit(1)
print("todas las pruebas pasaron")
