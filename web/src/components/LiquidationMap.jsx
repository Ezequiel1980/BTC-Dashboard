import { useState, useEffect, useMemo } from 'react';
import LiquidationChart from './LiquidationChart.jsx';
import StrategyPanel from './StrategyPanel.jsx';
import { useLiveMarket } from '../hooks/useLiveMarket.js';

/**
 * LiquidationMap — dashboard de pools de liquidación BTC/USDT.
 *
 * El chart (velas + heatmap superpuesto) vive en LiquidationChart.
 * Acá viven el estado de los datos, los controles y la lectura rápida.
 */

const LEVERAGES = ['x3', 'x5', 'x10', 'x25'];

const LEV_COLOR = {
  x3: '#5b8def',
  x5: '#26a69a',
  x10: '#e8b339',
  x25: '#ef5350',
};

const fmtUsd = (n) =>
  n.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

const fmtBtc = (n) =>
  n.toLocaleString('en-US', { minimumFractionDigits: 1, maximumFractionDigits: 1 });

/** Cantidades de BTC: 3 decimales como máximo, sin ceros de relleno ni ruido
 *  de punto flotante (0.1 + 0.2 y esas cosas). */
const fmtQty = (n) =>
  n.toLocaleString('en-US', { maximumFractionDigits: 3 });

export function LiquidationMap() {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [selectedLeverage, setSelectedLeverage] = useState('all');
  const [sideFilter, setSideFilter] = useState('both');

  // Array estable: se pasa como dependencia de useMemo en el chart, y uno
  // nuevo en cada render recalcularía el heatmap sin necesidad.
  const sides = useMemo(
    () => (sideFilter === 'both' ? ['long', 'short'] : [sideFilter]),
    [sideFilter]
  );

  // Precio y liquidaciones vienen directo de Binance, sin pasar por la VM
  const live = useLiveMarket('btcusdt');

  useEffect(() => {
    let cancelled = false;

    const fetchData = async () => {
      try {
        const response = await fetch('/api/liq-levels.json');
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const json = await response.json();
        if (cancelled) return;
        setData(json);
        setError(null);
      } catch (err) {
        if (cancelled) return;
        setError(err.message);
      } finally {
        if (!cancelled) setLoading(false);
      }
    };

    fetchData();
    const id = window.setInterval(fetchData, 60000);

    return () => {
      cancelled = true;
      window.clearInterval(id);
    };
  }, []);

  if (loading) {
    return <div className="p-8 text-center text-gray-500">Cargando pools de liquidación…</div>;
  }
  if (error) {
    return <div className="p-8 text-center text-red-400">Error: {error}</div>;
  }
  if (!data) {
    return <div className="p-8 text-center text-gray-500">Sin datos disponibles</div>;
  }

  return (
    <div className="rounded-lg border border-[#272b38] bg-[#171a23] p-4">
      <Header
        data={data}
        live={live}
        selectedLeverage={selectedLeverage}
        onSelectLeverage={setSelectedLeverage}
        sideFilter={sideFilter}
        onSelectSide={setSideFilter}
      />

      <StatStrip data={data} pools={data.pools} price={live.price ?? data.price} />

      <div className="mt-3 grid grid-cols-1 gap-4 xl:grid-cols-[1fr_260px]">
        <LiquidationChart
          heatmap={data.heatmap}
          pools={data.pools}
          priceBucket={data.metadata.price_bucket}
          currentPrice={data.price}
          selectedLeverage={selectedLeverage}
          sides={sides}
          livePrice={live.price}
          liquidations={live.liquidations}
        />
        <SideProfile
          pools={data.pools}
          currentPrice={live.price ?? data.price}
        />
      </div>

      <div className="mt-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
        {LEVERAGES.map((lev) => (
          <LeverageStats
            key={lev}
            leverage={lev}
            pool={data.pools[lev]}
            currentPrice={data.price}
          />
        ))}
      </div>

      <RecentLiquidations live={live.liquidations} fromCollector={data.liquidations_executed} />

      <StrategyPanel
        scorecard={data.metadata.scorecard}
        cascade={data.metadata.cascade}
        concentrationZones={data.metadata.concentration_zones}
        currentPrice={live.price ?? data.price}
      />
    </div>
  );
}

