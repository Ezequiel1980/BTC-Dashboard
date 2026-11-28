# HAR-RV como filtro: resultados

Generado en 28 s. Semilla 7. Señales: barrido_pool, ruptura_compresion, reversion_rango, continuacion_impulso (15m); resolución con velas 1m; TP = 3R; comisión maker/taker del repo + slippage 2 pb por lado taker; 1R = $200.

## Datos

- BTCUSDT: 225 días de evaluación (tras ~16 días de calentamiento del modelo), 7481 señales crudas.
- ETHUSDT: 225 días de evaluación (tras ~16 días de calentamiento del modelo), 7668 señales crudas.
- SOLUSDT: 225 días de evaluación (tras ~16 días de calentamiento del modelo), 7530 señales crudas.
- XRPUSDT: 225 días de evaluación (tras ~16 días de calentamiento del modelo), 7507 señales crudas.

## Calidad del modelo HAR-RV (sólo tramo de test, fuera de muestra)

| símbolo | modelo horizonte | corr(ln v real, ln v pred) | R² OOS | MSE HAR / MSE ingenuo | σ mediana |
|---|---|---|---|---|---|
| BTCUSDT | M1 15m | 0.770 | 0.590 | 0.860 | 0.160% |
| BTCUSDT | M1 1h | 0.778 | 0.599 | 0.728 | 0.338% |
| BTCUSDT | M2 15m | 0.806 | 0.649 | 0.671 | 0.158% |
| BTCUSDT | M2 1h | 0.818 | 0.668 | 0.684 | 0.334% |
| ETHUSDT | M1 15m | 0.748 | 0.558 | 0.844 | 0.205% |
| ETHUSDT | M1 1h | 0.742 | 0.546 | 0.735 | 0.440% |
| ETHUSDT | M2 15m | 0.782 | 0.610 | 0.663 | 0.204% |
| ETHUSDT | M2 1h | 0.779 | 0.605 | 0.699 | 0.437% |
| SOLUSDT | M1 15m | 0.697 | 0.484 | 0.830 | 0.250% |
| SOLUSDT | M1 1h | 0.699 | 0.485 | 0.709 | 0.528% |
| SOLUSDT | M2 15m | 0.742 | 0.550 | 0.695 | 0.248% |
| SOLUSDT | M2 1h | 0.748 | 0.558 | 0.705 | 0.525% |
| XRPUSDT | M1 15m | 0.724 | 0.523 | 0.848 | 0.234% |
| XRPUSDT | M1 1h | 0.726 | 0.526 | 0.736 | 0.495% |
| XRPUSDT | M2 15m | 0.768 | 0.589 | 0.683 | 0.232% |
| XRPUSDT | M2 1h | 0.777 | 0.603 | 0.694 | 0.490% |

## Elección de parámetros (SOLO train, 4 monedas juntas)

| variante | n | win% | exp neta R | exp bruta R | PF | maxDD R | neto R | neto $ |
|---|---|---|---|---|---|---|---|---|
| A | 8009 | 23.8% | -0.455 | -0.047 |  0.59 | 3650.9 | -3648.1 |   -729610 |
| B M1 15m 1.0 | 0 | nan% | +nan | +nan |   nan |    0.0 |    +0.0 |        +0 |
| B M1 15m 1.5 | 0 | nan% | +nan | +nan |   nan |    0.0 |    +0.0 |        +0 |
| B M1 15m 2.0 | 11 | 27.3% | -1.908 | +0.818 |  0.18 |   21.0 |   -21.0 |     -4197 |
| B M1 1h 1.0 | 38 | 23.7% | -2.316 | +0.368 |  0.12 |   89.8 |   -88.0 |    -17605 |
| B M1 1h 1.5 | 632 | 27.7% | -0.991 | +0.120 |  0.38 |  632.3 |  -626.5 |   -125303 |
| B M1 1h 2.0 | 2518 | 25.9% | -0.661 | +0.037 |  0.50 | 1677.6 | -1665.2 |   -333045 |
| C M1 0.5 | 8565 | 24.5% | -0.642 | -0.022 |  0.50 | 5504.1 | -5498.9 |  -1099781 |
| C M1 1.0 | 8196 | 23.5% | -0.372 | -0.059 |  0.64 | 3082.1 | -3052.6 |   -610530 |
| C M1 1.5 | 7351 | 19.9% | -0.419 | -0.203 |  0.58 | 3114.2 | -3079.4 |   -615873 |
| B M2 15m 1.0 | 0 | nan% | +nan | +nan |   nan |    0.0 |    +0.0 |        +0 |
| B M2 15m 1.5 | 0 | nan% | +nan | +nan |   nan |    0.0 |    +0.0 |        +0 |
| B M2 15m 2.0 | 1 | 0.0% | -5.879 | -1.000 |  0.00 |    5.9 |    -5.9 |     -1176 |
| B M2 1h 1.0 | 12 | 25.0% | -3.056 | +0.667 |  0.10 |   40.1 |   -36.7 |     -7335 |
| B M2 1h 1.5 | 388 | 24.0% | -1.291 | -0.021 |  0.28 |  502.8 |  -500.8 |   -100163 |
| B M2 1h 2.0 | 2293 | 24.8% | -0.730 | -0.007 |  0.46 | 1684.0 | -1674.4 |   -334886 |
| C M2 0.5 | 8565 | 24.8% | -0.666 | -0.007 |  0.49 | 5705.0 | -5705.0 |  -1141004 |
| C M2 1.0 | 8251 | 23.9% | -0.378 | -0.044 |  0.64 | 3134.2 | -3118.2 |   -623634 |
| C M2 1.5 | 7471 | 20.5% | -0.410 | -0.182 |  0.59 | 3118.4 | -3066.7 |   -613340 |
| K 0.5 | 8537 | 24.9% | -0.616 | -0.005 |  0.51 | 5259.5 | -5255.2 |  -1051041 |
| K 1.0 | 8182 | 23.2% | -0.381 | -0.074 |  0.63 | 3135.4 | -3120.0 |   -623996 |
| K 1.5 | 7427 | 19.6% | -0.424 | -0.216 |  0.57 | 3170.9 | -3150.8 |   -630157 |

