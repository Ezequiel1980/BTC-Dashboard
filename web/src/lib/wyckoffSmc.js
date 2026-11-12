/**
 * wyckoffSmc.js — estructura de mercado y Wyckoff sobre las velas del gráfico.
 *
 * Es un PORT de `wyckoff_smc.py` (preregistro: Fase 10 de
 * docs/INVESTIGACION_ESTRATEGIAS.md). Tiene que dar EXACTAMENTE los mismos
 * eventos: `test-wyckoff.mjs` los compara contra los que calcula Python sobre
 * velas reales. Si se cambia un parámetro acá sin cambiarlo allá, ese test falla.
 *
 * AYUDA VISUAL, NO UNA SEÑAL. Medido sobre 7 años de BTC y ETH, ni el spring ni el
 * upthrust ni los BOS/CHoCH predijeron nada (Fase 10). Se dibujan para leer el
 * gráfico, y la leyenda lo dice.
 *
 * Todo se decide con velas CERRADAS: cada evento lleva el índice de la vela en
 * cuyo cierre se conoce. La última vela del arreglo puede estar viva: los
 * eventos que se apoyan en ella se ven recién cuando cierra.
 */

export const PARAMS = {
  N_PIVOTE: 3,
  VENTANA: 40,
  ALTURA_MAX_ATR: 6.0,
  TOQUE: 0.15,
  TOQUES_MIN: 2,
  SEPARACION_TOQUES: 3,
  PENETRACION_ATR: 0.1,
  ATR_PERIODO: 14,
  SEPARACION_EVENTOS: 24,
};

/** ATR simple (media del rango verdadero); el valor de la vela i usa hasta i. */
export function atr(h, l, c, periodo = PARAMS.ATR_PERIODO) {
  const n = h.length;
  const tr = new Array(n);
  tr[0] = h[0] - l[0];
  for (let i = 1; i < n; i += 1) {
    tr[i] = Math.max(h[i] - l[i], Math.abs(h[i] - c[i - 1]), Math.abs(l[i] - c[i - 1]));
  }
  const out = new Array(n).fill(NaN);
  if (n >= periodo) {
    const cs = new Array(n);
    let acc = 0;
    for (let i = 0; i < n; i += 1) { acc += tr[i]; cs[i] = acc; }
    for (let i = periodo - 1; i < n; i += 1) {
      out[i] = (cs[i] - (i >= periodo ? cs[i - periodo] : 0)) / periodo;
    }
  }
  return out;
}

/**
 * BOS y CHoCH por cierre más allá del último pivote conocido. La tendencia
 * arranca sin definir: la primera ruptura la fija y no cuenta como evento.
 * Cada evento: { i, tipo, nivel, iNivel } (el pivote roto y su vela).
 */
export function eventosEstructura(h, l, c, n = PARAMS.N_PIVOTE) {
  let sh = null; let shI = -1;
  let sl = null; let slI = -1;
  let tendencia = null;
  const out = [];
  for (let t = 0; t < c.length; t += 1) {
    const p = t - n;
    if (p >= n) {
      let mh = -Infinity; let cuentaH = 0;
      let ml = Infinity; let cuentaL = 0;
      for (let k = p - n; k <= p + n; k += 1) {
        if (h[k] > mh) mh = h[k];
        if (l[k] < ml) ml = l[k];
      }
      for (let k = p - n; k <= p + n; k += 1) {
        if (h[k] === h[p]) cuentaH += 1;
        if (l[k] === l[p]) cuentaL += 1;
      }
      if (h[p] === mh && cuentaH === 1) { sh = h[p]; shI = p; }
      if (l[p] === ml && cuentaL === 1) { sl = l[p]; slI = p; }
    }
    if (sh !== null && c[t] > sh) {
      if (tendencia !== null) {
        out.push({ i: t, tipo: tendencia === 'up' ? 'BOS_UP' : 'CHOCH_UP', nivel: sh, iNivel: shI });
      }
      tendencia = 'up';
      sh = null;
    } else if (sl !== null && c[t] < sl) {
      if (tendencia !== null) {
        out.push({ i: t, tipo: tendencia === 'down' ? 'BOS_DOWN' : 'CHOCH_DOWN', nivel: sl, iNivel: slI });
      }
      tendencia = 'down';
      sl = null;
    }
  }
  return out;
}

function toques(serie, umbral, haciaArriba) {
  let cuenta = 0;
  let previo = null;
  for (let k = 0; k < serie.length; k += 1) {
    const toca = haciaArriba ? serie[k] >= umbral : serie[k] <= umbral;
    if (!toca) continue;
    if (previo === null || k - previo >= PARAMS.SEPARACION_TOQUES) cuenta += 1;
    previo = k;
  }
  return cuenta;
}

