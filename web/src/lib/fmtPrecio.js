/**
 * Precio con los decimales que pide su magnitud: ~5 cifras significativas,
 * nunca menos de 2 decimales.
 *
 * Con 2 decimales fijos un nivel de ARB (0,1554) salía "$0.15" y uno de
 * RUNE "$0.54": no se podía saber dónde estaba el nivel, y la distancia de
 * al lado no cuadraba con el número mostrado.
 */
export function decimalesPrecio(n) {
  const a = Math.abs(n);
  if (!a || !Number.isFinite(a)) return 2;
  return Math.min(8, Math.max(2, 4 - Math.floor(Math.log10(a))));
}

export const fmtPrecio = (n) => {
  const d = decimalesPrecio(n);
  return n.toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
};
