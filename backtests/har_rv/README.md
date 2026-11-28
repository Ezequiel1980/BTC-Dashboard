# HAR-RV como filtro — veredicto

Reproducir: `python backtests/har_rv/datos.py && python backtests/har_rv/har_rv.py` (tablas completas en `resultados.md`, operaciones en `trades.csv`).

1. **¿Sirve el filtro? No.** B (distancia al TP ≤ k·σ) empeora a A en 0 de 4 monedas en test (−0,67 R vs −0,48 R por operación, neto) y pierde contra un filtro al azar con la misma retención (p = 1,00).
2. **Por qué:** con TP = 3R, filtrar por σ deja sólo las señales de stop corto, donde la comisión pesa más en R. El bruto mejora un poco (−0,10 → −0,02 R) pero el costo lo borra.
3. **El modelo sí predice volatilidad** (R² fuera de muestra 0,48–0,67; mejor que la persistencia ingenua en las 4 monedas, M2 15m/1h/4h algo mejor que M1 1m/5m/15m). El problema no es el pronóstico: es que las señales base no tienen ventaja (bruto ≈ −0,05 R en train, −0,10 R en test).
4. **SL/TP adaptativos (C) "ganan" a A en 4 de 4, pero es un espejismo:** un σ constante (control K) da lo mismo (−0,37 R vs −0,37 R). Lo que ayuda es ensanchar el stop (menos comisión por R), no que sea adaptativo.
5. **Límites:** las señales son el sustituto del motor del repo, no Triple TF/EZQ (discrecionales, no codificables); slippage 2 pb por lado supuesto; 7,5 meses de datos; 18 combinaciones probadas (elegidas sólo en train).
