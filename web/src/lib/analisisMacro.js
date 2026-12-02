// Análisis mensual del contexto macro (lo escribe analisis_macro_mensual.py en /api/analisis-macro.json). Acá sólo se arma lo que la pantalla muestra:
// se valida la forma (para no romper si el archivo viene a medias o nginx devuelve el index.html), se calcula la edad y se elige qué mes mostrar.
// Es un razonamiento sobre el contexto, NO una predicción: la pantalla lo rotula así.

const esTexto = (x) => typeof x === 'string' && x.trim().length > 0;
const lista = (x) => (Array.isArray(x) ? x : []);

/** Un análisis (el `analisis` de un mes) a una forma segura para pintar, o null si no sirve. */
export function normalizarAnalisis(a) {
  if (!a || typeof a !== 'object' || !esTexto(a.resumen)) return null;
  const temas = lista(a.temas).filter((t) => t && esTexto(t.nombre) && esTexto(t.lectura)).map((t) => ({
    nombre: t.nombre, lectura: t.lectura, matiz: esTexto(t.matiz) ? t.matiz : '',
    estado: ['favorable', 'neutral', 'adverso', 'mixto', 'sin-dato'].includes(t.estado) ? t.estado : 'sin-dato',
    evidencia: lista(t.evidencia).filter(esTexto),
  }));
  if (!temas.length) return null;
  return {
    titulo: esTexto(a.titulo) ? a.titulo : 'Contexto del mes', resumen: a.resumen, temas,
    tensiones: lista(a.tensiones).filter(esTexto),
    escenarios: lista(a.escenarios_condicionales).filter((e) => e && esTexto(e.condicion) && esTexto(e.efecto))
      .map((e) => ({ condicion: e.condicion.replace(/^\s*si[\s,:]+/i, ''), efecto: e.efecto.replace(/^\s*entonces[\s,:]+/i, ''), tipo: e.tipo === 'umbral' ? 'umbral' : 'aritmético', limite: esTexto(e.limite) ? e.limite : '' })),
    vigilar: lista(a.que_vigilar).filter((v) => v && esTexto(v.dato)).map((v) => ({ dato: v.dato, porQue: esTexto(v.por_que) ? v.por_que : '', umbral: esTexto(v.umbral) ? v.umbral : '' })),
    limites: lista(a.limites_de_los_datos).filter(esTexto),
  };
}

/** Días enteros entre `iso` y `ahora` (Date). null si la fecha no se puede leer. */
export function edadDias(iso, ahora = new Date()) {
  const t = Date.parse(iso);
  if (!Number.isFinite(t)) return null;
  return Math.max(0, Math.floor((ahora.getTime() - t) / 86400000));
}

/**
 * Del JSON completo, qué se muestra: los meses disponibles (el actual primero) y el estado. `estado`: 'ok' | 'pendiente-clave' | 'error' | 'sin-archivo'.
 * Un mes cuyo análisis no pasa `normalizarAnalisis` se descarta.
 */
export function mesesDisponibles(j, clave = 'mes') {
  if (!j || typeof j !== 'object' || (!('actual' in j) && !('estado' in j))) return { estado: 'sin-archivo', meses: [], error: null };
  const crudos = [j.actual, ...lista(j.anteriores)].filter((x) => x && esTexto(x[clave]));
  const meses = crudos.map((x) => ({
    mes: x[clave], generadoAt: x.generado_at ?? null, datosHasta: x.datos_hasta ?? null, modelo: x.modelo ?? null,
    advertencias: lista(x.advertencias), uso: x.uso ?? null, analisis: normalizarAnalisis(x.analisis),
  })).filter((x) => x.analisis);
  const err = j.ultimo_error && typeof j.ultimo_error === 'object' ? j.ultimo_error : null;
  return { estado: meses.length ? 'ok' : (err?.estado === 'pendiente-clave' || j.estado === 'pendiente-clave' ? 'pendiente-clave' : 'error'), meses, error: err };
}

/** "2026-W49" -> "semana 49 de 2026". */
export function nombreSemana(s) {
  const m = /^(\d{4})-W(\d{2})$/.exec(s ?? '');
  return m && Number(m[2]) >= 1 && Number(m[2]) <= 53 ? `semana ${Number(m[2])} de ${m[1]}` : String(s ?? '');
}

/** "2026-11" -> "noviembre de 2026". */
export function nombreMes(mes) {
  const m = /^(\d{4})-(\d{2})$/.exec(mes ?? '');
  if (!m) return String(mes ?? '');
  const nombres = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre'];
  const i = Number(m[2]) - 1;
  return i >= 0 && i < 12 ? `${nombres[i]} de ${m[1]}` : String(mes);
}
