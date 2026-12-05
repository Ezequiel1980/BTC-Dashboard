import { useEffect, useMemo, useRef, useState } from 'react';
import {
  CandlestickSeries,
  createChart,
  createSeriesMarkers,
  LineStyle,
  PriceScaleMode,
} from 'lightweight-charts';
import { HeatmapPrimitive } from '../lib/heatmapPrimitive.js';
import { ProfilePrimitive } from '../lib/profilePrimitive.js';
import { carrilPerfil, offsetDerechoSugerido } from '../lib/layoutDerecha.js';
import { EventosPrimitive } from '../lib/eventosPrimitive.js';
import { expandirEventos } from '../lib/eventosMapa.js';
import { PerfilEventosPrimitive, perfilDesde, lecturaEnPrecio, nivelesClave, fmtCompacto } from '../lib/perfilEventos.js';
import { paredMasFuerte } from '../lib/nivelesVivos.js';
import { BurbujasPrimitive } from '../lib/burbujasPrimitive.js';
import { EstructuraPrimitive } from '../lib/estructuraPrimitive.js';
import { analizar as analizarEstructura } from '../lib/wyckoffSmc.js';
import { fetchKlines, fetchUltimasVelas, INTERVALS } from '../lib/binance.js';
import { denseProfile, expandDenseHeatmap } from '../lib/denseHeatmap.js';
import { DrawingToolsPrimitive } from '../lib/drawingTools/DrawingToolsPrimitive.js';
import { HERRAMIENTAS, puntosDe, tipoDe } from '../lib/drawingTools/herramientas.js';
import { instalarEdicion } from '../lib/drawingTools/interaccion.js';
import { COLORES, GROSORES, ESTILOS, imanPrecio, velaMasCercana, nuevoId } from '../lib/drawingTools/edicion.js';

/** Niveles del heatmap del collector (el de respaldo). Mismos cuatro que la
 *  página: x3 y x5 quedan fuera por caer a más del 10% del precio. */
const LEVERAGES = ['x10', 'x25', 'x50', 'x100'];

/** Segundos que dura una vela de cada timeframe. */
const TF_SECONDS = { '5m': 300, '15m': 900, '1h': 3600, '4h': 14400, '1d': 86400 };

/**
 * Cuántos días de velas pedir por timeframe.
 *
 * Cada valor es la ventana del heatmap denso de ese timeframe más un ~30% de
 * margen a la izquierda, para ver de dónde viene el precio sin que el mapa
 * quede nadando en velas vacías.
 *
 * Tienen que coincidir con el ancho del mapa (CANDLES en liq_heatmap.py), ni
 * más ni menos: de menos, el mapa queda cortado a la izquierda; de más, el
 * mapa ocupa una fracción del gráfico y parece que faltaran datos.
 *
 *   timeframe   velas del mapa   cubre
 *   5m          1500              5.2 días
 *   15m         1500             15.6 días
 *   1h          1500             62.5 días
 *   4h          1500            250.0 días
 */
const TF_DAYS = { '5m': 5.2, '15m': 15.6, '1h': 62.5, '4h': 250, '1d': 365 };

/**
 * Lo mismo, para el modelo por EVENTOS, cuyas ventanas son mucho mas cortas.
 *
 * La tabla de arriba se escribio para el heatmap de cohortes, que cubre
 * 1500 velas. El modelo por eventos usa `VENTANAS_H` de
 * liq_pools_eventos_render.py —12 h en 5m, 36 h en 15m, 120 h en 1h y 480 h
 * en 4h— o sea entre 0,5 y 20 dias. Pedir 5,2 dias de velas para un mapa de
 * 0,5 es diez veces de mas, y el propio comentario de arriba decia que pasa:
 * "el mapa ocupa una fraccion del grafico y parece que faltaran datos".
 *
 * En la carga inicial no se notaba porque el encuadre arranca en la primera
 * columna del mapa; aparecia al alejar el zoom o al desplazarse, que es
 * cuando quedaban a la vista las otras diez partes de velas sin mapa.
 *
 * Los valores son la ventana + ~30% de margen a la izquierda, igual que la
 * otra tabla. El JSON del mapa trae `ventanas_h`, asi que si alguna vez se
 * cambian del lado del modelo, esto se puede derivar de ahi en vez de
 * repetirlo.
 */
const TF_DAYS_EVENTOS = { '5m': 0.65, '15m': 2, '1h': 6.5, '4h': 26, '1d': 36 };

/** Cuántas liquidaciones se marcan en el chart. Más satura el gráfico. */
const MAX_MARKERS = 40;

/**
 * El rango vertical de la vista por timeframe, como fracción del precio.
 *
 * UNO POR VENTANA Y NO UN NÚMERO SOLO
 * -----------------------------------
 * ±5% en todos dejaba 5m ilegible. El alto del panel es fijo, así que el
 * rango decide cuántos píxeles mide una fila: con el bucket de 0,03% y ±5%
 * son 334 filas en 530 px —1,59 px cada una— y encima en 12 horas sólo el
 * 57% de las filas cambia de valor. Filas de un píxel y medio que no cambian
 * con el tiempo es un código de barras horizontal.
 *
 * El rango se achica donde la ventana es corta, que es donde el precio
 * recorre menos: en 12 horas BTC rara vez se mueve 5%, así que ±5% en 5m
 * gastaba dos tercios de la pantalla en zonas que el precio no va a visitar.
 *
 * No se toca el bucket: el grano del dato es una decisión del modelo y el
 * encuadre es una decisión de la vista. Con ±1,5% en 5m las mismas 100 filas
 * tienen 5 px cada una.
 *
 * Es sólo el ENCUADRE. Los datos llegan con ±10% (`RANGO_PCT` del render),
 * porque el archivo se ancla al precio del momento de generarlo y vive hasta
 * cinco minutos: si los datos vinieran recortados al encuadre, un movimiento
 * del 1% dejaría el borde del mapa sin nada que dibujar.
 */
// 1h: con el encuadre a ±15% (2026-11-22) una fila de 0,08% mide ~1,5 px y los bordes salen
// borrosos; fusionadas de a 2 miden ~3 px.
const FUSION_FILAS = { '5m': 3, '15m': 2, '1h': 2 };
// 1h y 4h pasaron de ±5% a ±15% (2026-11-22): a ±5% el mapa se veía "hinchado" —muy cerca,
// con las velas altísimas— y no se leía la estructura. ±15% es el encuadre de la captura
// ideal que marcó Ezequiel; "Amplio" y "Máximo" siguen mostrando más.
const RANGO_VISTA = { '5m': 0.015, '15m': 0.03, '1h': 0.15, '4h': 0.15, '1d': 0.10 };

/**
 * El 1D es el mapa de LARGO plazo: 365 columnas diarias que arma una vez al día
 * `mapa_largo_cron.py` (interés abierto histórico de Binance Vision) y que se
 * pide aparte (/api/liq-eventos-<SIM>LARGO.json). Si ese archivo no existe
 * —símbolo con poca historia, o el cron falló— el 1D cae solo al mapa de 28 días
 * que escribe el ciclo de 5 minutos, con su encuadre de siempre.
 */
const RANGO_VISTA_LARGO = 0.30;
const ALCANCE_LARGO = { auto: null, amplio: 0.45, maximo: 0.60 };
/** Más columnas que esto = es el mapa largo (el de 28 días trae unas 29). */
const COLUMNAS_MAPA_LARGO = 100;
const RANGO_VISTA_DEFECTO = 0.05;

/**
 * Alcance vertical del modelo por Eventos: cuánto del eje de precios se
 * fuerza a mostrar, más allá del default de `RANGO_VISTA`.
 *
 * El eje no se puede hacer zoom libre con la rueda — `autoscaleInfoProvider`
 * lo pisa en cada frame a propósito, para que el mapa no se vaya de
 * pantalla cuando el precio se mueve rápido (ver el comentario de arriba).
 * Sin un control explícito, ensanchar sólo el archivo (`RANGO_PCT` en
 * liq_pools_eventos_render.py, ahora ±20%) no cambiaría nada en pantalla:
 * los datos de más estarían ahí pero el eje seguiría cortando en ±5%.
 *
 * 'maximo' es el tope real del archivo (`rango_pct` del JSON: ±20% en 5m/15m y
 * ±60% en 1h/4h desde 2026-11-22): pedir más mostraría un hueco vacío, no más
 * pools. 'amplio' es ±10% cuando el archivo llega a ±20% y ±25% cuando llega
 * mucho más lejos.
 */
const ALCANCE_EV = { auto: null, amplio: 0.10, maximo: 0.20 };

function alcanceEvDe(alcance, rangoDatos) {
  if (alcance === 'maximo') return rangoDatos;
  if (alcance === 'amplio') return rangoDatos > 0.3 ? 0.25 : ALCANCE_EV.amplio;
  return null;
}

/** El rango vertical a forzar: el alcance manual pisa el default del tf,
 *  pero sólo en Eventos — Cohortes no tiene este control. */
function rangoVertical(timeframe, modelo, alcance, largo1d = false, rangoDatos = ALCANCE_EV.maximo) {
  if (largo1d && timeframe === '1d' && modelo === 'eventos') return ALCANCE_LARGO[alcance] ?? RANGO_VISTA_LARGO;
  const base = RANGO_VISTA[timeframe] ?? RANGO_VISTA_DEFECTO;
  if (modelo !== 'eventos') return base;
  const forzado = alcanceEvDe(alcance, rangoDatos);
  return forzado ?? base;
}

/** Segundos por vela, para que la Regla pueda decir "N velas" y no sólo tiempo. */
const TF_SEGUNDOS = { '5m': 300, '15m': 900, '1h': 3600, '4h': 14400, '1d': 86400 };

// Fondo negro SÓLO en el modelo por eventos (como Trading Different): el negro es lo que separa las
// zonas del mapa. Cohortes y el resto del chart siguen con `THEME.bg`.
const BG_EVENTOS = '#000000';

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

/**
 * La antigüedad del mapa largo, en silencio: el cron lo regenera una vez al día, así que lo normal son horas. Si pasan más de 30 sin
 * novedades se dice (sin mandar nada a ningún lado): es la señal de que el cron no está corriendo.
 */
function textoEdadLargo(generadoAt) {
  const t = generadoAt ? Date.parse(generadoAt) : NaN;
  if (!Number.isFinite(t)) return '';
  const h = Math.max(0, Math.round((Date.now() - t) / 3_600_000));
  return h > 30 ? ` · mapa de hace ${h} h (desactualizado)` : ` · mapa de hace ${h} h`;
}

/** Ventana que cubre cada timeframe, para decirlo en la barra. */
const VENTANA_TEXTO = {
  '5m': 'últimas 12 h',
  '15m': 'últimas 36 h',
  '1h': 'últimos 5 días',
  '4h': 'últimos 20 días',
  '1d': 'últimos 28 días',
};

// La ventana la dice el JSON (`ventanas_h`): 1h pasó de 5 a 20 días el 2026-11-22 y un texto fijo mentiría.
function textoVentana(timeframe, eventos) {
  const h = eventos?.ventanas_h?.[timeframe];
  if (!Number.isFinite(h) || h <= 0) return VENTANA_TEXTO[timeframe] ?? '';
  return h >= 48 ? `últimos ${Math.round(h / 24)} días` : `últimas ${h} h`;
}

/**
 * Un grupo de botones con su etiqueta.
 *
 * La etiqueta va ARRIBA y no al lado: al lado, con seis grupos en la fila, el
 * texto empuja los botones fuera de la pantalla. Y `whitespace-nowrap` en
 * todo porque "Por apal." partido en dos líneas deja la barra irregular.
 */
function Grupo({ titulo, children }) {
  return (
    <div className="flex min-w-0 items-center gap-1">
      {titulo && (
        <span className="whitespace-nowrap text-[10px] uppercase tracking-wide text-gray-500">
          {titulo}
        </span>
      )}
      <div className="flex overflow-hidden rounded border border-[#2a3040]">
        {children}
      </div>
    </div>
  );
}

/** Botón de la barra. Texto claro siempre; el activo con fondo. */
function Boton({ activo, onClick, titulo, children }) {
  return (
    <button
      onClick={onClick}
      title={titulo}
      className={`whitespace-nowrap px-2 py-1 text-[11px] font-medium transition-colors ${
        activo
          ? 'bg-[#2f3a52] text-slate-100'
          : 'bg-[#171b26] text-slate-400 hover:bg-[#1f2533] hover:text-slate-200'
      }`}
    >
      {children}
    </button>
  );
}

/** Slider con su valor al lado, para no tener que adivinarlo. */
function Deslizador({ etiqueta, valor, min, max, step, value, onChange, titulo }) {
  return (
    <label
      title={titulo}
      className="flex items-center gap-1.5 whitespace-nowrap text-[11px] text-slate-400"
    >
      <span>{etiqueta}</span>
      <input
        type="range" min={min} max={max} step={step} value={value}
        onChange={(e) => onChange(Number(e.target.value))}
        className="w-16 accent-[#5b6478]"
      />
      <span className="w-8 text-slate-300">{valor}</span>
    </label>
  );
}

