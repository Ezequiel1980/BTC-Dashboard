/**
 * Señales de ciclo y clasificación de régimen.
 *
 * Portado desde btc_cycle/index.html SIN cambiar la lógica: son reglas
 * calibradas contra datos reales (ver MAYER_BAND) y ya tuvieron una ronda de
 * corrección de bugs importantes. Sacarlas del HTML a un módulo propio las
 * hace testeables y deja el componente sólo con el render.
 */

export const REGIMES = {
  R1: 'Capitulación / Acumulación',
  R2: 'Alcista · Alta liquidez',
  R3: 'Distribución / Sobre-apalancado',
  R4: 'Bearish / Contracción',
};

/**
 * Banda de histéresis alrededor de Mayer = 1.
 *
 * Medido sobre 801 días reales de BTC: el umbral duro en 1.0 se cruza 28
 * veces (una por mes). Con ±5% baja a 7 cruces (una cada ~114 días).
 * Ampliar a ±8% no mejora nada (también 7), así que 5% es donde deja de
 * pagar. Dentro de la banda se conserva la tendencia previa.
 */
export const MAYER_BAND = 0.05;
export const NUPL_CONSTRUCTIVO = 0.25;

/** Señales de suelo macro. [etiqueta, activa, valor mostrado] */
export function floorSignals(s) {
  return [
    ['MVRV Z-Score < 0', s.z != null && s.z < 0, s.z?.toFixed(2)],
    ['NUPL < 0 (Capitulación)', s.nupl != null && s.nupl < 0, s.nupl?.toFixed(2)],
    ['Mayer Multiple < 0,8', s.mayer != null && s.mayer < 0.8, s.mayer?.toFixed(2)],
    ['Precio < Realized Price', s.rpDist != null && s.rpDist < 0, s.rpDist != null ? `${s.rpDist.toFixed(1)}%` : null],
    ['Puell Multiple < 0,5', s.puell != null && s.puell < 0.5, s.puell?.toFixed(2)],
    ['Hash Ribbon: cruce de recuperación', s.hashState === 'cross', s.hashState],
    ['Funding negativo', s.fund != null && s.fund < 0, s.fund != null ? `${s.fund.toFixed(4)}%` : null],
    ['Fear & Greed < 20', s.fg != null && s.fg < 20, s.fg],
  ];
}

/** Señales de techo parabólico. */
export function topSignals(s) {
  return [
    ['MVRV Z-Score > 3,5', s.z != null && s.z > 3.5, s.z?.toFixed(2)],
    ['NUPL > 0,75 (Euforia)', s.nupl != null && s.nupl > 0.75, s.nupl?.toFixed(2)],
    ['Mayer Multiple > 2,4', s.mayer != null && s.mayer > 2.4, s.mayer?.toFixed(2)],
    ['Puell Multiple > 2,2', s.puell != null && s.puell > 2.2, s.puell?.toFixed(2)],
    ['Funding > +0,05%/8h', s.fund != null && s.fund > 0.05, s.fund != null ? `${s.fund.toFixed(4)}%` : null],
    ['OI/MC Binance > 1,2%', s.oiPct != null && s.oiPct > 1.2, s.oiPct != null ? `${s.oiPct.toFixed(2)}%` : null],
    ['RSI semanal > 80', s.rsi != null && s.rsi > 80, s.rsi?.toFixed(1)],
    ['Fear & Greed > 85', s.fg != null && s.fg > 85, s.fg],
  ];
}

