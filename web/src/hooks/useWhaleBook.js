import { useCallback, useEffect, useRef, useState } from 'react';
import { sondear } from '../lib/sondeo.js';

const POLL_MS = 15000;

/**
 * Estado del book de ballenas que escribe whale_listener.py en la VM.
 *
 * Es polling y no WebSocket a propósito: el archivo lo reescribe un daemon
 * en disco cada pocos segundos, y nginx lo sirve como estático. Abrir un
 * socket contra Binance desde acá duplicaría el trabajo que ese daemon ya
 * hace (y que además reconstruye el book completo, no un snapshot parcial).
 *
 * `keepPrevious`: ante un fetch fallido se conserva el último dato bueno
 * marcando `stale`, en vez de vaciar la pantalla. Un hipo de red de 15s no
 * debería borrar el book que estabas mirando.
 */
export function useWhaleBook() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);
  const [stale, setStale] = useState(false);
  const alive = useRef(true);

  const load = useCallback(async () => {
    try {
      const r = await fetch('/whales/whale_state.json', { cache: 'no-cache' });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const json = await r.json();
      if (!alive.current) return;
      setData(json);
      setError(null);
      setStale(false);
    } catch (e) {
      if (!alive.current) return;
      setError(e.message);
      // Sólo se marca stale si ya había datos; si nunca cargó, es un error real.
      setStale((prev) => prev || Boolean(dataRef.current));
    } finally {
      if (alive.current) setLoading(false);
    }
  }, []);

  // Ref espejo para que `load` no dependa de `data` (evita recrear el
  // intervalo en cada refresco).
  const dataRef = useRef(null);
  useEffect(() => {
    dataRef.current = data;
  }, [data]);

  useEffect(() => {
    alive.current = true;
    load();
    const parar = sondear(load, POLL_MS);
    return () => {
      alive.current = false;
      parar();
    };
  }, [load]);

  return { data, error, loading, stale, reload: load };
}
