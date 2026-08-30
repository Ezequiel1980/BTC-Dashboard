/**
 * Alertas del algoritmo para la barra del header.
 *
 * Criterios explícitos y en un solo lugar, para que se puedan discutir y
 * ajustar sin leer JSX. Dos reglas de diseño que importan:
 *
 * 1. NO se alerta sobre el scorecard de aciertos. Con n=3 operaciones no hay
 *    señal que reportar, y un "hit rate 100%" en el header leería como logro
 *    cuando es ruido: la tasa base de estas señales ronda 0,43, así que hasta
 *    con decenas de casos hay que compararlas contra eso antes de afirmar
 *    nada. Cuando haya muestra suficiente, se agrega comparando contra la
 *    base, nunca en crudo.
 *
 * 2. Cada alerta dice de dónde sale (el detalle lleva el número que la
 *    disparó). Una alerta sin su evidencia obliga a ir a buscarla, y en la
 *    práctica se termina ignorando.
 */

/** Confluencia fuerte: apalancamientos distintos apilados en la misma zona. */
const CONFLUENCIA_MIN_LEVERAGES = 3;
/** Más allá de esto la zona existe pero no es accionable hoy. */
const CONFLUENCIA_MAX_DIST_PCT = 10;
/** Zona cercana: menos apalancamientos pero al alcance de un movimiento normal. */
const CERCANA_MAX_DIST_PCT = 5;
const CERCANA_MIN_LEVERAGES = 2;
/** Señales de ciclo necesarias para que el régimen las considere decisivas. */
const CICLO_MIN_SENALES = 4;

const fmtUsd = (n) => `$${Math.round(n).toLocaleString('en-US')}`;
const fmtBtc = (n) => `${n.toLocaleString('en-US', { maximumFractionDigits: 0 })} BTC`;

/**
 * @param {{liq?: object, informe?: object, cycle?: object}} sources
 * @returns {Array<{id:string, severity:string, title:string, detail:string}>}
 */
export function buildAlerts({ liq, informe, cycle } = {}) {
  const out = [];

  // ── Pools de liquidación: zonas de concentración ────────────────────────
  const zones = liq?.metadata?.concentration_zones ?? {};
  for (const dir of ['up', 'down']) {
    const list = zones[dir] ?? [];
    for (const z of list) {
      const dist = Math.abs(z.distance_pct);
      const nLev = z.leverages?.length ?? 0;
      const confluencia = nLev >= CONFLUENCIA_MIN_LEVERAGES && dist <= CONFLUENCIA_MAX_DIST_PCT;
      const cercana = nLev >= CERCANA_MIN_LEVERAGES && dist <= CERCANA_MAX_DIST_PCT;
      if (!confluencia && !cercana) continue;

      out.push({
        id: `zone-${dir}-${z.mid_price}`,
        severity: dir === 'up' ? 'bull' : 'bear',
        title: dir === 'up' ? 'Posible short squeeze' : 'Posible cascada de longs',
        detail: `${fmtUsd(z.price_low)}–${fmtUsd(z.price_high)} (${z.distance_pct >= 0 ? '+' : ''}${z.distance_pct.toFixed(1)}%) · ${fmtBtc(z.total_volume)} en ${nLev} apalancamientos`,
        // Ordena primero lo más cerca y con más confluencia.
        _score: nLev * 10 - dist,
      });
      break; // una alerta por dirección: la mejor, no todas
    }
  }

  // ── Régimen del informe diario ──────────────────────────────────────────
  const reg = informe?.regime?.regime;
  if (reg === 'RISK-OFF' || reg === 'RISK-ON') {
    out.push({
      id: `regime-${reg}`,
      severity: reg === 'RISK-ON' ? 'bull' : 'bear',
      title: reg,
      detail: `${informe.regime.bearish_layers}/${informe.regime.known_layers} capas duras bajistas`,
      _score: 5,
    });
  }

  // ── Ciclo: sólo cuando las señales son decisivas ────────────────────────
  if (cycle?.signals) {
    const { floorCount, topCount } = cycle.signals;
    if (floorCount >= CICLO_MIN_SENALES) {
      out.push({
        id: 'cycle-floor',
        severity: 'bull',
        title: 'Suelo macro',
        detail: `${floorCount}/8 señales de suelo activas`,
        _score: 20,
      });
    }
    if (topCount >= CICLO_MIN_SENALES) {
      out.push({
        id: 'cycle-top',
        severity: 'bear',
        title: 'Techo parabólico',
        detail: `${topCount}/8 señales de techo activas`,
        _score: 20,
      });
    }
  }

  // ── Sentimiento extremo ─────────────────────────────────────────────────
  const fg = informe?.fng?.value ?? cycle?.fng?.value;
  if (fg != null && (fg < 20 || fg > 85)) {
    out.push({
      id: `fng-${fg < 20 ? 'fear' : 'greed'}`,
      severity: fg < 20 ? 'bull' : 'bear',
      title: fg < 20 ? 'Miedo extremo' : 'Codicia extrema',
      detail: `Fear & Greed ${fg} · zona que históricamente coincidió con ${fg < 20 ? 'suelos' : 'techos'}`,
      _score: 8,
    });
  }

  // El header es una tira horizontal: más de cuatro alertas dejan de leerse
  // de un vistazo, que es justamente para lo que sirve.
  return out
    .sort((a, b) => b._score - a._score)
    .slice(0, 4)
    .map(({ _score, ...a }) => a);
}