const STATUS_STYLE = {
  live: { dot: 'bg-[#26a69a]', text: 'text-gray-500', label: 'en vivo' },
  connecting: { dot: 'bg-amber-400', text: 'text-amber-400', label: 'conectando…' },
  reconnecting: { dot: 'bg-red-400', text: 'text-red-400', label: 'reconectando…' },
};

/** A los cuántos minutos de antigüedad se considera que algo anda mal.
 *  El cron corre cada 15, así que 35 da margen para una corrida fallida. */
const STALE_AFTER_MIN = 35;

/**
 * Avisa si el JSON dejó de actualizarse. Sin esto el dashboard muestra pools
 * de hace tres días con total naturalidad y nadie se entera de que el
 * collector murió.
 */
function StaleWarning({ timestamp }) {
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), 60000);
    return () => window.clearInterval(id);
  }, []);

  const minutes = Math.floor((now - Date.parse(timestamp)) / 60000);
  if (minutes < STALE_AFTER_MIN) return null;

  const age =
    minutes < 120 ? `${minutes} min` : `${Math.floor(minutes / 60)} h`;

  return (
    <span
      className="rounded bg-red-500/15 px-1.5 py-0.5 text-red-400"
      title="El cron del collector corre cada 15 min. Revisá: tail ~/liq-collector/collector.log"
    >
      collector sin actualizar hace {age}
    </span>
  );
}

const SIDE_OPTIONS = [
  { id: 'both', label: 'Ambos', color: null },
  { id: 'long', label: 'Longs', color: '#ef5350' },
  { id: 'short', label: 'Shorts', color: '#26a69a' },
];

function Header({
  data,
  live,
  selectedLeverage,
  onSelectLeverage,
  sideFilter,
  onSelectSide,
}) {
  const status = STATUS_STYLE[live.status] ?? STATUS_STYLE.connecting;
  const price = live.price ?? data.price;
  const tickColor =
    live.tick > 0 ? 'text-[#26a69a]' : live.tick < 0 ? 'text-[#ef5350]' : 'text-gray-100';

  return (
    <div className="flex flex-wrap items-start justify-between gap-4">
      <div>
        <h1 className="text-xl font-semibold text-gray-100">
          BTC/USDT · Liquidation Pools
        </h1>
        <p className="mt-0.5 flex flex-wrap items-center gap-2 text-xs text-gray-500">
          <span>pools de {new Date(data.timestamp).toLocaleTimeString()}</span>
          {data.stale && (
            <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-amber-400">
              datos cacheados — Binance no respondió
            </span>
          )}
          <StaleWarning timestamp={data.timestamp} />
        </p>

        <div className="mt-3 flex flex-wrap items-center gap-1.5">
          {['all', ...LEVERAGES].map((lev) => (
            <button
              key={lev}
              onClick={() => onSelectLeverage(lev)}
              className={`rounded border px-2.5 py-1 text-xs font-medium transition-colors ${
                selectedLeverage === lev
                  ? 'border-transparent bg-[#2a2f3e] text-gray-100'
                  : 'border-[#272b38] text-gray-500 hover:text-gray-300'
              }`}
              style={
                selectedLeverage === lev && lev !== 'all'
                  ? { color: LEV_COLOR[lev] }
                  : undefined
              }
            >
              {lev === 'all' ? 'Todos' : lev}
            </button>
          ))}

          <span className="mx-1 h-4 w-px bg-[#272b38]" />

          {SIDE_OPTIONS.map((opt) => (
            <button
              key={opt.id}
              onClick={() => onSelectSide(opt.id)}
              className={`rounded border px-2.5 py-1 text-xs font-medium transition-colors ${
                sideFilter === opt.id
                  ? 'border-transparent bg-[#2a2f3e] text-gray-100'
                  : 'border-[#272b38] text-gray-500 hover:text-gray-300'
              }`}
              style={
                sideFilter === opt.id && opt.color ? { color: opt.color } : undefined
              }
            >
              {opt.label}
            </button>
          ))}
        </div>
      </div>

      <div className="text-right">
        <div
          className={`font-mono text-3xl font-semibold tabular-nums transition-colors duration-150 ${tickColor}`}
        >
          ${fmtUsd(price)}
        </div>
        <p className={`flex items-center justify-end gap-1.5 text-xs ${status.text}`}>
          <span className={`inline-block h-1.5 w-1.5 rounded-full ${status.dot}`} />
          {status.label}
        </p>
        <div className="mt-2 flex justify-end gap-2">
          <a
            href="/cycle/"
            className="inline-block rounded border border-[#272b38] px-2.5 py-1 text-xs font-medium text-gray-500 transition-colors hover:text-gray-300"
          >
            BTC Cycle Terminal →
          </a>
          <a
            href="/informe/"
            className="inline-block rounded border border-[#272b38] px-2.5 py-1 text-xs font-medium text-gray-500 transition-colors hover:text-gray-300"
          >
            Informe Diario →
          </a>
          <a
            href="/whales/"
            className="inline-block rounded border border-[#272b38] px-2.5 py-1 text-xs font-medium text-gray-500 transition-colors hover:text-gray-300"
          >
            Ballenas →
          </a>
        </div>
      </div>
    </div>
  );
}

