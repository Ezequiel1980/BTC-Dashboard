/**
 * Datos del "mapa de liquidaciones simple": barras apiladas por nivel de precio y por apalancamiento, más las dos curvas acumuladas
 * (hacia abajo desde el precio, en rojo, y hacia arriba, en verde).
 *
 * Es sólo una vista de lo que el modelo ya calculó: no recalcula nada. Las barras muestran la IMPORTANCIA RELATIVA de cada zona, no un
 * número exacto de contratos.
 */

export const TIERS = ['x10', 'x25', 'x50', 'x100'];

/**
 * Junta los niveles de las dos fuentes posibles en una lista plana [{precio, tier, valor}] en USD:
 *  - `porTier` del modelo por eventos ({x10: {niveles: [{precio, valor}]}}), que ya viene en USD;
 *  - `pools` del collector ({x10: [{price, volume}]}), cuyo volumen es del activo: se pasa a USD con el precio.
 */
export function nivelesPlanos({ porTier = null, pools = null, precio }) {
  const out = [];
  if (porTier) {
    for (const tier of TIERS) {
      for (const n of porTier[tier]?.niveles || []) {
        if (n.valor > 0 && Number.isFinite(n.precio)) out.push({ precio: n.precio, tier, valor: n.valor });
      }
    }
    return { niveles: out, fuente: 'eventos', unidad: 'USD' };
  }
  if (pools) {
    for (const tier of TIERS) {
      for (const p of pools[tier] || []) {
        if (p.volume > 0 && Number.isFinite(p.price)) out.push({ precio: p.price, tier, valor: p.volume * (precio || p.price) });
      }
    }
    return { niveles: out, fuente: 'cohortes', unidad: 'USD (aprox.)' };
  }
  return { niveles: [], fuente: null, unidad: 'USD' };
}

/**
 * Arma las barras. `rangoPct` es la distancia al precio que se muestra a cada lado (10 = ±10%).
 * Devuelve { barras: [{x0, x1, centro, total, porTier}], maxBarra, cumAbajo: [{precio, valor}], cumArriba: [...], totalAbajo, totalArriba, lo, hi }.
 */
export function armarMapa(niveles, precio, rangoPct = 10, nBarras = 120, tiersVisibles = TIERS) {
  // Rejilla FIJA: el ancho de barra es un valor "redondo" (1, 2, 2,5, 5 × 10^n) y los bordes son múltiplos de ese ancho, no del precio actual.
  // Antes los bordes se movían con cada tick de precio y los niveles saltaban de una barra a la vecina (el gráfico "temblaba").
  const ancho = pasoRedondo(((2 * precio * rangoPct) / 100 / nBarras) * (1 + 1e-9));
  const EPS = 1e-9;   // el ruido de coma flotante (100 × 0,9 = 90,00000000000001) no debe sumar una barra
  const lo = Math.floor((precio * (1 - rangoPct / 100)) / ancho + EPS) * ancho;
  const hi = Math.ceil((precio * (1 + rangoPct / 100)) / ancho - EPS) * ancho;
  nBarras = Math.round((hi - lo) / ancho);
  const barras = Array.from({ length: nBarras }, (_, i) => ({
    x0: lo + i * ancho, x1: lo + (i + 1) * ancho, centro: lo + (i + 0.5) * ancho, total: 0, porTier: { x10: 0, x25: 0, x50: 0, x100: 0 },
  }));
  for (const n of niveles) {
    if (!tiersVisibles.includes(n.tier) || n.precio < lo || n.precio >= hi) continue;
    const i = Math.min(nBarras - 1, Math.floor((n.precio - lo) / ancho));
    barras[i].porTier[n.tier] += n.valor;
    barras[i].total += n.valor;
  }
  const maxBarra = Math.max(0, ...barras.map((b) => b.total));

  // Acumulado hacia abajo: desde el precio hacia la izquierda (longs que se liquidan si cae). Hacia arriba: shorts que se liquidan si sube.
  const abajo = barras.filter((b) => b.centro <= precio);
  const arriba = barras.filter((b) => b.centro > precio);
  let acc = 0;
  const cumAbajo = [];
  for (let i = abajo.length - 1; i >= 0; i--) {
    acc += abajo[i].total;
    cumAbajo.unshift({ precio: abajo[i].centro, valor: acc });
  }
  const totalAbajo = acc;
  acc = 0;
  const cumArriba = arriba.map((b) => {
    acc += b.total;
    return { precio: b.centro, valor: acc };
  });
  return { barras, maxBarra, cumAbajo, cumArriba, totalAbajo, totalArriba: acc, lo, hi };
}

/** Redondea un ancho al paso 1/2/2,5/5 × 10^n más cercano hacia abajo (así hay al menos las barras pedidas). */
export function pasoRedondo(v) {
  if (!(v > 0)) return 1;
  const e = 10 ** Math.floor(Math.log10(v));
  const f = v / e;
  return (f >= 5 ? 5 : f >= 2.5 ? 2.5 : f >= 2 ? 2 : 1) * e;
}

/** Un techo "redondo" para un eje: 3,4M -> 4M. */
export function techoRedondo(v) {
  if (!(v > 0)) return 1;
  const e = 10 ** Math.floor(Math.log10(v));
  const f = v / e;
  const paso = f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10;
  return paso * e;
}

export function fmtCorto(v) {
  const a = Math.abs(v);
  if (a >= 1e9) return `${(v / 1e9).toFixed(a >= 1e10 ? 0 : 1)}B`;
  if (a >= 1e6) return `${(v / 1e6).toFixed(a >= 1e7 ? 0 : 1)}M`;
  if (a >= 1e3) return `${(v / 1e3).toFixed(a >= 1e4 ? 0 : 1)}K`;
  return `${Math.round(v)}`;
}
