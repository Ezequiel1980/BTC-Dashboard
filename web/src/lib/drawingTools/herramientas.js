/**
 * Qué herramientas hay y cuántos clicks necesita cada una.
 *
 * Un solo lugar con esto evita que el toolbar (qué botones mostrar) y el
 * manejo de mouse (cuándo cerrar el dibujo) tengan cada uno su propia lista
 * y se desincronicen al agregar una herramienta nueva.
 */
export const HERRAMIENTAS = [
  { id: 'regla', label: 'Regla', puntos: 2, titulo: 'mide precio, % y velas entre dos puntos (no se guarda)' },
  { id: 'posicionLong', label: 'Pos. Long', puntos: 3, tipo: 'posicion', side: 'long', titulo: 'entrada, objetivo y stop — click en ese orden' },
  { id: 'posicionShort', label: 'Pos. Short', puntos: 3, tipo: 'posicion', side: 'short', titulo: 'entrada, objetivo y stop — click en ese orden' },
  { id: 'linea', label: 'Tendencia', puntos: 2, titulo: 'línea de tendencia entre dos puntos' },
  { id: 'rayoH', label: 'Rayo H.', puntos: 1, titulo: 'rayo horizontal: un click fija el precio' },
  { id: 'canal', label: 'Canal', puntos: 3, titulo: 'línea de tendencia + un tercer click para la paralela' },
  { id: 'gann', label: 'Gann', puntos: 2, titulo: 'abanico de Gann desde el pivote' },
  { id: 'rectangulo', label: 'Rectángulo', puntos: 2, titulo: 'rectángulo entre dos esquinas' },
];

import { HERRAMIENTAS_EXTRA } from './nuevas.js';

// HERRAMIENTAS es la lista del mapa principal y NO cambia. Las herramientas nuevas de Mapa Pro (nuevas.js) se buscan aparte: sólo Mapa Pro las ofrece.
const buscar = (id) => HERRAMIENTAS.find((h) => h.id === id) ?? HERRAMIENTAS_EXTRA.find((h) => h.id === id) ?? null;

/** La definición de una herramienta (de las de siempre o de las nuevas). */
export function defDe(id) {
  return buscar(id);
}

export function puntosDe(id) {
  return buscar(id)?.puntos ?? 2;
}

export function tipoDe(id) {
  const h = buscar(id);
  return h?.type ?? h?.tipo ?? id;
}
