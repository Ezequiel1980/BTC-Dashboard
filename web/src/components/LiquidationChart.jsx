import { useEffect, useMemo, useRef, useState } from 'react';
import {
  CandlestickSeries,
  createChart,
  createSeriesMarkers,
  LineStyle,
} from 'lightweight-charts';
import { HeatmapPrimitive } from '../lib/heatmapPrimitive.js';
import { ProfilePrimitive } from '../lib/profilePrimitive.js';
import { fetchKlines, INTERVALS } from '../lib/binance.js';

const LEVERAGES = ['x3', 'x5', 'x10', 'x25'];

/** Segundos que dura una vela de cada timeframe. */
const TF_SECONDS = { '15m': 900, '1h': 3600, '4h': 14400, '1d': 86400, '1w': 604800 };

/** Cuántas liquidaciones se marcan en el chart. Más satura el gráfico. */
const MAX_MARKERS = 40;

const THEME = {
  bg: '#12141c',
  grid: '#1e222d',
  text: '#8b90a3',
  border: '#272b38',
  up: '#26a69a',
  down: '#ef5350',
  price: '#5b8def',
};

/**
 * Convierte el heatmap del collector al formato del primitive, sumando las
 * combinaciones de apalancamiento y lado que estén seleccionadas.
 *
 * El collector entrega z_by_leverage[lev][side][fila_precio][col_tiempo].
 */
function prepareHeatmap(heatmap, selectedLeverage, sides) {
  if (!heatmap) return null;

  const { times, prices, bucket, z_by_leverage: byLev } = heatmap;
  const levs = selectedLeverage === 'all' ? LEVERAGES : [selectedLeverage];

  const z = prices.map((_, r) =>
    times.map((__, c) => {
      let sum = 0;
      for (const lev of levs) {
        for (const side of sides) {
          sum += byLev[lev]?.[side]?.[r]?.[c] ?? 0;
        }
      }
      return sum;
    })
  );

  let max = 0;
  for (const row of z) for (const v of row) if (v > max) max = v;

  return {
    times: times.map((t) => Date.parse(t) / 1000),
    prices,
    bucket,
    z,
    max,
  };
}

/**
 * Agrupa los pools en niveles para el perfil lateral. Usa los pools y no el
 * heatmap porque tienen mejor resolución de precio (buckets de $250 contra
 * las 50 filas del heatmap).
 */
function prepareProfile(pools, selectedLeverage, sides, priceBucket) {
  if (!pools) return null;

  const levs = selectedLeverage === 'all' ? LEVERAGES : [selectedLeverage];
  const acc = new Map();

  for (const lev of levs) {
    for (const p of pools[lev] ?? []) {
      if (!sides.includes(p.side)) continue;
      const key = `${p.price}|${p.side}`;
      acc.set(key, (acc.get(key) ?? 0) + p.volume);
    }
  }

  if (!acc.size) return null;

  const levels = [...acc.entries()].map(([key, volume]) => {
    const [price, side] = key.split('|');
    return { price: Number(price), volume, side };
  });

  return {
    levels,
    max: Math.max(...levels.map((l) => l.volume)),
    bucket: priceBucket || 250,
  };
}

