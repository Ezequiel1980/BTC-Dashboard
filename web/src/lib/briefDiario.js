// Brief matinal: lo genera la tarea de Claude web (artefacto "Brief Matinal Ezequiel") y se importa con brief_importar.py a /api/brief-diario.json.
// Acá sólo se arma lo que la pantalla muestra: se valida la forma (para no romper si el archivo viene a medias o nginx devuelve el index.html), se calcula la
// edad y se elige qué día mostrar. No es el análisis macro mensual (analisisMacro.js): es otra cosa.

const esTexto = (x) => typeof x === 'string' && x.trim().length > 0;
const lista = (x) => (Array.isArray(x) ? x : []);
const txt = (x) => (esTexto(x) ? x : '');
const url = (u) => (typeof u === 'string' && /^https:\/\//i.test(u) ? u : '');

const noticia = (n) => (n && esTexto(n.titulo)
  ? { titulo: n.titulo, porque: txt(n.porque), activos: txt(n.activos), fuente: txt(n.fuente), url: url(n.url) } : null);

/** Un brief (el JSON del artefacto) a una forma segura para pintar, o null si no sirve. */
export function normalizarBrief(b) {
  if (!b || typeof b !== 'object' || !b.veredicto || !esTexto(b.veredicto.regimen)) return null;
  const ns = b.noticias && typeof b.noticias === 'object' ? b.noticias : {};
  const globales = lista(ns.global).map(noticia).filter(Boolean);
  const argentina = lista(ns.argentina).map(noticia).filter(Boolean);
  const calendario = lista(b.calendario).filter((c) => c && esTexto(c.evento)).map((c) => ({
    hoy: c.hoy === true, dia: txt(c.dia), hora: txt(c.hora), pais: txt(c.pais), evento: c.evento, previo: txt(c.previo) || 's/d', consenso: txt(c.consenso) || 's/d',
    impacto: ['alto', 'medio', 'bajo'].includes(c.impacto) ? c.impacto : 'medio', sensibles: txt(c.sensibles),
  }));
  const tablero = lista(b.tablero).filter((x) => x && esTexto(x.bloque)).map((x) => ({
    bloque: x.bloque, nota: txt(x.nota),
    items: lista(x.items).filter((i) => i && esTexto(i.n)).map((i) => ({
      n: i.n, v: txt(i.v) || 's/d', c: txt(i.c), d: ['up', 'down', 'flat'].includes(i.d) ? i.d : 'flat', x: txt(i.x),
    })),
  })).filter((x) => x.items.length);
  if (!globales.length && !argentina.length && !calendario.length && !tablero.length) return null;
  return {
    fechaIso: txt(b.fecha_iso), dia: txt(b.dia), fecha: txt(b.fecha), generado: txt(b.generado), aviso: txt(b.aviso),
    veredicto: {
      regimen: b.veredicto.regimen, conviccion: ['baja', 'media', 'alta'].includes(b.veredicto.conviccion) ? b.veredicto.conviccion : 'media', texto: txt(b.veredicto.texto),
      clases: lista(b.veredicto.clases).filter((c) => c && esTexto(c.clase) && esTexto(c.texto))
        .map((c) => ({ clase: c.clase, texto: c.texto, sesgo: ['alcista', 'bajista', 'neutral'].includes(c.sesgo) ? c.sesgo : 'neutral' })),
    },
    globales, argentina, calendario, calendarioNota: txt(b.calendario_nota),
    earnings: lista(b.earnings).filter((e) => e && esTexto(e.empresas)).map((e) => ({ fecha: txt(e.fecha), empresas: e.empresas, momento: txt(e.momento) })),
    tablero,
    oportunidades: lista(b.oportunidades).filter((o) => o && esTexto(o.activo)).map((o) => ({
      activo: o.activo, direccion: txt(o.direccion), condicional: o.condicional === true, horizonte: txt(o.horizonte), catalizador: txt(o.catalizador),
      entrada: txt(o.entrada), invalidacion: txt(o.invalidacion), objetivo: txt(o.objetivo), rr: txt(o.rr), como: txt(o.como), nota: txt(o.nota),
    })),
    implicancias: lista(b.implicancias).filter((i) => i && esTexto(i.titulo) && esTexto(i.texto)),
    riesgos: lista(b.riesgos).filter((r) => r && esTexto(r.titulo) && esTexto(r.texto)),
    proximoPaso: txt(b.proximo_paso),
    fuentes: lista(b.fuentes).filter((f) => f && esTexto(f.nombre)).map((f) => ({ nombre: f.nombre, url: url(f.url) })),
  };
}

/** Días enteros entre una fecha "AAAA-MM-DD" (hora de Argentina) y `ahora` (Date). null si no se puede leer. */
export function edadDias(fechaIso, ahora = new Date()) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(fechaIso ?? '');
  if (!m) return null;
  const hoyArt = new Date(ahora.getTime() - 3 * 3600 * 1000);                 // UTC-3
  const hoy = Date.UTC(hoyArt.getUTCFullYear(), hoyArt.getUTCMonth(), hoyArt.getUTCDate());
  return Math.max(0, Math.round((hoy - Date.UTC(+m[1], +m[2] - 1, +m[3])) / 86400000));
}

