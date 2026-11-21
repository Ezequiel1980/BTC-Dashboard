"""
Divergence score y detección de anomalías de volumen.

Vive separado del colector a propósito: son reglas de negocio discutibles, y
tienen que poder leerse y testearse sin abrir el código de red ni el de SQL.

=== ADVERTENCIA QUE NO HAY QUE BORRAR ===

Este score NO está calibrado contra retornos. Nadie midió todavía si un score
de +0.8 predice algo. Los pesos y umbrales de abajo son puntos de partida
razonables, no resultados de un backtest — exactamente el mismo estatus que
tienen los coeficientes "de la literatura" del otro proyecto. Este servicio es
el paso 1 (juntar la serie); el paso 2 es medir si el score tiene edge contra
la tasa base, y recién ahí los números de acá se pueden defender.
"""

from __future__ import annotations

import math
from statistics import mean, pstdev

# ── Ventana de referencia ────────────────────────────────────────────────────
# 7 días de snapshots horarios = 168 muestras.
LOOKBACK_HOURS = 168

# Mínimo de muestras para emitir un score. Con menos, el score queda en None y
# el dashboard lo muestra como "sin historia", NO como 0: un cero se lee como
# "no hay divergencia", que es una afirmación sobre el mercado que con n=3 no
# se puede hacer. 24 = un día entero de ciclos horarios.
MIN_SAMPLES_FOR_SCORE = 24

# Por debajo de esto el score se emite pero marcado como provisional: la media
# y el desvío de referencia todavía se mueven mucho con cada muestra nueva.
FULL_CONFIDENCE_SAMPLES = 120

# ── Pesos del score (SIN CALIBRAR) ───────────────────────────────────────────
# El funding es la señal direccional (quién le paga a quién => qué lado está
# amontonado). El OI no tiene dirección propia: sólo dice cuánto apalancamiento
# hay. Por eso entra como CONFIRMACIÓN del sesgo que ya marcó el funding, y con
# menos peso, en vez de sumarse como si fuera otra señal direccional.
W_FUNDING = 0.7
W_OI_CONFIRM = 0.3

# Divisor antes de la tanh: convierte desvíos estándar en algo acotado a
# [-1, 1]. Con 2.0, el umbral de alerta de ±0.6 cae en z ≈ 1.4 desvíos, que es
# "notablemente fuera de su rango normal" sin ser un extremo de una vez al año.
#     tanh(1.4 / 2.0) = 0.60
Z_SCALE = 2.0

ALERT_THRESHOLD = 0.6

# ── Anomalía de volumen ──────────────────────────────────────────────────────
VOLUME_ANOMALY_RATIO = 3.0


def zscore(current: float | None, history: list[float]) -> float | None:
    """
    Desvíos estándar respecto de la propia historia del activo.

    Se usa desvío poblacional (pstdev) y no muestral: la historia son TODOS los
    snapshots que tenemos de esa ventana, no una muestra de algo más grande.

    Si el desvío es 0 (funding clavado en el mismo valor toda la semana, pasa
    en activos ilíquidos) devuelve None en vez de dividir por cero o devolver
    infinito disfrazado de señal.
    """
    if current is None or len(history) < 2:
        return None
    sd = pstdev(history)
    if sd <= 0:
        return None
    return (current - mean(history)) / sd


def divergence_score(funding_z: float | None, oi_z: float | None) -> float | None:
    """
    Combina el sesgo de funding con la confirmación de OI en [-1, 1].

    Signo:
      > 0  funding anormalmente ALTO para este activo => longs pagando de más
           => posicionamiento largo amontonado (lectura contraria: bajista)
      < 0  funding anormalmente BAJO/negativo => shorts pagando
           => posicionamiento corto amontonado (lectura contraria: alcista)

    El OI sólo amplifica cuando está POR ENCIMA de su media (max(0, oi_z)):
    un OI bajo no invierte la señal del funding, simplemente no la confirma.
    """
    if funding_z is None:
        return None
    confirm = 0.0
    if oi_z is not None and oi_z > 0:
        confirm = math.copysign(oi_z, funding_z)
    raw = W_FUNDING * funding_z + W_OI_CONFIRM * confirm
    return math.tanh(raw / Z_SCALE)


