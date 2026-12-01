import { useState, useEffect, useMemo } from 'react';
import LiquidationChart from './LiquidationChart.jsx';
import { totalesVivos } from '../lib/denseHeatmap.js';
import { paredMasFuerte, paredRelevante, resumenTier, mayorPool } from '../lib/nivelesVivos.js';
import StrategyPanel from './StrategyPanel.jsx';
import MapaSimple from './MapaSimple.jsx';
import MapaSimpleAbajo from './MapaSimpleAbajo.jsx';
import { fmtPrecio } from '../lib/fmtPrecio.js';
import { useLiveMarket } from '../hooks/useLiveMarket.js';
import Tooltip from './ui/Tooltip.jsx';

/**
 * LiquidationMap — dashboard de pools de liquidación BTC/USDT.
 *
 * El chart (velas + heatmap superpuesto) vive en LiquidationChart.
 * Acá viven el estado de los datos, los controles y la lectura rápida.
 */

// Los pools existen en seis niveles; estos cuatro son los que se muestran.
// x3 y x5 quedan fuera porque sus niveles caen a más del 10% del precio: no
// son alcanzables en una operación intradiaria y sólo ensucian la lectura.
const LEVERAGES = ['x10', 'x25', 'x50', 'x100'];

const LEV_COLOR = {
  x3: '#5b8def',
  x5: '#00e676',
  x10: '#ffb300',
  x25: '#ff5252',
  x50: '#e0417d',
  x100: '#b14aed',
};

// Precios: decimales según la magnitud (ver lib/fmtPrecio.js).
const fmtUsd = fmtPrecio;

const fmtBtc = (n) =>
  n.toLocaleString('en-US', { minimumFractionDigits: 1, maximumFractionDigits: 1 });

/**
 * El activo base del símbolo ("ZECUSDT" -> "ZEC"), para las etiquetas de
 * cantidad del panel "Liquidez por lado".
 *
 * Antes decían "BTC" fijo porque el panel sólo existía para BTCUSDT. Al
 * habilitarlo para los otros once símbolos del núcleo (ver
 * `simbolos_mapa.py`), dejar el literal hubiera mostrado "200 BTC de longs"
 * mirando el mapa de ZEC — un número que ni siquiera está en la unidad
 * correcta, porque la división es por el precio DE ESE símbolo.
 */
const unidadDe = (symbol) => (symbol || 'BTC').replace(/USDT?$|USDC$/, '');

/** Cantidades de BTC: 3 decimales como máximo, sin ceros de relleno ni ruido
 *  de punto flotante (0.1 + 0.2 y esas cosas). */
/** Volumen en formato corto para la barra: 12.300 -> 12,3K */
const fmtCorto = (n) =>
  n == null
    ? ''
    : Math.abs(n) >= 1000
      ? `${(n / 1000).toFixed(1).replace('.', ',')}K`
      : Math.round(n).toString();

const fmtQty = (n) =>
  n.toLocaleString('en-US', { maximumFractionDigits: 3 });

/** Apalancamientos del mapa denso (liq_heatmap.py), distintos de los pools. */
const DENSE_LEVERAGES = ['x10', 'x25', 'x50', 'x100'];

/**
 * Umbral de intensidad con el que arranca el mapa.
 *
 * Era 0.1 y escondía la mayor parte de la liquidez: medido sobre los 22
 * símbolos en 4h, dejaba 8-26% de celdas pintadas cuando sin filtro hay
 * 27-44%. En los pares menos líquidos (XPL, BCH, UNI) borraba más del 70% del
 * mapa, que es de donde salía la sensación de que "casi no muestra nada".
 *
 * El default es no esconder nada. El slider sigue ahí para limpiar el ruido
 * cuando molesta, pero eso es una decisión de quien mira, no del arranque.
 */
const MIN_INTENSITY_DEFAULT = 0;

