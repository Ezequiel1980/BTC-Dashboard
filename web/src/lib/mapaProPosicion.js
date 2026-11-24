// Mapa Pro: aritmética de las herramientas "Pos. Long" / "Pos. Short".
//
// Una posición es un dibujo `{ type: 'posicion', side, points: [entrada, objetivo, stop] }` (cada punto { time, price }; del objetivo y el stop sólo importa el precio).
// Acá vive todo lo que se calcula sobre ella: armarla a partir de un clic con el stop en % y el R:R configurados, validarla, invertirla y resumirla
// (distancias, R:R y, si se da el riesgo en USD, el tamaño). Es aritmética, no predicción: no dice si la operación conviene.

export const POSICION_POR_DEFECTO = { modo: 'un-clic', stopPct: 1, rr: 2, riesgoUsd: 100 };

const acotar = (v, lo, hi, d) => (Number.isFinite(Number(v)) && v !== null && v !== '' ? Math.min(hi, Math.max(lo, Number(v))) : d);

/** Una configuración (de localStorage, a medio escribir...) a una válida: lo que no tiene sentido vuelve al valor por defecto. */
export function normalizarCfgPosicion(raw) {
  const c = raw && typeof raw === 'object' ? raw : {};
  const d = POSICION_POR_DEFECTO;
  return {
    modo: c.modo === 'tres-clics' ? 'tres-clics' : 'un-clic',
    stopPct: acotar(c.stopPct, 0.05, 50, d.stopPct),
    rr: acotar(c.rr, 0.2, 20, d.rr),
    riesgoUsd: acotar(c.riesgoUsd, 0, 1e7, d.riesgoUsd),
  };
}

/**
 * Los tres puntos de una posición a partir de la entrada: el stop a `stopPct` % de la entrada (debajo en un long, encima en un short) y el objetivo a `rr` veces
 * esa distancia del otro lado.
 */
export function armarPosicion({ side, entrada, time, stopPct, rr }) {
  const dist = entrada * (stopPct / 100);
  const signo = side === 'long' ? 1 : -1;
  return [
    { time, price: entrada },
    { time, price: entrada + signo * rr * dist },
    { time, price: entrada - signo * dist },
  ];
}

/**
 * Cambia los precios de una posición validando el orden: en un long el stop va debajo de la entrada y el objetivo arriba; en un short, al revés.
 * @returns {{d:object}|{error:string}} el dibujo nuevo (no muta el original) o el motivo del rechazo
 */
export function conPrecios(d, { entrada, stop, objetivo }) {
  const nums = [entrada, stop, objetivo];
  if (!nums.every((n) => Number.isFinite(n) && n > 0)) return { error: 'Los tres precios tienen que ser números mayores que cero.' };
  const long = d.side === 'long';
  if (long && !(stop < entrada && entrada < objetivo)) return { error: 'En un long el stop va debajo de la entrada y el objetivo arriba.' };
  if (!long && !(objetivo < entrada && entrada < stop)) return { error: 'En un short el objetivo va debajo de la entrada y el stop arriba.' };
  const points = d.points.map((p) => ({ ...p }));
  points[0].price = entrada;
  points[1].price = objetivo;
  points[2].price = stop;
  return { d: { ...d, points } };
}

/** Pasa un long a short (o al revés) conservando las distancias en precio: el stop y el objetivo quedan del otro lado de la entrada. */
export function invertirPosicion(d) {
  const [e, o, s] = d.points;
  const points = [{ ...e }, { ...o, price: e.price - (o.price - e.price) }, { ...s, price: e.price - (s.price - e.price) }];
  return { ...d, side: d.side === 'long' ? 'short' : 'long', points };
}

/**
 * Lo que dice una posición: precios, distancias en %, R:R y, si `riesgoUsd` > 0, el tamaño que deja ese riesgo (monedas, nocional y ganancia en el objetivo).
 * No incluye comisiones ni deslizamiento.
 */
export function resumenPosicion(d, { riesgoUsd = 0 } = {}) {
  const [e, o, s] = d.points;
  const entrada = e.price;
  const distStop = Math.abs(entrada - s.price);
  const distObj = Math.abs(o.price - entrada);
  const r = {
    side: d.side, entrada, stop: s.price, objetivo: o.price,
    stopPct: entrada > 0 ? (distStop / entrada) * 100 : 0,
    objetivoPct: entrada > 0 ? (distObj / entrada) * 100 : 0,
    rr: distStop > 0 ? distObj / distStop : null,
    tamano: null,
  };
  if (riesgoUsd > 0 && distStop > 0) {
    const monedas = riesgoUsd / distStop;
    r.tamano = { monedas, nocional: monedas * entrada, gananciaUsd: monedas * distObj, perdidaUsd: riesgoUsd };
  }
  return r;
}
