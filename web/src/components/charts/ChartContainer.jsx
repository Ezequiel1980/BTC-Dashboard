import { useCallback, useRef, useState } from 'react';
import { useMarketStore } from '../../store/marketStore.js';

const TIMEFRAMES = ['15m', '1h', '4h', '1d'];
const LEVERAGES = ['3x', '5x', '10x', '25x'];

/**
 * Carcasa de gráficos: toolbar (timeframe + visibilidad de series) y capa de
 * crosshair/tooltip unificada.
 *
 * Deliberadamente NO dibuja nada. El gráfico real (lightweight-charts,
 * canvas propio, lo que sea) se pasa como children y recibe por render-prop
 * el estado del cursor. Así la interacción se implementa UNA vez y no una
 * por gráfico, que es de donde venía la inconsistencia: el heatmap tenía su
 * propio manejo de hover y el resto no tenía ninguno.
 */
export default function ChartContainer({
  title,
  subtitle,
  children,
  showTimeframes = true,
  showLeverages = false,
  /** (px:{x,y}) => ({ price, volumeUsd, volumeBtc, leverage, ... }) | null */
  resolvePoint,
  height = 420,
}) {
  const timeframe = useMarketStore((s) => s.timeframe);
  const setTimeframe = useMarketStore((s) => s.setTimeframe);
  const visibleLeverages = useMarketStore((s) => s.visibleLeverages);
  const toggleLeverage = useMarketStore((s) => s.toggleLeverage);

  const [cursor, setCursor] = useState(null); // {x,y,data}
  const bodyRef = useRef(null);

  const onMove = useCallback(
    (e) => {
      const el = bodyRef.current;
      if (!el) return;
      const r = el.getBoundingClientRect();
      const x = e.clientX - r.left;
      const y = e.clientY - r.top;
      setCursor({ x, y, data: resolvePoint ? resolvePoint({ x, y, width: r.width, height: r.height }) : null });
    },
    [resolvePoint]
  );

  return (
    <section className="overflow-hidden rounded-xl border border-line bg-surface">
      <div className="flex flex-wrap items-center gap-3 border-b border-line-soft px-5 py-3">
        <div className="min-w-0">
          <h2 className="font-display text-[12.5px] font-bold uppercase tracking-wider text-dim">{title}</h2>
          {subtitle && <p className="mt-0.5 truncate text-[10.5px] text-faint">{subtitle}</p>}
        </div>

        <div className="ml-auto flex flex-wrap items-center gap-3">
          {showLeverages && (
            <div className="flex items-center gap-1">
              <span className="mr-1 text-[9.5px] uppercase tracking-wider text-faint">Apalanc.</span>
              {LEVERAGES.map((lev) => {
                const on = visibleLeverages.includes(lev);
                return (
                  <button
                    key={lev}
                    onClick={() => toggleLeverage(lev)}
                    aria-pressed={on}
                    className={`rounded-md border px-2 py-1 text-[10.5px] font-semibold transition-colors ${
                      on
                        ? 'border-warn/40 bg-warn-soft text-warn'
                        : 'border-line bg-surface-2 text-faint hover:text-dim'
                    }`}
                  >
                    {lev}
                  </button>
                );
              })}
            </div>
          )}

          {showTimeframes && (
            <div className="flex overflow-hidden rounded-md border border-line">
              {TIMEFRAMES.map((tf) => (
                <button
                  key={tf}
                  onClick={() => setTimeframe(tf)}
                  aria-pressed={timeframe === tf}
                  className={`px-2.5 py-1 text-[10.5px] font-semibold transition-colors ${
                    timeframe === tf ? 'bg-surface-3 text-txt' : 'bg-surface-2 text-faint hover:text-dim'
                  }`}
                >
                  {tf}
                </button>
              ))}
            </div>
          )}
        </div>
      </div>

      <div
        ref={bodyRef}
        style={{ height }}
        className="relative"
        onMouseMove={onMove}
        onMouseLeave={() => setCursor(null)}
      >
        {typeof children === 'function' ? children({ cursor, timeframe, visibleLeverages }) : children}

        {/* Crosshair: pointer-events-none para no robarle el mouse al canvas. */}
        {cursor && (
          <div className="pointer-events-none absolute inset-0 z-10">
            <div className="absolute h-full border-l border-dashed border-dim/35" style={{ left: cursor.x }} />
            <div className="absolute w-full border-t border-dashed border-dim/35" style={{ top: cursor.y }} />
            {cursor.data && <CursorTooltip x={cursor.x} y={cursor.y} data={cursor.data} />}
          </div>
        )}
      </div>
    </section>
  );
}

/** Tooltip unificado: mismo formato de precio/volumen en todos los gráficos. */
function CursorTooltip({ x, y, data }) {
  // Salta al otro lado del cursor cerca del borde para no salirse del panel.
  const flip = x > 320;
  return (
    <div
      className="absolute z-20 min-w-[168px] rounded-lg border border-line bg-surface-3/97 px-3 py-2 shadow-xl backdrop-blur"
      style={{ left: flip ? x - 180 : x + 14, top: Math.max(4, y - 12) }}
    >
      {data.price != null && (
        <div className="tabular font-display text-[13px] font-bold text-txt">
          ${data.price.toLocaleString('en-US', { maximumFractionDigits: 0 })}
        </div>
      )}
      <dl className="mt-1 space-y-0.5">
        {data.volumeUsd != null && <Row label="Volumen" value={`$${(data.volumeUsd / 1e6).toFixed(2)}M`} />}
        {data.volumeBtc != null && <Row label="BTC" value={data.volumeBtc.toFixed(2)} />}
        {data.leverage && <Row label="Apalanc." value={data.leverage} />}
        {data.distancePct != null && (
          <Row label="Distancia" value={`${data.distancePct >= 0 ? '+' : ''}${data.distancePct.toFixed(2)}%`} />
        )}
      </dl>
    </div>
  );
}

function Row({ label, value }) {
  return (
    <div className="flex justify-between gap-4 text-[10.5px]">
      <dt className="text-faint">{label}</dt>
      <dd className="tabular font-semibold text-dim">{value}</dd>
    </div>
  );
}