Elegidos en train: B = B|M1|1h|2.0, C = C|M1|1.0. A (referencia) en train: exp neta -0.455 R.

## TEST (30% final, parámetros ya fijados) — 4 monedas juntas

| variante | n | win% | exp neta R | exp bruta R | PF | maxDD R | neto R | neto $ |
|---|---|---|---|---|---|---|---|---|
| A | 3385 | 22.4% | -0.475 | -0.104 |  0.56 | 1615.2 | -1606.8 |   -321365 |
| B M1 15m 1.0 | 0 | nan% | +nan | +nan |   nan |    0.0 |    +0.0 |        +0 |
| B M1 15m 1.5 | 0 | nan% | +nan | +nan |   nan |    0.0 |    +0.0 |        +0 |
| B M1 15m 2.0 | 0 | nan% | +nan | +nan |   nan |    0.0 |    +0.0 |        +0 |
| B M1 1h 1.0 | 9 | 44.4% | -1.323 | +0.778 |  0.38 |   12.5 |   -11.9 |     -2381 |
| B M1 1h 1.5 | 229 | 27.5% | -0.927 | +0.100 |  0.41 |  221.5 |  -212.4 |    -42477 |
| B M1 1h 2.0 **(elegida)** | 982 | 24.4% | -0.672 | -0.022 |  0.48 |  667.9 |  -660.2 |   -132035 |
| C M1 0.5 | 3643 | 24.7% | -0.583 | -0.011 |  0.52 | 2131.2 | -2124.7 |   -424945 |
| C M1 1.0 **(elegida)** | 3470 | 23.0% | -0.372 | -0.081 |  0.63 | 1299.1 | -1291.6 |   -258320 |
| C M1 1.5 | 3150 | 20.8% | -0.369 | -0.170 |  0.62 | 1166.2 | -1161.6 |   -232319 |
| B M2 15m 1.0 | 0 | nan% | +nan | +nan |   nan |    0.0 |    +0.0 |        +0 |
| B M2 15m 1.5 | 0 | nan% | +nan | +nan |   nan |    0.0 |    +0.0 |        +0 |
| B M2 15m 2.0 | 0 | nan% | +nan | +nan |   nan |    0.0 |    +0.0 |        +0 |
| B M2 1h 1.0 | 1 | 0.0% | -5.201 | -1.000 |  0.00 |    5.2 |    -5.2 |     -1040 |
| B M2 1h 1.5 | 132 | 30.3% | -1.000 | +0.212 |  0.39 |  133.8 |  -132.0 |    -26401 |
| B M2 1h 2.0 | 925 | 26.1% | -0.613 | +0.042 |  0.52 |  572.2 |  -566.9 |   -113390 |
| C M2 0.5 | 3642 | 25.4% | -0.585 | +0.015 |  0.53 | 2136.7 | -2130.3 |   -426056 |
| C M2 1.0 | 3474 | 23.5% | -0.363 | -0.058 |  0.64 | 1270.7 | -1260.9 |   -252186 |
| C M2 1.5 | 3158 | 20.7% | -0.380 | -0.170 |  0.61 | 1204.7 | -1200.1 |   -240011 |
| K 0.5 | 3635 | 24.7% | -0.625 | -0.012 |  0.50 | 2277.7 | -2273.3 |   -454660 |
| K 1.0 | 3509 | 23.6% | -0.366 | -0.057 |  0.64 | 1291.5 | -1282.8 |   -256559 |
| K 1.5 | 3244 | 22.9% | -0.291 | -0.085 |  0.69 |  952.6 |  -944.4 |   -188889 |

