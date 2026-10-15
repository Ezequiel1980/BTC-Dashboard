/**
 * Marco de validación de señales, en el browser.
 *
 * Es el gemelo de `signal_scorecard.py` para los paneles que calculan contra
 * datos crudos que ya tienen en memoria, como /quant: traer el veredicto del
 * backend obligaría a que el servicio de Hyperliquid recalcule y republique
 * algo que acá se deduce de lo que ya se bajó.
 *
 * La duplicación es deliberada y acotada: las dos implementaciones comparten
 * los mismos umbrales (N_MINIMO_EFECTIVO, ALFA) y las mismas tres categorías
 * de veredicto. Si cambia una, cambia la otra.
 *
 * Las tres reglas que impone, iguales que en Python:
 *   1. Nada se celebra sin tasa base.
 *   2. Los eventos del mismo día y dirección cuentan como uno.
 *   3. Con n efectivo < 100 el veredicto es SIN EVIDENCIA, no "sin edge".
 */

export const N_MINIMO_EFECTIVO = 100;
export const ALFA = 0.05;

/** log(n!) por Stirling/Lanczos — alcanza y sobra para n de tres dígitos. */
function logFactorial(n) {
  if (n < 2) return 0;
  // Lanczos sobre la gamma: log(n!) = lgamma(n+1)
  const g = 7;
  const c = [
    0.99999999999980993, 676.5203681218851, -1259.1392167224028,
    771.32342877765313, -176.61502916214059, 12.507343278686905,
    -0.13857109526572012, 9.9843695780195716e-6, 1.5056327351493116e-7,
  ];
  let x = n + 1;
  if (x < 0.5) return Math.log(Math.PI / Math.sin(Math.PI * x)) - logFactorial(-n - 1);
  x -= 1;
  let a = c[0];
  const t = x + g + 0.5;
  for (let i = 1; i < g + 2; i++) a += c[i] / (x + i);
  return 0.5 * Math.log(2 * Math.PI) + (x + 0.5) * Math.log(t) - t + Math.log(a);
}

function probBinomial(k, n, p) {
  const logC = logFactorial(n) - logFactorial(k) - logFactorial(n - k);
  return Math.exp(logC + k * Math.log(p) + (n - k) * Math.log(1 - p));
}

/**
 * p-valor bilateral exacto. Sin aproximación normal: con n chico —que es
 * siempre el caso acá— la normal miente justo cuando más importa.
 */
export function testBinomial(aciertos, n, p0) {
  if (!(n > 0) || !(p0 > 0 && p0 < 1)) return null;
  const observada = probBinomial(aciertos, n, p0);
  let total = 0;
  for (let k = 0; k <= n; k++) {
    const p = probBinomial(k, n, p0);
    if (p <= observada * (1 + 1e-9)) total += p;
  }
  return Math.min(1, total);
}

/**
 * Observaciones realmente independientes: agrupa por (día, dirección).
 *
 * Veinte scores del mismo día apuntando al mismo lado comparten el mismo
 * movimiento de mercado. Contarlos como veinte pruebas hace que cualquier
 * cosa parezca significativa.
 */
export function nEfectivo(eventos) {
  const grupos = new Set();
  for (const e of eventos) {
    const fecha = String(e.fecha ?? '').slice(0, 10);
    grupos.add(`${fecha}|${e.direccion ?? ''}`);
  }
  return grupos.size;
}

/**
 * @param {Array<{acierto:boolean, direccion?:string, fecha?:string}>} eventos
 * @param {number} tasaBase  qué habría dado el azar
 */
export function evaluar(eventos, tasaBase, nombre = 'señal') {
  const n = eventos.length;
  if (!n) return { nombre, n: 0, veredicto: 'sin_evidencia', motivo: 'sin eventos' };

  const aciertos = eventos.filter((e) => e.acierto).length;
  const efectivo = nEfectivo(eventos);

  // El test corre sobre el n efectivo, escalando los aciertos igual: con el n
  // crudo saldrían p-valores diminutos por eventos que son la misma
  // observación contada varias veces.
  const aciertosEf = Math.round((aciertos * efectivo) / n);
  const p = tasaBase > 0 && tasaBase < 1 ? testBinomial(aciertosEf, efectivo, tasaBase) : null;

  const acierto = aciertos / n;
  const diferencia = acierto - tasaBase;

  let veredicto;
  let motivo;
  if (efectivo < N_MINIMO_EFECTIVO) {
    veredicto = 'sin_evidencia';
    motivo = `n efectivo ${efectivo} < ${N_MINIMO_EFECTIVO}`;
  } else if (p !== null && p < ALFA && diferencia > 0) {
    veredicto = 'edge_probable';
    motivo = `supera la tasa base por ${(diferencia * 100).toFixed(1)} puntos (p=${p.toFixed(3)})`;
  } else {
    veredicto = 'sin_edge';
    motivo = p !== null ? `indistinguible del azar (p=${p.toFixed(3)})` : 'no se pudo testear';
  }

  return {
    nombre,
    n,
    n_efectivo: efectivo,
    aciertos,
    acierto,
    tasa_base: tasaBase,
    diferencia,
    p_valor: p,
    veredicto,
    motivo,
  };
}
