// node src/lib/suavizarFilas.test.mjs
import assert from 'node:assert/strict';
import { suavizarFilas, suavizarColumnas, cuantizar } from './suavizarFilas.js';

const col = (vals) => Float32Array.from(vals);
const un = (vals, mascara = null, alto = 2) => {
  const t = col(vals);
  suavizarFilas(t, mascara, vals.length, 1, alto);
  return Array.from(t);
};

// 1) Rayas alternadas dentro de una zona: los valles suben, los picos no bajan, y no queda ningún hueco adentro.
{
  const antes = [0.9, 0, 0.95, 0, 0.9, 0, 0.95, 0, 0.9];
  const despues = un(antes);
  antes.forEach((v, i) => assert.ok(despues[i] >= v - 1e-6, `fila ${i} no puede bajar`));
  for (let i = 0; i < antes.length; i++) assert.ok(despues[i] > 0.5, `fila ${i} debería quedar integrada`);
  assert.ok(Math.abs(despues[2] - 0.95) < 1e-6, 'el pico se conserva');
}

// 2) Un pool aislado no se agranda: las celdas vacías lejos de otras con dato siguen vacías.
{
  const despues = un([0, 0, 0, 0, 0.9, 0, 0, 0, 0, 0, 0]);
  assert.equal(despues[0], 0);
  assert.equal(despues[10], 0);
  assert.ok(despues[4] === Math.fround(0.9) || Math.abs(despues[4] - 0.9) < 1e-6);
}

// 3) Un valor nunca sube por encima del máximo de su entorno (no se inventa liquidez más alta).
{
  const antes = [0.6, 0.7, 0.2, 0.9, 0.3, 0.65, 0.4];
  const despues = un(antes);
  const max = Math.max(...antes);
  despues.forEach((v) => assert.ok(v <= max + 1e-6, 'sin valores por encima del máximo'));
}

// 4) El aire de las velas (máscara) queda vacío aunque el entorno esté lleno.
{
  const m = new Uint8Array([0, 0, 0, 1, 0, 0, 0]);
  const despues = un([0.9, 0.9, 0.9, 0.9, 0.9, 0.9, 0.9], m);
  assert.equal(despues[3], 0);
  assert.ok(despues[2] > 0.8 && despues[4] > 0.8);
}

// 5) Todo vacío sigue vacío.
{
  assert.deepEqual(un([0, 0, 0, 0, 0]), [0, 0, 0, 0, 0]);
}

// 6) Cada columna es independiente (no se mezclan tiempos).
{
  const t = Float32Array.from([0.9, 0, 0, 0, 0, 0]);  // 3 filas x 2 columnas: col0 = [0.9,0,0], col1 = [0,0,0]
  suavizarFilas(t, null, 3, 2, 2);
  assert.equal(t[1], 0);   // fila 0, col 1
  assert.equal(t[3], 0);   // fila 1, col 1
  assert.equal(t[5], 0);   // fila 2, col 1
}

// 7) En el tiempo: los valles entre columnas suben, el borde recto de un pool NO avanza, y los picos no bajan.
{
  const t = Float32Array.from([0, 0, 0, 0.9, 0.95, 0.9, 0.95, 0.9, 0, 0, 0]);  // 1 fila x 11 columnas
  suavizarColumnas(t, null, 1, 11, 5);
  assert.equal(t[2], 0, 'el borde izquierdo no avanza');
  assert.equal(t[9], 0, 'el borde derecho no avanza');
  assert.ok(t[3] > 0.85 && t[4] >= Math.fround(0.95) - 1e-6);
}
{
  const t = Float32Array.from([0.9, 0.9, 0.9, 0, 0.9, 0.9, 0.9]);
  suavizarColumnas(t, null, 1, 7, 5);
  assert.ok(t[3] > 0.5, 'un hueco suelto entre columnas con dato se integra');
}

// 8) Cuantizar: nada cae a 0 si tenía valor, y los valores iguales siguen siendo iguales.
{
  const t = cuantizar(Float32Array.from([0, 0.0001, 0.5, 0.5001, 1]));
  assert.equal(t[0], 0);
  assert.ok(t[1] > 0);
  assert.equal(t[2], t[3]);
  assert.equal(t[4], 1);
}

console.log('suavizarFilas.test.mjs OK');