/**
 * Barra de lectura rápida. Lo que un trader quiere saber sin buscar:
 * de qué lado hay más para barrer, y qué tan cerca está.
 */
function StatStrip({ data, pools, price }) {
  const stats = useMemo(() => {
    let above = 0;
    let below = 0;
    let nearest = null;

    for (const lev of LEVERAGES) {
      for (const p of pools[lev] ?? []) {
        if (p.price > price) above += p.volume;
        else below += p.volume;

        if (!nearest || Math.abs(p.price - price) < Math.abs(nearest.price - price)) {
          nearest = { ...p, lev };
        }
      }
    }

    const total = above + below;
    return {
      above,
      below,
      skew: total ? ((above - below) / total) * 100 : 0,
      nearest,
    };
  }, [pools, price]);

  const meta = data.metadata;

  const cells = [
    {
      label: 'Shorts arriba',
      value: `${fmtBtc(stats.above)} BTC`,
      color: '#26a69a',
    },
    {
      label: 'Longs abajo',
      value: `${fmtBtc(stats.below)} BTC`,
      color: '#ef5350',
    },
    {
      label: 'Presión',
      value: `${stats.skew > 0 ? '+' : ''}${stats.skew.toFixed(0)}%`,
      color: stats.skew > 0 ? '#26a69a' : '#ef5350',
      hint: stats.skew > 0 ? 'hacia arriba' : 'hacia abajo',
    },
    {
      // Score de imán (M2): pondera cada pool por volumen Y cercanía, no
      // sólo por volumen como "Presión". Un pool grande a 2% pesa más acá
      // que uno igual de grande a 20% — que es justamente la parte que la
      // Presión simple no distingue.
      label: 'Imán',
      value: meta.magnet
        ? `${meta.magnet.score > 0 ? '+' : ''}${(meta.magnet.score * 100).toFixed(0)}%`
        : '—',
      color: (meta.magnet?.score ?? 0) >= 0 ? '#26a69a' : '#ef5350',
      hint: meta.magnet
        ? (meta.magnet.score > 0 ? 'liquidez cercana tira arriba' : 'liquidez cercana tira abajo')
        : null,
    },
    {
      label: 'Nivel más cercano',
      value: stats.nearest ? `$${fmtUsd(stats.nearest.price)}` : '—',
      color: stats.nearest?.side === 'long' ? '#ef5350' : '#26a69a',
      hint: stats.nearest
        ? `${stats.nearest.lev} · ${(
            (Math.abs(stats.nearest.price - price) / price) *
            100
          ).toFixed(1)}%`
        : null,
    },
    {
      label: 'Longs',
      value: `${(meta.long_share * 100).toFixed(0)}%`,
      color: meta.long_share >= 0.5 ? '#26a69a' : '#ef5350',
      // "real" = dato de posicionamiento de Binance; "funding" = estimado,
      // sólo aparece si ese endpoint falló en la corrida del collector.
      hint: meta.long_share_source === 'position_ratio' ? 'dato real' : 'estimado (funding)',
    },
    {
      label: 'Cohortes activas',
      value: meta.active_cohorts,
      hint: `decay ${meta.decay_half_life_days}d`,
    },
  ];

  return (
    <div className="mt-3 grid grid-cols-2 gap-px overflow-hidden rounded border border-[#272b38] bg-[#272b38] sm:grid-cols-3 lg:grid-cols-7">
      {cells.map((c) => (
        <div key={c.label} className="bg-[#12141c] px-3 py-2">
          <div className="text-[10px] uppercase tracking-wider text-gray-600">
            {c.label}
          </div>
          <div
            className="font-mono text-sm font-medium tabular-nums"
            style={{ color: c.color ?? '#d1d5db' }}
          >
            {c.value}
          </div>
          {c.hint && <div className="text-[10px] text-gray-600">{c.hint}</div>}
        </div>
      ))}
    </div>
  );
}