## TEST por moneda: A vs B elegida vs C elegida

| símbolo | variante | n | win% | exp neta R | exp bruta R | PF | maxDD R | neto R | neto $ |
|---|---|---|---|---|---|---|---|---|---|
| BTCUSDT | A (A) | 876 | 22.4% | -0.620 | -0.105 |  0.49 |  544.5 |  -543.3 |   -108664 |
| BTCUSDT | B (B M1 1h 2.0) | 265 | 24.5% | -0.944 | -0.019 |  0.39 |  252.8 |  -250.1 |    -50029 |
| BTCUSDT | C (C M1 1.0) | 892 | 21.6% | -0.534 | -0.135 |  0.53 |  477.6 |  -476.3 |    -95256 |
| ETHUSDT | A (A) | 828 | 21.9% | -0.515 | -0.126 |  0.54 |  428.2 |  -426.6 |    -85315 |
| ETHUSDT | B (B M1 1h 2.0) | 230 | 23.5% | -0.764 | -0.061 |  0.44 |  179.5 |  -175.7 |    -35146 |
| ETHUSDT | C (C M1 1.0) | 847 | 24.6% | -0.313 | -0.018 |  0.69 |  274.4 |  -265.1 |    -53013 |
| SOLUSDT | A (A) | 846 | 23.8% | -0.327 | -0.050 |  0.67 |  279.7 |  -276.8 |    -55359 |
| SOLUSDT | B (B M1 1h 2.0) | 226 | 26.5% | -0.409 | +0.062 |  0.63 |   95.1 |   -92.5 |    -18491 |
| SOLUSDT | C (C M1 1.0) | 868 | 24.0% | -0.272 | -0.041 |  0.71 |  238.2 |  -236.5 |    -47304 |
| XRPUSDT | A (A) | 835 | 21.6% | -0.431 | -0.138 |  0.58 |  373.5 |  -360.1 |    -72026 |
| XRPUSDT | B (B M1 1h 2.0) | 261 | 23.4% | -0.543 | -0.065 |  0.53 |  147.3 |  -141.8 |    -28370 |
| XRPUSDT | C (C M1 1.0) | 863 | 21.8% | -0.364 | -0.129 |  0.63 |  324.9 |  -313.7 |    -62747 |

- B supera a A en expectativa neta en 0 de 4 monedas (test).

- C supera a A en expectativa neta en 4 de 4 monedas (test).

## Control: ¿importa que el SL/TP sea adaptativo? (C C|M1|1.0 vs K constante, mismo ks=1.0, test)

| símbolo | variante | n | win% | exp neta R | exp bruta R | PF | maxDD R | neto R | neto $ |
|---|---|---|---|---|---|---|---|---|---|
| BTCUSDT | C adaptativo | 892 | 21.6% | -0.534 | -0.135 |  0.53 |  477.6 |  -476.3 |    -95256 |
| BTCUSDT | K constante | 889 | 21.8% | -0.517 | -0.127 |  0.54 |  461.2 |  -459.9 |    -91977 |
| ETHUSDT | C adaptativo | 847 | 24.6% | -0.313 | -0.018 |  0.69 |  274.4 |  -265.1 |    -53013 |
| ETHUSDT | K constante | 843 | 23.8% | -0.346 | -0.046 |  0.66 |  293.5 |  -292.1 |    -58415 |
| SOLUSDT | C adaptativo | 868 | 24.0% | -0.272 | -0.041 |  0.71 |  238.2 |  -236.5 |    -47304 |
| SOLUSDT | K constante | 881 | 24.6% | -0.270 | -0.015 |  0.72 |  242.4 |  -237.9 |    -47584 |
| XRPUSDT | C adaptativo | 863 | 21.8% | -0.364 | -0.129 |  0.63 |  324.9 |  -313.7 |    -62747 |
| XRPUSDT | K constante | 896 | 24.0% | -0.327 | -0.040 |  0.67 |  309.9 |  -292.9 |    -58583 |

Juntas: C -0.372 R vs K -0.366 R (neto, test).

## ¿Es ruido? Filtro al azar con la misma retención (test)

- B|M1|1h|2.0: exp neta observada -0.672 R; filtro al azar da en media -0.479 R (p95 -0.402); **p = 1.000** (5000 sorteos).

Nota: se probaron 12 combinaciones de B y 6 de C. El p anterior es de la elegida en train, no de la mejor en test, pero con 4 monedas y pocas operaciones el poder es bajo: un p alto no prueba que no sirva, sólo que no se distingue del azar.
