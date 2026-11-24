import { useCallback, useState } from 'react';
import { normalizarCfgPosicion } from '../../lib/mapaProPosicion.js';

const CLAVE = 'liq.mapaPro.posicion.v1';

function leer() {
  try { return normalizarCfgPosicion(JSON.parse(window.localStorage.getItem(CLAVE) ?? 'null')); } catch { return normalizarCfgPosicion(null); }
}

/** La configuración de las herramientas de posición (modo de colocación, stop en %, R:R, riesgo en USD), que se recuerda entre visitas. */
export function usePosicionCfg() {
  const [cfg, setCfgCrudo] = useState(leer);
  const setCfg = useCallback((cambios) => {
    setCfgCrudo((previa) => {
      const nueva = normalizarCfgPosicion({ ...previa, ...cambios });
      try { window.localStorage.setItem(CLAVE, JSON.stringify(nueva)); } catch { /* sin almacenamiento funciona igual */ }
      return nueva;
    });
  }, []);
  return [cfg, setCfg];
}