export default function LiquidationChart({
  symbol = 'BTCUSDT',
  heatmap,
  dense,
  denseLeverage = 'all',   // 'all' o lista de niveles — ver denseHeatmap.js
  minIntensity = 0,  // ver MIN_INTENSITY_DEFAULT en LiquidationMap
  soloReal = false,
  heatOpacity = 1,
  pools,
  priceBucket,
  currentPrice,
  selectedLeverage,
  sides,
  livePrice,
  liquidations = [],
  onTimeframeChange,
  onModeloChange,
  onResumenEventos,
  reloadToken = 0,
  onLoadingChange,
}) {
  const containerRef = useRef(null);
  const eventosPrimRef = useRef(null);
  const perfilEvPrimRef = useRef(null);
  const chartRef = useRef(null);
  const seriesRef = useRef(null);
  // El precio al que se ancla el rango vertical. Lo lee
  // `autoscaleInfoProvider`, que corre en cada frame y no puede depender de
  // un estado de React: un ref es la forma de que vea el valor de ahora.
  const anclaRef = useRef(null);
  // El rango del timeframe actual. Igual que el ancla: lo lee el provider en
  // cada frame, así que no puede venir de un estado de React.
  const rangoRef = useRef(RANGO_VISTA_DEFECTO);
  // Encuadre vertical adaptativo (fracciones bajo y sobre el ancla) calculado al encuadrar; null = simétrico por rangoRef.
  const ajusteRef = useRef(null);
  const primitiveRef = useRef(null);
  const profileRef = useRef(null);
  const priceLineRef = useRef(null);
  const markersRef = useRef(null);
  const burbujasRef = useRef(null);
  const estructuraRef = useRef(null);
  const drawingsPrimRef = useRef(null);
  // Los puntos que ya se clickearon para el dibujo en curso. Un ref porque
  // el handler de mousemove lo necesita en cada frame sin volver a montar
  // el listener — si fuera estado, cada click re-crearía la función y el
  // listener viejo (con el array viejo) seguiría escuchando mousemove.
  const draftPuntosRef = useRef([]);
  // Cuántas columnas tenía el mapa con el que se encuadró por última vez: si cambia mucho (el 1D pasa de 28 a 365 días
  // cuando llega el mapa largo) hay que volver a encuadrar, porque el primero se dibujó con el mapa provisional.
  const framedColsRef = useRef(0);
  const lastBarRef = useRef(null);
  const flashedRef = useRef(0);
  const candlesRef = useRef(null);
  const heatmapRef = useRef(null);
  const framedRef = useRef(false);
  // Qué símbolo/timeframe tienen DE VERDAD las velas que están en la serie.
  // No alcanza con la prop `symbol`: entre que cambia y que llegan las velas
  // nuevas hay medio segundo en el que la serie todavía tiene las viejas.
  const loadedRef = useRef(null);

  // ── Mapa por eventos ────────────────────────────────────────────────
  //
  // El modelo por eventos es el default: los pools nacen con el OI y mueren
  // cuando el precio los cruza, así que un bloque en el mapa es "esta
  // liquidez sigue en pie", no "había liquidez acá y se está desvaneciendo".
  const [modelo, setModelo] = useState('eventos');
  // La opacidad del mapa vive acá porque la barra es una sola: tenerla en el
  // panel de cohortes dejaba dos sliders para la misma cosa.
  // Al 100%: con 85% el amarillo de la rampa (242,229,42) se mezclaba con
  // el fondo y salía oliva, que es un color distinto y no un amarillo más
  // tenue. Los dos escalones de arriba son los que marcan dónde está la
  // concentración, y tienen que salir con su color. El control sigue ahí
  // para bajarlo cuando el mapa tapa las velas.
  const [opacidadEv, setOpacidadEv] = useState(1);
  // GRANO (sólo vista): con "Fino" las filas de precio NO se agrupan, así cada celda mide lo que mide en el modelo (0,03% en 5m, 0,05% en
  // 15m, 0,08% en 1h). "Normal" es el agrupado de siempre (FUSION_FILAS). El dato no cambia. Se recuerda en el navegador.
  // Por defecto FINO (pedido de Ezequiel 2026-12-05: los cuadros eran muy grandes y la información se volvía ilegible).
  const [granoFino, setGranoFino] = useState(() => {
    try { return window.localStorage.getItem('lt.mapa.granoFino') !== '0'; } catch { return true; }
  });
  useEffect(() => {
    try { window.localStorage.setItem('lt.mapa.granoFino', granoFino ? '1' : '0'); } catch { /* sin almacenamiento: no se recuerda */ }
  }, [granoFino]);
  // ESTILO del mapa de eventos: 'limpio' (rampa continua verde→oro→violeta, como la referencia que mostró Ezequiel) o 'clasico'
  // (los 6 escalones de siempre). Sólo cambia el color de la vista; los datos son los mismos.
  // INTEGRACIÓN de pools (sólo vista): las filas vecinas se funden en un degradé continuo en vez de rayas separadas por huecos
  // (ver lib/suavizarFilas.js). Los colores y los datos no cambian. Por defecto encendido (pedido de Ezequiel, 2026-12-05).
  const [poolsIntegrados, setPoolsIntegrados] = useState(() => {
    try { return window.localStorage.getItem('lt.mapa.integrado') !== '0'; } catch { return true; }
  });
  useEffect(() => {
    try { window.localStorage.setItem('lt.mapa.integrado', poolsIntegrados ? '1' : '0'); } catch { /* sin almacenamiento: no se recuerda */ }
  }, [poolsIntegrados]);
  const [estiloMapa, setEstiloMapa] = useState(() => {
    try { return window.localStorage.getItem('lt.mapa.estilo2') === 'limpio' ? 'limpio' : 'clasico'; } catch { return 'clasico'; }
  });
  useEffect(() => {
    try { window.localStorage.setItem('lt.mapa.estilo2', estiloMapa); } catch { /* sin almacenamiento: no se recuerda */ }
  }, [estiloMapa]);
  const [eventos, setEventos] = useState(null);

  // Los cuatro apalancamientos marcados por defecto. Con la escala por
  // apalancamiento eso ya no hunde a los cercanos: cada nivel se normaliza
  // contra el suyo. El preset Scalping deja x50+x100, que son los que se
  // liquidan a 1-2% del precio.
  const [nivelesEv, setNivelesEv] = useState(['x10', 'x25', 'x50', 'x100']);
  const [ladosEv, setLadosEv] = useState(['long', 'short']);
  // Filtro de antigüedad del mapa por eventos: sólo pools nacidos en las últimas N horas (0 = todos). Sólo vista.
  const [edadHoras, setEdadHoras] = useState(0);
  // p30 y no p50: con p50 se descartaba la mitad de las celdas antes de
  // pintar, y el mapa quedaba como líneas sueltas en vez de zonas. El
  // deslizador llega hasta 0 para ver la foto completa.
  // p50 por defecto: ver el comentario de `_umbralQ` en eventosPrimitive.js.
  const [umbralEv, setUmbralEv] = useState(0.50);

  // La escala de color del mapa: 'global' (contra todo lo visible), 'abs'
  // (contra 30 días del símbolo) o 'apal' (contra lo visible de cada
  // apalancamiento). Ver el comentario de cabecera de eventosPrimitive.js.
  //
  // EL DEFAULT ES 'global', Y FUE 'abs'.
  //
  // La absoluta es la que significa algo comparable entre días, y por eso
  // se eligió primero. El problema es que NO ACOTA cuánto se pinta de
  // caliente, porque lo que varía de un día a otro es justamente la cola.
  // Medido sobre BTC: entre las 673 ventanas del mes el cociente p99,5/p50
  // va de 2 a 6; el 22/10 a las 16 h el mapa de 15m estaba en el percentil
  // 87 de cola y el de 1h en el 10, al mismo tiempo — 11% de rojo en uno y
  // 0% en el otro. Y en 5m el rojo pasó de 3,8% a 20,4% en una hora, con
  // el mismo código y la misma curva.
  //
  // Con los tres mapas al lado (Whalesmaker, Trading Different y el
  // nuestro, mismo BTC 15m, mismo minuto) los otros dos tenían 1,6% y 2,5%
  // de rojo y nosotros 26,7%. Los dos muestran un slider de intensidad, que
  // es lo que delata que normalizan contra la vista.
  //
  // La relativa da rojo 0,4-0,5% y amarillo 2,1-2,5% en los cuatro
  // timeframes, estable por construcción. Lo que se pierde es real: el
  // color ya no dice si hoy hay más liquidez que ayer, sólo dónde está la
  // de ahora. Por eso 'abs' sigue en el selector y no se borró.
  const [escala, setEscala] = useState('global');

  // El perfil se puede ocultar: en pantallas angostas el carril se come un
  // 25% del ancho, y a veces lo que se quiere mirar es el mapa.
  const [mostrarPerfil, setMostrarPerfil] = useState(true);
  // Líneas con etiqueta en el eje para los pools más grandes (modelo por eventos).
  const [mostrarNiveles, setMostrarNiveles] = useState(true);
  const [tipEv, setTipEv] = useState(null);
  const nivelesLineasRef = useRef([]);
  // Capa de estructura y Wyckoff (ayuda visual, sin ventaja medida: Fase 10).
  const [mostrarEstructura, setMostrarEstructura] = useState(false);
  const [mostrarWyckoff, setMostrarWyckoff] = useState(false);

  // RECARGA MANUAL DEL MAPA Y LAS VELAS.
  //
  // El mapa se pedia una sola vez, al montar o al cambiar de simbolo o de
  // modelo. El cron lo reescribe cada 5 minutos y el navegador no se
  // enteraba nunca: con la pestana abierta un rato, el mapa quedaba
  // congelado en la hora de la carga mientras la ultima vela seguia
  // moviendose por WebSocket. Se veia como dos fallas distintas —"los
  // pools se cortan" y "las velas tienen saltos"— y era una sola.
  //
  // El contador entra en las dependencias de los dos fetch: subirlo los
  // vuelve a disparar sin remontar nada.
  const [recarga, setRecarga] = useState(0);
  const [recargando, setRecargando] = useState(false);
  // Cuando se genero el mapa que esta en pantalla, para poder decir que
  // tan viejo es en vez de que el usuario lo descubra por el dibujo.
  const [generadoAt, setGeneradoAt] = useState(null);
  // null = todavia no se sabe; true/false = la busqueda ya termino.
  const [hayEventos, setHayEventos] = useState(null);
  const [ahora, setAhora] = useState(() => Date.now());

  // Un tic por minuto, solo para que la antiguedad que se muestra avance.
  // No recarga nada: refrescar solo tiene que pasar cuando alguien lo pide.
  useEffect(() => {
    const id = setInterval(() => setAhora(Date.now()), 60_000);
    return () => clearInterval(id);
  }, []);

  const minutosDelMapa = useMemo(() => {
    if (!generadoAt) return null;
    const t = Date.parse(generadoAt);
    return Number.isFinite(t) ? Math.max(0, Math.round((ahora - t) / 60_000)) : null;
  }, [generadoAt, ahora]);

  // Tooltip del perfil. Se guarda en estado y no se dibuja en el canvas para
  // que el texto sea seleccionable y use la misma tipografía que el resto de
  // la UI; dibujarlo en canvas obligaría a reimplementar el ajuste de línea.
  const [tipPerfil, setTipPerfil] = useState(null);

  // ── Herramientas de dibujo (regla, posición, tendencia, rayo, canal,
  // Gann, rectángulo) ──────────────────────────────────────────────────
  // `herramienta` es el id activo del toolbar o null (modo cursor: click
  // selecciona un dibujo existente en vez de crear uno). Se guardan por
  // símbolo en localStorage; no por timeframe, porque una línea de
  // tendencia trazada en 1h sigue significando lo mismo mirada en 4h.
  const [herramienta, setHerramienta] = useState(null);
  const [dibujos, setDibujos] = useState([]);
  const [seleccionado, setSeleccionado] = useState(null);

  // Edición dinámica de dibujos (mover, estirar, estilo, deshacer). Los refs
  // espejan el estado para que el controlador de mouse —que se instala una
  // sola vez— lea siempre lo vigente sin reinstalarse.
  const [iman, setIman] = useState(false);
  const [ocultarDibujos, setOcultarDibujos] = useState(false);
  const [, setHistorialVersion] = useState(0);
  const dibujosRef = useRef([]);
  const seleccionadoRef = useRef(null);
  const herramientaRef = useRef(null);
  const imanRef = useRef(false);
  const pasadoRef = useRef([]);
  const futuroRef = useRef([]);
  const edicionRef = useRef(null);

  /** Todo cambio hecho por el usuario pasa por acá: un gesto = un paso de deshacer. */
  const confirmar = (lista) => {
    pasadoRef.current = [...pasadoRef.current.slice(-99), dibujosRef.current];
    futuroRef.current = [];
    dibujosRef.current = lista;
    setDibujos(lista);
    setHistorialVersion((n) => n + 1);
  };
  const deshacer = () => {
    const previo = pasadoRef.current[pasadoRef.current.length - 1];
    if (!previo) return;
    pasadoRef.current = pasadoRef.current.slice(0, -1);
    futuroRef.current = [...futuroRef.current, dibujosRef.current];
    dibujosRef.current = previo;
    setDibujos(previo);
    if (!previo.some((d) => d.id === seleccionadoRef.current)) setSeleccionado(null);
    setHistorialVersion((n) => n + 1);
  };
  const rehacer = () => {
    const sig = futuroRef.current[futuroRef.current.length - 1];
    if (!sig) return;
    futuroRef.current = futuroRef.current.slice(0, -1);
    pasadoRef.current = [...pasadoRef.current, dibujosRef.current];
    dibujosRef.current = sig;
    setDibujos(sig);
    setHistorialVersion((n) => n + 1);
  };
  const editarSeleccionado = (cambios) => {
    confirmar(dibujosRef.current.map((d) => (d.id === seleccionadoRef.current ? { ...d, ...cambios } : d)));
  };
  const clonarSeleccionado = () => {
    const d = dibujosRef.current.find((q) => q.id === seleccionadoRef.current);
    if (!d) return;
    // Se desplaza un poco para que el clon no quede tapando al original.
    const copia = { ...d, id: nuevoId(), points: d.points.map((p) => ({ ...p, price: p.price * 1.002 })), locked: false };
    confirmar([...dibujosRef.current, copia]);
    setSeleccionado(copia.id);
  };
  const seleccionadoObj = dibujos.find((d) => d.id === seleccionado) || null;

  // Alcance vertical del modelo por Eventos ('auto'|'amplio'|'maximo'), ver
  // ALCANCE_EV. Sólo pisa el rango de 1h/4h: en 5m y 15m el rango por
  // defecto ya es chico porque ahí importa el detalle cerca del precio, no
  // alejar la vista.
  const [alcanceEv, setAlcanceEv] = useState('auto');
  // ¿El 1D que hay cargado es el mapa largo? (si no, es el de 28 días de siempre)
  const largo1d = (eventos?.timeframes?.['1d']?.times?.length ?? 0) > COLUMNAS_MAPA_LARGO;

  const [timeframe, setTimeframe] = useState('4h');
  const fusionActiva = granoFino ? 1 : (FUSION_FILAS[timeframe] || 1);
  // Contador para avisar que las velas cambiaron. `candlesRef` es un ref y
  // mutarlo no dispara ningún efecto; la regla de "la vela que mata al pool
  // no lo pinta" necesita enterarse, tanto al cargar como en cada vela nueva.
  const [velasVersion, setVelasVersion] = useState(0);

  // El mismo número que impone el encuadre, para el texto de la barra. Sale
  // de la constante y no de un literal: la etiqueta decía "±5%" en los
  // cuatro timeframes cuando 5m ya mostraba ±1,5%, que es peor que no poner
  // nada — el que lee la pantalla no tiene cómo saber que miente. Pasa por
  // `rangoVertical` y no por `RANGO_VISTA` directo para que el "Alcance"
  // manual (Amplio/Máximo) también se refleje acá.
  // Hasta dónde llegan los datos de este timeframe (el JSON lo dice en `rango_pct`).
  const rangoDatosEv = Number.isFinite(eventos?.timeframes?.[timeframe]?.rango_pct)
    ? eventos.timeframes[timeframe].rango_pct / 100 : ALCANCE_EV.maximo;
  const rangoDatosRef = useRef(rangoDatosEv);
  rangoDatosRef.current = rangoDatosEv;
  const textoRango = `${(rangoVertical(timeframe, modelo, alcanceEv, largo1d, rangoDatosEv) * 100)
    .toFixed(1).replace('.0', '').replace('.', ',')}%`;
  const [candleError, setCandleError] = useState(null);

  // Cargar los dibujos del símbolo al entrar o al cambiar de símbolo.
  // `loadedSymbolRef` evita que el efecto de guardado (de abajo) pise el
  // storage del símbolo B con el array vacío del símbolo A en el instante
  // en que todavía no cargó nada.
  const loadedSymbolRef = useRef(null);
  useEffect(() => {
    let lista = [];
    try {
      const crudo = window.localStorage.getItem(`liqmap.dibujos.${symbol}`);
      if (crudo) lista = JSON.parse(crudo);
    } catch {
      /* localStorage puede fallar en una pestaña privada; se arranca vacío */
    }
    const limpia = Array.isArray(lista) ? lista : [];
    dibujosRef.current = limpia;
    pasadoRef.current = [];
    futuroRef.current = [];
    setDibujos(limpia);
    setSeleccionado(null);
    loadedSymbolRef.current = symbol;
  }, [symbol]);

  useEffect(() => {
    if (loadedSymbolRef.current !== symbol) return; // todavía no cargó este símbolo
    try {
      window.localStorage.setItem(`liqmap.dibujos.${symbol}`, JSON.stringify(dibujos));
    } catch {
      /* ver comentario de arriba */
    }
  }, [dibujos, symbol]);

  useEffect(() => {
    drawingsPrimRef.current?.setData(dibujos);
  }, [dibujos]);

  useEffect(() => {
    drawingsPrimRef.current?.setSeleccionado(seleccionado);
  }, [seleccionado]);

  useEffect(() => {
    dibujosRef.current = dibujos;
    seleccionadoRef.current = seleccionado;
    herramientaRef.current = herramienta;
    imanRef.current = iman;
  }, [dibujos, seleccionado, herramienta, iman]);

  useEffect(() => {
    drawingsPrimRef.current?.setOcultar(ocultarDibujos);
  }, [ocultarDibujos]);

  // --- Crear el chart una sola vez -----------------------------------------
  useEffect(() => {
    const container = containerRef.current;
    const chart = createChart(container, {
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
      // El rightOffset se recalcula cuando hay datos y se conoce el ancho
      // real del panel (ver el efecto de abajo): tiene que dejar lugar para
      // las 6 columnas de extensión, la separación y el carril del perfil.
      // Acá sólo hace falta un valor inicial para que el primer frame no
      // quede pegado al borde.
      timeScale: { borderColor: THEME.border, timeVisible: true, rightOffset: 28 },
      crosshair: {
        mode: 0, // libre, como en TradingView
        vertLine: { color: THEME.text, width: 1, style: LineStyle.Dashed, labelBackgroundColor: THEME.grid },
        horzLine: { color: THEME.text, width: 1, style: LineStyle.Dashed, labelBackgroundColor: THEME.grid },
      },
    });

    // Sin márgenes en la escala de precio.
    //
    // Por defecto lightweight-charts reserva 20% arriba y 10% abajo, y esos
    // márgenes se aplican ENCIMA del rango que devuelve
    // `autoscaleInfoProvider`: pedir ±5% mostraba ±6,4%. El número de la
    // barra y el de la pantalla tienen que ser el mismo.
    chart.priceScale('right').applyOptions({
      scaleMargins: { top: 0, bottom: 0 },
    });

    const series = chart.addSeries(CandlestickSeries, {
      upColor: THEME.up,
      downColor: THEME.down,
      // Borde del color del cuerpo, sin contorno oscuro.
      //
      // Hubo un intento de separar la vela del mapa con un borde en
      // #0b0e14. Trataba el síntoma: la vela se mezclaba con los pools
      // porque había celdas pintadas DENTRO de su rango, y ahí no debería
      // haber mapa. Resuelto eso en el render y en el modelo, el borde
      // oscuro sólo ensuciaba la vela.
      borderUpColor: THEME.up,
      borderDownColor: THEME.down,
      wickUpColor: THEME.up,
      wickDownColor: THEME.down,
      // El rango vertical fijo en ±5% del precio.
      //
      // No se puede hacer con `setAutoScale(false)` y `scaleMargins`: eso
      // deja la escala SIN rango definido y `priceToCoordinate` devuelve 0
      // para cualquier precio, incluido el actual. El primitive mide el alto
      // de celda como yA - yB = 0 y retorna sin dibujar; el mapa queda vacío
      // mientras las velas se siguen viendo, porque la serie dibuja con su
      // propio camino. `autoscaleInfoProvider` es la vía que sí expone
      // lightweight-charts para imponer un rango.
      //
      // El rango sale de `RANGO_VISTA`, uno por timeframe. Dejado al
      // autoscale salía del recorrido de las velas visibles, y en una
      // ventana tranquila el mapa se iba de pantalla por arriba y por abajo.
      //
      // Si todavía no hay ancla se devuelve el rango original: durante el
      // primer render no hay precio y forzar un rango inventado movería el
      // eje dos veces.
      autoscaleInfoProvider: (original) => {
        const ancla = anclaRef.current;
        if (!ancla || !Number.isFinite(ancla)) return original();
        const aj = ajusteRef.current;
        return {
          priceRange: {
            minValue: ancla * (1 - (aj ? aj.lo : rangoRef.current)),
            maxValue: ancla * (1 + (aj ? aj.hi : rangoRef.current)),
          },
        };
      },
    });

    const primitive = new HeatmapPrimitive();
    series.attachPrimitive(primitive);

    const profile = new ProfilePrimitive();
    series.attachPrimitive(profile);

    // El de eventos va primero para quedar DEBAJO del de cohortes: cuando se
    // alternan sólo uno tiene datos, así que el orden no se nota, pero si
    // algún día se superponen el de cohortes queda arriba.
    const eventosPrim = new EventosPrimitive();
    series.attachPrimitive(eventosPrim);
    eventosPrimRef.current = eventosPrim;

    // El perfil de eventos va DESPUÉS del heatmap de eventos: las barras
    // violetas se dibujan sobre el carril derecho y tienen que quedar
    // encima, igual que el perfil de cohortes queda encima del suyo.
    const perfilEv = new PerfilEventosPrimitive();
    series.attachPrimitive(perfilEv);
    perfilEvPrimRef.current = perfilEv;

    // Tooltip del perfil, por hit-test contra las cajas que la primitive
    // dejó en el último draw.
    //
    // Se usa el evento del contenedor y no `subscribeCrosshairMove` del
    // chart: el crosshair sólo reporta coordenadas cuando cae sobre una
    // vela, y el carril del perfil está a la derecha de la última — justo
    // donde no hay velas. Con el evento del DOM se cubre todo el panel.
    const onMove = (ev) => {
      const cajas = profile._cajas;
      const carril = profile._carril;
      if (!cajas || !carril) {
        setTipPerfil(null);
        return;
      }

      const rect = ev.currentTarget.getBoundingClientRect();
      const x = ev.clientX - rect.left;
      const y = ev.clientY - rect.top;

      if (x < carril.inicio) {
        setTipPerfil(null);
        return;
      }

      // La caja cuyo rango vertical contiene el cursor. Con dos lados en el
      // mismo nivel puede haber dos; se juntan las dos para que el tooltip
      // diga longs Y shorts en vez de la que casualmente vino primero.
      const tocadas = cajas.filter((c) => y >= c.y0 && y <= c.y1);
      if (!tocadas.length) {
        setTipPerfil(null);
        return;
      }

      setTipPerfil({
        x: carril.inicio,
        y,
        price: tocadas[0].price,
        lados: tocadas.map((c) => ({ side: c.side, volume: c.volume })),
      });
    };

    // Tooltip del perfil de EVENTOS: precio, distancia al spot, acumulado de la
    // curva y lo que hay en ese nivel. Se lee del precio bajo el cursor, no de
    // una barra: la curva se puede leer también donde no hay barra.
    const onMoveEv = (ev) => {
      const carrilEv = perfilEv._carril;
      const datos = perfilEv._data;
      if (!carrilEv || !datos) { setTipEv(null); return; }
      const rect = ev.currentTarget.getBoundingClientRect();
      const x = ev.clientX - rect.left;
      const y = ev.clientY - rect.top;
      if (x < carrilEv.inicio) { setTipEv(null); return; }
      const precio = series.coordinateToPrice(y);
      const lectura = precio === null ? null : lecturaEnPrecio(datos, precio);
      setTipEv(lectura ? { ...lectura, y } : null);
    };

    const onLeave = () => { setTipPerfil(null); setTipEv(null); };
    container.addEventListener('mousemove', onMove);
    container.addEventListener('mousemove', onMoveEv);
    container.addEventListener('mouseleave', onLeave);

    chartRef.current = chart;
    seriesRef.current = series;
    primitiveRef.current = primitive;
    profileRef.current = profile;
    markersRef.current = createSeriesMarkers(series, []);

    // Las burbujas de liquidaciones ejecutadas. Van en una primitiva propia
    // y no en los marcadores de la librería: ver burbujasPrimitive.js.
    const burbujas = new BurbujasPrimitive();
    series.attachPrimitive(burbujas);
    burbujasRef.current = burbujas;

    // Estructura de mercado y Wyckoff: ayuda visual, apagada por defecto.
    const estructuraPrim = new EstructuraPrimitive();
    series.attachPrimitive(estructuraPrim);
    estructuraRef.current = estructuraPrim;

    // Las herramientas de dibujo. Van últimas para quedar por encima de
    // todo (zOrder 'top'), igual que las burbujas: una línea de tendencia
    // debajo del heatmap no se podría ni ver.
    const drawingTools = new DrawingToolsPrimitive();
    series.attachPrimitive(drawingTools);
    drawingsPrimRef.current = drawingTools;

    return () => {
      container.removeEventListener('mousemove', onMove);
      container.removeEventListener('mousemove', onMoveEv);
      container.removeEventListener('mouseleave', onLeave);
      chart.remove();
      chartRef.current = null;
      seriesRef.current = null;
      primitiveRef.current = null;
      profileRef.current = null;
      priceLineRef.current = null;
      markersRef.current = null;
      burbujasRef.current = null;
      estructuraRef.current = null;
      drawingsPrimRef.current = null;
      eventosPrimRef.current = null;
      perfilEvPrimRef.current = null;
      lastBarRef.current = null;
    };
  }, []);

  // --- Edición dinámica: mover, estirar, resaltar (ver drawingTools/interaccion.js)
  useEffect(() => {
    const container = containerRef.current;
    if (!container) return undefined;
    const ctrl = instalarEdicion({
      container,
      getChart: () => chartRef.current,
      getSeries: () => seriesRef.current,
      getPrim: () => drawingsPrimRef.current,
      getDibujos: () => dibujosRef.current,
      getHerramienta: () => herramientaRef.current,
      getIman: () => imanRef.current,
      getVelas: () => candlesRef.current,
      onSeleccionar: (id) => setSeleccionado(id),
      onCommit: (lista) => confirmar(lista),
    });
    edicionRef.current = ctrl;
    return () => { ctrl.destruir(); edicionRef.current = null; };
  }, []);

  // --- Herramientas de dibujo: clicks, borrador en vivo y borrado ----------
  //
  // Un solo listener de click cubre las ocho herramientas: cada una sólo
  // dice cuántos puntos necesita (`puntosDe`, en herramientas.js) y el
  // mismo código junta esa cantidad de clicks antes de cerrar el dibujo.
  // Agregar una herramienta nueva no toca este efecto si no necesita una
  // interacción distinta de "juntar N clicks".
  useEffect(() => {
    draftPuntosRef.current = [];
    drawingsPrimRef.current?.setDraft(null);
  }, [herramienta]);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    const armarDraft = (puntos) => {
      const def = HERRAMIENTAS.find((h) => h.id === herramienta);
      return { type: tipoDe(herramienta), points: puntos, ...(def?.side ? { side: def.side } : {}) };
    };

    const puntoDesde = (ev) => {
      if (!chartRef.current || !seriesRef.current) return null;
      const rect = container.getBoundingClientRect();
      const x = ev.clientX - rect.left;
      const y = ev.clientY - rect.top;
      const time = chartRef.current.timeScale().coordinateToTime(x);
      const price = seriesRef.current.coordinateToPrice(y);
      if (time === null || price === null) return null;
      const precio = imanRef.current
        ? imanPrecio(velaMasCercana(candlesRef.current, time), price, (v) => seriesRef.current.priceToCoordinate(v))
        : price;
      return { time, price: precio };
    };

    const onClick = (ev) => {
      if (edicionRef.current?.huboArrastreReciente()) return; // el click que cierra un arrastre no re-selecciona
      if (!herramienta) {
        // Modo cursor: un click selecciona (o deselecciona) un dibujo ya
        // puesto. No hace falta tocar `dibujos`, sólo decirle a la
        // primitive cuál resaltar.
        const rect = container.getBoundingClientRect();
        const id = drawingsPrimRef.current?.buscarEn(
          ev.clientX - rect.left, ev.clientY - rect.top,
        ) ?? null;
        setSeleccionado(id);
        return;
      }

      const p = puntoDesde(ev);
      if (!p) return;

      const necesarios = puntosDe(herramienta);
      const puntos = [...draftPuntosRef.current, p];
      draftPuntosRef.current = puntos;

      if (puntos.length < necesarios) {
        drawingsPrimRef.current?.setDraft(armarDraft(puntos));
        return;
      }

      const def = HERRAMIENTAS.find((h) => h.id === herramienta);
      const nuevo = {
        id: nuevoId(),
        type: tipoDe(herramienta),
        points: puntos,
        ...(def?.side ? { side: def.side } : {}),
        ...(herramienta === 'regla' ? { intervaloSeg: TF_SEGUNDOS[timeframe] } : {}),
      };
      confirmar([...dibujosRef.current, nuevo]);
      draftPuntosRef.current = [];
      drawingsPrimRef.current?.setDraft(null);
      // Un dibujo por click de herramienta, sin "lock": mismo comportamiento
      // por defecto que TradingView. Si hace falta dibujar varios seguidos,
      // conviene agregar un botón de lock más adelante, no cambiar esto.
      setHerramienta(null);
    };

    const onMoveDibujo = (ev) => {
      if (!herramienta || !draftPuntosRef.current.length) return;
      const p = puntoDesde(ev);
      if (!p) return;
      drawingsPrimRef.current?.setDraft(armarDraft([...draftPuntosRef.current, p]));
    };

    const onKeyDown = (ev) => {
      const enCampo = ['INPUT', 'TEXTAREA', 'SELECT'].includes(ev.target?.tagName);
      if (enCampo) return;
      if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'z') {
        ev.preventDefault();
        if (ev.shiftKey) rehacer(); else deshacer();
      } else if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'y') {
        ev.preventDefault();
        rehacer();
      } else if ((ev.key === 'Delete' || ev.key === 'Backspace') && seleccionado) {
        const d = dibujosRef.current.find((q) => q.id === seleccionado);
        if (d?.locked) return;
        confirmar(dibujosRef.current.filter((q) => q.id !== seleccionado));
        setSeleccionado(null);
      } else if (ev.key === 'Escape') {
        draftPuntosRef.current = [];
        drawingsPrimRef.current?.setDraft(null);
        setHerramienta(null);
        setSeleccionado(null);
      }
    };

    container.addEventListener('click', onClick);
    container.addEventListener('mousemove', onMoveDibujo);
    window.addEventListener('keydown', onKeyDown);
    return () => {
      container.removeEventListener('click', onClick);
      container.removeEventListener('mousemove', onMoveDibujo);
      window.removeEventListener('keydown', onKeyDown);
    };
  }, [herramienta, seleccionado, timeframe]);

  // --- Heatmap --------------------------------------------------------------
  // Dos fuentes, y gana la densa cuando existe para este timeframe:
  //
  //   dense (liq_heatmap.py)  -> celdas del timeframe que se está mirando,
  //                              x10/x25/x50/x100, sin filtro de percentil
  //   heatmap (collector.py)  -> celdas de 4h, x3/x5/x10/x25, sólo el top 30%
  //                              de aperturas de OI
  //
  // El fallback no es decorativo: 1D y 1W no tienen mapa denso (el OI de
  // Binance no llega tan atrás), y ahí el de collector sigue siendo el único.
  const denseTf = dense?.timeframes?.[timeframe] ?? null;

  const prepared = useMemo(() => {
    if (denseTf) {
      return expandDenseHeatmap(denseTf, {
        leverage: denseLeverage,
        sides,
        halfLifeDays: dense?.half_life_days ?? 0,
        soloReal,
      });
    }
    return prepareHeatmap(heatmap, selectedLeverage, sides);
    // minIntensity NO está en las dependencias a propósito: lo aplica el
    // renderer, así arrastrar el slider no recalcula la grilla.
  }, [denseTf, denseLeverage, dense, heatmap, selectedLeverage, sides, soloReal]);

  useEffect(() => {
    primitiveRef.current?.setData(prepared);
  }, [prepared]);

  useEffect(() => {
    primitiveRef.current?.setOpacity(heatOpacity);
  }, [heatOpacity]);

  useEffect(() => {
    primitiveRef.current?.setMinIntensity(minIntensity);
  }, [minIntensity]);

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

    framedColsRef.current = hm?.times?.length || 0;
    let fromIdx;
    if (hm?.times?.length) {
      // `hm` es el mapa ACTIVO, no siempre el de cohortes.
      //
      // Antes era siempre `prepared`, el de cohortes, que cubre 30 días. Con
      // el modelo por eventos activo —cuya ventana es de 12 h en 5m— el
      // gráfico se encuadraba en 30 días igual, y las 121 columnas del mapa
      // se comprimían en 60 px MÁS ALLÁ del borde derecho del área
      // dibujable. Medido: ancho útil 640,32 y el mapa ocupando x de 660,25
      // a 720,25, con las celdas visibles en cero para los cuatro
      // apalancamientos.
      //
      // El síntoma era idéntico a "el primitive no dibuja": canvas limpio,
      // sin errores, con datos correctos.

      // Índice de la vela cargada más cercana al comienzo real del heatmap.
      // `times` acá ya está en segundos: lo preparan prepareHeatmap y
      // expandDenseHeatmap, no es el ISO crudo del JSON.
      // En el modelo por eventos la ventana puede ser de 10 días pero lo que se ve (dentro del rango vertical
      // y por encima del umbral p50) ocupar sólo el último día y medio: encuadrar desde el inicio de la ventana
      // deja todo apretado contra la derecha. Se arranca en la primera columna con contenido visible.
      let t0 = hm.times[0];
      let pisoVista = 0;
      const ancla = Number.isFinite(anclaRef.current) && anclaRef.current > 0 ? anclaRef.current : hm.precio;
      const rangoV = rangoVertical(timeframe, modelo, alcanceEv, largo1d, rangoDatosRef.current);
      if (hm.porNivel && Number.isFinite(ancla) && ancla > 0 && hm.times.length > 40) {
        const lo = ancla * (1 - rangoV);
        const hi = ancla * (1 + rangoV);
        const vals = [];
        for (const celdas of Object.values(hm.porNivel)) {
          for (const c of celdas) if (c.precio >= lo && c.precio <= hi) vals.push(c.v);
        }
        if (vals.length) {
          vals.sort((a, b) => a - b);
          const piso = vals[Math.floor(vals.length * 0.5)];
          let c0min = hm.times.length - 1;
          for (const celdas of Object.values(hm.porNivel)) {
            for (const c of celdas) {
              if (c.precio >= lo && c.precio <= hi && c.v >= piso && c.c0 < c0min) c0min = c.c0;
            }
          }
          // Aire a la izquierda (3 % de la ventana) y como mínimo 40 columnas a la vista.
          const margen = Math.ceil(hm.times.length * 0.03);
          const colMax = hm.times.length - Math.max(40, Math.round(hm.times.length * 0.2));
          const col = Math.max(0, Math.min(c0min - margen, colMax));
          t0 = hm.times[col];
          pisoVista = piso;
        }
      }
      const i = candles.findIndex((c) => c.time >= t0);
      fromIdx = i === -1 ? 0 : i;

      // Encuadre vertical adaptativo (sólo en Auto): el eje abarca las velas de la vista y los pools visibles
      // (por encima del umbral), con un poco de aire, en vez de un ±N% fijo que dejaba la mitad del panel vacía
      // o las velas fuera de pantalla. Tope: 2,5 veces el rango por defecto, sin pasar del alcance de los datos.
      ajusteRef.current = null;
      if (hm.porNivel && alcanceEv === 'auto' && Number.isFinite(ancla) && ancla > 0) {
        const base = rangoVertical(timeframe, modelo, alcanceEv, largo1d, rangoDatosRef.current);
        const tope = Math.min(rangoDatosRef.current, base * 2.5);
        let lo = Infinity;
        let hi = -Infinity;
        for (let k = fromIdx; k < candles.length; k++) {
          const v = candles[k];
          if (v.low < lo) lo = v.low;
          if (v.high > hi) hi = v.high;
        }
        const tIni = candles[fromIdx]?.time ?? 0;
        for (const celdas of Object.values(hm.porNivel)) {
          for (const c of celdas) {
            if (c.v < pisoVista || hm.times[c.c1] < tIni) continue;
            if (c.precio < ancla * (1 - tope) || c.precio > ancla * (1 + tope)) continue;
            if (c.precio < lo) lo = c.precio;
            if (c.precio > hi) hi = c.precio;
          }
        }
        if (Number.isFinite(lo) && Number.isFinite(hi) && hi > lo) {
          const aire = (hi - lo) * 0.06;
          const fLo = Math.min(tope, Math.max(base * 0.35, (ancla - (lo - aire)) / ancla));
          const fHi = Math.min(tope, Math.max(base * 0.35, ((hi + aire) - ancla) / ancla));
          ajusteRef.current = { lo: fLo, hi: fHi };
        }
      }
      seriesRef.current?.priceScale().applyOptions({ autoScale: true });
    } else {
      // El heatmap todavía no llegó (primera carga): se aproxima con 30 días
      // a este timeframe, se corrige solo apenas heatmap esté disponible.
      const perDay = 86400 / TF_SECONDS[timeframe];
      fromIdx = candles.length - 30 * perDay;
    }

    // El margen derecho se recalcula acá, con datos y ancho real, para que
    // el carril del perfil quede justo después de la extensión más la
    // separación y no sobre un hueco vacío.
    //
    // No se recalcula durante el zoom a propósito: cambiar el offset mueve el
    // rango visible, lo que volvería a disparar el handler del zoom, en un
    // lazo. Y no hace falta — el carril se respeta igual a cualquier zoom
    // porque las primitivas lo recortan; lo único que cambia con el zoom es
    // el tamaño del hueco entre la extensión y el carril.
    const ts = chartRef.current.timeScale();
    const ancho = containerRef.current?.clientWidth || 0;
    if (ancho > 0) {
      const paso = ts.options().barSpacing || 6;
      ts.applyOptions({ rightOffset: offsetDerechoSugerido(ancho, paso) });
    }

    // Sin margen a la izquierda: la primera columna del mapa arranca en el
    // eje. Había cuatro velas de aire, y con el mapa disperso de antes no se
    // notaban; desde que el heatmap cubre la ventana entera son una franja
    // vacía contra el borde que parece un bug de datos.
    // El aire a la derecha se mide en píxeles (~130 px), no en 28 velas fijas: en 4H cada vela mide ~14 px y 28 velas
    // eran un tercio del ancho vacío; en 15m son ~110 px y alcanzaban.
    const desdeIdx = Math.max(0, fromIdx);
    const velasVista = Math.max(1, candles.length - desdeIdx);
    const aireVelas = ancho > 260
      ? Math.max(3, Math.min(28, Math.round((velasVista * 130) / (ancho - 130))))
      : 28;
    chartRef.current.timeScale().setVisibleLogicalRange({
      from: desdeIdx,
      to: candles.length + aireVelas,
    });
    // El encuadre provisional (30 días, sin mapa todavía) NO cuenta como
    // encuadrado: si las velas llegan antes que el mapa, hay que reencuadrar a
    // toda su ventana cuando éste llegue (en el 1D largo, el año completo).
    framedRef.current = !!hm?.times?.length;
  }

  // Cambiar de modelo o de timeframe fuerza un re-encuadre: las ventanas son
  // distintas (12 h en 5m por eventos contra 30 días por cohortes) y el
  // encuadre anterior deja el mapa nuevo fuera de pantalla.
  useEffect(() => {
    framedRef.current = false;
  }, [modelo, timeframe]);

  // Re-encuadra cuando llega/actualiza el heatmap, SÓLO si todavía no se
  // encuadró con datos reales: los refrescos de heatmap son cada 15 min y no
  // tienen que pisarle el zoom/pan a alguien que ya está mirando el gráfico.
  // El mapa por eventos se declara ACÁ, antes del efecto que lo usa.
  //
  // Estaba cien líneas más abajo, así que el efecto no podía recibirlo como
  // dependencia —zona muerta temporal— y lo leía del primitive con
  // `eventosPrimRef.current._data`. Ese ref lo actualiza OTRO efecto, y según
  // el orden en que React los corre, el encuadre veía el mapa del timeframe
  // anterior: al pasar de 5m a 4H el heatmap caía a cero píxeles.
  //
  // Agregar `timeframe` a las dependencias dejó los DOS timeframes en cero.
  // El orden entre efectos no se arregla con más dependencias: se arregla
  // declarando el dato antes de quien lo necesita.

  // Cuántas horas abarca la ventana del timeframe activo: los atajos del filtro de antigüedad sólo tienen sentido por debajo.
  const ventanaHoras = useMemo(() => {
    const t = eventos?.timeframes?.[timeframe]?.times;
    if (!t?.length) return 0;
    return Math.round((Date.parse(t[t.length - 1]) - Date.parse(t[0])) / 3600000);
  }, [eventos, timeframe]);

  const mapaEventos = useMemo(() => {
    if (modelo !== 'eventos') return null;
    const tf = eventos?.timeframes?.[timeframe];
    if (!tf) return null;
    return expandirEventos(tf, {
      niveles: nivelesEv,
      sides: ladosEv,
      // Sin agrupar: cada celda se colorea con SU valor en ESA vela.
      //
      // El agrupado igualaba todas las celdas de una zona contigua al
      // máximo del grupo, y por eso un bloque salía de un verde uniforme:
      // el color decía "pertenezco a este cluster" en vez de "valgo esto".
      // Trading Different colorea celda por celda, y de ahí salen las
      // franjas mezcladas dentro de una zona y el color que cambia con el
      // tiempo en una misma fila.
      clusters: false,
      fusion: fusionActiva,
      edadMaxHoras: edadHoras,
    });
  }, [modelo, eventos, timeframe, nivelesEv, ladosEv, edadHoras, fusionActiva]);

  // La curva de percentiles absolutos del timeframe activo. La publica el
  // servidor en `escala_abs` y es por timeframe: el valor de una celda
  // depende del alto de su bucket, que va de 0,03% en 5m a 0,15% en 4h.
  // Con filas fusionadas (FUSION_FILAS) cada celda suma k filas: la curva de percentiles se escala por k para que el color siga diciendo lo mismo.
  const escalaAbs = useMemo(() => {
    const e = eventos?.timeframes?.[timeframe]?.escala_abs || null;
    const k = fusionActiva;
    if (!e || k === 1 || !Array.isArray(e.v)) return e;
    return { ...e, v: e.v.map((x) => x * k) };
  }, [eventos, timeframe, fusionActiva]);

  useEffect(() => {
    // El mapa que manda el encuadre: el de eventos cuando está activo.
    //
    // El mapa activo: el de eventos cuando lo está, el de cohortes si no.
    const mapaActivo = modelo === 'eventos' ? mapaEventos : prepared;
    heatmapRef.current = mapaActivo;
    const columnas = mapaActivo?.times?.length || 0;
    if (!framedRef.current || (columnas > 0 && Math.abs(columnas - framedColsRef.current) > 50)) frameToHeatmap();
  }, [modelo, prepared, mapaEventos]);

  // --- Velas: se recargan al cambiar el timeframe ---------------------------
  useEffect(() => {
    let cancelled = false;
    framedRef.current = false;

    // Se vacía la serie ANTES de pedir las velas nuevas.
    //
    // Sin esto, al cambiar de activo quedaban en pantalla las velas del
    // anterior mientras el WebSocket del nuevo ya mandaba precios, y el
    // efecto de "vela en vivo" los aplicaba sobre la última vela vieja. Con
    // monedas de escalas distintas (BTC a 81.700, NEAR a 4,81) eso creaba una
    // vela con low 4,81 y high 81.700: el eje de precios se estiraba para
    // cubrir las dos y el gráfico entero se aplastaba en una línea. Eso era
    // "se cuelga al cambiar de activo".
    loadedRef.current = null;
    lastBarRef.current = null;
    candlesRef.current = null;
    markersRef.current?.setMarkers([]);
    burbujasRef.current?.setData(null);
    estructuraRef.current?.setData(null);
    seriesRef.current?.setData([]);
    // El eje puede haber quedado con el rango de la moneda anterior.
    chartRef.current?.priceScale('right').applyOptions({ autoScale: true });

    onLoadingChange?.(true);

    const dias = (modelo === 'eventos' ? TF_DAYS_EVENTOS : TF_DAYS)[timeframe];
    fetchKlines(symbol, timeframe, dias)
      .then((candles) => {
        if (cancelled || !seriesRef.current) return;
        seriesRef.current.setData(candles);
        const cierre = candles[candles.length - 1]?.close;
        rangoRef.current = rangoVertical(timeframe, modelo, alcanceEv, largo1d, rangoDatosRef.current);
        if (Number.isFinite(cierre)) {
          anclaRef.current = cierre;
          // El provider ya está puesto, pero sólo se consulta cuando la
          // serie recalcula su escala. Sin esto el primer encuadre sale con
          // el ancla anterior —o sin ancla— hasta el próximo cambio.
          seriesRef.current.priceScale().applyOptions({ autoScale: true });
        }
        lastBarRef.current = candles[candles.length - 1] ?? null;
        candlesRef.current = candles;
        setVelasVersion((n) => n + 1);
        loadedRef.current = `${symbol}|${timeframe}`;
        setCandleError(null);
        frameToHeatmap();
      })
      .catch((err) => {
        if (!cancelled) setCandleError(err.message);
      })
      .finally(() => {
        if (!cancelled) onLoadingChange?.(false);
      });

    return () => {
      cancelled = true;
    };
  }, [symbol, timeframe, reloadToken, recarga, modelo]);

  // Cambiar el alcance NO vuelve a pedir velas — serían las mismas — sólo
  // fuerza al eje a recalcular con el nuevo rango. Por eso va en un efecto
  // aparte del de arriba y no agregado a sus dependencias.
  useEffect(() => {
    if (!seriesRef.current || !Number.isFinite(anclaRef.current)) return;
    rangoRef.current = rangoVertical(timeframe, modelo, alcanceEv, largo1d, rangoDatosEv);
    if (alcanceEv !== 'auto') ajusteRef.current = null;
    seriesRef.current.priceScale().applyOptions({ autoScale: true });
  }, [alcanceEv, timeframe, modelo, largo1d, rangoDatosEv]);

  // --- Botones del rincón del eje, como TradingView: A (centrar) y L (logarítmico) ---
  //
  // A: vuelve a encuadrar todo — el eje de precios sigue al precio (autoScale) y el tiempo
  // cubre la ventana del mapa. Arrastrar o hacer zoom sobre el eje de precios apaga el
  // autoScale y el mapa queda "estirado" hasta la próxima carga: este botón lo devuelve.
  const [autoEscala, setAutoEscala] = useState(true);
  // L: escala logarítmica. Sólo en el modelo por eventos (las capas de cohortes miden el
  // alto de celda con un valor único y en log se desarmarían).
  const [escalaLog, setEscalaLog] = useState(() => {
    try { return localStorage.getItem('liq.escalaLog') === '1'; } catch { return false; }
  });
  const logActivo = escalaLog && modelo === 'eventos';

  function centrar() {
    const ch = chartRef.current;
    if (!ch) return;
    ch.priceScale('right').applyOptions({ autoScale: true });
    frameToHeatmap();
    setAutoEscala(true);
  }

  useEffect(() => {
    chartRef.current?.priceScale('right').applyOptions({
      mode: logActivo ? PriceScaleMode.Logarithmic : PriceScaleMode.Normal,
    });
  }, [logActivo]);

  // El estado de A refleja la realidad: si el usuario tocó el eje, deja de estar activo.
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return undefined;
    const leer = () => requestAnimationFrame(() => {
      const ch = chartRef.current;
      if (ch) setAutoEscala(ch.priceScale('right').options().autoScale !== false);
    });
    el.addEventListener('mouseup', leer);
    el.addEventListener('wheel', leer, { passive: true });
    el.addEventListener('dblclick', leer);
    return () => {
      el.removeEventListener('mouseup', leer);
      el.removeEventListener('wheel', leer);
      el.removeEventListener('dblclick', leer);
    };
  }, []);

  // El fondo sigue al modelo: negro en eventos, el de siempre en cohortes.
  useEffect(() => {
    chartRef.current?.applyOptions({
      layout: { background: { color: modelo === 'eventos' ? BG_EVENTOS : THEME.bg } },
    });
  }, [modelo]);

  // --- Perfil de liquidez lateral -------------------------------------------
  // Del mapa denso cuando hay (misma resolución y mismos datos que el heatmap);
  // de los pools del collector sólo en los timeframes que no tienen mapa denso.
  const profile = useMemo(() => {
    if (denseTf) {
      return denseProfile(denseTf, {
        leverage: denseLeverage,
        sides,
        halfLifeDays: dense?.half_life_days ?? 0,
      });
    }
    return prepareProfile(pools, selectedLeverage, sides, priceBucket);
  }, [denseTf, denseLeverage, dense, pools, selectedLeverage, sides, priceBucket]);

  useEffect(() => {
    // Con el perfil oculto se le pasa null en vez de no llamar: así la
    // primitive limpia sus cajas y el tooltip no sigue respondiendo a un
    // carril que ya no se dibuja.
    // Con el modelo por eventos activo el perfil de cohortes se apaga: los
    // dos dibujan en el mismo carril derecho y superpuestos se suman a ojo,
    // que es justo la lectura que el perfil tiene que evitar.
    const visible = mostrarPerfil && modelo !== 'eventos';
    profileRef.current?.setData(visible ? profile : null);
  }, [profile, mostrarPerfil, modelo]);

  // --- Mapa por eventos: datos ----------------------------------------------
  //
  // Se pide aparte del heatmap de cohortes y no se cachea entre símbolos: son
  // 90-135 KB por símbolo y el cron lo reescribe cada 5 minutos, así que
  // guardarlos obligaría a invalidar por tiempo para ganar muy poco.
  useEffect(() => {
    if (modelo !== 'eventos' || !symbol) return;
    let vivo = true;
    setHayEventos(null);

    (async () => {
      try {
        // El 1D largo se pide sólo cuando se mira el 1D, y con la caché normal
        // del navegador: el archivo (~3 MB) cambia una vez al día y nginx lo
        // revalida con ETag, así que cada recarga posterior es un 304.
        const pedirLargo = timeframe === '1d';
        const [r, rl] = await Promise.all([
          fetch(`/api/liq-eventos-${symbol}.json`, { cache: 'no-store' }),
          pedirLargo ? fetch(`/api/liq-eventos-${symbol}LARGO.json`).catch(() => null) : null,
        ]);
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        const j = await r.json();
        if (rl && rl.ok) {
          try {
            const largo = await rl.json();
            const tf1d = largo?.timeframes?.['1d'];
            // Sólo si es un mapa de verdad: un fallback con index.html daría error al parsear.
            if (tf1d?.times?.length > COLUMNAS_MAPA_LARGO) {
              j.timeframes = { ...j.timeframes, '1d': tf1d };
              j.largo_generado_at = largo.generado_at ?? null;
            }
          } catch {
            /* sin mapa largo se queda con el 1D de 28 días */
          }
        }
        if (vivo) {
          setEventos(j);
          setGeneradoAt(j?.generado_at ?? null);
          setHayEventos(true);
        }
      } catch {
        // Sin mapa de eventos para este símbolo se deja el canvas vacío: el
        // toggle sigue disponible y cohortes funciona igual.
        if (vivo) { setEventos(null); setGeneradoAt(null); setHayEventos(false); }
      } finally {
        if (vivo) setRecargando(false);
      }
    })();

    return () => { vivo = false; };
  }, [modelo, symbol, recarga, timeframe === '1d']);

  // --- Mapa por eventos: expansión y render ---------------------------------

  useEffect(() => {
    const prim = eventosPrimRef.current;
    if (!prim) return;
    prim.setEscalaAbs(escalaAbs);
    prim.setEscala(escala);
    prim.setUmbral(umbralEv);
    prim.setData(mapaEventos);
  }, [mapaEventos, escala, escalaAbs, umbralEv]);

  // Las velas que ya están en pantalla, para la regla de "la vela que mata
  // al pool no lo pinta".
  //
  // Se arma un Map y no se le pasa el array: la primitiva busca por tiempo
  // en cada frame y por columna, y un `find` sobre miles de velas por
  // columna y por frame no cierra. `velasVersion` es un contador que cambia
  // cuando la vela en vivo se actualiza, porque `candlesRef` es un ref y
  // mutarlo no dispara este efecto.
  useEffect(() => {
    const prim = eventosPrimRef.current;
    if (!prim) return;
    const velas = candlesRef.current;
    if (!velas?.length) { prim.setVelas(null); return; }
    const mapa = new Map();
    for (const v of velas) mapa.set(v.time, [v.low, v.high]);
    prim.setVelas(mapa);
  }, [mapaEventos, velasVersion]);

  // El perfil del modelo por eventos sale del timeframe CRUDO, no del mapa
  // expandido.
  //
  // `expandirEventos` descomprime los segmentos a celdas por columna para
  // pintar el heatmap; el perfil sólo necesita la última columna sumada por
  // nivel. Recorrer el mapa expandido para quedarse con una columna de
  // ~1.200 es trabajo tirado, y `perfilDesde` lee los segmentos directo.
  const perfilEventos = useMemo(() => {
    if (modelo !== 'eventos') return null;
    const tf = eventos?.timeframes?.[timeframe];
    if (!tf) return null;
    return perfilDesde(tf, { niveles: nivelesEv, sides: ladosEv, edadMaxHoras: edadHoras });
  }, [modelo, eventos, timeframe, nivelesEv, ladosEv, edadHoras]);

  useEffect(() => {
    // Mismo criterio que el perfil de cohortes: oculto se le pasa null para
    // que limpie sus cajas, no se omite la llamada.
    perfilEvPrimRef.current?.setData(mostrarPerfil ? perfilEventos : null);
  }, [perfilEventos, mostrarPerfil]);

  // Los pools más grandes, con línea y etiqueta en el eje de precios.
  useEffect(() => {
    const series = seriesRef.current;
    if (!series) return;
    for (const l of nivelesLineasRef.current) { try { series.removePriceLine(l); } catch { /* ya no existe */ } }
    nivelesLineasRef.current = [];
    if (!mostrarNiveles || !perfilEventos) return;
    // Uno por lado (el mayor de arriba y el mayor de abajo), en gris neutro: con
    // cinco en rojo parecían alertas de precio y ensuciaban el eje.
    for (const nv of nivelesClave(perfilEventos, { n: 2, porLado: 1 })) {
      nivelesLineasRef.current.push(series.createPriceLine({
        price: nv.precio,
        color: '#9ca3af',
        lineWidth: 1,
        lineStyle: LineStyle.Dotted,
        axisLabelVisible: true,
        title: fmtCompacto(nv.total),
      }));
    }
  }, [perfilEventos, mostrarNiveles]);

  // El rango vertical ±5% lo impone `autoscaleInfoProvider`, donde se crea
  // la serie. Acá no hay nada que hacer, pero sí algo que NO hacer: apagar
  // el autoscale. Ver el comentario de la serie.

  // El mapa de cohortes se apaga cuando manda eventos, y al revés: dos capas
  // de pools superpuestas no se pueden leer.
  //
  // Se le pasa `null` en vez de opacidad 0: con opacidad 0 la frontera
  // "estimado ←" seguía dibujándose —usa su propio alfa— y quedaba la marca
  // del modelo de cohortes sobre un mapa de eventos, que es exactamente la
  // confusión que hay que evitar.
  useEffect(() => {
    onModeloChange?.(modelo);
  }, [modelo, onModeloChange]);

  // El resumen del modelo por eventos sube al padre.
  //
  // Los paneles de alrededor —liquidez por lado, las tarjetas de arriba—
  // vivían siempre del modelo de cohortes, así que con el mapa en Eventos
  // mostraban otros números sin decirlo: dos modelos en la misma pantalla
  // presentados como uno. El gráfico es el que tiene el JSON de eventos,
  // así que lo reporta hacia arriba en vez de que el padre lo pida otra vez.
  useEffect(() => {
    if (!onResumenEventos) return;
    if (modelo !== 'eventos') { onResumenEventos(null); return; }
    const tf = eventos?.timeframes?.[timeframe];
    if (!tf) { onResumenEventos(null); return; }

    const sumar = (lista) => (lista || []).reduce(
      (a, x) => a + (x.notional || 0), 0);
    const arriba = sumar(tf.acumulados?.short);
    const abajo = sumar(tf.acumulados?.long);
    // El nivel más cercano es la PARED más cercana, no la primera fila de
    // `acumulados`.
    //
    // Antes se tomaba `acumulados.short[0]` y `acumulados.long[0]`, que son
    // las filas pegadas al precio porque la curva se acumula DESDE el precio
    // hacia afuera. En BTC esas filas suelen tener notional 0,0: el panel
    // mostraba una fila vacía a 0,1% y decía que ahí estaba el nivel, mientras
    // la liquidez de verdad estaba a 400 USD de distancia.
    //
    // `tf.paredes` ya trae lo que hace falta — el backend las detecta por
    // salto del acumulado (ver `_detectar_paredes`) y son justo las zonas que
    // se ven pintadas en el mapa. Se usa el borde CERCANO de la pared, que es
    // donde el precio se encuentra primero con la concentración.
    const bordeDePared = (p, arriba) => ({
      precio: arriba ? p.desde : p.hasta,
      notional: p.notional,
      niveles: p.niveles,
      esPared: true,
      arriba,
    });
    // TODAS las paredes, no sólo la primera de cada lado. El backend devuelve
    // dos por lado y la segunda suele ser la grande: en ETH la primera de
    // abajo tenía 1,9M a 0,23% y la segunda 55,4M a 2,27%. Quedarse con la
    // primera descartaba 29 veces más liquidez por estar dos puntos más
    // lejos, que es exactamente el problema que esto venía a resolver.
    const candidatos = [
      ...(tf.paredes?.arriba || []).map((p) => bordeDePared(p, true)),
      ...(tf.paredes?.abajo || []).map((p) => bordeDePared(p, false)),
    ];
    // Sin paredes detectadas, la primera fila que al menos TENGA liquidez.
    // Sigue siendo peor que una pared, pero nunca es una fila vacía.
    if (!candidatos.length) {
      const conLiquidez = (lista) => (lista || []).find((x) => (x.notional || 0) > 0);
      for (const lista of [tf.acumulados?.short, tf.acumulados?.long]) {
        const x = conLiquidez(lista);
        if (x) {
          candidatos.push({ precio: x.precio, notional: x.notional, niveles: null,
                            arriba: x.precio > tf.price });
        }
      }
    }
    // Entre las dos paredes NO gana la más cercana sino la más relevante, con
    // la misma ponderación de gravedad que el Imán (peso ∝ notional/(1+d/d0)²).
    //
    // Ordenar sólo por distancia elegía cualquier cosa: medido en BTC había
    // una pared arriba de 100,6M a 0,19% y otra abajo de 0,6M a 0,20%, y
    // ganaba la de 0,6M por un centésimo de punto porcentual. El panel
    // señalaba el lado equivocado teniendo 167 veces más liquidez del otro.
    //
    // La distancia sigue pesando —y mucho, va al cuadrado— pero ya no decide
    // sola. Sin pared, el peso es el mismo sobre la fila con liquidez.
    // Distancia de referencia del modelo de gravedad, compartida con el Imán
    // de más abajo: un nivel al 2% pesa la cuarta parte de uno pegado al
    // precio. Una sola constante para que las dos lecturas del panel no
    // puedan decir cosas distintas sobre la misma liquidez.
    //
    // La elección final se rehace en el panel contra el precio EN VIVO (ver
    // lib/nivelesVivos.js): ésta, contra el precio del render, es sólo el
    // valor de respaldo mientras no hay precio vivo.
    const D0 = 0.02;
    const cercano = paredMasFuerte(candidatos, tf.price);

    // Imán: el mismo modelo de gravedad que `magnet_score()` en
    // collector.py (peso ∝ 1/(1+d/d0)², d0 = 2%), para que el panel diga
    // lo mismo en cualquiera de los doce símbolos y no sólo en BTC —que lo
    // saca de ESE pipeline, que no corre para el resto. `tf.acumulados` ya
    // trae precio + notional por nivel, que es justo el insumo que pide la
    // fórmula.
    let pullUp = 0;
    let pullDown = 0;
    // Con los pools LEJANOS incluidos (2026-11-22): en 1h y 4h el render trae
    // `acumulados_ancho` (hasta ±60% del precio); en el resto no hay datos más allá de ±20%
    // y se usa `acumulados`. El peso por distancia ya los atenúa (a 30% pesan 1/256).
    const acumIman = tf.acumulados_ancho || tf.acumulados;
    for (const n of [...(acumIman?.short || []), ...(acumIman?.long || [])]) {
      const d = Math.abs(n.precio - tf.price) / tf.price;
      const w = (n.notional || 0) / (1 + d / D0) ** 2;
      if (n.precio > tf.price) pullUp += w; else pullDown += w;
    }
    const totalPull = pullUp + pullDown;
    const magnet = {
      score: totalPull > 0 ? (pullUp - pullDown) / totalPull : 0,
      pull_up: pullUp, pull_down: pullDown,
    };

    // Longs: longAccount/shortAccount de Binance (ver liq_pools_eventos.py),
    // convertido a fracción de longs. null si el símbolo no tiene el dato
    // (ventana sin histora suficiente), igual que en BTC.
    const r = tf.ratio_largos;
    const longShare = (typeof r === 'number') ? r / (1 + r) : null;

    // Por tier: total y nivel más cercano, para las cuatro tarjetas de
    // abajo (x10/x25/x50/x100) — antes sólo existían para BTC, con datos
    // del pipeline viejo. `perfilDesde` ya separa por `porTier` fila por
    // fila; acá sólo se agrega por tier en vez de por precio.
    //
    // Se pasan los niveles por tier y no el cercano ya elegido: el cercano
    // depende del precio, y el panel lo elige contra el precio en vivo (ver
    // lib/nivelesVivos.js). Elegirlo acá, contra el precio del render, daba
    // pools que el precio ya había cruzado.
    const perfilTodo = perfilDesde(tf, { sides: ['long', 'short'] });
    const porTier = {};
    for (const tier of ['x10', 'x25', 'x50', 'x100']) {
      const niveles = [];
      for (const n of perfilTodo?.niveles || []) {
        const valor = n.porTier?.[tier];
        if (valor > 0) niveles.push({ precio: n.precio, lado: n.lado, valor });
      }
      porTier[tier] = { niveles };
    }

    onResumenEventos({
      porNivel: tf.totales_lado_nivel || null,
      arriba,
      abajo,
      precio: tf.price,
      cercano,
      paredes: candidatos,
      // Filas con su liquidez total, para el "mayor pool" del panel (se
      // calcula contra el precio vivo, ver lib/nivelesVivos.js).
      // `porTier` para que la pared cercana diga de qué apalancamientos está hecha.
      filas: (perfilTodo?.niveles || []).map((n) => ({ precio: n.precio, lado: n.lado, valor: n.total, porTier: n.porTier })),
      magnet,
      longShare,
      porTier,
      timeframe,
    });
  }, [modelo, eventos, timeframe, onResumenEventos]);

  useEffect(() => {
    eventosPrimRef.current?.setOpacity(opacidadEv);
  }, [opacidadEv]);

  useEffect(() => {
    eventosPrimRef.current?.setEstilo(estiloMapa);
  }, [estiloMapa]);

  useEffect(() => {
    eventosPrimRef.current?.setSuave(poolsIntegrados);
  }, [poolsIntegrados]);

  useEffect(() => {
    if (modelo === 'eventos') {
      primitiveRef.current?.setData(null);
    } else if (prepared) {
      primitiveRef.current?.setData(prepared);
    }
  }, [modelo, prepared]);

  // --- Corrección de la cola con Binance ------------------------------------
  // La vela en vivo es una aproximación: el precio llega muestreado cada
  // 250 ms, y con la pestaña en segundo plano el navegador frena ese
  // muestreo hasta una vez por minuto. Resultado, en 5m y 15m: mechas que
  // faltan, y una vela nueva que abre lejos del cierre de la anterior y
  // queda "flotando". Cada minuto, al cambiar de período y al volver a la
  // pestaña se piden las últimas velas a Binance y se reemplaza la cola.
  const sincronizarColaRef = useRef(() => {});
  useEffect(() => {
    const clave = `${symbol}|${timeframe}`;
    let vivo = true;
    let enCurso = false;
    const sincronizar = async () => {
      const velas = candlesRef.current;
      if (enCurso || document.hidden || !velas?.length || loadedRef.current !== clave) return;
      enCurso = true;
      try {
        const step = TF_SECONDS[timeframe];
        const ultima = velas[velas.length - 1].time;
        // Las que faltan desde la última que tenemos, más dos para cubrir
        // la cerrada anterior y la actual.
        const limit = Math.max(3, Math.ceil((Date.now() / 1000 - ultima) / step) + 2);
        const frescas = await fetchUltimasVelas(symbol, timeframe, limit);
        if (!vivo || !frescas.length || loadedRef.current !== clave || candlesRef.current !== velas) return;

        let i = velas.length;
        while (i > 0 && velas[i - 1].time >= frescas[0].time) i -= 1;
        const viejas = velas.slice(i);
        // La vela en curso puede tener un tick más nuevo que la respuesta
        // REST: se conserva el extremo más amplio y el cierre en vivo.
        const vivaAntes = lastBarRef.current;
        const ult = frescas[frescas.length - 1];
        if (vivaAntes && vivaAntes.time === ult.time) {
          ult.high = Math.max(ult.high, vivaAntes.high);
          ult.low = Math.min(ult.low, vivaAntes.low);
          ult.close = vivaAntes.close;
        }
        const igual = viejas.length === frescas.length && viejas.every((v, k) => {
          const f = frescas[k];
          return v.time === f.time && v.open === f.open && v.high === f.high
            && v.low === f.low && v.close === f.close;
        });
        if (igual) return;
        velas.splice(i, velas.length - i, ...frescas);
        lastBarRef.current = velas[velas.length - 1];
        seriesRef.current?.setData(velas);
        setVelasVersion((n) => n + 1);
      } catch {
        // Sin Binance queda la vela aproximada; se reintenta en el próximo turno.
      } finally {
        enCurso = false;
      }
    };
    sincronizarColaRef.current = sincronizar;
    const intervalo = window.setInterval(sincronizar, 60_000);
    const alVolver = () => { if (!document.hidden) sincronizar(); };
    document.addEventListener('visibilitychange', alVolver);
    return () => {
      vivo = false;
      sincronizarColaRef.current = () => {};
      window.clearInterval(intervalo);
      document.removeEventListener('visibilitychange', alVolver);
    };
  }, [symbol, timeframe]);

  // --- Estructura y Wyckoff -------------------------------------------------
  // Se recalcula sobre las velas del gráfico cuando cambian (carga, vela
  // nueva, rango que se ensancha) o se prende/apaga la capa. Son unas pocas
  // pasadas sobre <= 600 velas: no hace falta memoizar nada más.
  useEffect(() => {
    const prim = estructuraRef.current;
    if (!prim) return;
    const velas = candlesRef.current;
    if ((!mostrarEstructura && !mostrarWyckoff) || !velas?.length
        || loadedRef.current !== `${symbol}|${timeframe}`) {
      prim.setData(null);
      return;
    }
    prim.setData({ analisis: analizarEstructura(velas), estructura: mostrarEstructura, wyckoff: mostrarWyckoff });
  }, [velasVersion, mostrarEstructura, mostrarWyckoff, symbol, timeframe]);

  // --- Vela en vivo ---------------------------------------------------------
  // Cada tick del WebSocket extiende la última vela. Cuando el precio cruza al
  // siguiente período, se abre una vela nueva sin volver a pedir el histórico.
  useEffect(() => {
    const series = seriesRef.current;
    const bar = lastBarRef.current;
    if (!series || !bar || !livePrice) return;
    // El tick tiene que ser del mismo símbolo que las velas que están en la
    // serie. Al cambiar de activo, el stream nuevo arranca antes que la
    // descarga de velas, y aplicar ese precio a la vela vieja rompe la escala.
    if (loadedRef.current !== `${symbol}|${timeframe}`) return;

    const step = TF_SECONDS[timeframe];
    const barStart = Math.floor(Date.now() / 1000 / step) * step;

    let next;
    let cambioRango;
    if (barStart > bar.time) {
      next = { time: barStart, open: livePrice, high: livePrice, low: livePrice, close: livePrice };
      cambioRango = true;
      // Al abrir período, la vela que cerró se corrige con la oficial (unos
      // segundos después, para que Binance ya la tenga cerrada).
      window.setTimeout(() => sincronizarColaRef.current(), 3000);
    } else {
      next = {
        ...bar,
        high: Math.max(bar.high, livePrice),
        low: Math.min(bar.low, livePrice),
        close: livePrice,
      };
      cambioRango = next.high !== bar.high || next.low !== bar.low;
    }

    lastBarRef.current = next;
    // La vela en vivo también mata pools, así que el mapa tiene que
    // enterarse — pero sólo cuando el RANGO se ensancha. Con cada tick se
    // re-armaría el Map de miles de velas varias veces por segundo para
    // nada: un cierre que no mueve el high ni el low no mata a nadie.
    if (cambioRango) {
      const velas = candlesRef.current;
      if (velas?.length) {
        if (velas[velas.length - 1]?.time === next.time) {
          velas[velas.length - 1] = next;
        } else {
          velas.push(next);
        }
        setVelasVersion((n) => n + 1);
      }
    }
    series.update(next);
  }, [livePrice, timeframe, symbol]);

  // --- Liquidaciones: marcadores y destello ---------------------------------
  useEffect(() => {
    if (!markersRef.current) return;

    // Mismo motivo que el precio: las liquidaciones del stream nuevo no se
    // dibujan sobre las velas del anterior.
    if (loadedRef.current !== `${symbol}|${timeframe}`) return;

    // El tamaño sale del notional, para que una liquidación de dos millones
    // no se vea igual que una de mil dólares. La escala logarítmica y el
    // dibujo viven en la primitiva; acá sólo se le pasan los datos.
    //
    // Los marcadores de la librería quedan vacíos: se conservan porque la
    // serie los tiene creados, pero el círculo opaco que dibujaban se
    // confundía con una celda caliente del mapa.
    const visibles = liquidations.slice(-MAX_MARKERS);

    markersRef.current.setMarkers([]);
    burbujasRef.current?.setData(
      visibles.map((liq) => ({
        time: Math.floor(liq.time ?? Date.parse(liq.timestamp) / 1000),
        price: liq.price,
        side: liq.side,
        notional_usd: liq.notional_usd,
      }))
    );

    // Sólo las nuevas destellan: al re-renderizar por otra causa, las viejas
    // no tienen que volver a encenderse.
    const fresh = liquidations.slice(flashedRef.current);
    flashedRef.current = liquidations.length;
    for (const liq of fresh) {
      primitiveRef.current?.flash(liq.price, liq.side);
    }
  }, [liquidations, symbol, timeframe]);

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
      {/* UNA sola barra, dos filas.
          `min-w-0` + `overflow-hidden` en el contenedor y `flex-wrap` en cada
          fila: sin eso la fila crecía hasta 1.807px en un viewport de 1.399 y
          los botones 1H/4H quedaban fuera de la pantalla, sin scroll para
          llegar. Envolver es preferible a scrollear una barra de controles:
          nadie busca un botón arrastrando. */}
      <div className="mb-2 min-w-0 space-y-1.5 overflow-hidden">
        {/* Fila 1 — qué se mira */}
        <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1.5">
          <Grupo titulo="Timeframe">
            {INTERVALS.map((iv) => (
              <Boton
                key={iv.id}
                activo={timeframe === iv.id}
                onClick={() => {
                  setTimeframe(iv.id);
                  onTimeframeChange?.(iv.id);
                }}
              >
                {iv.label}
              </Boton>
            ))}
          </Grupo>

          <Grupo titulo="Modelo">
            {[['eventos', 'Eventos'], ['cohortes', 'Cohortes']].map(([id, lbl]) => (
              <Boton
                key={id}
                activo={modelo === id}
                onClick={() => setModelo(id)}
                titulo={id === 'eventos'
                  ? 'pools que nacen con el OI y mueren cuando el precio los cruza'
                  : 'pools con decay exponencial de 7 días, sin muerte'}
              >
                {lbl}
              </Boton>
            ))}
          </Grupo>

          {modelo === 'eventos' && (
            <Grupo titulo="Lado">
              {[[['long', 'short'], 'Ambos'], [['long'], 'Longs'],
                [['short'], 'Shorts']].map(([val, lbl]) => (
                <Boton
                  key={lbl}
                  activo={ladosEv.length === val.length && ladosEv[0] === val[0]}
                  onClick={() => setLadosEv(val)}
                >
                  {lbl}
                </Boton>
              ))}
            </Grupo>
          )}

          <span className="text-[11px] text-gray-400">
            {modelo === 'eventos'
              ? `${(largo1d && timeframe === '1d') ? `últimos ${(eventos.timeframes['1d'].times.length - 1)} días${textoEdadLargo(eventos.largo_generado_at)}` : textoVentana(timeframe, eventos)} · ±${textoRango} · sólo OI medido${edadHoras > 0 ? ` · nacidos en las últimas ${edadHoras} h` : ''}`
              : (denseTf
                  ? `celdas de ${timeframe}` +
                    (soloReal
                      ? ' · sólo interés abierto medido'
                      : denseTf.oi_from_col > 0
                        ? ' · 30 días con OI real, antes estimado'
                        : ' · interés abierto real')
                  : 'celdas de 4h · x3 a x25')}
          </span>
        </div>

        {/* Fila dibujo — las herramientas tipo TradingView. Van en las dos
            vistas (Eventos y Cohortes) porque una línea de tendencia no es
            un dato del modelo, es una marca del que mira. Un click en una
            herramienta la activa para UN dibujo; "Cursor" vuelve a
            seleccionar en vez de dibujar. */}
        <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1.5">
          <Grupo titulo="Dibujo">
            <Boton
              activo={!herramienta}
              onClick={() => setHerramienta(null)}
              titulo="click para seleccionar un dibujo existente (Supr para borrarlo)"
            >
              Cursor
            </Boton>
            {HERRAMIENTAS.map((h) => (
              <Boton
                key={h.id}
                activo={herramienta === h.id}
                onClick={() => setHerramienta((v) => (v === h.id ? null : h.id))}
                titulo={h.titulo}
              >
                {h.label}
              </Boton>
            ))}
          </Grupo>
          <Grupo>
            <Boton onClick={deshacer} titulo="deshacer (Ctrl+Z)" activo={false}>
              <span style={{ opacity: pasadoRef.current.length ? 1 : 0.35 }}>↶</span>
            </Boton>
            <Boton onClick={rehacer} titulo="rehacer (Ctrl+Y)" activo={false}>
              <span style={{ opacity: futuroRef.current.length ? 1 : 0.35 }}>↷</span>
            </Boton>
            <Boton
              activo={iman}
              onClick={() => setIman((v) => !v)}
              titulo="imán: los puntos se pegan al open/high/low/close de la vela más cercana"
            >
              Imán
            </Boton>
            <Boton
              activo={ocultarDibujos}
              onClick={() => setOcultarDibujos((v) => !v)}
              titulo="oculta todos los dibujos sin borrarlos"
            >
              {ocultarDibujos ? 'Mostrar' : 'Ocultar'}
            </Boton>
          </Grupo>
          {dibujos.length > 0 && (
            <Boton
              onClick={() => { confirmar([]); setSeleccionado(null); }}
              titulo="borra todos los dibujos de este símbolo (se puede deshacer)"
            >
              Borrar todo
            </Boton>
          )}
        </div>

        {/* Fila 2 — cómo se muestra. Sólo en modo Eventos: los controles de
            cohortes viven en su propio panel. */}
        {modelo === 'eventos' && (
          <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1.5">
            <Grupo titulo="Apalancamiento">
              <Boton onClick={() => setNivelesEv(['x10', 'x25', 'x50', 'x100'])}>
                Todos
              </Boton>
              <Boton
                onClick={() => setNivelesEv(['x50', 'x100'])}
                titulo="x50 + x100: los que se liquidan a 1-2% del precio"
              >
                Scalping
              </Boton>
            </Grupo>

            {/* Antigüedad: sólo los pools nacidos en las últimas N horas (el "Custom" de Trading Different). 0 = todos. */}
            <Grupo titulo="Antigüedad">
              <Boton
                activo={edadHoras === 0}
                onClick={() => setEdadHoras(0)}
                titulo="todos los pools de la ventana"
              >
                Todos
              </Boton>
              {[[6, '6 h'], [12, '12 h'], [24, '24 h'], [72, '3 d'], [168, '7 d']]
                .filter(([h]) => h < ventanaHoras)
                .map(([h, lbl]) => (
                  <Boton
                    key={h}
                    activo={edadHoras === h}
                    onClick={() => setEdadHoras(h)}
                    titulo={`sólo pools nacidos en las últimas ${lbl}`}
                  >
                    {lbl}
                  </Boton>
                ))}
              <input
                type="number"
                min="0"
                step="1"
                value={edadHoras || ''}
                placeholder="h"
                onChange={(e) => setEdadHoras(Math.max(0, Math.floor(Number(e.target.value)) || 0))}
                title="horas a mirar hacia atrás (0 o vacío = todos)"
                className="w-12 bg-[#171b26] px-1 py-1 text-[11px] text-slate-300 outline-none placeholder:text-slate-600"
              />
            </Grupo>

            {/* El eje vertical está fijo a propósito (ver ALCANCE_EV): sin
                este control no hay forma de ver más lejos aunque el archivo
                tenga datos hasta ±20%. */}
            <Grupo titulo="Alcance">
              <Boton
                activo={alcanceEv === 'auto'}
                onClick={() => setAlcanceEv('auto')}
                titulo={`el encuadre normal del timeframe (±${(((largo1d && timeframe === '1d' ? RANGO_VISTA_LARGO : RANGO_VISTA[timeframe]) ?? RANGO_VISTA_DEFECTO) * 100).toFixed(1).replace('.0', '')}%)`}
              >
                Auto
              </Boton>
              <Boton
                activo={alcanceEv === 'amplio'}
                onClick={() => setAlcanceEv('amplio')}
                titulo={largo1d && timeframe === '1d' ? '±45% del precio' : `±${(alcanceEvDe('amplio', rangoDatosEv) * 100).toFixed(0)}% del precio`}
              >
                Amplio
              </Boton>
              <Boton
                activo={alcanceEv === 'maximo'}
                onClick={() => setAlcanceEv('maximo')}
                titulo={largo1d && timeframe === '1d' ? '±60%, el límite del mapa largo — más que esto no hay dato' : `±${(rangoDatosEv * 100).toFixed(0)}%, el límite de lo que dibuja el mapa — más que esto no hay dato`}
              >
                Máximo
              </Boton>
            </Grupo>

            <div className="flex items-center gap-1 rounded border border-[#2a3040] bg-[#171b26] px-1.5 py-0.5">
              {['x10', 'x25', 'x50', 'x100'].map((lev) => {
                const total = eventos?.timeframes?.[timeframe]
                  ?.totales_por_nivel?.[lev];
                const activo = nivelesEv.includes(lev);
                const hay = Boolean(total);
                return (
                  <button
                    key={lev}
                    disabled={!hay}
                    onClick={() => setNivelesEv((prev) => prev.includes(lev)
                      ? prev.filter((x) => x !== lev)
                      : [...prev, lev])}
                    title={hay
                      ? `${(total / 1e6).toFixed(0)}M de nocional en la ventana`
                      : `sin pools de ${lev} en ±${textoRango}: se liquida más lejos`}
                    className={`whitespace-nowrap rounded px-1.5 py-0.5 text-[11px] font-medium transition-colors ${
                      !hay
                        ? 'cursor-not-allowed text-gray-600'
                        : activo
                          ? 'text-slate-100'
                          : 'text-slate-400 hover:text-slate-200'
                    }`}
                    style={hay && activo
                      ? { background: '#2f3a52', color: '#e2e8f0' }
                      : undefined}
                  >
                    {lev.slice(1)}X
                    {hay && (
                      <span className="ml-1 text-slate-500">
                        {(total / 1e6).toFixed(0)}M
                      </span>
                    )}
                  </button>
                );
              })}
            </div>

            <Grupo titulo="Escala">
              <Boton
                activo={escala === 'abs'}
                onClick={() => setEscala('abs')}
                titulo={escalaAbs
                  ? `magnitud absoluta: percentil sobre ${escalaAbs.dias} días `
                    + 'de este símbolo. El mismo color quiere decir el mismo '
                    + 'dinero en cualquier zoom'
                  : 'el servidor todavía no publicó la curva de 30 días; '
                    + 'se dibuja por apalancamiento'}
              >
                Absoluta
              </Boton>
              <Boton
                activo={escala === 'apal'}
                onClick={() => setEscala('apal')}
                titulo="cada apalancamiento contra su propia distribución visible"
              >
                Por apal.
              </Boton>
              <Boton
                activo={escala === 'global'}
                onClick={() => setEscala('global')}
                titulo="todas las celdas visibles en una sola escala"
              >
                Global
              </Boton>
            </Grupo>

            <Deslizador
              etiqueta="Umbral"
              valor={`p${Math.round(umbralEv * 100)}`}
              min={0} max={0.9} step={0.05}
              value={umbralEv}
              onChange={setUmbralEv}
              titulo="esconde las celdas por debajo de este percentil de lo visible"
            />

            <Deslizador
              etiqueta="Opacidad"
              valor={`${Math.round(opacidadEv * 100)}%`}
              min={0.2} max={1} step={0.05}
              value={opacidadEv}
              onChange={setOpacidadEv}
            />

            <Grupo titulo="Grano">
              <Boton
                activo={granoFino}
                onClick={() => setGranoFino(true)}
                titulo="sin agrupar filas de precio: celdas del tamaño real del modelo (más angostas, más detalle)"
              >
                Fino
              </Boton>
              <Boton
                activo={!granoFino}
                onClick={() => setGranoFino(false)}
                titulo="filas agrupadas (el ajuste de siempre): zonas más anchas y fáciles de ver de lejos"
              >
                Normal
              </Boton>
            </Grupo>

            <Grupo titulo="Pools">
              <Boton
                activo={poolsIntegrados}
                onClick={() => setPoolsIntegrados(true)}
                titulo="las filas vecinas se funden en un degradé continuo: la zona se lee como una sola, sin rayas ni huecos adentro. Sólo la vista"
              >
                Integrados
              </Boton>
              <Boton
                activo={!poolsIntegrados}
                onClick={() => setPoolsIntegrados(false)}
                titulo="cada fila con su propio color, tal como sale del modelo"
              >
                Crudos
              </Boton>
            </Grupo>

            <Grupo titulo="Estilo">
              <Boton
                activo={estiloMapa === 'limpio'}
                onClick={() => setEstiloMapa('limpio')}
                titulo="rampa continua verde → oro → violeta: el fondo queda en verde oscuro y sólo lo cargado cambia de tono"
              >
                Limpio
              </Boton>
              <Boton
                activo={estiloMapa === 'clasico'}
                onClick={() => setEstiloMapa('clasico')}
                titulo="la paleta de siempre: azul, cian, verde, amarillo y rojo"
              >
                Clásico
              </Boton>
            </Grupo>

            <Boton
              activo={mostrarPerfil}
              onClick={() => setMostrarPerfil((v) => !v)}
              titulo="el perfil de liquidez pegado al eje de precios"
            >
              Perfil
            </Boton>

            <Boton
              activo={mostrarNiveles}
              onClick={() => setMostrarNiveles((v) => !v)}
              titulo="el pool más grande de arriba y el de abajo, con su monto en el eje de precios (modelo por eventos)"
            >
              Niveles
            </Boton>

            <Boton
              activo={mostrarEstructura}
              onClick={() => setMostrarEstructura((v) => !v)}
              titulo="BOS / CHoCH y huecos de valor (FVG) sin cubrir. Ayuda visual: no predijo nada en 7 años de BTC y ETH"
            >
              Estructura
            </Boton>

            <Boton
              activo={mostrarWyckoff}
              onClick={() => setMostrarWyckoff((v) => !v)}
              titulo="rangos, spring y upthrust. Ayuda visual: no predijo nada en 7 años de BTC y ETH"
            >
              Wyckoff
            </Boton>

            {(mostrarEstructura || mostrarWyckoff) && (
              <span className="text-[10px] text-amber-500/80" title="Fase 10: spring/upthrust, BOS y CHoCH no mostraron ventaja">
                ayuda visual · sin ventaja medida
              </span>
            )}

            {/* Recargar, y la edad del dato al lado.
                La edad no es decoracion: el mapa se regenera cada 5 minutos
                y antes no habia forma de saber si el que estabas mirando era
                de hace un minuto o de hace tres horas. Se pone ambar pasados
                los 10 para que el aviso llegue antes que la confusion. */}
            <Boton
              onClick={() => { setRecargando(true); setRecarga((n) => n + 1); }}
              titulo="vuelve a pedir el mapa y las velas: el cron los regenera cada 5 min"
            >
              {recargando ? 'Actualizando…' : 'Actualizar'}
            </Boton>
            {minutosDelMapa != null && (
              <span
                className={`self-center text-[11px] ${
                  minutosDelMapa > 10 ? 'text-amber-300/80' : 'text-slate-500'}`}
                title={`mapa generado ${generadoAt}`}
              >
                {minutosDelMapa === 0 ? 'recién' : `hace ${minutosDelMapa} min`}
              </span>
            )}
          </div>
        )}
      </div>

      <div className="relative">
        <div
          ref={containerRef}
          className="liq-chart h-[560px] w-full overflow-hidden rounded border border-[#272b38]"
        />

        {/* A / L en el rincón entre los dos ejes, como TradingView. */}
        <div className="absolute bottom-[4px] right-[6px] z-20 flex gap-1">
          <button
            type="button"
            onClick={centrar}
            title="Centrar: el eje sigue al precio y el tiempo cubre el mapa (adapta los datos a la pantalla)"
            className={`h-[20px] w-[20px] rounded border text-[11px] font-semibold leading-none ${
              autoEscala
                ? 'border-[#3b4256] bg-[#2a3040] text-gray-100'
                : 'border-[#2a2f3e] bg-[#12151c] text-gray-400 hover:text-gray-100'}`}
          >
            A
          </button>
          <button
            type="button"
            disabled={modelo !== 'eventos'}
            onClick={() => {
              const nuevo = !escalaLog;
              setEscalaLog(nuevo);
              try { localStorage.setItem('liq.escalaLog', nuevo ? '1' : '0'); } catch { /* sin storage */ }
            }}
            title={modelo === 'eventos' ? 'Escala logarítmica' : 'La escala logarítmica sólo está en el modelo por eventos'}
            className={`h-[20px] w-[20px] rounded border text-[11px] font-semibold leading-none disabled:opacity-40 ${
              logActivo
                ? 'border-[#3b4256] bg-[#2a3040] text-gray-100'
                : 'border-[#2a2f3e] bg-[#12151c] text-gray-400 hover:text-gray-100'}`}
          >
            L
          </button>
        </div>

        {/* Cursor sobre los dibujos. lightweight-charts fija su propio cursor
            en los canvas hijos, por eso va con !important y por data-attr. */}
        <style>{`
          .liq-chart[data-cursor-dibujo="move"], .liq-chart[data-cursor-dibujo="move"] * { cursor: move !important; }
          .liq-chart[data-cursor-dibujo="ancla"], .liq-chart[data-cursor-dibujo="ancla"] * { cursor: pointer !important; }
        `}</style>

        {/* Barra flotante del dibujo seleccionado, como la de TradingView:
            color, grosor, estilo de línea, clonar, bloquear y borrar. */}
        {seleccionadoObj && !ocultarDibujos && (
          <div className="absolute left-1/2 top-2 z-10 flex -translate-x-1/2 items-center gap-2 rounded border border-[#2a3040] bg-[#171b26]/95 px-2 py-1 shadow-lg">
            <div className="flex items-center gap-1" title="color">
              {COLORES.map((c) => (
                <button
                  key={c}
                  type="button"
                  onClick={() => editarSeleccionado({ color: c })}
                  className="h-4 w-4 rounded-full border"
                  style={{ background: c, borderColor: (seleccionadoObj.color || '#f0b90b') === c ? '#fff' : '#2a3040' }}
                />
              ))}
            </div>
            <div className="flex overflow-hidden rounded border border-[#2a3040]" title="grosor">
              {GROSORES.map((g) => (
                <Boton key={g} activo={(seleccionadoObj.width || 1.5) === g} onClick={() => editarSeleccionado({ width: g })}>
                  {g}
                </Boton>
              ))}
            </div>
            <div className="flex overflow-hidden rounded border border-[#2a3040]" title="estilo de línea">
              {ESTILOS.map((e) => (
                <Boton key={e.id} activo={(seleccionadoObj.dash || 'solid') === e.id} onClick={() => editarSeleccionado({ dash: e.id })}>
                  {e.label}
                </Boton>
              ))}
            </div>
            <div className="flex overflow-hidden rounded border border-[#2a3040]">
              <Boton onClick={clonarSeleccionado} titulo="duplica el dibujo">Clonar</Boton>
              <Boton
                activo={!!seleccionadoObj.locked}
                onClick={() => editarSeleccionado({ locked: !seleccionadoObj.locked })}
                titulo="bloqueado: no se puede mover ni borrar con el teclado"
              >
                {seleccionadoObj.locked ? 'Bloqueado' : 'Bloquear'}
              </Boton>
              <Boton
                onClick={() => { confirmar(dibujosRef.current.filter((d) => d.id !== seleccionado)); setSeleccionado(null); }}
                titulo="borra el dibujo (Supr)"
              >
                Borrar
              </Boton>
            </div>
          </div>
        )}

        {/* SIN MAPA POR EVENTOS: se dice, y se ofrece la salida.
            Antes el canvas quedaba vacio y nada explicaba por que: trece de
            los veinticinco simbolos del selector no tienen este modelo, y
            elegir AAVE o SUI parecia que el terminal estuviera roto. El
            heatmap de Cohortes SI los cubre, asi que el aviso no es una
            disculpa, es un atajo. */}
        {modelo === 'eventos' && hayEventos === false && (
          // z-10: el canvas de lightweight-charts se pinta encima y se
          // comia el click del boton. El aviso se veia perfecto y no se
          // podia tocar, que es peor que no tenerlo.
          <div className="pointer-events-none absolute inset-0 z-10 flex items-center justify-center">
            <div className="pointer-events-auto max-w-md rounded border border-amber-500/30 bg-slate-900/95 p-4 text-center">
              <p className="text-sm text-slate-200">
                {symbol} no tiene mapa por <b>eventos</b>.
              </p>
              <p className="mt-2 text-xs leading-relaxed text-slate-400">
                El modelo por eventos corre sobre un núcleo fijo de doce
                símbolos (ver <code>simbolos_mapa.py</code>) por el límite de
                peso de la API de Binance. El mapa de <b>cohortes</b> sí
                cubre este símbolo y está igual de fresco.
              </p>
              <button
                type="button"
                onClick={() => setModelo('cohortes')}
                className="mt-3 rounded border border-amber-400/40 bg-amber-500/10 px-3 py-1 text-xs text-amber-200 hover:bg-amber-500/20"
              >
                Ver en Cohortes
              </button>
            </div>
          </div>
        )}
      </div>

      {/* Tooltip del perfil. Posicionado en el DOM y no dibujado en el canvas
          para que use la tipografía del resto de la UI: hacerlo en canvas
          obligaría a reimplementar el ajuste de línea y el antialiasing del
          texto. */}
      {tipPerfil && mostrarPerfil && (
        <div
          className="pointer-events-none absolute z-10 rounded border border-[#2a2f3e] bg-[#12151c]/95 px-2 py-1.5 text-[11px] shadow-lg"
          style={{
            right: 8,
            top: Math.max(4, tipPerfil.y - 28),
          }}
        >
          <div className="font-medium text-gray-200">
            {tipPerfil.price.toLocaleString('es-AR', {
              maximumFractionDigits: 8,
            })}
          </div>
          {tipPerfil.lados.map((l) => (
            <div key={l.side} className="flex items-center gap-2">
              <span
                className="inline-block h-2 w-2 rounded-sm"
                style={{
                  background:
                    l.side === 'long'
                      ? 'rgba(239,83,80,0.9)'
                      : 'rgba(38,166,154,0.9)',
                }}
              />
              <span className="text-gray-400">
                {l.side === 'long' ? 'longs' : 'shorts'}
              </span>
              <span className="ml-auto font-mono text-gray-200">
                {l.volume >= 1e6
                  ? `${(l.volume / 1e6).toFixed(2)}M`
                  : l.volume >= 1e3
                    ? `${(l.volume / 1e3).toFixed(1)}k`
                    : l.volume.toFixed(2)}
              </span>
            </div>
          ))}
        </div>
      )}

      {tipEv && mostrarPerfil && modelo === 'eventos' && (
        <div
          className="pointer-events-none absolute z-10 rounded border border-[#2a2f3e] bg-[#12151c]/95 px-2 py-1.5 text-[11px] shadow-lg"
          style={{ right: 200, top: Math.max(4, tipEv.y - 30) }}
        >
          <div className="font-medium text-gray-200">
            Precio {tipEv.precio.toLocaleString('es-AR', { maximumFractionDigits: 1 })}{' '}
            <span className="text-gray-400">
              ({tipEv.distPct >= 0 ? '+' : ''}{tipEv.distPct.toFixed(2).replace('.', ',')}%)
            </span>
          </div>
          <div className="flex items-center gap-2">
            <span style={{ color: tipEv.lado === 'short' ? '#ef4444' : '#22c55e' }}>
              Acumulado {tipEv.lado === 'short' ? 'shorts ↑' : 'longs ↓'}
            </span>
            <span className="ml-auto font-mono text-gray-100">{fmtCompacto(tipEv.acumulado)}</span>
          </div>
          {tipEv.nivel && (
            <div className="flex items-center gap-2 text-gray-400">
              <span>En este nivel</span>
              <span className="ml-auto font-mono text-gray-200">{fmtCompacto(tipEv.nivel.total)}</span>
            </div>
          )}
        </div>
      )}

      {candleError && (
        <div className="absolute inset-x-0 top-1/2 text-center text-sm text-red-400">
          No se pudieron cargar las velas: {candleError}
        </div>
      )}
    </div>
  );
}
