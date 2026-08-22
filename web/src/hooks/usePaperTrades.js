import { useEffect, useState } from 'react';

/**
 * paper_trades.json lo escribe signal_tracker.py, encadenado con collector.py
 * en el mismo cron. Puede no existir todavía (deploy fresco, o el cron
 * todavía no corrió una vez) — eso es un estado normal, no un error: se
 * muestra como "sin datos" en vez de una pantalla roja.
 */
export function usePaperTrades() {
  const [data, setData] = useState(null);
  const [missing, setMissing] = useState(false);

  useEffect(() => {
    let cancelled = false;

    const fetchData = async () => {
      try {
        const res = await fetch('/api/paper-trades.json');
        if (res.status === 404) {
          if (!cancelled) setMissing(true);
          return;
        }
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const json = await res.json();
        if (cancelled) return;
        setData(json);
        setMissing(false);
      } catch {
        // Silencioso a propósito: este panel es secundario al mapa
        // principal, no tiene sentido tapar el dashboard por esto.
      }
    };

    fetchData();
    const id = window.setInterval(fetchData, 60000);
    return () => {
      cancelled = true;
      window.clearInterval(id);
    };
  }, []);

  return { data, missing };
}
