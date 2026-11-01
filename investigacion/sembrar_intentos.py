#!/usr/bin/env python3
"""
sembrar_intentos.py — Anota lo que ya se probó antes de que existiera el registro.

El DSR descuenta el Sharpe por CUÁNTAS configuraciones se miraron para llegar a
la elegida. Esa cuenta no puede empezar de cero el día que se escribe el
módulo: lo probado antes cuenta igual, y arrancar en cero haría optimista a
cualquier resultado de la primera semana.

Todo lo de acá está marcado `reconstruido`, porque se anotó DESPUÉS de hecho a
partir del historial del trabajo (commits, salidas de consola y memoria del
proyecto). Los conteos que no son exactos están además marcados `aproximado` y
se redondearon HACIA ARRIBA: contar de menos es el error que vuelve engañoso al
DSR, y contar de más sólo lo vuelve más exigente.

Lo que NO está acá: Fibonacci, porque no hay forma de saber cuántas variantes
se probaron y no se va a inventar un número.

Es idempotente: si el registro ya tiene intentos, no hace nada.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import validacion as V  # noqa: E402

SEMBRADO = [
    # (familia, descripcion, n_configs, aproximado, fuente)
    ("mapa/carrera",
     "Barrido de R:R (1 a 12), retroceso de entrada (0, 25%, 50%) y horizonte "
     "(4 a 120 h) sobre BTC y ETH: celdas (R:R x retroceso x horizonte x simbolo) "
     "efectivamente corridas.",
     50, True, "carrera_test.py"),
    ("mapa/carrera",
     "Cortes por tamano (grandes/chicos) y direccion (largo/corto) aplicados a "
     "cada configuracion anterior. Son variantes que se pudieron haber elegido: "
     "'los cortos de ETH' salio de elegir un corte entre estos.",
     150, True, "carrera_test.py"),
    ("mapa/rango-fade",
     "Fade del extremo del rango: objetivo (pool grande o cercano) x disparador "
     "(muestreo horario, evento con enfriamiento 12, evento con enfriamiento 6) "
     "sobre BTC/ETH y sobre el panel de 12 simbolos.",
     12, True, "rango_test.py"),
    ("bot/variantes-sesgo",
     "Las cuatro variantes de sesgo V1 a V4 evaluadas sobre las mismas senales.",
     4, False, "signals/sesgo.py"),
    ("bot/setups-cs",
     "Backtest de 180 dias de los setups C, S y S-rescate.",
     3, False, "backtest_cs.py"),
    ("hyperliquid/score",
     "Barrido de 12 combinaciones del score de Hyperliquid, todas negativas "
     "(memoria del proyecto: hl-score-momentum-no-reversion).",
     12, False, "hyperliquid-paper-trader"),
    ("reversion/15m",
     "Apostar contra la vela previa a 15 min: 2 simbolos x 3 cortes (todo, flujo "
     "agresivo alineado en el tercio mas fuerte, el resto).",
     6, False, "reversion15_test.py"),
]


def main() -> int:
    previos = V.leer_intentos()
    if previos:
        print(f"el registro ya tiene {len(previos)} lineas; no se siembra de nuevo")
        return 0
    for fam, desc, n, aprox, fuente in SEMBRADO:
        V.registrar_intento(fam, desc, n_configs=n, fuente=fuente,
                            reconstruido=True, aproximado=aprox)
    print(f"sembradas {len(SEMBRADO)} lineas en {V.INTENTOS_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
