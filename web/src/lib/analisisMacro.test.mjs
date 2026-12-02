import assert from 'node:assert/strict';
import { edadDias, mesesDisponibles, nombreMes, nombreSemana, normalizarAnalisis } from './analisisMacro.js';

const OK = {
  titulo: 'T', resumen: 'R', temas: [{ nombre: 'Liquidez', estado: 'neutral', lectura: 'L', evidencia: ['e1', '', 3], matiz: 'M' }],
  tensiones: ['t', 5], escenarios_condicionales: [{ condicion: 'si x', efecto: 'y', tipo: 'umbral', limite: 'l' }, { condicion: 'si z', efecto: 'w', tipo: 'otro' }],
  que_vigilar: [{ dato: 'SOFR', por_que: 'p', umbral: 'u' }, { por_que: 'sin dato' }], limites_de_los_datos: ['lim'],
};

// ── normalizarAnalisis ──
{
  const n = normalizarAnalisis(OK);
  assert.equal(n.titulo, 'T');
  assert.deepEqual(n.temas[0].evidencia, ['e1'], 'sólo evidencias de texto no vacío');
  assert.deepEqual(n.tensiones, ['t']);
  assert.equal(n.escenarios.length, 2);
  assert.equal(n.escenarios[0].tipo, 'umbral');
  assert.equal(n.escenarios[1].tipo, 'aritmético', 'tipo desconocido cae en aritmético');
  // la pantalla ya escribe "Si" y "entonces": se sacan los del texto del modelo para no duplicarlos
  const dup = normalizarAnalisis({ ...OK, escenarios_condicionales: [{ condicion: 'Si la TGA sube 0,1 T', efecto: 'Entonces la liquidez baja', tipo: 'aritmetico' },
    { condicion: 'si, el VIX supera 30', efecto: 'entonces: sube la lectura' }, { condicion: 'Silicio sube', efecto: 'Entonceses no es palabra' }] }).escenarios;
  assert.equal(dup[0].condicion, 'la TGA sube 0,1 T'); assert.equal(dup[0].efecto, 'la liquidez baja');
  assert.equal(dup[1].condicion, 'el VIX supera 30'); assert.equal(dup[1].efecto, 'sube la lectura');
  const medio = normalizarAnalisis({ ...OK, escenarios_condicionales: [{ condicion: 'la TGA sube y si el RRP no cambia', efecto: 'baja, y entonces: ya no hay colchón' }] }).escenarios[0];
  assert.equal(medio.condicion, 'la TGA sube y si el RRP no cambia', 'un "si" en medio de la frase no se toca');
  assert.equal(medio.efecto, 'baja, y entonces: ya no hay colchón');
  assert.equal(dup[2].condicion, 'Silicio sube', 'sólo se saca la palabra "si" entera'); assert.equal(dup[2].efecto, 'Entonceses no es palabra');
  assert.equal(n.vigilar.length, 1, 'un ítem a vigilar sin dato se descarta');
  assert.equal(n.vigilar[0].porQue, 'p');
  // estado inválido -> sin-dato; sin título -> genérico
  assert.equal(normalizarAnalisis({ ...OK, temas: [{ nombre: 'a', lectura: 'b', estado: 'euforia' }], titulo: '' }).temas[0].estado, 'sin-dato');
  assert.equal(normalizarAnalisis({ ...OK, titulo: undefined }).titulo, 'Contexto del mes');
  // lo inservible da null (la pantalla no se rompe)
  for (const malo of [null, undefined, 'texto', 5, [], {}, { resumen: ' ' }, { resumen: 'r' }, { resumen: 'r', temas: [] }, { resumen: 'r', temas: [{ nombre: 'x' }] }]) {
    assert.equal(normalizarAnalisis(malo), null, JSON.stringify(malo));
  }
  // campos que no son lista no rompen
  const raro = normalizarAnalisis({ ...OK, tensiones: 'x', escenarios_condicionales: null, que_vigilar: {}, limites_de_los_datos: 3 });
  assert.deepEqual([raro.tensiones, raro.escenarios, raro.vigilar, raro.limites], [[], [], [], []]);
}

