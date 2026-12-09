import { MOVIMIENTO } from './tema.js';

/**
 * Cuándo y cómo animar un gráfico.
 *
 * Regla de fondo: la animación nunca cambia el dato. El último cuadro es EXACTAMENTE el valor final, y los tooltips leen el dato
 * crudo, no el valor intermedio.
 */
export const CLAVE_MOVIMIENTO = 'lt.movimiento';

/** True si el usuario pidió menos movimiento (sistema operativo o el interruptor propio de la plataforma). */
export function movimientoReducido() {
  try {
    if (typeof window === 'undefined') return false;
    if (window.localStorage?.getItem(CLAVE_MOVIMIENTO) === 'reducido') return true;
    return !!window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches;
  } catch {
    return false;
  }
}

/** ¿El sistema operativo ya pide menos movimiento? (en ese caso el interruptor de la plataforma no puede volver a encenderlo) */
export function movimientoDelSistema() {
  try { return !!window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches; } catch { return false; }
}

/** Recuerda la preferencia y marca <html> para que el CSS apague las animaciones de entrada y las transiciones. */
export function fijarMovimientoReducido(reducido) {
  try { window.localStorage?.setItem(CLAVE_MOVIMIENTO, reducido ? 'reducido' : 'normal'); } catch { /* sin almacenamiento */ }
  try { document.documentElement.classList.toggle('lt-sin-movimiento', !!reducido); } catch { /* sin documento */ }
}

/** ¿Vale la pena animar una serie de `n` puntos ahora mismo? */
export function debeAnimar(n = 0) {
  if (movimientoReducido()) return false;
  if (typeof document !== 'undefined' && document.hidden) return false;
  return n <= MOVIMIENTO.maxPuntosAnimados;
}

export const easeOutCubic = (t) => 1 - (1 - t) ** 3;

const raf = (f) => (typeof requestAnimationFrame === 'function' ? requestAnimationFrame(f) : setTimeout(() => f(Date.now()), 16));
const sinRaf = (id) => (typeof cancelAnimationFrame === 'function' ? cancelAnimationFrame(id) : clearTimeout(id));
const ahora = () => (typeof performance !== 'undefined' ? performance.now() : Date.now());

/**
 * Corre `alCuadro(p)` con p en 0..1 (ya suavizado) durante `duracion` ms. El último llamado es SIEMPRE p === 1 exacto.
 * Devuelve `cancelar()`; cancelar no llama al último cuadro (quien cancela decide el estado final).
 */
export function animar({ duracion = MOVIMIENTO.actualizacion, alCuadro, alTerminar }) {
  let id = null;
  let vivo = true;
  const t0 = ahora();
  const paso = () => {
    if (!vivo) return;
    const lineal = duracion <= 0 ? 1 : Math.min(1, (ahora() - t0) / duracion);
    if (lineal >= 1) {
      alCuadro(1);
      vivo = false;
      alTerminar?.();
      return;
    }
    alCuadro(easeOutCubic(lineal));
    id = raf(paso);
  };
  id = raf(paso);
  return () => {
    vivo = false;
    if (id != null) sinRaf(id);
  };
}
