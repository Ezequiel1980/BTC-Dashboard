// Mapa avanzado: lo que le faltaba al Mapa Simple (ventana de rango arbitraria y exportar) y los controles persistentes del mapa de calor.
// Todo es VISTA sobre lo que el modelo ya calculó: nada acá recalcula liquidez ni toca el modelo.

import { TIERS, armarMapa } from './mapaSimple.js';

// ───────────── Mapa Simple: de niveles del modelo a barras, con ventana y exportación ─────────────

/** El perfil del modelo por eventos (`perfilDesde`) a una lista plana [{precio, tier, valor}] en USD, que es lo que arma las barras. */
export function nivelesDesdePerfil(perfil) {
  const out = [];
  for (const n of perfil?.niveles ?? []) {
    for (const tier of TIERS) {
      const v = n.porTier?.[tier];
      if (v > 0 && Number.isFinite(n.precio)) out.push({ precio: n.precio, tier, valor: v });
    }
  }
  return out;
}

/**
 * Las barras en una VENTANA arbitraria [desdePct, hastaPct] respecto del precio (p. ej. -4 a +12). Los acumulados se calculan SIEMPRE desde el precio
 * hacia afuera sobre todo el rango (si no, una ventana que no incluyera la zona cercana mostraría acumulados que arrancan de cero en el borde, que
 * es mentira): después se recorta. `maxPct` es el rango total sobre el que se calcula (por defecto el más lejano de los dos bordes).
 */
export function ventanaDeMapa(niveles, precio, desdePct, hastaPct, { nBarras = 120, tiers = TIERS, maxPct = null } = {}) {
  if (!(precio > 0)) return null;
  const lo = Math.min(desdePct, hastaPct);
  const hi = Math.max(desdePct, hastaPct);
  if (!(hi > lo)) return null;
  const rango = Math.max(maxPct ?? 0, Math.abs(lo), Math.abs(hi), 0.5);
  const m = armarMapa(niveles, precio, rango, nBarras, tiers);
  const pLo = precio * (1 + lo / 100);
  const pHi = precio * (1 + hi / 100);
  const barras = m.barras.filter((b) => b.x1 > pLo && b.x0 < pHi);
  const cumAbajo = m.cumAbajo.filter((p) => p.precio >= pLo && p.precio <= pHi);
  const cumArriba = m.cumArriba.filter((p) => p.precio >= pLo && p.precio <= pHi);
  return {
    precio, desdePct: lo, hastaPct: hi, barras, cumAbajo, cumArriba,
    maxBarra: Math.max(0, ...barras.map((b) => b.total)),
    lo: barras.length ? barras[0].x0 : pLo, hi: barras.length ? barras[barras.length - 1].x1 : pHi,
    totalAbajo: m.totalAbajo, totalArriba: m.totalArriba,
  };
}

const f = (v, d = 2) => (Number.isFinite(v) ? Number(v.toFixed(d)) : '');

/** CSV de lo que se está viendo: una fila por barra, con cada apalancamiento y el acumulado desde el precio (hacia abajo o hacia arriba según el lado). */
export function csvDeVentana(v, { simbolo = '' } = {}) {
  if (!v) return '';
  const cum = new Map();
  for (const p of v.cumAbajo) cum.set(p.precio, ['abajo', p.valor]);
  for (const p of v.cumArriba) cum.set(p.precio, ['arriba', p.valor]);
  const filas = [['simbolo', 'precio_desde', 'precio_hasta', 'centro', 'distancia_pct', ...TIERS.map((t) => `${t}_usd`), 'total_usd', 'lado', 'acumulado_usd'].join(',')];
  for (const b of v.barras) {
    const [lado, acum] = cum.get(b.centro) ?? ['', ''];
    filas.push([simbolo, f(b.x0, 6), f(b.x1, 6), f(b.centro, 6), f((b.centro / v.precio - 1) * 100, 3), ...TIERS.map((t) => f(b.porTier[t], 0)), f(b.total, 0), lado, f(acum, 0)].join(','));
  }
  return filas.join('\n') + '\n';
}

/** Lo mismo como JSON, con el contexto necesario para interpretarlo después (precio, ventana, unidad). */
export function jsonDeVentana(v, { simbolo = '', generado = null } = {}) {
  if (!v) return '';
  return JSON.stringify({
    simbolo, generado_at: generado, unidad: 'USD estimados por el modelo (no contratos)', precio: v.precio,
    ventana_pct: [v.desdePct, v.hastaPct], total_abajo_usd: Math.round(v.totalAbajo), total_arriba_usd: Math.round(v.totalArriba),
    barras: v.barras.map((b) => ({ desde: b.x0, hasta: b.x1, por_apalancamiento: b.porTier, total: b.total })),
  }, null, 1);
}

// ───────────── Mapa de calor: filtros de vista ─────────────

/** Cuántas celdas hay en total (lo que el dibujo tiene que recorrer en cada cuadro). */
export function contarCeldas(mapa) {
  return Object.values(mapa?.porNivel ?? {}).reduce((s, l) => s + l.length, 0);
}

/**
 * Liquidez mínima por celda, en USD: las celdas con menos que eso no se dibujan. Devuelve un mapa NUEVO (el original no se toca) y cuántas se quitaron.
 * Sólo VISTA: no cambia el modelo ni los umbrales de color.
 */