export function LiquidationMap() {
  const [data, setData] = useState(null);
  const [dense, setDense] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  // Los pools del collector existen en x3/x5/x10/x25 y el mapa denso en
  // x10/x25/x50/x100. Con un solo control, los pools muestran la intersección
  // de lo elegido; si no hay ninguno en común (por ejemplo, sólo x50 y x100),
  // se muestran todos en vez de dejar el panel vacío — los pools son otra
  // lectura, no una versión filtrada del mapa.
  const [selectedLeverage, setSelectedLeverage] = useState('all');
  const [sideFilter, setSideFilter] = useState('both');

  // Símbolo del mapa. Sólo BTCUSDT tiene pools, scorecard y cascadas (los
  // calcula collector.py, que es BTC-only); el resto de las monedas tiene
  // mapa denso y nada más. Lo que no aplica se oculta en vez de mostrar datos
  // de BTC bajo el nombre de otra moneda.
  const [symbol, setSymbol] = useState(() => {
    try {
      return window.localStorage.getItem('liqmap.symbol') || 'BTCUSDT';
    } catch {
      return 'BTCUSDT';
    }
  });
  const [symbolIndex, setSymbolIndex] = useState(null);
  const isPrimary = symbol === 'BTCUSDT';

  // Token de recarga: al incrementarse, el chart vuelve a pedir las velas y la
  // página vuelve a pedir el mapa. Es lo que dispara el botón de refrescar.
  const [reloadToken, setReloadToken] = useState(0);
  const [chartLoading, setChartLoading] = useState(false);
  const [denseLoading, setDenseLoading] = useState(false);

  // Controles del mapa denso. Viven acá y no en el chart porque son de la
  // página: el chart ya tiene bastante con dibujar.
  // Lista, no un valor: se pueden mirar varios apalancamientos a la vez.
  const [denseLeverage, setDenseLeverage] = useState(DENSE_LEVERAGES);
  const [minIntensity, setMinIntensity] = useState(MIN_INTENSITY_DEFAULT);
  const [heatOpacity, setHeatOpacity] = useState(1);
  // Mostrar sólo el tramo con interés abierto medido, sin la estimación por
  // volumen. Es el modo "nada de esto es un supuesto".
  const [soloReal, setSoloReal] = useState(false);
  const [timeframe, setTimeframe] = useState('4h');

  // Array estable: se pasa como dependencia de useMemo en el chart, y uno
  // nuevo en cada render recalcularía el heatmap sin necesidad.
  // Qué modelo está mostrando el gráfico. Lo reporta el hijo: la barra de
  // controles es una sola y vive ahí, pero este componente necesita saberlo
  // para esconder sus propios controles de cohortes.
  const [modeloGrafico, setModeloGrafico] = useState('eventos');
  // El resumen del modelo por eventos, que reporta el gráfico. Null
  // cuando manda el modelo de cohortes.
  const [resumenEventos, setResumenEventos] = useState(null);


  const sides = useMemo(
    () => (sideFilter === 'both' ? ['long', 'short'] : [sideFilter]),
    [sideFilter]
  );

  // Cuánta liquidez sigue sin barrer en cada nivel. Es el "¿qué falta?" que
  // se lee de un vistazo, sin tener que interpretar el mapa.
  const totales = useMemo(() => {
    const tf = dense?.timeframes?.[timeframe];
    if (!tf) return null;
    return totalesVivos(tf, { sides, halfLifeDays: dense?.half_life_days ?? 0 });
  }, [dense, timeframe, sides]);

  // El filtro del mapa manda también sobre los pools, en los niveles que
  // existen en los dos lados.
  useEffect(() => {
    const comunes = denseLeverage.filter((l) => LEVERAGES.includes(l));
    setSelectedLeverage(comunes.length === 1 ? comunes[0] : 'all');
  }, [denseLeverage]);

  // Qué apalancamientos tienen niveles DENTRO de la ventana de este timeframe.
  // No es cosmético: en 5m la ventana es ±6% del precio y los niveles de x10
  // caen a ±10%, o sea fuera del mapa. Sin esto, elegir x10 en 5m apagaba el
  // heatmap entero sin decir por qué.
  const denseLevels = useMemo(() => {
    const segs = dense?.timeframes?.[timeframe]?.segments;
    if (!segs) return DENSE_LEVERAGES;
    return DENSE_LEVERAGES.filter(
      (lev) => (segs[lev]?.long?.length ?? 0) + (segs[lev]?.short?.length ?? 0) > 0
    );
  }, [dense, timeframe]);

  // Al cambiar de timeframe o de moneda, los niveles disponibles cambian (en
  // 5m los de x10 caen fuera de la ventana). Se conserva la intersección, y si
  // queda vacía se vuelve a todos en vez de dejar el mapa en blanco.
  useEffect(() => {
    const validos = denseLeverage.filter((l) => denseLevels.includes(l));
    if (validos.length !== denseLeverage.length) {
      setDenseLeverage(validos.length ? validos : denseLevels);
    }
  }, [denseLevels, denseLeverage]);

  // Precio y liquidaciones vienen directo de Binance, sin pasar por la VM
  const live = useLiveMarket(symbol.toLowerCase());

  // El precio del símbolo que se está mirando.
  //
  // `data.price` es SIEMPRE de BTC —lo escribe el collector, que sólo corre
  // para BTC—, así que usarlo de respaldo fuera de BTC mostraba 81.000 en el
  // encabezado de ZEC. Fuera de BTC el respaldo correcto es el precio del
  // propio mapa por eventos, que sí es del símbolo. Mientras el socket no
  // mandó su primer trade, eso es lo único cierto que hay.
  // `data?` y no `data.`: esto corre ANTES del guard de carga de más abajo,
  // así que en el primer render `data` todavía es null.
  const precioVivo = isPrimary
    ? (live.price ?? data?.price ?? null)
    : (live.price ?? resumenEventos?.precio ?? null);

  // Las liquidaciones que van al gráfico: las del feed en vivo MÁS las que
  // dejó el collector.
  //
  // El gráfico recibía sólo `live.liquidations`, que viene del stream
  // @forceOrder de Binance — y ese stream abre pero no entrega nada desde
  // esta red. O sea que el gráfico no mostró nunca una liquidación, aunque
  // el listener de OKX tenía 594 de BTC guardadas. Se unen las dos fuentes
  // y se descartan los duplicados por timestamp y precio.
  const liquidacionesGrafico = useMemo(() => {
    const vivas = live.liquidations || [];
    // `data` es null hasta que carga el JSON: el memo corre en el primer
    // render, antes de que exista.
    const delCollector = (isPrimary ? data?.liquidations_executed : []) || [];
    const vistas = new Set(vivas.map(liqKey));
    const normal = delCollector
      .map((l) => ({
        ...l,
        side: l.side === 'SELL' || l.side === 'long' ? 'long' : 'short',
      }))
      .filter((l) => !vistas.has(liqKey(l)));
    return [...normal, ...vivas].sort(
      (a, b) => Date.parse(a.timestamp) - Date.parse(b.timestamp));
  }, [live.liquidations, data?.liquidations_executed, isPrimary]);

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

  // Qué símbolos hay. Sale del índice que escribe liq_heatmap.py y no de una
  // lista acá, que se desincronizaría apenas se agregue o saque una moneda.
  useEffect(() => {
    let cancelled = false;

    fetch('/api/liq-heatmap-index.json')
      .then((r) => (r.ok ? r.json() : null))
      .then((json) => {
        if (!cancelled && json?.symbols?.length) setSymbolIndex(json);
      })
      .catch(() => {
        /* sin índice, el selector no aparece y queda BTCUSDT */
      });

    return () => {
      cancelled = true;
    };
  }, []);

  // Heatmap denso del símbolo elegido: archivo aparte, cron aparte
  // (liq_heatmap.py, cada 5 min). Si falta no se muestra ningún error: el
  // chart cae solo al heatmap de 4h del collector.
  useEffect(() => {
    let cancelled = false;
    setDense(null); // que no se vea el mapa de la moneda anterior mientras carga
    setDenseLoading(true);

    const fetchDense = async () => {
      try {
        // cache: 'no-store' para que el botón de refrescar traiga de verdad el
        // archivo nuevo y no el que el browser ya tiene guardado.
        const response = await fetch(`/api/liq-heatmap-${symbol}.json`, { cache: 'no-store' });
        if (!response.ok) return;
        const json = await response.json();
        if (!cancelled) setDense(json);
      } catch {
        /* sin mapa denso se sigue con el de 4h */
      } finally {
        if (!cancelled) setDenseLoading(false);
      }
    };

    fetchDense();
    const id = window.setInterval(fetchDense, 300000);

    return () => {
      cancelled = true;
      window.clearInterval(id);
    };
  }, [symbol, reloadToken]);

  // Recordar la última moneda mirada: volver siempre a BTC al recargar es
  // molesto si estás siguiendo otra.
  useEffect(() => {
    try {
      window.localStorage.setItem('liqmap.symbol', symbol);
    } catch {
      /* sin localStorage se pierde la preferencia, nada más */
    }
  }, [symbol]);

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
    <div className="rounded-lg border border-line bg-surface-2 p-4">
      <Header
        data={data}
        live={live}
        precio={precioVivo}
        selectedLeverage={selectedLeverage}
        onSelectLeverage={setSelectedLeverage}
        sideFilter={sideFilter}
        onSelectSide={setSideFilter}
        symbol={symbol}
        onSelectSymbol={setSymbol}
        symbolIndex={symbolIndex}
        isPrimary={isPrimary}
        modeloGrafico={modeloGrafico}
      />

      {/* StatStrip lee del modelo por Eventos cuando hay `resumenEventos`,
          que existe para los 12 símbolos del núcleo (ver `simbolos_mapa.py`)
          y no sólo BTC. Fuera de BTC, sin eventos no hay nada propio del
          símbolo que mostrar acá —`data`/`pools`/`meta` son siempre de
          BTC— así que ahí se sigue sin mostrar nada. */}
      {(isPrimary || resumenEventos) && (
        <StatStrip data={data} pools={data.pools} price={precioVivo}
                   resumenEventos={resumenEventos} isPrimary={isPrimary} symbol={symbol} />
      )}

      {/* Los controles de cohortes sólo cuando manda cohortes: en modo
          Eventos sus apalancamientos, su intensidad mínima y su "sólo dato
          medido" no aplican —el modelo por eventos es todo dato medido— y
          tener dos barras para lo mismo fue lo que hizo ilegible la pantalla. */}
      {modeloGrafico !== 'eventos' && <DenseControls
        available={Boolean(dense?.timeframes?.[timeframe])}
        levels={denseLevels}
        generatedAt={dense?.generated_at}
        loading={denseLoading || chartLoading}
        onRefresh={() => setReloadToken((t) => t + 1)}
        totales={totales}
        soloReal={soloReal}
        onSoloReal={setSoloReal}
        columnasEstimadas={dense?.timeframes?.[timeframe]?.oi_from_col ?? 0}
        columnasTotales={dense?.timeframes?.[timeframe]?.times?.length ?? 0}
        leverage={denseLeverage}
        onLeverage={setDenseLeverage}
        minIntensity={minIntensity}
        onMinIntensity={setMinIntensity}
        opacity={heatOpacity}
        onOpacity={setHeatOpacity}
      />}

      {/* El gráfico va a ancho completo. "Liquidez por lado" vivía en una
          columna de 260px a la derecha y le comía ese ancho al mapa en todas
          las pantallas; abajo, como franja horizontal, entra igual y el mapa
          gana el espacio. */}
      <div className="mt-3">
        <LiquidationChart
          symbol={symbol}
          heatmap={isPrimary ? data.heatmap : null}
          dense={dense}
          denseLeverage={denseLeverage}
          minIntensity={minIntensity}
          heatOpacity={heatOpacity}
          onTimeframeChange={setTimeframe}
          reloadToken={reloadToken}
          onLoadingChange={setChartLoading}
          soloReal={soloReal}
          pools={data.pools}
          priceBucket={data.metadata.price_bucket}
          // La línea de "spot" tiene que ser del activo que se está mirando.
          // `data.price` es siempre BTC (lo escribe el collector), así que
          // fuera de BTC dibujaba una línea en 81.700 sobre un gráfico de
          // NEAR a 4,81 y estiraba el eje.
          currentPrice={precioVivo}
          selectedLeverage={selectedLeverage}
          sides={sides}
          onModeloChange={setModeloGrafico}
          onResumenEventos={setResumenEventos}
          livePrice={live.price}
          liquidations={liquidacionesGrafico}
        />
      </div>

      {(isPrimary || resumenEventos) && (
        <div className="mt-3">
          <MapaSimple resumenEventos={resumenEventos} pools={isPrimary ? data.pools : null}
                      currentPrice={precioVivo} symbol={symbol} />
        </div>
      )}

      <div className="mt-4">
        {(isPrimary || resumenEventos) ? (
          <SideProfile pools={data.pools} currentPrice={precioVivo}
                       resumenEventos={resumenEventos} symbol={symbol} />
        ) : (
          <OtherSymbolNote symbol={symbol} />
        )}
      </div>

      {(isPrimary || resumenEventos) && (
        <div className="mt-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
          {LEVERAGES.map((lev) => (
            <LeverageStats
              key={lev}
              leverage={lev}
              pool={isPrimary ? data.pools[lev] : null}
              currentPrice={precioVivo}
              resumen={resumenEventos?.porTier?.[lev]}
              unidad={unidadDe(symbol)}
            />
          ))}
        </div>
      )}

      {/* Mapa simple completo (rango y exportar): vivía en /mapa-avanzado/, sacado del menú a pedido (2026-12-01). */}
      <MapaSimpleAbajo symbol={symbol} />

      <RecentLiquidations
        live={live.liquidations}
        fromCollector={isPrimary ? data.liquidations_executed : []}
        listenerStatus={isPrimary ? data.listener_status : null}
      />

      {isPrimary && (
        <StrategyPanel
          scorecard={data.metadata.scorecard}
          veredicto={data.metadata.veredicto}
          modelVersion={data.model_version}
          concentrationZones={data.metadata.concentration_zones}
          currentPrice={live.price ?? data.price}
        />
      )}
    </div>
  );
}

