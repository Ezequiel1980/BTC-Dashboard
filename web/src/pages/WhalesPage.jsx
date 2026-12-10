import { useEffect, useState } from 'react';
import AppShell, { Card } from '../components/shell/AppShell.jsx';
import OrderbookVisualizer from '../components/orderbook/OrderbookVisualizer.jsx';
import KpiCard, { KpiGrid } from '../components/ui/KpiCard.jsx';
import Badge from '../components/ui/Badge.jsx';
import { useWhaleBook } from '../hooks/useWhaleBook.js';
import { useMarketSync } from '../hooks/useMarketSync.js';

const fmtM = (n) => (n == null ? '—' : `$${(n / 1e6).toFixed(1)}M`);

/**
 * Ballenas · book en vivo.
 *
 * El bloque de metodología que antes ocupaba la parte de arriba de la página
 * (un párrafo de ocho líneas sobre umbrales y confirmación) pasó a un
 * <details> plegado y a los tooltips de cada KPI: el dato queda arriba, la
 * teoría a un clic.
 */
/**
 * El contenido sin el shell, para que /smart-money/ pueda montarlo como
 * pestaña sin anidar dos sidebars. La página suelta sigue existiendo y sólo
 * agrega el shell alrededor.
 */
export function WhalesContent() {
  useMarketSync();
  const { data, error, loading, stale, reload } = useWhaleBook();

  // El "hace cuánto" de cada pared se recalcula solo, sin refetch.
  const [nowMs, setNowMs] = useState(() => Date.now());
  useEffect(() => {
    const id = window.setInterval(() => setNowMs(Date.now()), 5000);
    return () => window.clearInterval(id);
  }, []);

  const markets = data?.markets ?? {};
  const countActive = (m) => (m?.walls ?? []).filter((w) => w.status === 'active').length;
  const sumActive = (m) =>
    (m?.walls ?? []).filter((w) => w.status === 'active').reduce((s, w) => s + w.usd, 0);

  // Sin book sincronizado no hay CERO paredes: no hay DATO. Mostrar "0" y
  // "$0.0M" mientras el WebSocket está caído se lee como "no hay ninguna
  // pared en el book", que es una afirmación sobre el mercado que no podemos
  // hacer. El book de futuros se desincroniza seguido desde esta red (el
  // stream @depth de fstream a veces conecta y no entrega nada), así que
  // este estado no es raro: es habitual.
  const noData = (m) => !m || !m.synced;

  return (
    <>
      {loading && !data ? (
        <p className="p-8 text-center text-xs text-dim">cargando el book…</p>
      ) : error && !data ? (
        <Card title="Error">
          <p className="text-xs text-bear">No se pudo cargar whale_state.json ({error}).</p>
          <button
            onClick={reload}
            className="mt-3 rounded-md border border-line px-3 py-1.5 text-[length:var(--fs-2xs)] text-dim hover:bg-surface-3 hover:text-txt"
          >
            Reintentar
          </button>
        </Card>
      ) : (
        <div className="space-y-4">
          <Card
            title="Resumen"
            actions={
              <>
                {stale && <Badge tone="warn">dato viejo · reintentando</Badge>}
                <span className="text-[length:var(--fs-2xs)] text-faint">
                  {data?.updated_at
                    ? `actualizado ${new Date(data.updated_at).toLocaleTimeString('es-AR', {
                        hour: '2-digit',
                        minute: '2-digit',
                        second: '2-digit',
                      })}`
                    : ''}
                </span>
              </>
            }
          >
            <KpiGrid>
              <KpiCard
                label="Paredes spot"
                value={countActive(markets.spot)}
                empty={noData(markets.spot)}
                delta={noData(markets.spot) ? 'book desconectado' : `${fmtM(sumActive(markets.spot))} en total`}
                info="Órdenes límite activas que superaron el umbral y sobrevivieron la ventana de confirmación."
              />
              <KpiCard
                label="Paredes futuros"
                value={countActive(markets.futures)}
                empty={noData(markets.futures)}
                delta={noData(markets.futures) ? 'book desconectado' : `${fmtM(sumActive(markets.futures))} en total`}
                info="Libro distinto al de spot, con dinámica propia: no se suman entre sí."
              />
              <KpiCard
                label="Umbral"
                value={Object.entries(data?.threshold_usd ?? {})
                  .map(([, v]) => `$${(v / 1e6).toFixed(0)}M`)
                  .join(' / ')}
                delta="spot / futuros"
                info="Futuros tiene más liquidez de fondo en todo el book, así que el mismo número ahí significa algo distinto — por eso el umbral no es el mismo."
              />
              <KpiCard
                label="Confirmación"
                value={data?.confirm_seconds ?? '—'}
                unit="s"
                info="Tiempo mínimo que una orden tiene que sobrevivir para contar. Filtra el churn de market-making cerca del precio, que puede superar el umbral y desaparecer en segundos."
              />
            </KpiGrid>

            <details className="mt-4 border-t border-line-soft pt-3">
              <summary className="cursor-pointer list-none text-[length:var(--fs-2xs)] text-faint hover:text-dim">
                ▸ Metodología
              </summary>
              <p className="mt-2 text-[length:var(--fs-2xs)] leading-relaxed text-dim">
                Órdenes límite reales detectadas en el book de Binance que además quedaron a más de{' '}
                <b className="text-txt">0,4% del precio</b>. El book se reconstruye completo vía WebSocket, no por
                snapshot: esos sólo cubren ±0,2-0,4% del precio, muy poco para ver algo interesante. Spot y futuros se
                muestran por separado porque son libros distintos.{' '}
                <b className="text-txt">"Se fue" todavía no distingue si la orden se ejecutó o se canceló.</b> Los
                umbrales son provisorios: se calibraron con minutos de datos, no con las horas o días que hacen falta
                para saber cuánto dura de verdad una pared.
              </p>
            </details>
          </Card>

          <div className="grid gap-4 xl:grid-cols-2">
            <OrderbookVisualizer market={markets.spot} label="Spot" nowMs={nowMs} />
            <OrderbookVisualizer market={markets.futures} label="Futuros" nowMs={nowMs} />
          </div>
        </div>
      )}
    </>
  );
}

export default function WhalesPage() {
  return (
    <AppShell title="Ballenas · Book en vivo" activeHref="/smart-money/">
      <WhalesContent />
    </AppShell>
  );
}
