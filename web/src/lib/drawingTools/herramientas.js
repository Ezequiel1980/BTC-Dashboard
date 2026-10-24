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

export function puntosDe(id) {
  return HERRAMIENTAS.find((h) => h.id === id)?.puntos ?? 2;
}

export function tipoDe(id) {
  return HERRAMIENTAS.find((h) => h.id === id)?.tipo ?? id;
}
