// Calculadora de riesgo del Journal: ARITMÉTICA, no predicción.
// Responde "dado este R:R, estos costos y esta meta, ¿qué porcentaje de aciertos haría falta?" y lo compara con lo que el Journal
// midió, pero sólo cuando hay muestra suficiente. Con pocas operaciones un porcentaje de aciertos no distingue nada del azar.

export const MIN_OPERACIONES = 30;

const finito = (x) => typeof x === 'number' && Number.isFinite(x);

/**
 * Ganancia media que cada operación tiene que dejar, medida en R (múltiplos de lo que se arriesga por operación).
 * Sin interés compuesto y suponiendo riesgo fijo: es un promedio, no un pronóstico.
 */
export function expectativaNecesariaR({ capital, objetivoAnualPct, tradesPorMes, riesgoPct }) {
  if (![capital, objetivoAnualPct, tradesPorMes, riesgoPct].every(finito)) return null;
  if (capital <= 0 || tradesPorMes <= 0 || riesgoPct <= 0) return null;
  const gananciaPorTrade = (capital * objetivoAnualPct) / 100 / (tradesPorMes * 12);
  const riesgoPorTrade = (capital * riesgoPct) / 100;
  return gananciaPorTrade / riesgoPorTrade;
}

/**
 * Porcentaje de aciertos mínimo (0..1, puede dar > 1 = imposible con ese R:R).
 * Esperanza por operación = p·payoff − (1−p) − costo  =>  p = (1 + costo + esperanza) / (1 + payoff).
 * payoff = ganancia media / pérdida media (en R: el R:R del plan); costo = comisiones + deslizamiento en R.
 */
export function winRateMinimo({ payoff, costoR = 0, expectativaR = 0 }) {
  if (![payoff, costoR, expectativaR].every(finito) || payoff <= 0) return null;
  return (1 + costoR + expectativaR) / (1 + payoff);
}

/** Intervalo de Wilson al 95% para una proporción observada: cuánto puede ser en realidad el porcentaje de aciertos. */
export function intervaloWilson(aciertos, n, z = 1.96) {
  if (!finito(aciertos) || !finito(n) || n <= 0 || aciertos < 0 || aciertos > n) return null;
  const p = aciertos / n;
  const z2 = z * z;
  const centro = (p + z2 / (2 * n)) / (1 + z2 / n);
  const mitad = (z * Math.sqrt((p * (1 - p)) / n + z2 / (4 * n * n))) / (1 + z2 / n);
  return { p, lo: Math.max(0, centro - mitad), hi: Math.min(1, centro + mitad) };
}

/**
 * Compara lo necesario con lo medido. Estados:
 *   sin_datos  : menos de MIN_OPERACIONES decididas -> "todavía no se sabe" (no se muestra ni un veredicto)
 *   imposible  : la meta pide más de 100% de aciertos con ese R:R
 *   por_encima : TODO el intervalo de lo medido supera lo necesario
 *   por_debajo : TODO el intervalo queda bajo lo necesario
 *   indistinto : lo necesario cae dentro del intervalo: con esta muestra no se distingue
 */
export function compararConMedido({ pMin, ganadas, decididas }) {
  if (!finito(pMin)) return { estado: 'sin_datos', n: decididas ?? 0 };
  if (pMin > 1) return { estado: 'imposible', n: decididas ?? 0 };
  if (!finito(decididas) || decididas < MIN_OPERACIONES) return { estado: 'sin_datos', n: decididas ?? 0 };
  const w = intervaloWilson(ganadas, decididas);
  if (!w) return { estado: 'sin_datos', n: decididas };
  let estado = 'indistinto';
  if (w.lo > pMin) estado = 'por_encima';
  else if (w.hi < pMin) estado = 'por_debajo';
  return { estado, n: decididas, ...w };
}

/** Todo junto, para la pantalla. */
export function analizar({ capital, objetivoAnualPct, tradesPorMes, riesgoPct, payoff, costoR }) {
  const expectativaR = expectativaNecesariaR({ capital, objetivoAnualPct, tradesPorMes, riesgoPct });
  if (expectativaR == null) return null;
  const pMin = winRateMinimo({ payoff, costoR, expectativaR });
  if (pMin == null) return null;
  const pEquilibrio = winRateMinimo({ payoff, costoR, expectativaR: 0 });   // sólo para no perder (con costos)
  return { expectativaR, pMin, pEquilibrio, viable: pMin <= 1 };
}