const STATUS_STYLE = {
  live: { dot: 'bg-bull', text: 'text-gray-500', label: 'en vivo' },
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
  { id: 'long', label: 'Longs', color: '#ff5252' },
  { id: 'short', label: 'Shorts', color: '#00e676' },
];

function Header({
  data,
  live,
  // El precio del símbolo que se mira. Llega resuelto desde arriba porque
  // `data.price` es siempre de BTC y acá no hay forma de saberlo.
  precio,
  selectedLeverage,
  onSelectLeverage,
  sideFilter,
  onSelectSide,
  symbol,
  onSelectSymbol,
  symbolIndex,
  isPrimary,
  // Qué modelo muestra el gráfico. El filtro de lado de acá es el de
  // cohortes; en modo Eventos el lado se elige en la barra del gráfico y
  // tener los dos visibles es lo que confundía.
  modeloGrafico = 'cohortes',
}) {
  const status = STATUS_STYLE[live.status] ?? STATUS_STYLE.connecting;
  const price = precio;
  const tickColor =
    live.tick > 0 ? 'text-bull' : live.tick < 0 ? 'text-bear' : 'text-gray-100';

  return (
    <div className="flex flex-wrap items-start justify-between gap-4">
      <div>
        <div className="flex flex-wrap items-center gap-2.5">
          <h1 className="text-xl font-semibold text-gray-100">
            {isPrimary ? 'BTC/USDT · Liquidation Pools' : symbol + ' · Mapa de liquidaciones'}
          </h1>

          {symbolIndex?.symbols?.length > 1 && (
            <select
              value={symbol}
              onChange={(e) => onSelectSymbol(e.target.value)}
              className="rounded border border-line bg-surface-2 px-2 py-1 text-xs text-gray-200"
              title="Mercado"
            >
              {symbolIndex.symbols.map((s) => (
                <option key={s.symbol} value={s.symbol}>
                  {s.symbol}
                </option>
              ))}
            </select>
          )}
        </div>

        <p className="mt-0.5 flex flex-wrap items-center gap-2 text-xs text-gray-500">
          {isPrimary ? (
            <>
              <span>pools de {new Date(data.timestamp).toLocaleTimeString()}</span>
              {data.stale && (
                <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-amber-400">
                  datos cacheados — Binance no respondió
                </span>
              )}
              <StaleWarning timestamp={data.timestamp} />
            </>
          ) : (
            <span>mapa de calor y precio en vivo · sin pools ni señales</span>
          )}
        </p>

        {/* El filtro de apalancamiento de los pools vivía acá y había OTRO en
            la barra del mapa, con niveles distintos (x3-x25 contra x10-x100).
            Dos controles que se parecen y no hacen lo mismo es peor que uno
            solo: quedó únicamente el de la barra del mapa, que además filtra
            el perfil lateral. Los pools se filtran desde ahí (ver
            LEVERAGE_EQUIVALENTE en DenseControls). */}
        <div className={`mt-3 flex flex-wrap items-center gap-1.5 ${
          modeloGrafico === 'eventos' ? 'hidden' : ''
        }`}>
          {SIDE_OPTIONS.map((opt) => (
            <button
              key={opt.id}
              onClick={() => onSelectSide(opt.id)}
              className={`rounded border px-2.5 py-1 text-xs font-medium transition-colors ${
                sideFilter === opt.id
                  ? 'border-transparent bg-surface-3 text-gray-100'
                  : 'border-line text-gray-500 hover:text-gray-300'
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
          {/* Puede no haber precio todavía: al cambiar de símbolo el socket
              arranca de cero y el mapa por eventos quizá no llegó. Antes
              nunca era null porque caía al precio de BTC, que era justamente
              el bug. Un guion es correcto; 81.000 en ZEC no. */}
          {price == null ? '—' : `$${fmtUsd(price)}`}
        </div>
        <p className={`flex items-center justify-end gap-1.5 text-xs ${status.text}`}>
          <span className={`inline-block h-1.5 w-1.5 rounded-full ${status.dot}`} />
          {status.label}
        </p>
        <div className="mt-2 flex justify-end gap-2">
          <a
            href="/cycle/"
            className="inline-block rounded border border-line px-2.5 py-1 text-xs font-medium text-gray-500 transition-colors hover:text-gray-300"
          >
            BTC Cycle Terminal →
          </a>
          <a
            href="/informe/"
            className="inline-block rounded border border-line px-2.5 py-1 text-xs font-medium text-gray-500 transition-colors hover:text-gray-300"
          >
            Informe Diario →
          </a>
          <a
            href="/whales/"
            className="inline-block rounded border border-line px-2.5 py-1 text-xs font-medium text-gray-500 transition-colors hover:text-gray-300"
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
function StatStrip({ data, pools, price, resumenEventos = null, isPrimary, symbol }) {
  const unidad = unidadDe(symbol);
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

  // Con el modelo por eventos activo, las tarjetas que ese modelo sabe
  // contestar se recalculan con SUS números.
  //
  // Mostrar el mapa de un modelo con las métricas de otro es la clase de
  // incoherencia que no se nota hasta que alguien opera con ella: el mapa
  // decía una cosa y la tarjeta de al lado otra, sin ninguna marca. Las dos
  // que el modelo por eventos no puede contestar —el imán, que pondera por
  // cercanía sobre los pools de cohortes, y el % de longs, que sale del
  // funding— quedan etiquetadas como modelo clásico en vez de disfrazadas.
  const ev = resumenEventos;
  // La pared se elige contra el precio vivo (`price`), no contra el del
  // render: entre ciclos el precio puede cruzarla. Sin precio vivo queda la
  // elegida en el render.
  //
  // La pared cercana es la zona RELEVANTE más próxima (>= 35% de la mayor zona de ±5%, de
  // cualquiera de los dos lados): ver `paredRelevante`. Sólo si no hay zonas se cae a la
  // pared de mayor peso por gravedad que detecta el servidor.
  const precioRef = price ?? ev?.precio;
  const pared = ev
    ? (precioRef
      ? (paredRelevante(ev.filas, precioRef) ?? (price ? paredMasFuerte(ev.paredes, price) : ev.cercano))
      : ev.cercano)
    : null;
  const mayor = ev && precioRef ? mayorPool(ev.filas, precioRef) : null;
  const fmtCorto = (n) => (n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : n >= 1e3 ? `${(n / 1e3).toFixed(0)}k` : n.toFixed(0));
  const evStats = ev ? {
    above: ev.arriba / (price || 1),
    below: ev.abajo / (price || 1),
    skew: (ev.arriba + ev.abajo)
      ? ((ev.arriba - ev.abajo) / (ev.arriba + ev.abajo)) * 100 : 0,
    nearest: pared
      ? { price: pared.precio,
          side: pared.precio >= precioRef ? 'short' : 'long',
          // La pared trae de qué apalancamientos está hecha; sin pared no
          // hay nada que decir y queda el guion de antes.
          lev: (pared.niveles || []).join('/') || '—' }
      : null,
  } : null;
  const S = evStats || stats;

  // `meta` es SIEMPRE de BTC (liq_levels.json no tiene versión por
  // símbolo): usarla fuera de BTC sin `ev` sería enseñar el imán o el
  // posicionamiento de Bitcoin con el nombre de otro activo arriba.
  const magnetSrc = ev?.magnet ?? (isPrimary ? meta.magnet : null);
  const longShareSrc = ev ? ev.longShare : (isPrimary ? meta.long_share : null);

  const cells = [
    {
      label: 'Shorts arriba',
      value: `${fmtBtc(S.above)} ${unidad}`,
      color: '#00e676',
    },
    {
      label: 'Longs abajo',
      value: `${fmtBtc(S.below)} ${unidad}`,
      color: '#ff5252',
    },
    {
      label: 'Presión',
      value: `${S.skew > 0 ? '+' : ''}${S.skew.toFixed(0)}%`,
      color: S.skew > 0 ? '#00e676' : '#ff5252',
      hint: S.skew > 0 ? 'más liquidez arriba' : 'más liquidez abajo',
      info: (
        <>
          <b className="text-gray-200">Qué es.</b> Un balance simple de volumen: (shorts arriba − longs abajo) / (la suma de los dos). Positivo: hay más liquidez
          por encima del precio que por debajo; negativo, al revés.
          <br /><b className="text-gray-200">Ahora.</b> {fmtBtc(S.above)} {unidad} arriba y {fmtBtc(S.below)} {unidad} abajo.
          <br /><b className="text-gray-200">Ojo.</b> No mira la distancia: suma todo lo que hay en el rango visible, esté pegado al precio o lejos. Dice dónde está el
          grueso de la liquidez, no cuál lado se alcanza primero (eso lo muestra el Imán). No es un pronóstico.
        </>
      ),
    },
    {
      // Score de imán (M2): pondera cada pool por volumen Y cercanía, no
      // sólo por volumen como "Presión". Un pool grande a 2% pesa más acá
      // que uno igual de grande a 20% — que es justamente la parte que la
      // Presión simple no distingue.
      //
      // Con el modelo por Eventos activo (`ev`), sale de ESE modelo —mismo
      // cálculo que `magnet_score()` en collector.py, hecho de nuevo sobre
      // los acumulados del símbolo que se está mirando (ver el efecto de
      // `onResumenEventos` en LiquidationChart.jsx)— así que funciona en
      // cualquiera de los doce, no sólo BTC. Sin `ev` (Cohortes), sigue
      // siendo el de `meta`, que es BTC-only porque ese pipeline no corre
      // para el resto.
      label: 'Imán',
      value: magnetSrc
        ? `${magnetSrc.score > 0 ? '+' : ''}${(magnetSrc.score * 100).toFixed(0)}%`
        : '—',
      color: magnetSrc ? (magnetSrc.score >= 0 ? '#00e676' : '#ff5252') : '#d1d5db',
      hint: magnetSrc
        ? (magnetSrc.score > 0 ? 'más liquidez cercana arriba' : 'más liquidez cercana abajo')
        : null,
      info: (
        <>
          <b className="text-gray-200">Qué es.</b> Pesa cada pool por su monto y por qué tan cerca está del precio: monto / (1 + distancia / 2 %)². Un pool al 2 % pesa
          la cuarta parte de uno pegado al precio; al 4 %, 1/9; al 10 %, 1/36. El resultado es (peso arriba − peso abajo) / (peso total): positivo, la liquidez
          cercana está sobre todo arriba; negativo, abajo.
          <br /><b className="text-gray-200">Si no coincide con la Presión.</b> Hay más liquidez total de un lado, pero la del otro lado está más cerca. Los niveles
          concretos están en &quot;Pared cercana&quot; y &quot;Mayor pool&quot;.
          <br /><b className="text-gray-200">Ojo.</b> Describe dónde queda la liquidez más accesible; no se pudo probar que anticipe hacia dónde va el precio. Además
          el score se mueve solo cuando el precio barre pools (si sube y barre shorts, baja). No es un pronóstico.
        </>
      ),
    },
    {
      // El nombre cambia con lo que se está mostrando: con el modelo por
      // eventos esto es la pared que más pesa, no la fila más cercana, y
      // llamarla "más cercano" sería mentir sobre cómo se eligió.
      // Es la pared más relevante CERCA del precio (pondera por cercanía, y el
      // detector sólo mira las primeras de cada lado): por eso se llama así y
      // no "la más fuerte". El mayor pool a cualquier distancia es la celda
      // siguiente.
      label: pared?.esPared ? 'Pared cercana' : 'Nivel más cercano',
      value: S.nearest ? `$${fmtUsd(S.nearest.price)}` : '—',
      color: S.nearest?.side === 'long' ? '#ff5252' : '#00e676',
      // La distancia se mide contra el mismo precio contra el que se eligió
      // la pared: el vivo si lo hay, si no el del render. Medirla contra
      // otro precio daba distancias que no correspondían a nada (y contra el
      // de otro símbolo, los 637% que se veían al cambiar de activo).
      hint: S.nearest && precioRef
        ? `${S.nearest.lev} · ${(
            (Math.abs(S.nearest.price - precioRef) / precioRef) * 100
          ).toFixed(1)}%${pared?.notional ? ` · $${fmtCorto(pared.notional)}` : ''}`
        : null,
    },
    ...(mayor ? [{
      label: 'Mayor pool ±5%',
      value: `$${fmtUsd(mayor.precio)}`,
      color: mayor.lado === 'long' ? '#ff5252' : '#00e676',
      hint: `${mayor.lado === 'long' ? 'longs' : 'shorts'} · ${(
        (Math.abs(mayor.precio - precioRef) / precioRef) * 100
      ).toFixed(1)}% · $${fmtCorto(mayor.notional)}`,
    }] : []),
    {
      // Mismo patrón que Imán: con `ev` sale del long/short ratio que
      // `liq_pools_eventos.py` ya pide por símbolo (ver `ratio_largos` en
      // el JSON); sin `ev`, el de `meta`, BTC-only.
      label: 'Longs',
      value: (longShareSrc != null) ? `${(longShareSrc * 100).toFixed(0)}%` : '—',
      color: (longShareSrc != null && longShareSrc >= 0.5) ? '#00e676' : '#ff5252',
      hint: longShareSrc == null
        ? null
        : (ev
            ? 'posicionamiento real'
            // "real" = dato de posicionamiento de Binance; "funding" =
            // estimado, sólo aparece si ese endpoint falló en collector.py.
            : (meta.long_share_source === 'position_ratio'
                ? 'dato real' : 'estimado (funding)')),
    },

  ];

  return (
    <div className={`mt-3 grid grid-cols-2 gap-px overflow-hidden rounded border border-line bg-line sm:grid-cols-3 ${cells.length > 6 ? 'lg:grid-cols-7' : 'lg:grid-cols-6'}`}>
      {cells.map((c) => (
        <div key={c.label} className="bg-surface px-3 py-2">
          <div className="flex items-center gap-1">
            <span className="text-[10px] uppercase tracking-wider text-gray-600">{c.label}</span>
            {c.info && <Tooltip content={c.info} maxWidth={340} />}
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
function SideProfile({ pools, currentPrice, resumenEventos = null, symbol }) {
  const unidad = unidadDe(symbol);
  const rows = useMemo(() => {
    // Con el modelo por eventos activo, los números salen de ESE modelo.
    //
    // Antes el panel se alimentaba siempre de los pools de cohortes, así
    // que al lado de un mapa por eventos mostraba otros totales sin avisar:
    // dos modelos distintos en la misma pantalla presentados como si
    // fueran uno. El dato viene en USD y acá se muestra en BTC, de ahí la
    // división por el precio.
    if (resumenEventos?.porNivel) {
      return LEVERAGES.map((lev) => {
        const t = resumenEventos.porNivel[lev] || {};
        const p = currentPrice || 1;
        return {
          lev,
          above: (t.short || 0) / p,
          below: (t.long || 0) / p,
        };
      });
    }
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
  }, [pools, currentPrice, resumenEventos]);

  const max = Math.max(1, ...rows.flatMap((r) => [r.above, r.below]));

  const totalAbove = rows.reduce((s, r) => s + r.above, 0);
  const totalBelow = rows.reduce((s, r) => s + r.below, 0);

  return (
    <div className="rounded border border-line bg-surface p-3">
      <h2 className="text-[11px] font-semibold uppercase tracking-wider text-gray-500">
        Liquidez por lado
        <span className="ml-2 font-normal normal-case tracking-normal text-gray-600">
          {resumenEventos?.porNivel ? 'eventos · última foto' : 'modelo clásico'}
        </span>
      </h2>

      {/* En franja horizontal los cuatro apalancamientos van uno al lado del
          otro. Apilados ocupaban alto sin usar el ancho que ahora sobra. */}
      <div className="mt-3 grid grid-cols-1 gap-x-6 gap-y-3 sm:grid-cols-2 lg:grid-cols-4">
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
                  className="rounded-l-sm bg-bear"
                  style={{ width: `${(below / max) * 100}%` }}
                  title={`${fmtBtc(below)} ${unidad} de longs abajo`}
                />
              </div>
              <div className="w-px bg-gray-600" />
              <div className="flex h-2 flex-1">
                <div
                  className="rounded-r-sm bg-bull"
                  style={{ width: `${(above / max) * 100}%` }}
                  title={`${fmtBtc(above)} ${unidad} de shorts arriba`}
                />
              </div>
            </div>
          </div>
        ))}
      </div>

      <div className="mt-3 flex flex-wrap items-baseline gap-x-8 gap-y-1
                      border-t border-line pt-3 text-xs">
        <span className="flex items-baseline gap-2">
          <span className="text-bull">Shorts arriba</span>
          <span className="font-mono tabular-nums text-gray-300">
            {fmtBtc(totalAbove)} {unidad}
          </span>
        </span>
        <span className="flex items-baseline gap-2">
          <span className="text-bear">Longs abajo</span>
          <span className="font-mono tabular-nums text-gray-300">
            {fmtBtc(totalBelow)} {unidad}
          </span>
        </span>
        <span className="flex items-baseline gap-2 text-gray-500">
          <span>Desbalance</span>
          <span className="font-mono tabular-nums">
            {totalAbove + totalBelow === 0
              ? '—'
              : `${(((totalAbove - totalBelow) / (totalAbove + totalBelow)) * 100).toFixed(0)}%`}
          </span>
        </span>
      </div>
    </div>
  );
}

/**
 * `resumen` es `ev.porTier[leverage]` del modelo por Eventos —funciona en
 * cualquiera de los doce símbolos— y manda sobre `pool` cuando está. `pool`
 * (el array BTC-only de `data.pools`) queda como fallback para Cohortes en
 * BTC, donde `resumen` no existe.
 */
function LeverageStats({ leverage, pool, currentPrice, resumen = null, unidad = 'BTC' }) {
  let total = null;
  let nearestPrice = null;
  let nearestSide = null;

  // Los niveles por tier se filtran contra el precio vivo: un long por
  // encima del precio o un short por debajo ya fueron barridos (ver
  // lib/nivelesVivos.js).
  const vivo = resumen?.niveles ? resumenTier(resumen.niveles, currentPrice) : null;
  if (vivo?.nearest) {
    total = vivo.total / currentPrice;
    nearestPrice = vivo.nearest.precio;
    nearestSide = vivo.nearest.lado;
  } else if (pool?.length) {
    total = pool.reduce((s, p) => s + p.volume, 0);
    const nearest = pool.reduce((closest, p) =>
      Math.abs(p.price - currentPrice) < Math.abs(closest.price - currentPrice) ? p : closest
    );
    nearestPrice = nearest.price;
    nearestSide = nearest.side;
  }

  // Sin precio no se puede convertir el notional a unidades ni medir la
  // distancia: daría un total en USD disfrazado de BTC y un "NaN%".
  if (total == null || nearestPrice == null || !currentPrice) {
    return (
      <div className="rounded border border-line bg-surface p-3">
        <div className="text-sm font-semibold text-gray-600">{leverage}</div>
        <div className="mt-1 text-xs text-gray-700">sin niveles</div>
      </div>
    );
  }

  const distance = ((Math.abs(nearestPrice - currentPrice) / currentPrice) * 100).toFixed(1);

  return (
    <div
      className="rounded border bg-surface p-3"
      style={{ borderColor: `${LEV_COLOR[leverage]}44` }}
    >
      <div className="flex items-baseline justify-between">
        <span className="text-sm font-semibold" style={{ color: LEV_COLOR[leverage] }}>
          {leverage}
        </span>
        <span className="font-mono text-xs tabular-nums text-gray-400">
          {fmtBtc(total)} {unidad}
        </span>
      </div>

      <div className="mt-2 space-y-1 text-xs">
        <div className="flex justify-between">
          <span className="text-gray-600">Nivel más cercano</span>
          <span className="font-mono tabular-nums text-gray-300">
            ${fmtUsd(nearestPrice)}
          </span>
        </div>
        <div className="flex justify-between">
          <span className="text-gray-600">Distancia</span>
          <span
            className="font-mono tabular-nums"
            style={{ color: nearestSide === 'long' ? '#ff5252' : '#00e676' }}
          >
            {nearestSide === 'long' ? '−' : '+'}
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

function RecentLiquidations({ live = [], fromCollector = [], listenerStatus = null }) {

  // Qué fuente está entregando. Con varias fuentes conectadas, "no hay
  // liquidaciones" y "la fuente que miro está muda" son cosas distintas, y
  // sin decir cuál es cuál las dos se ven igual: una lista vacía.
  const fuentes = listenerStatus?.fuentes ?? {};
  const entregando = listenerStatus?.entregando ?? [];
  const mudas = Object.entries(fuentes)
    .filter(([, f]) => f.conectado && f.eventos_total === 0)
    .map(([n]) => n);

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
    <div className="mt-4 rounded border border-line bg-surface p-3">
      <h2 className="text-[11px] font-semibold uppercase tracking-wider text-gray-500">
        Liquidaciones ejecutadas
      </h2>

      {listenerStatus && (
        <p className="mb-2 flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] text-faint">
          <span>fuente:</span>
          {entregando.length > 0 ? (
            entregando.map((n) => (
              <span key={n} className="rounded bg-bull/15 px-1.5 py-0.5 text-bull">
                {n.toUpperCase()} · {fuentes[n]?.eventos_total ?? 0} eventos
              </span>
            ))
          ) : (
            <span className="rounded bg-warn/15 px-1.5 py-0.5 text-warn">ninguna entregando</span>
          )}
          {mudas.map((n) => (
            <span
              key={n}
              className="rounded bg-surface-3 px-1.5 py-0.5"
              title="Conectada pero sin entregar un solo evento: no es que el mercado esté tranquilo."
            >
              {n.toUpperCase()} muda
            </span>
          ))}
        </p>
      )}

      {rows.length === 0 ? (
        <p className="mt-2 text-xs text-gray-600">
          Sin liquidaciones en las últimas 6 horas. El feed es OKX: el
          stream de Binance abre pero no entrega nada desde esta red.
        </p>
      ) : (
        <div className="mt-2 space-y-1">
          {rows.map((liq, i) => (
            <div key={i} className="flex justify-between font-mono text-xs tabular-nums">
              <span style={{ color: liq.side === 'long' ? '#ff5252' : '#00e676' }}>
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


/**
 * Qué falta cuando el símbolo no es BTCUSDT. Se dice en vez de dejar el hueco:
 * nadie tiene por qué deducir que el scorecard y el simulador de cascadas son
 * BTC-only.
 *
 * La redacción anterior decía que "los pools los calcula el collector, que hoy
 * sigue sólo a BTCUSDT", y se leía como que en alts no hay pools de ningún
 * tipo. No es así, y la diferencia importa porque el bot opera doce símbolos
 * con setups que dependen de pools: hay DOS pipelines distintos y sólo uno es
 * BTC-only.
 */
function OtherSymbolNote({ symbol }) {
  return (
    <div className="rounded-lg border border-line bg-surface-2 p-3.5 text-xs leading-relaxed text-gray-500">
      <p className="mb-1.5 font-medium text-gray-300">
        Qué se ve y qué no en {symbol}
      </p>
      <p>
        El mapa de calor, el perfil lateral, el precio en vivo y los{' '}
        <strong className="text-gray-400">niveles del día</strong> son de {symbol}: los calcula
        liq_heatmap.py, que corre para los 25 símbolos cada 5 minutos, y de ahí salen los pools
        que usa el bot.
      </p>
      <p className="mt-1.5">
        Lo que no está acá es lo que depende de <code>collector.py</code> —el scorecard de
        barridos, el simulador de cascadas y las zonas de concentración—, que sigue sólo a
        BTCUSDT. Eso no se muestra en vez de enseñar números de Bitcoin con otro nombre arriba.
      </p>
    </div>
  );
}

/**
 * Controles del mapa denso. Sólo aparecen cuando hay mapa denso para el
 * timeframe que se está mirando: en 1D/1W no existe (el OI de Binance no llega
 * tan atrás) y mostrar sliders que no mueven nada sería peor que no mostrarlos.
 *
 * El apalancamiento es un filtro aparte del de los pools a propósito. Son dos
 * universos distintos: los pools razonan en x3-x25 sobre aperturas grandes de
 * OI, el mapa denso en x10-x100 sobre todas. Un solo selector obligaría a
 * inventar una equivalencia entre niveles que no se corresponden.
 */
function DenseControls({
  available,
  levels = DENSE_LEVERAGES,
  generatedAt,
  leverage,
  onLeverage,
  minIntensity,
  onMinIntensity,
  opacity,
  onOpacity,
  loading,
  onRefresh,
  totales,
  soloReal,
  onSoloReal,
  columnasEstimadas = 0,
  columnasTotales = 0,
}) {
  if (!available) return null;

  return (
    <div className="mt-3 flex flex-wrap items-center gap-x-5 gap-y-2 rounded border border-line bg-surface-3/40 px-3 py-2">
      <div className="flex items-center gap-1.5">
        <span className="text-[10px] uppercase tracking-wide text-gray-600">
          Apalancamiento estimado
        </span>

        <button
          onClick={() => onLeverage(levels)}
          className={`rounded border px-2 py-0.5 text-[11px] font-medium transition-colors ${
            leverage.length === levels.length
              ? 'border-transparent bg-surface-3 text-gray-100'
              : 'border-line text-gray-500 hover:text-gray-300'
          }`}
        >
          Todos
        </button>

        {levels.map((lev) => {
          const activo = leverage.includes(lev);
          const vivo = totales?.porNivel?.[lev];
          return (
            <button
              key={lev}
              onClick={() => {
                // El último no se puede apagar: un mapa sin ningún nivel es
                // una pantalla vacía sin nada que explique por qué.
                if (activo && leverage.length === 1) return;
                onLeverage(
                  activo ? leverage.filter((l) => l !== lev) : [...leverage, lev]
                );
              }}
              className={`rounded border px-2 py-0.5 text-[11px] font-medium transition-colors ${
                activo
                  ? 'border-transparent bg-surface-3 text-gray-100'
                  : 'border-line text-gray-600 hover:text-gray-400'
              }`}
              title={
                vivo != null
                  ? `${lev}: ${fmtQty(vivo)} BTC sin barrer${activo ? '' : ' (oculto)'}`
                  : activo
                    ? `Quitar ${lev}`
                    : `Agregar ${lev}`
              }
            >
              {lev}
              {vivo != null && vivo > 0 && (
                <span className="ml-1 text-[9px] text-faint">· {fmtCorto(vivo)}</span>
              )}
            </button>
          );
        })}
      </div>

      <label className="flex items-center gap-2 text-[11px] text-gray-500">
        Intensidad mínima
        <input
          type="range"
          min="0"
          max="0.6"
          step="0.02"
          value={minIntensity}
          onChange={(e) => onMinIntensity(Number(e.target.value))}
          className="h-1 w-28 accent-[#e0417d]"
        />
        <span className="w-8 font-mono tabular-nums text-gray-400">
          {Math.round(minIntensity * 100)}%
        </span>
      </label>

      <label className="flex items-center gap-2 text-[11px] text-gray-500">
        Opacidad
        <input
          type="range"
          min="0.2"
          max="1"
          step="0.05"
          value={opacity}
          onChange={(e) => onOpacity(Number(e.target.value))}
          className="h-1 w-28 accent-[#e0417d]"
        />
        <span className="w-8 font-mono tabular-nums text-gray-400">
          {Math.round(opacity * 100)}%
        </span>
      </label>

      {columnasEstimadas > 0 && (
        <label
          className="flex cursor-pointer items-center gap-1.5 text-[11px] text-gray-500"
          title={`${Math.round((100 * columnasEstimadas) / Math.max(1, columnasTotales))}% del mapa está estimado desde el volumen porque Binance no da interés abierto de más de 30 días atrás`}
        >
          <input
            type="checkbox"
            checked={Boolean(soloReal)}
            onChange={(e) => onSoloReal(e.target.checked)}
            className="accent-[#26a69a]"
          />
          Sólo dato medido
          <span className="text-faint">
            ({Math.round((100 * columnasEstimadas) / Math.max(1, columnasTotales))}% hoy es estimado)
          </span>
        </label>
      )}

      <div className="ml-auto flex items-center gap-2.5">
        {generatedAt && (
          <span className="text-[11px] text-gray-600">
            mapa de {new Date(generatedAt).toLocaleTimeString()}
          </span>
        )}

        <button
          onClick={onRefresh}
          disabled={loading}
          title="Volver a pedir el mapa y las velas"
          className="flex items-center gap-1.5 rounded border border-line px-2 py-0.5 text-[11px] font-medium text-gray-400 transition-colors hover:text-gray-200 disabled:opacity-50"
        >
          <span className={loading ? 'inline-block animate-spin' : 'inline-block'}>↻</span>
          {loading ? 'Actualizando…' : 'Actualizar'}
        </button>
      </div>
    </div>
  );
}


export default LiquidationMap;
