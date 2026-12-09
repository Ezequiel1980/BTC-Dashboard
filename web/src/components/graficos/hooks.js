import { useEffect, useRef, useState } from 'react';
import { MOVIMIENTO } from '../../lib/graficos/tema.js';
import { animar, debeAnimar } from '../../lib/graficos/movimiento.js';
import { interpolar } from '../../lib/graficos/curvas.js';

/** Ancho en píxeles del contenedor, siguiendo los cambios de tamaño. `inicial` se usa hasta tener una medida real (p. ej. en jsdom). */
export function useAncho(ref, inicial = 320) {
  const [ancho, setAncho] = useState(inicial);
  useEffect(() => {
    const el = ref.current;
    if (!el) return undefined;
    const medir = () => { const a = el.clientWidth; if (a > 0) setAncho(Math.round(a)); };
    medir();
    if (typeof ResizeObserver === 'undefined') return undefined;
    const ro = new ResizeObserver(medir);
    ro.observe(el);
    return () => ro.disconnect();
  }, [ref]);
  return ancho;
}

const iguales = (a, b) => a.length === b.length && a.every((fila, i) => fila.length === b[i].length && fila.every((v, k) => v === b[i][k]));

/**
 * Valores que se dibujan para una matriz de series (array de arrays de número|null): siguen al dato interpolando cuando cambia
 * (mismo tamaño y animación permitida); si no, saltan al dato. El último valor es siempre el dato exacto.
 */
export function useMatrizAnimada(matriz) {
  const [vals, setVals] = useState(matriz);
  const mostrado = useRef(matriz);
  const destino = useRef(matriz);
  useEffect(() => {
    if (iguales(destino.current, matriz)) return undefined;
    destino.current = matriz;
    const desde = mostrado.current;
    const n = matriz.reduce((a, f) => a + f.length, 0);
    const mismaForma = desde.length === matriz.length && desde.every((f, i) => f.length === matriz[i].length);
    if (!mismaForma || !debeAnimar(n)) {
      mostrado.current = matriz;
      setVals(matriz);
      return undefined;
    }
    return animar({
      duracion: MOVIMIENTO.actualizacion,
      alCuadro: (p) => { const v = matriz.map((f, i) => interpolar(desde[i], f, p)); mostrado.current = v; setVals(v); },
    });
  }, [matriz]);
  return vals;
}

/** Progreso de la entrada 0 → 1 (una sola vez al montar). Con movimiento reducido o demasiados puntos devuelve 1 de entrada. */
export function useEntrada(n = 0) {
  const [p, setP] = useState(() => (debeAnimar(n) ? 0 : 1));
  useEffect(() => {
    if (p >= 1) return undefined;
    return animar({ duracion: MOVIMIENTO.entrada, alCuadro: setP });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return p;
}