def volume_anomaly(hour_ntl_vlm: float | None, day_ntl_vlm: float | None) -> tuple[float | None, bool]:
    """
    Compara la última hora cerrada contra el promedio horario de las últimas 24h.

    El promedio sale de dividir `dayNtlVlm` (ventana móvil de 24h) por 24, que
    es la referencia correcta acá: preguntamos "¿esta hora fue anormal PARA
    ESTE activo?", y el propio activo es su mejor referencia.

    Nota honesta: la ventana de 24h INCLUYE la hora que estamos evaluando, así
    que el ratio está levemente sesgado hacia abajo (una hora enorme también
    infla su propio promedio). Con ratio 3x el sesgo es de ~4% y no cambia
    ninguna decisión; se documenta para que nadie lo descubra como bug después.
    """
    if not hour_ntl_vlm or not day_ntl_vlm or day_ntl_vlm <= 0:
        return None, False
    avg_hour = day_ntl_vlm / 24.0
    if avg_hour <= 0:
        return None, False
    ratio = hour_ntl_vlm / avg_hour
    return ratio, ratio >= VOLUME_ANOMALY_RATIO


def confidence_label(n_samples: int) -> str:
    if n_samples < MIN_SAMPLES_FOR_SCORE:
        return "sin_historia"
    if n_samples < FULL_CONFIDENCE_SAMPLES:
        return "provisional"
    return "ok"


def score_asset(
    coin: str,
    funding_now: float | None,
    oi_now: float | None,
    funding_hist: list[float],
    oi_hist: list[float],
    hour_ntl_vlm: float | None,
    day_ntl_vlm: float | None,
) -> dict:
    """
    Todo lo derivado de un activo en una corrida.

    `funding_hist` / `oi_hist` son las lecturas ANTERIORES (sin incluir la
    actual): incluir el valor que estamos evaluando dentro de su propia
    referencia atenúa justamente lo que queremos detectar.
    """
    n = min(len(funding_hist), len(oi_hist))
    ratio, anomaly = volume_anomaly(hour_ntl_vlm, day_ntl_vlm)

    if n < MIN_SAMPLES_FOR_SCORE:
        return {
            "coin": coin,
            "funding_z": None,
            "oi_z": None,
            "divergence_score": None,
            "n_samples": n,
            "confidence": confidence_label(n),
            "vol_ratio": ratio,
            "vol_anomaly": anomaly,
        }

    f_z = zscore(funding_now, funding_hist)
    o_z = zscore(oi_now, oi_hist)
    return {
        "coin": coin,
        "funding_z": f_z,
        "oi_z": o_z,
        "divergence_score": divergence_score(f_z, o_z),
        "n_samples": n,
        "confidence": confidence_label(n),
        "vol_ratio": ratio,
        "vol_anomaly": anomaly,
    }


def venue_spread_hourly(rows: list[dict]) -> dict | None:
    """
    Señal COMPLEMENTARIA: diferencia de funding del mismo activo entre
    Hyperliquid y los exchanges centralizados.

    Por qué vale la pena además del score principal: el score compara un activo
    CONTRA SÍ MISMO en el tiempo, así que no distingue "todo el mercado está
    pagando funding alto" de "en Hyperliquid puntualmente hay un lado
    amontonado". El spread entre venues sí lo distingue, y es el dato más
    parecido a posicionamiento diferencial que expone la API pública.

    Todas las tasas ya vienen normalizadas a por-hora (Hyperliquid cobra cada
    1h, Binance/Bybit cada 4-8h: comparar las tasas crudas sería un error de
    factor 4 a 8).
    """
    hl = next((r for r in rows if r["venue"].startswith("Hl")), None)
    others = [r for r in rows if not r["venue"].startswith("Hl")]
    if not hl or not others:
        return None
    ref = mean(r["funding_hourly"] for r in others)
    return {
        "hl_hourly": hl["funding_hourly"],
        "cex_hourly": ref,
        "spread_hourly": hl["funding_hourly"] - ref,
        "venues": [r["venue"] for r in others],
    }