/**
 * Perfil de liquidez: cuánto volumen hay arriba (shorts) y abajo (longs) del
 * precio, por apalancamiento. Barras en CSS — no justifica un motor de gráficos.
 */
function SideProfile({ pools, currentPrice }) {
  const rows = useMemo(() => {
    return LEVERAGES.map((lev) => {
      const pool = pools[lev] || [];
      const above = pool
        .filter((p) => p.price > currentPrice)
        .reduce((s, p) => s + p.volume, 0);
      const below = pool
        .filter((p) => p.price <= currentPrice)
        .reduce((s, p) => s + p.volume, 0);
      return { lev, above, below };
    });
  }, [pools, currentPrice]);

  const max = Math.max(1, ...rows.flatMap((r) => [r.above, r.below]));

  const totalAbove = rows.reduce((s, r) => s + r.above, 0);
  const totalBelow = rows.reduce((s, r) => s + r.below, 0);

  return (
    <div className="rounded border border-[#272b38] bg-[#12141c] p-3">
      <h2 className="text-[11px] font-semibold uppercase tracking-wider text-gray-500">
        Liquidez por lado
      </h2>

      <div className="mt-3 space-y-3">
        {rows.map(({ lev, above, below }) => (
          <div key={lev}>
            <div className="flex items-baseline justify-between text-xs">
              <span className="font-medium" style={{ color: LEV_COLOR[lev] }}>
                {lev}
              </span>
              <span className="font-mono tabular-nums text-gray-600">
                {fmtBtc(above + below)}
              </span>
            </div>

            {/* Arriba del precio = shorts; abajo = longs.
                Los wrappers llevan altura explícita: con `items-center` el
                flex no los estira y las barras colapsan a cero. */}
            <div className="mt-1 flex gap-px">
              <div className="flex h-2 flex-1 justify-end">
                <div
                  className="rounded-l-sm bg-[#ef5350]"
                  style={{ width: `${(below / max) * 100}%` }}
                  title={`${fmtBtc(below)} BTC de longs abajo`}
                />
              </div>
              <div className="w-px bg-gray-600" />
              <div className="flex h-2 flex-1">
                <div
                  className="rounded-r-sm bg-[#26a69a]"
                  style={{ width: `${(above / max) * 100}%` }}
                  title={`${fmtBtc(above)} BTC de shorts arriba`}
                />
              </div>
            </div>
          </div>
        ))}
      </div>

      <div className="mt-4 space-y-1 border-t border-[#272b38] pt-3 text-xs">
        <div className="flex justify-between">
          <span className="text-[#26a69a]">Shorts arriba</span>
          <span className="font-mono tabular-nums text-gray-300">
            {fmtBtc(totalAbove)} BTC
          </span>
        </div>
        <div className="flex justify-between">
          <span className="text-[#ef5350]">Longs abajo</span>
          <span className="font-mono tabular-nums text-gray-300">
            {fmtBtc(totalBelow)} BTC
          </span>
        </div>
        <div className="flex justify-between pt-1 text-gray-500">
          <span>Desbalance</span>
          <span className="font-mono tabular-nums">
            {totalAbove + totalBelow === 0
              ? '—'
              : `${(((totalAbove - totalBelow) / (totalAbove + totalBelow)) * 100).toFixed(0)}%`}
          </span>
        </div>
      </div>
    </div>
  );
}