/**
 * Del JSON completo, qué se muestra: los días disponibles (el más nuevo primero) y el estado. `estado`: 'ok' | 'error' | 'sin-archivo'.
 * Un día cuyo brief no pasa `normalizarBrief` se descarta.
 */
export function diasDisponibles(j) {
  if (!j || typeof j !== 'object' || !('actual' in j)) return { estado: 'sin-archivo', dias: [] };
  const crudos = [j.actual, ...lista(j.anteriores)].filter((x) => x && esTexto(x.fecha));
  const dias = crudos.map((x) => ({ fecha: x.fecha, importadoAt: x.importado_at ?? null, brief: normalizarBrief(x.brief) })).filter((x) => x.brief)
    .sort((a, b) => (a.fecha < b.fecha ? 1 : a.fecha > b.fecha ? -1 : 0));   // el más nuevo primero, sin depender del orden del archivo
  return { estado: dias.length ? 'ok' : 'error', dias };
}

/** "NVDA, SMH, QQQ" -> ["NVDA", "SMH", "QQQ"] (para mostrar los activos como chips). */
export function partirActivos(s) {
  return esTexto(s) ? s.split(',').map((x) => x.trim()).filter(Boolean) : [];
}

/** Un ítem del tablero sin valor ni variación: no merece un tile, va en la línea "Sin dato". */
export const sinDato = (item) => item.v === 's/d' && !item.c;

/** Los eventos de HOY con impacto alto (la franja que se ve en la primera pantalla). */
export const eventosHoyAlto = (calendario) => lista(calendario).filter((c) => c.hoy && c.impacto === 'alto');

/** ¿La variación es un número ("−0,4%", "+6,9%") o un texto libre ("máx. desde abr-25")? Sólo el número lleva flecha. */
export const esVariacion = (c) => /^[+\-−]?\s?\d/.test(c ?? '');

/** "Vie 13" a partir del día de la semana y la fecha ISO (botones del selector de días). */
export function etiquetaDia(fechaIso, dia) {
  const m = /^\d{4}-\d{2}-(\d{2})$/.exec(fechaIso ?? '');
  if (!m) return String(fechaIso ?? '');
  return `${esTexto(dia) ? dia.slice(0, 3) : ''} ${m[1]}`.trim();
}

/** Rótulo de un reporte archivado en el desplegable: "06/12 · Dom · Neutral". */
export function rotuloArchivo(fechaIso, dia, regimen) {
  const m = /^\d{4}-(\d{2})-(\d{2})$/.exec(fechaIso ?? '');
  const base = m ? `${m[2]}/${m[1]}${esTexto(dia) ? ' · ' + dia.slice(0, 3) : ''}` : String(fechaIso ?? '');
  return esTexto(regimen) ? `${base} · ${regimen}` : base;
}

/** "2026-12-01" -> "01/12". */
export function fechaCorta(f) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(f ?? '');
  return m ? `${m[3]}/${m[2]}` : String(f ?? '');
}