/** El rango de las VENTANA velas anteriores a t (t no entra), o null. */
export function rangoPrevio(h, l, a, t) {
  const { VENTANA, ATR_PERIODO, ALTURA_MAX_ATR, TOQUE, TOQUES_MIN } = PARAMS;
  if (t < VENTANA + ATR_PERIODO) return null;
  const hh = h.slice(t - VENTANA, t);
  const ll = l.slice(t - VENTANA, t);
  let techo = -Infinity; let piso = Infinity;
  for (let k = 0; k < VENTANA; k += 1) {
    if (hh[k] > techo) techo = hh[k];
    if (ll[k] < piso) piso = ll[k];
  }
  const altura = techo - piso;
  const atrT = a[t - 1];
  if (!(atrT > 0) || altura <= 0 || altura > ALTURA_MAX_ATR * atrT) return null;
  if (toques(hh, techo - TOQUE * altura, true) < TOQUES_MIN) return null;
  if (toques(ll, piso + TOQUE * altura, false) < TOQUES_MIN) return null;
  return { techo, piso, atr: atrT };
}

/** Spring: perfora el piso del rango en >= 0,1 ATR y cierra adentro. Upthrust: simétrico. */
export function eventosWyckoff(h, l, c) {
  const a = atr(h, l, c);
  const out = [];
  for (let t = PARAMS.VENTANA + PARAMS.ATR_PERIODO; t < c.length; t += 1) {
    const r = rangoPrevio(h, l, a, t);
    if (r === null) continue;
    const pen = PARAMS.PENETRACION_ATR * r.atr;
    if (l[t] < r.piso - pen && r.piso < c[t] && c[t] < r.techo) {
      out.push({ i: t, tipo: 'SPRING', ...r });
    } else if (h[t] > r.techo + pen && r.piso < c[t] && c[t] < r.techo) {
      out.push({ i: t, tipo: 'UPTHRUST', ...r });
    }
  }
  return out;
}

/** Descarta los eventos a menos de `sep` velas del último aceptado. */
export function espaciar(eventos, sep = PARAMS.SEPARACION_EVENTOS) {
  const out = [];
  let ultimo = null;
  for (const e of [...eventos].sort((x, y) => x.i - y.i)) {
    if (ultimo === null || e.i - ultimo >= sep) { out.push(e); ultimo = e.i; }
  }
  return out;
}

/** Huecos de 3 velas (FVG) que el precio no cubrió todavía. Sólo para dibujar. */
export function fvgsAbiertos(h, l, a, maxCantidad = 6) {
  const abiertos = [];
  for (let i = 2; i < h.length; i += 1) {
    const tam = (l[i] - h[i - 2] > 0) ? l[i] - h[i - 2] : (l[i - 2] - h[i] > 0 ? l[i - 2] - h[i] : 0);
    if (!tam || !(a[i] > 0) || tam < 0.3 * a[i]) continue;
    const alcista = l[i] > h[i - 2];
    const piso = alcista ? h[i - 2] : h[i];
    const techo = alcista ? l[i] : l[i - 2];
    const medio = (piso + techo) / 2;
    let cubierto = false;
    for (let k = i + 1; k < h.length; k += 1) {
      if (alcista ? l[k] <= medio : h[k] >= medio) { cubierto = true; break; }
    }
    if (!cubierto) abiertos.push({ i, alcista, piso, techo });
  }
  return abiertos.slice(-maxCantidad);
}

/**
 * Todo lo que se dibuja, sobre las velas del gráfico.
 * @param {Array<{time:number, open:number, high:number, low:number, close:number}>} velas
 * @param {{ maxVelas?: number }} [op]
 */
export function analizar(velas, { maxVelas = 600 } = {}) {
  const vacio = { estructura: [], wyckoff: [], rangos: [], fvgs: [], rangoActual: null };
  if (!velas || velas.length < PARAMS.VENTANA + PARAMS.ATR_PERIODO + 5) return vacio;
  const inicio = Math.max(0, velas.length - maxVelas);
  const sub = velas.slice(inicio);
  const h = sub.map((v) => v.high);
  const l = sub.map((v) => v.low);
  const c = sub.map((v) => v.close);
  const a = atr(h, l, c);
  const t = (i) => sub[i].time;

  // Sólo los últimos: más que eso es una pared de líneas.
  const estructura = eventosEstructura(h, l, c)
    .slice(-14)
    .map((e) => ({ ...e, time: t(e.i), timeNivel: t(e.iNivel) }));

  const wyckoff = espaciar(eventosWyckoff(h, l, c));
  const rangos = wyckoff.map((e) => {
    const ini = e.i - PARAMS.VENTANA;
    const previo = ini - PARAMS.VENTANA >= 0 ? c[ini - 1] - c[ini - PARAMS.VENTANA] : 0;
    const umbral = 2 * (a[ini] || e.atr);
    return {
      desde: t(ini), hasta: t(e.i), piso: e.piso, techo: e.techo,
      contexto: previo < -umbral ? 'acumulación' : previo > umbral ? 'distribución' : 'rango',
    };
  });
  const r = rangoPrevio(h, l, a, h.length - 1);   // el rango que termina en la última vela cerrada
  const rangoActual = r
    ? { desde: t(h.length - 1 - PARAMS.VENTANA), hasta: t(h.length - 1), piso: r.piso, techo: r.techo, contexto: 'rango' }
    : null;

  return {
    estructura,
    wyckoff: wyckoff.map((e) => ({ ...e, time: t(e.i), precio: e.tipo === 'SPRING' ? e.piso : e.techo })),
    rangos,
    fvgs: fvgsAbiertos(h, l, a).map((f) => ({ ...f, time: t(f.i) })),
    rangoActual,
  };
}
