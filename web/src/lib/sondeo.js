/**
 * Sondeo periódico que se calla mientras la pestaña está oculta.
 *
 * Antes cada página pedía su JSON cada N segundos aunque nadie la mirara: una pestaña olvidada, o varios dispositivos abiertos, multiplicaban
 * las peticiones por nada. Acá, con la pestaña oculta no se pide; al volver a verse se pide UNA vez enseguida (si no, se vería un dato de hace
 * horas hasta el próximo tick).
 *
 * Uso: `const parar = sondear(cargar, 30_000);` y llamar a `parar()` al desmontar. La primera carga la sigue haciendo quien llama.
 */
export function sondear(fn, ms) {
  const oculta = () => typeof document !== 'undefined' && document.visibilityState === 'hidden';
  const tick = () => { if (!oculta()) fn(); };
  const alVolver = () => { if (!oculta()) fn(); };
  const id = setInterval(tick, ms);
  if (typeof document !== 'undefined') document.addEventListener('visibilitychange', alVolver);
  return () => {
    clearInterval(id);
    if (typeof document !== 'undefined') document.removeEventListener('visibilitychange', alVolver);
  };
}
