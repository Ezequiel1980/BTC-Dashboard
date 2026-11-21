import assert from 'node:assert/strict';
import { analizar, compararConMedido, expectativaNecesariaR, intervaloWilson, winRateMinimo, MIN_OPERACIONES } from './calculadoraRiesgo.js';

const cerca = (a, b, tol = 1e-9) => assert.ok(Math.abs(a - b) < tol, `${a} !~ ${b}`);

// Equilibrio clásico: payoff 1 sin costos -> 50%; payoff 2 -> 1/3; payoff 0,5 -> 2/3
cerca(winRateMinimo({ payoff: 1 }), 0.5);
cerca(winRateMinimo({ payoff: 2 }), 1 / 3);
cerca(winRateMinimo({ payoff: 0.5 }), 2 / 3);
// Los costos suben el piso: 0,18R de costo con payoff 1 -> (1,18)/2 = 59%
cerca(winRateMinimo({ payoff: 1, costoR: 0.18 }), 0.59);
// Una esperanza exigida lo sube más
cerca(winRateMinimo({ payoff: 2, expectativaR: 0.5 }), 0.5);
// Entradas inválidas -> null, nunca NaN
assert.equal(winRateMinimo({ payoff: 0 }), null);
assert.equal(winRateMinimo({ payoff: NaN }), null);
assert.equal(winRateMinimo({ payoff: -1 }), null);

// Esperanza necesaria: 10.000 de capital, 24% anual, 10 trades/mes (120/año), 1% de riesgo (100 por trade)
// ganancia por trade = 2.400/120 = 20 -> 0,2R
cerca(expectativaNecesariaR({ capital: 10000, objetivoAnualPct: 24, tradesPorMes: 10, riesgoPct: 1 }), 0.2);
assert.equal(expectativaNecesariaR({ capital: 0, objetivoAnualPct: 24, tradesPorMes: 10, riesgoPct: 1 }), null);
assert.equal(expectativaNecesariaR({ capital: 1, objetivoAnualPct: 24, tradesPorMes: 0, riesgoPct: 1 }), null);
assert.equal(expectativaNecesariaR({ capital: 1, objetivoAnualPct: 24, tradesPorMes: 5, riesgoPct: 0 }), null);

// Wilson: valores de referencia (50/100 -> ~[0,404, 0,596]); extremos acotados a [0,1]
const w = intervaloWilson(50, 100);
cerca(w.p, 0.5);
assert.ok(Math.abs(w.lo - 0.4038) < 1e-3 && Math.abs(w.hi - 0.5962) < 1e-3, JSON.stringify(w));
assert.ok(intervaloWilson(0, 10).lo === 0 && intervaloWilson(10, 10).hi === 1);
assert.equal(intervaloWilson(5, 0), null);
assert.equal(intervaloWilson(11, 10), null);

// Comparación con lo medido: con menos de 30 decididas NO hay veredicto, aunque el porcentaje se vea muy bueno o muy malo
assert.equal(MIN_OPERACIONES, 30);
assert.equal(compararConMedido({ pMin: 0.4, ganadas: 29, decididas: 29 }).estado, 'sin_datos');
assert.equal(compararConMedido({ pMin: 0.4, ganadas: 0, decididas: 10 }).estado, 'sin_datos');
// Imposible gana sobre todo lo demás
assert.equal(compararConMedido({ pMin: 1.2, ganadas: 30, decididas: 30 }).estado, 'imposible');
// 30 decididas, 15 ganadas (50%): intervalo ~[0,33, 0,67]; piso 0,4 cae adentro -> indistinto; 0,2 por debajo del intervalo -> por_encima
assert.equal(compararConMedido({ pMin: 0.4, ganadas: 15, decididas: 30 }).estado, 'indistinto');
assert.equal(compararConMedido({ pMin: 0.2, ganadas: 15, decididas: 30 }).estado, 'por_encima');
// 200 decididas, 50 ganadas (25%): piso 0,5 queda por encima de todo el intervalo -> por_debajo
assert.equal(compararConMedido({ pMin: 0.5, ganadas: 50, decididas: 200 }).estado, 'por_debajo');
// pMin null -> sin_datos
assert.equal(compararConMedido({ pMin: null, ganadas: 50, decididas: 200 }).estado, 'sin_datos');

// analizar: todo junto y viabilidad
const a = analizar({ capital: 10000, objetivoAnualPct: 24, tradesPorMes: 10, riesgoPct: 1, payoff: 2, costoR: 0.1 });
cerca(a.expectativaR, 0.2);
cerca(a.pMin, (1 + 0.1 + 0.2) / 3);
cerca(a.pEquilibrio, 1.1 / 3);
assert.equal(a.viable, true);
// meta absurda con payoff 1: imposible
const b = analizar({ capital: 10000, objetivoAnualPct: 400, tradesPorMes: 5, riesgoPct: 1, payoff: 1, costoR: 0.1 });
assert.equal(b.viable, false);
assert.ok(b.pMin > 1);
assert.equal(analizar({ capital: 'x', objetivoAnualPct: 24, tradesPorMes: 10, riesgoPct: 1, payoff: 2 }), null);

console.log('calculadoraRiesgo: OK');