function LeverageStats({ leverage, pool, currentPrice }) {
  if (!pool || pool.length === 0) {
    return (
      <div className="rounded border border-[#272b38] bg-[#12141c] p-3">
        <div className="text-sm font-semibold text-gray-600">{leverage}</div>
        <div className="mt-1 text-xs text-gray-700">sin niveles</div>
      </div>
    );
  }

  const total = pool.reduce((s, p) => s + p.volume, 0);
  const nearest = pool.reduce((closest, p) =>
    Math.abs(p.price - currentPrice) < Math.abs(closest.price - currentPrice) ? p : closest
  );
  const distance = ((Math.abs(nearest.price - currentPrice) / currentPrice) * 100).toFixed(1);

  return (
    <div
      className="rounded border bg-[#12141c] p-3"
      style={{ borderColor: `${LEV_COLOR[leverage]}44` }}
    >
      <div className="flex items-baseline justify-between">
        <span className="text-sm font-semibold" style={{ color: LEV_COLOR[leverage] }}>
          {leverage}
        </span>
        <span className="font-mono text-xs tabular-nums text-gray-400">
          {fmtBtc(total)} BTC
        </span>
      </div>

      <div className="mt-2 space-y-1 text-xs">
        <div className="flex justify-between">
          <span className="text-gray-600">Nivel más cercano</span>
          <span className="font-mono tabular-nums text-gray-300">
            ${fmtUsd(nearest.price)}
          </span>
        </div>
        <div className="flex justify-between">
          <span className="text-gray-600">Distancia</span>
          <span
            className="font-mono tabular-nums"
            style={{ color: nearest.side === 'long' ? '#ef5350' : '#26a69a' }}
          >
            {nearest.side === 'long' ? '−' : '+'}
            {distance}%
          </span>
        </div>
      </div>
    </div>
  );
}

/**
 * Feed de liquidaciones. Combina dos fuentes:
 *   - live: WebSocket del browser, aparecen al instante
 *   - fromCollector: las que capturó liq_listener.py en la VM, que cubren el
 *     rato en que esta pestaña no estuvo abierta
 *
 * El collector guarda el lado como BUY/SELL (el de la orden). Se normaliza a
 * long/short, que es lo que realmente se liquidó.
 */

/**
 * Clave de deduplicación tolerante a las diferencias de formato entre las dos
 * fuentes. El listener escribe el timestamp al segundo y el browser lo tiene
 * al milisegundo, así que comparar los strings crudos jamás daba match: el
 * mismo evento aparecía dos veces. Se trunca al segundo y se redondean los
 * números a la precisión que ambas fuentes garantizan.
 */
function liqKey(l) {
  const t = Math.floor(Date.parse(l.timestamp) / 1000);
  return `${t}|${Math.round(l.price * 100)}|${Math.round(l.quantity * 1000)}`;
}

function RecentLiquidations({ live = [], fromCollector = [] }) {
  const rows = useMemo(() => {
    const normalized = fromCollector.map((l) => ({
      ...l,
      side: l.side === 'SELL' || l.side === 'long' ? 'long' : 'short',
    }));

    const seen = new Set(live.map(liqKey));
    const merged = [...normalized.filter((l) => !seen.has(liqKey(l))), ...live];

    return merged
      .sort((a, b) => Date.parse(a.timestamp) - Date.parse(b.timestamp))
      .slice(-10)
      .reverse();
  }, [live, fromCollector]);

  return (
    <div className="mt-4 rounded border border-[#272b38] bg-[#12141c] p-3">
      <h2 className="text-[11px] font-semibold uppercase tracking-wider text-gray-500">
        Liquidaciones ejecutadas
      </h2>

      {rows.length === 0 ? (
        <p className="mt-2 text-xs text-gray-600">
          Esperando liquidaciones… aparecen solas cuando Binance ejecuta una.
        </p>
      ) : (
        <div className="mt-2 space-y-1">
          {rows.map((liq, i) => (
            <div key={i} className="flex justify-between font-mono text-xs tabular-nums">
              <span style={{ color: liq.side === 'long' ? '#ef5350' : '#26a69a' }}>
                {liq.side === 'long' ? 'LONG' : 'SHORT'} {fmtQty(liq.quantity)} BTC
                {' @ $'}
                {fmtUsd(liq.price)}
                {liq.demo && <span className="ml-1 text-gray-600">(demo)</span>}
              </span>
              <span className="text-gray-600">
                {new Date(liq.timestamp).toLocaleTimeString()}
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}


export default LiquidationMap;
