import assert from 'node:assert/strict';
import fs from 'node:fs';
import { normalizarBrief, diasDisponibles, edadDias, fechaCorta, partirActivos, sinDato, eventosHoyAlto, esVariacion, etiquetaDia, rotuloArchivo } from './briefDiario.js';

// El ejemplo de desarrollo es el brief real del artefacto de Claude web importado con brief_importar.py.
const ejemplo = JSON.parse(fs.readFileSync(new URL('../../dev-data/brief-diario.json', import.meta.url), 'utf8'));

const r = diasDisponibles(ejemplo);
assert.equal(r.estado, 'ok');
assert.equal(r.dias.length, 1);
const b = r.dias[0].brief;
assert.equal(b.veredicto.regimen, 'Risk-OFF');
assert.equal(b.veredicto.clases.length, 4);
assert.equal(b.globales.length, 4);
assert.equal(b.argentina.length, 4);
assert.equal(b.tablero.length, 4);
assert.equal(b.calendario[0].hoy, true);
assert.equal(b.calendario[0].impacto, 'alto');
assert.ok(b.oportunidades.length >= 4 && b.oportunidades.every((o) => o.direccion));
assert.ok(b.oportunidades.some((o) => o.condicional));
assert.ok(b.fuentes.some((f) => f.url === '') && b.fuentes.some((f) => f.url.startsWith('https://')));   // la fuente sin link queda sin enlace

// formas inválidas: nada rompe, se descarta
assert.equal(normalizarBrief(null), null);
assert.equal(normalizarBrief({ veredicto: { regimen: ' ' } }), null);
assert.equal(normalizarBrief({ veredicto: { regimen: 'x' }, noticias: {}, calendario: [], tablero: [] }), null);
assert.equal(diasDisponibles('<html>').estado, 'sin-archivo');
assert.equal(diasDisponibles({ estado: 'ok', actual: { fecha: '2026-12-01', brief: {} }, anteriores: [] }).estado, 'error');

// enumeraciones fuera de rango se corrigen; urls no https se anulan; campos faltantes quedan en s/d
const raro = normalizarBrief({
  veredicto: { regimen: 'R', conviccion: 'altísima', clases: [{ clase: 'C', texto: 't', sesgo: 'raro' }] },
  noticias: { global: [{ titulo: 'T', url: 'javascript:alert(1)', fuente: 'F' }] },
  calendario: [{ evento: 'E', impacto: 'enorme' }], tablero: [{ bloque: 'B', items: [{ n: 'N', d: 'sideways' }] }],
  oportunidades: [{ activo: 'A' }], fuentes: [{ nombre: 'F', url: 'http://inseguro.com' }],
});
assert.equal(raro.veredicto.conviccion, 'media');
assert.equal(raro.veredicto.clases[0].sesgo, 'neutral');
assert.equal(raro.globales[0].url, '');
assert.equal(raro.calendario[0].impacto, 'medio');
assert.equal(raro.calendario[0].previo, 's/d');
assert.equal(raro.tablero[0].items[0].v, 's/d');
assert.equal(raro.tablero[0].items[0].d, 'flat');
assert.equal(raro.oportunidades[0].direccion, '');
assert.equal(raro.fuentes[0].url, '');
assert.equal(raro.proximoPaso, '');
assert.equal(normalizarBrief({ veredicto: { regimen: 'R' }, noticias: { global: [{ titulo: 'T' }] }, proximo_paso: 'Validar en 4h' }).proximoPaso, 'Validar en 4h');

// el actual va primero; un anterior sin brief válido se descarta
const dos = diasDisponibles({ estado: 'ok', actual: ejemplo.actual, anteriores: [{ fecha: '2026-11-12', brief: {} }, { fecha: '2026-11-11', brief: ejemplo.actual.brief }] });
assert.deepEqual(dos.dias.map((d) => d.fecha), ['2026-11-13', '2026-11-11']);

// la edad se cuenta en días de Argentina (UTC-3): a las 01:00 UTC del 2/12 en Argentina todavía es 1/12
assert.equal(edadDias('2026-12-01', new Date('2026-12-02T01:00:00Z')), 0);
assert.equal(edadDias('2026-12-01', new Date('2026-12-02T04:00:00Z')), 1);
assert.equal(edadDias('2026-11-13', new Date('2026-12-01T13:00:00Z')), 18);
assert.equal(edadDias('basura'), null);
assert.equal(fechaCorta('2026-12-01'), '01/12');

// helpers de la pantalla
assert.deepEqual(partirActivos('NVDA, SMH ,QQQ,, CEDEARs tech'), ['NVDA', 'SMH', 'QQQ', 'CEDEARs tech']);
assert.deepEqual(partirActivos(''), []);
const tab = b.tablero.flatMap((x) => x.items);
assert.ok(tab.some(sinDato) && tab.some((i) => !sinDato(i)));
assert.ok(sinDato({ v: 's/d', c: '' }) && !sinDato({ v: 's/d', c: '−1,7%' }) && !sinDato({ v: '7.592', c: '' }));
assert.equal(eventosHoyAlto(b.calendario).length, 1);
assert.equal(eventosHoyAlto(b.calendario)[0].evento, 'PPI octubre m/m');
assert.deepEqual(eventosHoyAlto(null), []);
assert.ok(esVariacion('−0,4%') && esVariacion('+6,9%') && esVariacion('-1') && !esVariacion('máx. desde abr-25') && !esVariacion('neutral') && !esVariacion(''));
assert.equal(etiquetaDia('2026-11-13', 'Viernes'), 'Vie 13');
assert.equal(etiquetaDia('2026-11-13', ''), '13');
assert.equal(etiquetaDia('basura', 'Lunes'), 'basura');
// Desplegable de reportes anteriores y orden: el más nuevo primero aunque el archivo venga desordenado
assert.equal(rotuloArchivo('2026-12-06', 'Domingo', 'Neutral'), '06/12 · Dom · Neutral');
assert.equal(rotuloArchivo('2026-12-06', '', ''), '06/12');
const desord = diasDisponibles({ estado: 'ok', actual: { fecha: '2026-12-06', brief: ejemplo.actual.brief }, anteriores: [{ fecha: '2026-12-12', brief: ejemplo.actual.brief }, { fecha: '2026-11-13', brief: ejemplo.actual.brief }] });
assert.deepEqual(desord.dias.map((x) => x.fecha), ['2026-12-12', '2026-12-06', '2026-11-13']);
console.log('briefDiario ok');
