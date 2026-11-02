/**
 * Lo que sigue vivo del mapa contra el precio EN VIVO.
 *
 * El mapa por eventos se renderiza en el servidor cada varios minutos y trae
 * su propio precio (`tf.price`). Entre un ciclo y otro el precio se mueve, y
 * todo lo que se elegía contra el precio del render quedaba viejo: en ZEC,
 * con el render a ~1.160 y el precio ya en 1.137, la tarjeta de x50 decía
 * "nivel más cercano 1.151,80 a −1,3%" — un pool de longs que estaba POR
 * ENCIMA del precio, o sea ya barrido, mostrado como si estuviera abajo.
 *
 * Misma regla que `_niveles_vivos` del bot (signals/setups.py): un long
 * sólo existe por debajo del precio y un short sólo por encima. Lo que el
 * precio cruzó desde el render se descarta, y la distancia se mide contra el
 * precio vivo.
 */

/** ¿El nivel sigue del lado correcto del precio? */
export const sigueVivo = (n, precio) =>
  n.lado === 'long' ? n.precio < precio : n.precio > precio;

/**
 * Total y nivel más cercano de un apalancamiento.
 * @param {Array<{precio:number,lado:string,valor:number}>} niveles
 * @returns {{total:number, nearest:{precio,lado}|null}}
 */
export function resumenTier(niveles, precio) {
  let total = 0;
  let nearest = null;
  if (!precio) return { total, nearest };
  for (const n of niveles || []) {
    if (!(n.valor > 0) || !sigueVivo(n, precio)) continue;
    total += n.valor;
    if (!nearest || Math.abs(n.precio - precio) < Math.abs(nearest.precio - precio)) {
      nearest = { precio: n.precio, lado: n.lado };
    }
  }
  return { total, nearest };
}

/**
 * La pared que más pesa contra el precio vivo, con la gravedad del Imán
 * (peso ∝ notional / (1 + d/D0)²).
 *
 * Una pared de arriba se mide por su borde inferior y una de abajo por el
 * superior: es donde el precio la encuentra primero. Si el precio ya pasó
 * ese borde, la pared está siendo barrida o ya lo fue, y no se ofrece.
 */
export const D0 = 0.02;
export function paredMasFuerte(candidatos, precio) {
  if (!precio) return null;
  const peso = (x) => {
    const d = Math.abs(x.precio - precio) / precio;
    return (x.notional || 0) / ((1 + d / D0) ** 2);
  };
  const vivas = (candidatos || []).filter((c) =>
    c.arriba == null ? true : (c.arriba ? c.precio > precio : c.precio < precio));
  return vivas.sort((a, b) => peso(b) - peso(a))[0] || null;
}