export default function LiquidationChart({
  heatmap,
  pools,
  priceBucket,
  currentPrice,
  selectedLeverage,
  sides,
  livePrice,
  liquidations = [],
}) {
  const containerRef = useRef(null);
  const chartRef = useRef(null);
  const seriesRef = useRef(null);
  const primitiveRef = useRef(null);
  const profileRef = useRef(null);
  const priceLineRef = useRef(null);
  const markersRef = useRef(null);
  const lastBarRef = useRef(null);
  const flashedRef = useRef(0);
  const candlesRef = useRef(null);
  const heatmapRef = useRef(null);
  const framedRef = useRef(false);

  const [timeframe, setTimeframe] = useState('4h');
  const [candleError, setCandleError] = useState(null);

  // --- Crear el chart una sola vez -----------------------------------------
  useEffect(() => {
    const chart = createChart(containerRef.current, {
      autoSize: true,
      layout: {
        background: { color: THEME.bg },
        textColor: THEME.text,
        fontFamily:
          "ui-sans-serif, system-ui, -apple-system, 'Segoe UI', sans-serif",
        attributionLogo: false,
      },
      grid: {
        vertLines: { color: THEME.grid },
        horzLines: { color: THEME.grid },
      },
      rightPriceScale: { borderColor: THEME.border },
      timeScale: { borderColor: THEME.border, timeVisible: true, rightOffset: 6 },
      crosshair: {
        mode: 0, // libre, como en TradingView
        vertLine: { color: THEME.text, width: 1, style: LineStyle.Dashed, labelBackgroundColor: THEME.grid },
        horzLine: { color: THEME.text, width: 1, style: LineStyle.Dashed, labelBackgroundColor: THEME.grid },
      },
    });

    const series = chart.addSeries(CandlestickSeries, {
      upColor: THEME.up,
      downColor: THEME.down,
      borderUpColor: THEME.up,
      borderDownColor: THEME.down,
      wickUpColor: THEME.up,
      wickDownColor: THEME.down,
    });

    const primitive = new HeatmapPrimitive();
    series.attachPrimitive(primitive);

    const profile = new ProfilePrimitive();
    series.attachPrimitive(profile);

    chartRef.current = chart;
    seriesRef.current = series;
    primitiveRef.current = primitive;
    profileRef.current = profile;
    markersRef.current = createSeriesMarkers(series, []);

    return () => {
      chart.remove();
      chartRef.current = null;
      seriesRef.current = null;
      primitiveRef.current = null;
      profileRef.current = null;
      priceLineRef.current = null;
      markersRef.current = null;
      lastBarRef.current = null;
    };
  }, []);

  // --- Encuadre inicial: cubrir el heatmap completo, no un número fijo ------
  // El heatmap ya NO tiene un largo fijo (antes eran siempre 30 columnas =
  // 5 días): ahora arranca en el pool vivo más viejo y puede ser de días o de
  // semanas según cuánto tarden en liquidarse. Encuadrar a "las últimas 70
  // velas" quedaba bien para 30 columnas de 4h, pero recortaba la mitad del
  // heatmap apenas éste creciera más — o sobraba de más en 15m.
  function frameToHeatmap() {
    const candles = candlesRef.current;
    const hm = heatmapRef.current;
    if (!candles?.length || !chartRef.current) return;

    let fromIdx;
    if (hm?.times?.length) {
      // Índice de la vela cargada más cercana al comienzo real del heatmap.
      const oldestHeatmapSec = new Date(hm.times[0]).getTime() / 1000;
      const i = candles.findIndex((c) => c.time >= oldestHeatmapSec);
      fromIdx = i === -1 ? 0 : i;
    } else {
      // El heatmap todavía no llegó (primera carga): se aproxima con 30 días
      // a este timeframe, se corrige solo apenas heatmap esté disponible.
      const perDay = 86400 / TF_SECONDS[timeframe];
      fromIdx = candles.length - 30 * perDay;
    }

    chartRef.current.timeScale().setVisibleLogicalRange({
      from: Math.max(0, fromIdx - 4), // un margen chico a la izquierda del pool más viejo
      to: candles.length + 6,
    });
    framedRef.current = true;
  }

  // Re-encuadra cuando llega/actualiza el heatmap, SÓLO si todavía no se
  // encuadró con datos reales: los refrescos de heatmap son cada 15 min y no
  // tienen que pisarle el zoom/pan a alguien que ya está mirando el gráfico.
  useEffect(() => {
    heatmapRef.current = heatmap;
    if (!framedRef.current) frameToHeatmap();
  }, [heatmap]);

  // --- Velas: se recargan al cambiar el timeframe ---------------------------
  useEffect(() => {
    let cancelled = false;
    framedRef.current = false;

    // Sin tercer argumento: cubre la misma profundidad calendario (250 días)
    // en cualquier timeframe, paginando Binance si hace falta. Ver binance.js.
    fetchKlines('BTCUSDT', timeframe)
      .then((candles) => {
        if (cancelled || !seriesRef.current) return;
        seriesRef.current.setData(candles);
        lastBarRef.current = candles[candles.length - 1] ?? null;
        candlesRef.current = candles;
        setCandleError(null);
        frameToHeatmap();
      })
      .catch((err) => {
        if (!cancelled) setCandleError(err.message);
      });

    return () => {
      cancelled = true;
    };
  }, [timeframe]);

  // --- Heatmap --------------------------------------------------------------
  const prepared = useMemo(
    () => prepareHeatmap(heatmap, selectedLeverage, sides),
    [heatmap, selectedLeverage, sides]
  );

  useEffect(() => {
    primitiveRef.current?.setData(prepared);
  }, [prepared]);

  // --- Perfil de liquidez lateral -------------------------------------------
  const profile = useMemo(
    () => prepareProfile(pools, selectedLeverage, sides, priceBucket),
    [pools, selectedLeverage, sides, priceBucket]
  );

  useEffect(() => {
    profileRef.current?.setData(profile);
  }, [profile]);

  // --- Vela en vivo ---------------------------------------------------------
  // Cada tick del WebSocket extiende la última vela. Cuando el precio cruza al
  // siguiente período, se abre una vela nueva sin volver a pedir el histórico.
  useEffect(() => {
    const series = seriesRef.current;
    const bar = lastBarRef.current;
    if (!series || !bar || !livePrice) return;

    const step = TF_SECONDS[timeframe];
    const barStart = Math.floor(Date.now() / 1000 / step) * step;

    let next;
    if (barStart > bar.time) {
      next = { time: barStart, open: livePrice, high: livePrice, low: livePrice, close: livePrice };
    } else {
      next = {
        ...bar,
        high: Math.max(bar.high, livePrice),
        low: Math.min(bar.low, livePrice),
        close: livePrice,
      };
    }

    lastBarRef.current = next;
    series.update(next);
  }, [livePrice, timeframe]);

  // --- Liquidaciones: marcadores y destello ---------------------------------
  useEffect(() => {
    if (!markersRef.current) return;

    markersRef.current.setMarkers(
      liquidations.slice(-MAX_MARKERS).map((liq) => ({
        time: Math.floor(liq.time ?? Date.parse(liq.timestamp) / 1000),
        position: 'atPriceMiddle',
        price: liq.price,
        shape: liq.side === 'long' ? 'arrowDown' : 'arrowUp',
        color: liq.side === 'long' ? '#ef5350' : '#26a69a',
        size: 0.6,
      }))
    );

    // Sólo las nuevas destellan: al re-renderizar por otra causa, las viejas
    // no tienen que volver a encenderse.
    const fresh = liquidations.slice(flashedRef.current);
    flashedRef.current = liquidations.length;
    for (const liq of fresh) {
      primitiveRef.current?.flash(liq.price, liq.side);
    }
  }, [liquidations]);

  // --- Línea de precio actual -----------------------------------------------
  useEffect(() => {
    const series = seriesRef.current;
    if (!series || !currentPrice) return;

    if (priceLineRef.current) series.removePriceLine(priceLineRef.current);
    priceLineRef.current = series.createPriceLine({
      price: currentPrice,
      color: THEME.price,
      lineWidth: 1,
      lineStyle: LineStyle.Dotted,
      axisLabelVisible: true,
      title: 'spot',
    });
  }, [currentPrice]);

  return (
    <div className="relative">
      <div className="mb-2 flex items-center gap-2">
        <div className="flex overflow-hidden rounded border border-[#272b38]">
          {INTERVALS.map((iv) => (
            <button
              key={iv.id}
              onClick={() => setTimeframe(iv.id)}
              className={`px-2.5 py-1 text-xs font-medium transition-colors ${
                timeframe === iv.id
                  ? 'bg-[#2a2f3e] text-gray-100'
                  : 'text-gray-500 hover:text-gray-300'
              }`}
            >
              {iv.label}
            </button>
          ))}
        </div>

        <span className="text-[11px] text-gray-600">
          celdas de 4h · el heatmap no cambia con el timeframe
        </span>

        <div className="ml-auto flex items-center gap-2 text-[11px] text-gray-500">
          <span>menos</span>
          <span
            className="h-2 w-24 rounded-sm"
            style={{
              background:
                'linear-gradient(90deg, rgba(61,42,107,.55), rgba(142,45,124,.78), rgba(224,65,125,.86), rgba(255,158,44,.92), rgba(255,233,168,.97))',
            }}
          />
          <span>más liquidez</span>
        </div>
      </div>

      <div
        ref={containerRef}
        className="h-[560px] w-full overflow-hidden rounded border border-[#272b38]"
      />

      {candleError && (
        <div className="absolute inset-x-0 top-1/2 text-center text-sm text-red-400">
          No se pudieron cargar las velas: {candleError}
        </div>
      )}
    </div>
  );
}