/**
 * Clasifica el régimen de ciclo.
 *
 * Tres defectos ya corregidos que NO hay que reintroducir:
 *
 * 1. R2 era el valor por defecto Y el destino del `else` final: "no pude
 *    clasificar" se renderizaba como "Alcista · Alta liquidez". El peor modo
 *    de falla posible, porque falla hacia una afirmación alcista con cara de
 *    certeza. Ahora hay un INDETERMINADO explícito (reg: null) y ningún
 *    camino cae en un régimen por descarte.
 * 2. El umbral de tendencia era duro en Mayer = 1.0, sin histéresis.
 * 3. Los drivers (Mayer y NUPL) no se mostraban, así que el cambio de
 *    régimen parecía salir de la nada.
 * 4. (2026-11-14) La tendencia era el precio DIARIO contra la SMA200 ±5%, guardada en localStorage: cualquier rebote de
 *    6% sobre una SMA200 que venía cayendo pasaba a "R2 · Alcista" (20/08/2026, 73k) y la caída siguiente volvía a R4
 *    (13/11). Además cada navegador tenía su propia "tendencia previa". Ahora la tendencia de fondo la calcula el
 *    colector desde el historial (`market.fondo`: cierre semanal, pendiente de la SMA200 y 4 cierres de confirmación),
 *    igual para todos. La histéresis local queda sólo como respaldo si ese dato falta.
 */
export function classifyRegime(ns, nt, mayer, nupl, prev, fondo = null) {
  // Falta de dato no es un régimen.
  const faltan = [];
  if (mayer == null) faltan.push('Mayer (Binance)');
  if (nupl == null) faltan.push('NUPL (on-chain)');
  if (faltan.length) {
    return { reg: null, trend: prev?.trend ?? null, note: `sin datos para clasificar, falta ${faltan.join(' y ')}.` };
  }

  let trend;
  if (fondo?.estado) {
    trend = fondo.estado;
  } else {
    // Respaldo (data.json viejo sin `fondo`): histéresis local, la regla anterior.
    trend = prev?.trend ?? null;
    if (mayer > 1 + MAYER_BAND) trend = 'up';
    else if (mayer < 1 - MAYER_BAND) trend = 'down';
  }

  if (ns >= 4) return { reg: 'R1', trend, note: `${ns} señales de suelo activas → acumulación macro.` };
  if (nt >= 4) return { reg: 'R3', trend, note: `${nt} señales de techo activas → distribución obligatoria.` };

  if (trend === null) {
    return { reg: null, trend, note: `Mayer ${mayer.toFixed(2)} está en la banda neutra y no hay tendencia previa guardada.` };
  }

  if (trend === 'down') {
    return ns >= 2
      ? { reg: 'R1', trend, note: `Bajo la SMA200 con ${ns} señales de suelo apareciendo → transición R4→R1.` }
      : { reg: 'R4', trend, note: fondo?.estado
          ? `Tendencia de fondo bajista y ${ns} señal(es) de suelo (hacen falta 2 para pasar a R1) → contracción.`
          : 'Bajo la SMA200 sin señales de suelo suficientes → contracción.' };
  }

  // trend === 'up'
  if (nupl > NUPL_CONSTRUCTIVO) {
    return { reg: 'R2', trend, note: fondo?.estado
      ? `Tendencia de fondo alcista con NUPL ${nupl.toFixed(2)} constructivo (> ${NUPL_CONSTRUCTIVO}).`
      : `Sobre la SMA200 (Mayer ${mayer.toFixed(2)}) con NUPL ${nupl.toFixed(2)} constructivo.` };
  }

  // Este es exactamente el caso que antes se colaba a R2 por el `else` final.
  return {
    reg: null,
    trend,
    note:
      `tendencia sobre la SMA200 (Mayer ${mayer.toFixed(2)}) pero NUPL ${nupl.toFixed(2)} no acompaña ` +
      `(hace falta >${NUPL_CONSTRUCTIVO}). Alcista sin confirmación on-chain.`,
  };
}

/** Aplana el data.json de btc_cycle a los campos que consumen las señales. */
export function toSignalInput(d) {
  const m = d?.market ?? {};
  const oc = d?.onchain ?? {};
  const f = d?.futures ?? {};
  return {
    z: oc.z,
    nupl: oc.nupl,
    mayer: m.mayer,
    fondo: m.fondo ?? null,
    rpDist: m.price != null && oc.realizedPrice ? (m.price / oc.realizedPrice - 1) * 100 : null,
    puell: oc.puell,
    hashState: oc.hashState,
    fund: f.fundingPct,
    fg: d?.fng?.value,
    oiPct: f.oiPctOfMc,
    rsi: m.rsi,
  };
}

