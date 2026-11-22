/**
 * Los bordes en píxeles de una fila de precio: [arriba, abajo].
 *
 * Se miden en los DOS extremos de la banda (`precio ± bucket/2`) y no con un alto
 * fijo: en escala logarítmica una fila de 48 USD mide menos píxeles a 80.000 que
 * a 50.000, y un alto único dejaba huecos arriba y solapes abajo. En escala lineal
 * da lo mismo que el alto fijo de antes.
 *
 * Devuelve null si el precio queda fuera de la escala.
 */
export function bordesFila(series, precio, bucket) {
  const a = series.priceToCoordinate(precio + bucket / 2);
  const b = series.priceToCoordinate(precio - bucket / 2);
  if (a === null || b === null) return null;
  return a <= b ? [a, b] : [b, a];
}