// ── edadDias ──
{
  const ahora = new Date('2026-11-25T12:00:00Z');
  assert.equal(edadDias('2026-11-21T23:50:00Z', ahora), 3);
  assert.equal(edadDias('2026-11-25T11:00:00Z', ahora), 0);
  assert.equal(edadDias('2026-12-01T00:00:00Z', ahora), 0, 'una fecha futura no da edad negativa');
  assert.equal(edadDias('basura', ahora), null);
  assert.equal(edadDias(undefined, ahora), null);
  assert.equal(edadDias('2026-10-26T12:00:00Z', ahora), 30);
  assert.equal(edadDias('2026-10-26T12:00:01Z', ahora), 29, 'un segundo menos de 30 días son 29');
}

// ── mesesDisponibles ──
{
  const act = (mes) => ({ mes, generado_at: `${mes}-21T23:50:00Z`, datos_hasta: 'd', modelo: 'claude-opus-5-5', analisis: OK, advertencias: ['va a subir'], uso: { costo_estimado_usd: 0.1 } });
  const r = mesesDisponibles({ estado: 'ok', actual: act('2026-12'), anteriores: [act('2026-11'), { mes: '2026-10', analisis: { resumen: '' } }], ultimo_error: null });
  assert.equal(r.estado, 'ok');
  assert.deepEqual(r.meses.map((m) => m.mes), ['2026-12', '2026-11'], 'actual primero; el mes con análisis inservible se descarta');
  assert.deepEqual(r.meses[0].advertencias, ['va a subir']);
  // pendiente de clave
  const p = mesesDisponibles({ estado: 'pendiente-clave', actual: null, anteriores: [], ultimo_error: { estado: 'pendiente-clave', mensaje: 'falta' } });
  assert.equal(p.estado, 'pendiente-clave'); assert.equal(p.meses.length, 0); assert.equal(p.error.mensaje, 'falta');
  // error sin nada bueno
  assert.equal(mesesDisponibles({ estado: 'error', actual: null, anteriores: [], ultimo_error: { estado: 'error', mensaje: 'x' } }).estado, 'error');
  // hay uno bueno y el último intento falló: se muestra el bueno y se informa el error
  const c = mesesDisponibles({ estado: 'ok', actual: act('2026-11'), anteriores: [], ultimo_error: { estado: 'error', mensaje: 'boom' } });
  assert.equal(c.estado, 'ok'); assert.equal(c.error.mensaje, 'boom');
  // lo que no es el archivo (p. ej. el index.html que nginx devuelve con 200 si falta la location) -> sin-archivo
  for (const raro of [null, undefined, '<html>', 5, {}, { error: 'endpoint inexistente' }]) assert.equal(mesesDisponibles(raro).estado, 'sin-archivo', JSON.stringify(raro));
}

// ── nombreMes ──
{
  assert.equal(nombreMes('2026-11'), 'noviembre de 2026');
  assert.equal(nombreMes('2027-01'), 'enero de 2027');
  assert.equal(nombreMes('2026-12'), 'diciembre de 2026');
  assert.equal(nombreMes('2026-13'), '2026-13');
  assert.equal(nombreMes('2026-00'), '2026-00');
  assert.equal(nombreMes('x'), 'x');
  assert.equal(nombreMes(undefined), '');
}

// ── semanal: misma forma, otra clave ──
{
  const sem = (semana) => ({ semana, generado_at: '2026-12-05T14:00:00Z', modelo: 'qwen2.5:7b', analisis: OK, advertencias: [] });
  const r = mesesDisponibles({ estado: 'ok', actual: sem('2026-W49'), anteriores: [sem('2026-W48')], ultimo_error: null }, 'semana');
  assert.deepEqual(r.meses.map((m) => m.mes), ['2026-W49', '2026-W48']);
  assert.equal(mesesDisponibles({ estado: 'ok', actual: sem('2026-W49'), anteriores: [] }).meses.length, 0, 'con la clave del mensual no ve semanas');
  assert.equal(nombreSemana('2026-W49'), 'semana 49 de 2026');
  assert.equal(nombreSemana('2026-W05'), 'semana 5 de 2026');
  assert.equal(nombreSemana('2026-W99'), '2026-W99');
  assert.equal(nombreSemana(undefined), '');
}

console.log('analisisMacro.test.mjs OK');