const STORAGE_KEY = 'btcCycleRegime';

/** El régimen previo se persiste porque la histéresis lo necesita entre cargas. */
export function loadPrevRegime() {
  try {
    return JSON.parse(localStorage.getItem(STORAGE_KEY) || 'null');
  } catch {
    return null;
  }
}

/**
 * La explicación de la tendencia de fondo, en palabras: desde cuándo, qué la confirmó y si está en revisión.
 * Devuelve { linea, revision } (revision: texto o null).
 */
export function explicarFondo(fondo, fmtFecha = (x) => x) {
  if (!fondo?.estado) return null;
  const nombre = fondo.estado === 'up' ? 'alcista' : 'bajista';
  const linea =
    `Tendencia de fondo ${nombre} desde el ${fmtFecha(fondo.desde)} (BTC ${fondo.precio_desde?.toLocaleString('es-AR')}), ` +
    `confirmada con ${fondo.reglas}.`;
  const r = fondo.revision;
  const hoy = fondo.hoy || {};
  let revision = null;
  const contraHoy = (fondo.estado === 'up' && hoy.mayer < 0.95) || (fondo.estado === 'down' && hoy.mayer > 1.05);
  if (r || contraHoy) {
    const hacia = fondo.estado === 'up' ? 'R4 (bajista)' : 'R2 (alcista)';
    const lado = fondo.estado === 'up' ? 'bajo' : 'sobre';
    const pendiente = fondo.estado === 'up' ? 'empiece a bajar' : 'empiece a subir';
    const pendienteOk = fondo.estado === 'up' ? hoy.sma_sube === false : hoy.sma_sube === true;
    revision =
      `En revisión: hoy el precio está ${Math.abs((hoy.mayer - 1) * 100).toFixed(0)}% ${lado} la SMA200` +
      (r ? `, con ${r.cierres_precio} cierre(s) semanal(es) seguido(s) así` : ' (todavía sin cierre semanal que lo confirme)') +
      `. Pasa a ${hacia} cuando la SMA200 ${pendiente}${pendienteOk ? ' (ya lo hace)' : ' (todavía no)'} y haya ` +
      `${r?.necesarios ?? 4} cierres semanales seguidos ${lado} la banda` +
      (r?.confirmados ? ` — van ${r.confirmados}.` : '.');
  }
  return { linea, revision };
}

/**
 * La estructura de precio (máximos y mínimos semanales), en palabras. Es una línea aparte de la tendencia de fondo:
 * no alimenta el régimen y puede discrepar con ella (cierra al romperse el último pivote, no por la SMA200).
 * Devuelve { actual, linea } o null si el servidor no la mandó.
 */
export function explicarEstructura(est, fmtFecha = (x) => x) {
  if (!est?.estado) return null;
  const baja = est.estado === 'down';
  const lado = baja ? 'por debajo' : 'por encima';
  const nivel = est.nivel_roto?.precio?.toLocaleString('es-AR');
  return {
    actual: baja ? 'bajista' : 'alcista',
    linea:
      `Desde el ${fmtFecha(est.desde)} un cierre semanal quedó ${lado} del último ${baja ? 'mínimo' : 'máximo'} relevante ` +
      `(${nivel}) y rompió la estructura. Pasa a ${baja ? 'alcista' : 'bajista'} si un cierre semanal rompe ` +
      `${baja ? `por encima el último máximo (${est.ultimo_maximo?.precio?.toLocaleString('es-AR')})` : `por debajo el último mínimo (${est.ultimo_minimo?.precio?.toLocaleString('es-AR')})`}. ` +
      `Confirma tarde y cambia de lado más que la tendencia de fondo.`,
  };
}

export function savePrevRegime(v) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(v));
  } catch {
    /* sin persistencia se pierde la histéresis, no la app */
  }
}
