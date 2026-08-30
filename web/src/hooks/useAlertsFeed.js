import { useEffect } from 'react';
import { useMarketStore } from '../store/marketStore.js';
import { buildAlerts } from '../lib/alerts.js';
import { floorSignals, topSignals, toSignalInput } from '../lib/cycleSignals.js';

const POLL_MS = 5 * 60 * 1000;

/**
 * Alimenta las alertas del header, en cualquier página.
 *
 * Se monta en AppShell y no en cada página: los setups que detecta importan
 * estés donde estés, y perderlos por estar mirando otra sección sería el peor
 * caso. Por eso pide los tres archivos aunque la página actual sólo use uno.
 *
 * Rutas absolutas a propósito: desde /whales/ un fetch relativo a
 * 'data.json' resolvería a /whales/data.json, que no existe.
 *
 * El costo es bajo: son estáticos que sirve nginx con revalidación, así que
 * a partir del segundo poll casi siempre son 304 sin cuerpo. Un fallo de
 * cualquiera de los tres degrada a menos alertas, nunca rompe la página.
 */
export function useAlertsFeed() {
  const setAlerts = useMarketStore((s) => s.setAlerts);

  useEffect(() => {
    let alive = true;

    const getJson = async (url) => {
      try {
        const r = await fetch(url);
        return r.ok ? await r.json() : null;
      } catch {
        return null;
      }
    };

    const load = async () => {
      const [liq, informe, cycle] = await Promise.all([
        getJson('/api/liq-levels.json'),
        getJson('/informe/data.json'),
        getJson('/cycle/data.json'),
      ]);
      if (!alive) return;

      // Las señales de ciclo se cuentan acá y no en alerts.js para que ese
      // módulo quede sólo con los criterios de alerta, sin saber cómo se
      // evalúa una señal de ciclo.
      let cycleWithSignals = cycle;
      if (cycle) {
        const s = toSignalInput(cycle);
        cycleWithSignals = {
          ...cycle,
          signals: {
            floorCount: floorSignals(s).filter(([, on]) => on).length,
            topCount: topSignals(s).filter(([, on]) => on).length,
          },
        };
      }

      setAlerts(buildAlerts({ liq, informe, cycle: cycleWithSignals }));
    };

    load();
    const id = window.setInterval(load, POLL_MS);
    return () => {
      alive = false;
      window.clearInterval(id);
    };
  }, [setAlerts]);
}