export function filtrarPorLiquidezMinima(mapa, minUsd) {
  if (!mapa || !(minUsd > 0)) return { mapa, quitadas: 0 };
  let quitadas = 0;
  const porNivel = {};
  for (const [lev, celdas] of Object.entries(mapa.porNivel)) {
    porNivel[lev] = celdas.filter((c) => {
      if (c.v >= minUsd) return true;
      quitadas += 1;
      return false;
    });
  }
  const vacio = Object.values(porNivel).every((l) => !l.length);
  return { mapa: vacio ? { ...mapa, porNivel: {} } : { ...mapa, porNivel }, quitadas };
}

/** Por encima de esto, dibujar cada cuadro empieza a costar: se avisa (y se sugiere agrupar más o subir la liquidez mínima). */
export const LIMITE_CELDAS = 60_000;

// ───────────── disposiciones guardadas ─────────────

export const CONFIG_POR_DEFECTO = {
  simbolo: 'BTCUSDT', tf: '1h', niveles: [...TIERS], lados: ['long', 'short'], fusion: 1, minUsd: 0, edadHoras: 0, umbralQ: 0.5, opacidad: 1, escala: 'abs',
};
const TFS = ['5m', '15m', '1h', '4h'];
const ESCALAS = ['abs', 'apal', 'global'];
const FUSIONES = [1, 2, 3, 4, 6, 8];

const num = (v, lo, hi, d) => (Number.isFinite(Number(v)) && v !== null && v !== '' ? Math.min(hi, Math.max(lo, Number(v))) : d);

/**
 * Una configuración (de localStorage, de un archivo viejo, a medio escribir...) a una VÁLIDA: lo que no tiene sentido vuelve a su valor por defecto y
 * nunca se lanza. Así una disposición guardada con una versión anterior de la página no la rompe.
 */
export function normalizarConfig(cfg) {
  const c = cfg && typeof cfg === 'object' ? cfg : {};
  const d = CONFIG_POR_DEFECTO;
  const niveles = Array.isArray(c.niveles) ? TIERS.filter((t) => c.niveles.includes(t)) : [];
  const lados = Array.isArray(c.lados) ? ['long', 'short'].filter((l) => c.lados.includes(l)) : [];
  return {
    simbolo: typeof c.simbolo === 'string' && /^[A-Z0-9]{3,20}$/.test(c.simbolo) ? c.simbolo : d.simbolo,
    tf: TFS.includes(c.tf) ? c.tf : d.tf,
    niveles: niveles.length ? niveles : [...d.niveles],
    lados: lados.length ? lados : [...d.lados],
    fusion: FUSIONES.includes(Number(c.fusion)) ? Number(c.fusion) : d.fusion,
    minUsd: num(c.minUsd, 0, 1e9, d.minUsd),
    edadHoras: num(c.edadHoras, 0, 24 * 30, d.edadHoras),
    umbralQ: num(c.umbralQ, 0, 0.95, d.umbralQ),
    opacidad: num(c.opacidad, 0.1, 1, d.opacidad),
    escala: ESCALAS.includes(c.escala) ? c.escala : d.escala,
  };
}

const CLAVE_PRESETS = 'liq.mapaAvanzado.disposiciones.v1';
const CLAVE_ULTIMA = 'liq.mapaAvanzado.ultima.v1';

function leer(storage, clave, vacio) {
  try {
    const crudo = storage?.getItem(clave);
    return crudo ? JSON.parse(crudo) : vacio;
  } catch {
    return vacio;
  }
}

function escribir(storage, clave, valor) {
  try {
    storage?.setItem(clave, JSON.stringify(valor));
    return true;
  } catch {
    return false;                                   // sin almacenamiento (modo privado, cuota): la página funciona igual, sólo no recuerda
  }
}

/** Disposiciones guardadas: { nombre: config }. Las inválidas se normalizan; lo que no es un objeto se descarta. */
export function cargarDisposiciones(storage) {
  const crudo = leer(storage, CLAVE_PRESETS, {});
  const out = {};
  if (crudo && typeof crudo === 'object' && !Array.isArray(crudo)) {
    for (const [nombre, cfg] of Object.entries(crudo)) if (cfg && typeof cfg === 'object') out[String(nombre).slice(0, 40)] = normalizarConfig(cfg);
  }
  return out;
}

export function guardarDisposicion(storage, nombre, cfg) {
  const n = String(nombre ?? '').trim().slice(0, 40);
  if (!n) return { ok: false, motivo: 'poné un nombre' };
  const todas = cargarDisposiciones(storage);
  todas[n] = normalizarConfig(cfg);
  return escribir(storage, CLAVE_PRESETS, todas) ? { ok: true, disposiciones: todas } : { ok: false, motivo: 'el navegador no deja guardar' };
}

export function borrarDisposicion(storage, nombre) {
  const todas = cargarDisposiciones(storage);
  delete todas[nombre];
  escribir(storage, CLAVE_PRESETS, todas);
  return todas;
}

export const cargarUltima = (storage) => normalizarConfig(leer(storage, CLAVE_ULTIMA, null));
export const guardarUltima = (storage, cfg) => escribir(storage, CLAVE_ULTIMA, normalizarConfig(cfg));
