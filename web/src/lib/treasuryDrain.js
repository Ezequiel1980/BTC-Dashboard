/**
 * Drenaje del Tesoro: cálculos puros para la tarjeta de /contexto/#macro (datos de treasury_drain.py, en miles de millones de USD).
 * Convención de pantalla: EFECTO sobre la liquidez. Emisión neta > 0 (el Tesoro absorbe efectivo) = barra hacia ABAJO ("drena");
 * emisión neta < 0 (devuelve efectivo) = barra hacia ARRIBA. La parte de las letras pagada con RRP no mueve la liquidez: va aparte, en gris.
 */
export const RANGOS = [
  { id: '3m', t: '3M', dias: 92 }, { id: '6m', t: '6M', dias: 183 }, { id: '1y', t: '1A', dias: 365 },
  { id: '4y', t: '4A', dias: 1461 }, { id: '8y', t: '8A', dias: 2922 }, { id: 'todo', t: 'Todo', dias: null },
];

const MS = 86400000;
const aMs = (f) => Date.parse(`${f}T00:00:00Z`);
const aFecha = (ms) => new Date(ms).toISOString().slice(0, 10);

/** Últimos `dias` corridos hasta la última fecha de los datos (no hasta hoy: si el colector se atrasa, el gráfico no queda vacío). */
export function recortar(filas, dias) {
  if (!filas.length || dias == null) return filas;
  const corte = aFecha(aMs(filas[filas.length - 1][0]) - dias * MS);
  return filas.filter((f) => f[0] >= corte);
}

/** Hasta 1 año se muestra por día; más allá, por semana (lunes) para que las barras se vean. */
export function modoDe(rango) { return rango.dias != null && rango.dias <= 365 ? 'dia' : 'semana'; }

function lunes(f) {
  const ms = aMs(f);
  const dow = (new Date(ms).getUTCDay() + 6) % 7;            // lunes = 0
  return aFecha(ms - dow * MS);
}

/** Suma las filas [fecha, bonos, letras, letras_rrp] por día o por semana. Devuelve [{fecha, bonos, letras, rrp}]. */
export function agrupar(filas, modo) {
  const out = new Map();
  for (const [f, bonos, letras, rrp] of filas) {
    const k = modo === 'semana' ? lunes(f) : f;
    const o = out.get(k) ?? { fecha: k, bonos: 0, letras: 0, rrp: 0 };
    o.bonos += bonos; o.letras += letras; o.rrp += rrp;
    out.set(k, o);
  }
  return [...out.values()].sort((a, b) => (a.fecha < b.fecha ? -1 : 1));
}

/**
 * Seis series de barras apiladas, todas en "efecto sobre la liquidez". La emisión neta de letras se reparte: la parte cubierta por RRP
 * (gris, no mueve liquidez) y el resto (drena de verdad).
 */
export function efectos(g) {
  const bonosSale = g.map((x) => (x.bonos > 0 ? -x.bonos : 0));
  const bonosVuelve = g.map((x) => (x.bonos < 0 ? -x.bonos : 0));
  const rrp = g.map((x) => (x.letras > 0 ? -Math.min(x.rrp, x.letras) : 0));
  const letrasSale = g.map((x) => (x.letras > 0 ? -(x.letras - Math.min(x.rrp, x.letras)) : 0));
  const letrasVuelve = g.map((x) => (x.letras < 0 ? -x.letras : 0));
  return { bonosSale, bonosVuelve, letrasSale, letrasVuelve, rrp };
}

/** Pasa una serie [[fecha, valor]] a los casilleros `fechas` (último dato conocido, sin mirar al futuro) y la rebasa a 100 en el primer valor disponible. */
export function rebasar(serie, fechas) {
  if (!serie?.length || !fechas.length) return fechas.map(() => null);
  const ord = [...serie].sort((a, b) => (a[0] < b[0] ? -1 : 1));
  let j = 0, vig = null, base = null;
  return fechas.map((f) => {
    while (j < ord.length && ord[j][0] <= f) { vig = ord[j][1]; j += 1; }
    if (vig == null) return null;
    if (base == null) base = vig;
    return Math.round((vig / base) * 10000) / 100;
  });
}

/** Totales del tramo visible, en el mismo signo de efecto: lo que el Tesoro absorbió (neto) por bonos y por letras, y lo cubierto con RRP. */
export function totales(g) {
  const s = (k) => g.reduce((a, x) => a + x[k], 0);
  const letras = s('letras');
  return { bonos: s('bonos'), letras, rrp: g.reduce((a, x) => a + (x.letras > 0 ? Math.min(x.rrp, x.letras) : 0), 0) };
}
