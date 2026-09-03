import { useEffect } from 'react';
import { useMarketStore } from '../store/marketStore.js';
import { buildAlerts } from '../lib/alerts.js';
import { floorSignals, topSignals, toSignalInput } from '../lib/cycleSignals.js';

const POLL_MS = 5 * 60 * 1000;

/**
 * Alimenta lo que es GLOBAL al producto, en cualquier página: las alertas del
 * algoritmo y las estadísticas del header (variación 24h, volumen, dominancia).
 *
 * Antes se llamaba useAlertsFeed y sólo hacía las alertas. Se renombró al
 * agregarle las stats: un hook llamado "alerts" que además setea el precio del
 * header es exactamente el tipo de cosa que después nadie encuentra.
 *
 * Las tres stats del header estaban declaradas en el store y renderizadas en
 * GlobalHeader, pero `setMarketStats` NO SE LLAMABA DESDE NINGÚN LADO — el
 * header mostraba "24h — / Vol 24h $—B / Dom —" permanentemente en las cuatro
 * páginas, y era indistinguible de "el socket está caído". Se alimentan desde
 * acá y no con un fetch propio porque este hook ya trae esos mismos archivos
 * para las alertas: cero pedidos de red extra.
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
export function useDashboardFeed() {
  const setAlerts = useMarketStore((s) => s.setAlerts);
  const setMarketStats = useMarketStore((s) => s.setMarketStats);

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

      // Sólo se escriben los campos que llegaron: un `undefined` pisaría el
      // valor bueno del poll anterior con "sin dato" cada vez que una de las
      // fuentes falle, que es peor que mostrar el último valor conocido.
      const market = cycle?.market ?? {};
      const stats = {};
      if (typeof market.chg24h === 'number') stats.chg24h = market.chg24h;
      if (typeof market.vol24hUsd === 'number') stats.volume24h = market.vol24hUsd;
      if (typeof cycle?.dominance?.btcPct === 'number') stats.dominance = cycle.dominance.btcPct;
      if (Object.keys(stats).length) setMarketStats(stats);
    };

    load();
    const id = window.setInterval(load, POLL_MS);
    return () => {
      alive = false;
      window.clearInterval(id);
    };
  }, [setAlerts, setMarketStats]);
}
