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

/**
 * El mayor pool VIVO dentro de ±`banda` del precio, a cualquier distancia dentro
 * de esa banda.
 *
 * Es la contracara de `paredMasFuerte`: aquélla busca "el primer lugar donde la
 * liquidez se amontona" desde el precio hacia afuera y pesa por cercanía, así
 * que casi siempre devuelve algo a menos de 2%. Acá no se pondera nada: se
 * suma la liquidez de las filas dentro de una ventana de `ancho` de precio y
 * gana la ventana con más. Un long sólo cuenta por debajo del precio y un
 * short sólo por encima (misma regla que el resto).
 *
 * @param {Array<{precio:number,lado:string,valor:number}>} filas
 * @returns {{precio:number, desde:number, hasta:number, notional:number, lado:string}|null}
 */
export function mayorPool(filas, precio, banda = 0.05, ancho = 0.003) {
  if (!precio) return null;
  let mejor = null;
  for (const lado of ['long', 'short']) {
    const f = (filas || [])
      .filter((n) => n.lado === lado && n.valor > 0 && sigueVivo(n, precio)
        && Math.abs(n.precio - precio) / precio <= banda)
      .sort((a, b) => a.precio - b.precio);
    let j = 0;
    let suma = 0;
    for (let i = 0; i < f.length; i += 1) {
      suma += f[i].valor;
      while (f[i].precio - f[j].precio > ancho * precio) {
        suma -= f[j].valor;
        j += 1;
      }
      if (!mejor || suma > mejor.notional) {
        let pw = 0;
        for (let k = j; k <= i; k += 1) pw += f[k].precio * f[k].valor;
        mejor = { precio: pw / suma, desde: f[j].precio, hasta: f[i].precio, notional: suma, lado };
      }
    }
  }
  return mejor;
}

/**
 * Las zonas de liquidez de un lado: ventanas de `ancho` (fracción del precio) que no se
 * pisan, de mayor a menor liquidez. Un muro de varias filas contiguas es UNA zona.
 * Sólo cuenta lo vivo (long debajo del precio, short encima) dentro de `banda`.
 *
 * @returns {Array<{lado, desde, hasta, borde, notional, niveles:string[]}>}
 */
export function zonasDeLiquidez(filas, precio, { banda = 0.05, ancho = 0.005 } = {}) {
  if (!precio) return [];
  const out = [];
  for (const lado of ['short', 'long']) {
    let resto = (filas || [])
      .filter((n) => n.lado === lado && n.valor > 0 && sigueVivo(n, precio)
        && Math.abs(n.precio - precio) / precio <= banda)
      .sort((a, b) => a.precio - b.precio);
    while (resto.length) {
      let mejor = null;
      let j = 0;
      let suma = 0;
      for (let i = 0; i < resto.length; i += 1) {
        suma += resto[i].valor;
        while (resto[i].precio - resto[j].precio > ancho * precio) { suma -= resto[j].valor; j += 1; }
        if (!mejor || suma > mejor.suma) mejor = { suma, a: j, b: i };
      }
      const seg = resto.slice(mejor.a, mejor.b + 1);
      const desde = seg[0].precio;
      const hasta = seg[seg.length - 1].precio;
      const porTier = {};
      for (const n of seg) for (const [t, v] of Object.entries(n.porTier || {})) porTier[t] = (porTier[t] || 0) + v;
      const niveles = Object.entries(porTier).sort((x, y) => y[1] - x[1]).slice(0, 2).map(([t]) => t);
      out.push({ lado, desde, hasta, borde: lado === 'short' ? desde : hasta, notional: mejor.suma, niveles });
      resto = resto.filter((n) => n.precio < desde || n.precio > hasta);
    }
  }
  return out;
}

/** Qué fracción de la mayor zona de ±5% tiene que tener una zona para ser "relevante". */
export const FRAC_RELEVANTE = 0.35;

/**
 * La pared cercana RELEVANTE: la zona más próxima al precio que importa de verdad.
 *
 * No alcanza con estar cerca: una zona a 0,3% con 1M no mueve nada si a 1,4% hay 17M.
 * Relevante = su liquidez es al menos `frac` de la de la MAYOR zona dentro de ±`banda`
 * (la misma referencia de la tarjeta "Mayor pool ±5%"). Entre las relevantes gana la
 * más cercana al precio, de cualquiera de los dos lados, medida por su borde cercano
 * (donde el precio la encuentra primero). Sin zonas devuelve null.
 */
export function paredRelevante(filas, precio, { frac = FRAC_RELEVANTE, banda = 0.05, ancho = 0.005 } = {}) {
  const zonas = zonasDeLiquidez(filas, precio, { banda, ancho });
  if (!zonas.length) return null;
  const mayor = Math.max(...zonas.map((z) => z.notional));
  if (!(mayor > 0)) return null;
  const relevantes = zonas.filter((z) => z.notional >= frac * mayor);
  relevantes.sort((a, b) => Math.abs(a.borde - precio) - Math.abs(b.borde - precio));
  const z = relevantes[0];
  return {
    precio: z.borde, desde: z.desde, hasta: z.hasta, notional: z.notional,
    niveles: z.niveles, esPared: true, arriba: z.lado === 'short', lado: z.lado,
    fraccionDelMayor: z.notional / mayor,
  };
}
