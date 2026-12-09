import { useEffect, useState } from 'react';
import { debeAnimar } from '../../lib/graficos/movimiento.js';

/**
 * Barra horizontal de HTML que crece con `transform: scaleX` (lo resuelve el compositor; `width` recalcula el layout).
 * Ocupa el 100 % de su contenedor y se escala hasta `pct` (0-100). La primera vez crece desde cero, salvo movimiento reducido.
 * El valor final es siempre `pct` exacto.
 */
export default function Barra({ pct, color, opacidad = 1, className = '', titulo }) {
  const [listo, setListo] = useState(() => !debeAnimar(0));
  useEffect(() => {
    if (listo) return undefined;
    const id = requestAnimationFrame(() => setListo(true));
    return () => cancelAnimationFrame(id);
  }, [listo]);
  const v = Math.max(0, Math.min(100, Number.isFinite(pct) ? pct : 0)) / 100;
  return (
    <div className={`lt-bar h-full w-full ${className}`} title={titulo}
         style={{ transform: `scaleX(${listo ? v : 0})`, background: color, opacity: opacidad }} />
  );
}

/**
 * Barra vertical de alto fijo `alto` (px) que crece desde la base con `scaleY` (compositor). Para histogramas. La primera vez crece
 * desde cero, salvo movimiento reducido; el valor final es `alto` exacto.
 */
export function BarraV({ alto, className = '', titulo }) {
  const [listo, setListo] = useState(() => !debeAnimar(0));
  useEffect(() => {
    if (listo) return undefined;
    const id = requestAnimationFrame(() => setListo(true));
    return () => cancelAnimationFrame(id);
  }, [listo]);
  return <div className={`lt-bar lt-bar--v w-full ${className}`} title={titulo} style={{ height: alto, transform: `scaleY(${listo ? 1 : 0})` }} />;
}
