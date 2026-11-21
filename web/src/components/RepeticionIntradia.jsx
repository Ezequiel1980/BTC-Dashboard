import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { CandlestickSeries, createChart } from 'lightweight-charts';
import { Card } from './shell/AppShell.jsx';
import ListaParedes from './ListaParedes.jsx';
import { EventosPrimitive } from '../lib/eventosPrimitive.js';
import { expandirEventos } from '../lib/eventosMapa.js';
import { perfilDesde } from '../lib/perfilEventos.js';
import { paredesCercanas, velasDiarias } from '../lib/repeticion.js';
import {
  PASO_TF_SEG, crearCache, cuadrosValidos, etiquetaInstante, leerGzJson, velasCerradas,
} from '../lib/repeticionIntradia.js';

/**
 * Repetición intradía del mapa de liquidaciones: cómo lo calcula el modelo con los datos ASENTADOS hasta cada instante, sin mirar lo posterior.
 *
 * Cada cuadro lo genera qa/replay_intradia.py volviendo a correr el modelo y el render REALES con los datos recortados en ese instante (no se corta el
 * JSON actual: ése pinta cada pool con su valor final y mostraría el futuro). Acá sólo se eligen y se muestran. Ayuda visual: no mide ninguna estrategia.
 */
const SIMBOLOS = ['BTCUSDT', 'ETHUSDT', 'SOLUSDT', 'XRPUSDT', 'BNBUSDT', 'HYPEUSDT', 'AAVEUSDT', 'ARBUSDT', 'NEARUSDT', 'RUNEUSDT', 'ZECUSDT', 'XAUTUSDT'];
const TFS = [{ id: '1h', t: '1 hora' }, { id: '4h', t: '4 horas' }];
const VELOCIDADES = [{ v: 1, t: '1 cuadro/s' }, { v: 2, t: '2 cuadros/s' }, { v: 4, t: '4 cuadros/s' }];
const VENTANA_VELAS = { '1h': 120, '4h': 90 };
const THEME = { bg: '#12141c', grid: '#1e222d', text: '#8b90a3', border: '#272b38', up: '#26a69a', down: '#ef5350' };
const precio = (v) => (v == null ? '—' : v.toLocaleString('en-US', { maximumFractionDigits: v < 10 ? 4 : 2 }));

export default function RepeticionIntradia() {
  const [simbolo, setSimbolo] = useState('BTCUSDT');
  const [tfId, setTfId] = useState('4h');
  const [cuadros, setCuadros] = useState(null);          // null = cargando; [] = no hay
  const [velas, setVelas] = useState([]);
  const [i, setI] = useState(0);
  const [cuadro, setCuadro] = useState(null);
  const [error, setError] = useState(null);
  const [jugando, setJugando] = useState(false);
  const [vel, setVel] = useState(1);

  const contenedor = useRef(null);
  const serieRef = useRef(null);
  const chartRef = useRef(null);
  const primRef = useRef(null);
  const cache = useRef(crearCache(8));
  const pedido = useRef(0);

  // ── índice de cuadros y velas del símbolo/timeframe ──
  useEffect(() => {
    let vivo = true;
    setCuadros(null);
    setCuadro(null);
    setError(null);
    setJugando(false);
    cache.current = crearCache(8);
    Promise.all([
      fetch(`/api/replay/${simbolo}/indice.json`, { cache: 'no-store' }).then((r) => (r.ok ? r.json() : null)).catch(() => null),
      fetch(`/api/velas-${simbolo}-${tfId}.json`).then((r) => (r.ok ? r.json() : [])).catch(() => []),
    ]).then(([indice, crudas]) => {
      if (!vivo) return;
      const lista = cuadrosValidos(indice);
      setCuadros(lista);
      setVelas(velasDiarias(crudas));                    // el formato de las velas crudas de Binance es el mismo en todos los timeframes
      setI(Math.max(0, lista.length - 1));
    });
    return () => { vivo = false; };
  }, [simbolo, tfId]);

  // ── el cuadro del instante elegido (con caché y lectura del siguiente por adelantado) ──
  const leer = useCallback(async (c) => {
    const k = `${simbolo}/${c.archivo}`;
    const guardado = cache.current.get(k);
    if (guardado) return guardado;
    const r = await fetch(`/api/replay/${simbolo}/${c.archivo}`);
    if (!r.ok) throw new Error(`cuadro ${c.archivo}: HTTP ${r.status}`);
    const datos = await leerGzJson(await r.arrayBuffer());
    cache.current.set(k, datos);
    return datos;
  }, [simbolo]);

  useEffect(() => {
    if (!cuadros?.length || !cuadros[i]) return undefined;
    const mio = ++pedido.current;
    leer(cuadros[i])
      .then((d) => { if (pedido.current === mio) { setCuadro(d); setError(null); } })
      .catch((e) => { if (pedido.current === mio) setError(e.message); });
    if (cuadros[i + 1]) leer(cuadros[i + 1]).catch(() => {});
    return undefined;
  }, [cuadros, i, leer]);

  const tf = cuadro?.timeframes?.[tfId] ?? null;
  const mapa = useMemo(() => (tf ? expandirEventos(tf) : null), [tf]);
  const paredes = useMemo(() => paredesCercanas(tf ? perfilDesde(tf) : null, { n: 5, maxDistPct: 0.1 }), [tf]);
  const tSeg = cuadro ? Math.floor(cuadro.t / 1000) : null;

  // ── el gráfico, una sola vez ──
  useEffect(() => {
    const chart = createChart(contenedor.current, {
      autoSize: true,
      layout: { background: { color: THEME.bg }, textColor: THEME.text, attributionLogo: false },
      grid: { vertLines: { color: THEME.grid }, horzLines: { color: THEME.grid } },
      rightPriceScale: { borderColor: THEME.border },
      timeScale: { borderColor: THEME.border, timeVisible: true, rightOffset: 14 },
    });
    const serie = chart.addSeries(CandlestickSeries, {
      upColor: THEME.up, downColor: THEME.down, borderUpColor: THEME.up, borderDownColor: THEME.down, wickUpColor: THEME.up, wickDownColor: THEME.down,
    });
    const prim = new EventosPrimitive();
    serie.attachPrimitive(prim);
    chartRef.current = chart;
    serieRef.current = serie;
    primRef.current = prim;
    return () => { chart.remove(); chartRef.current = serieRef.current = primRef.current = null; };
  }, []);

  // ── lo que se ve en ese instante: velas cerradas hasta t y el mapa de ese cuadro ──
  useEffect(() => {
    const serie = serieRef.current;
    const prim = primRef.current;
    if (!serie || !prim) return;
    if (!tf || !tSeg) {
      serie.setData([]);
      prim.setData(null);
      prim.setVelas(null);
      return;
    }
    const visibles = velasCerradas(velas, tSeg, PASO_TF_SEG[tfId]);
    serie.setData(visibles);
    prim.setVelas(new Map(visibles.map((v) => [v.time, [v.low, v.high]])));
    // La escala absoluta de ESTE cuadro se calculó con datos hasta t: es coherente con el instante (a diferencia de la del mapa de 365 días).
    prim.setEscala(tf.escala_abs?.v?.length ? 'abs' : 'apal');
    prim.setEscalaAbs(tf.escala_abs ?? null);
    prim.setData(mapa);
    const n = visibles.length;
    chartRef.current?.timeScale().setVisibleLogicalRange({ from: Math.max(0, n - 1 - (VENTANA_VELAS[tfId] ?? 120)), to: n - 1 + 14 });
  }, [tf, tSeg, velas, mapa, tfId]);

  // ── reproducción ──
  const n = cuadros?.length ?? 0;
  useEffect(() => {
    if (!jugando) return undefined;
    const id = window.setInterval(() => {
      setI((x) => {
        if (x >= n - 1) { setJugando(false); return x; }
        return x + 1;
      });
    }, 1000 / vel);
    return () => window.clearInterval(id);
  }, [jugando, vel, n]);

  const ir = useCallback((x) => setI(Math.max(0, Math.min(n - 1, x))), [n]);
  const sinCuadros = cuadros && cuadros.length === 0;
  const fuente = cuadro?.fuente_oi;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 'var(--sp-4)' }}>
      <header className="lt-page__head">
        <div style={{ maxWidth: '86ch' }}>
          <h2 className="lt-page__title">Repetición intradía del mapa</h2>
          <p className="lt-page__sub" style={{ lineHeight: 1.6 }}>
            El mapa tal como lo calcula el modelo con los datos asentados hasta cada instante, sin mirar lo posterior (se vuelve a correr el modelo con los datos
            recortados en ese momento). No es la captura de lo que mostraba el mapa en vivo a esa hora: allí la última vela venía parcial y las últimas horas de
            interés abierto sin revisar. Ayuda visual: no mide ninguna estrategia ni predice.
          </p>
        </div>
      </header>

      {error && <Card><p className="text-sm text-bear">No se pudo cargar: {error}</p></Card>}

      <Card>
        <div className="flex flex-wrap items-end gap-4">
          <label className="flex flex-col gap-1">
            <span className="text-[10px] uppercase tracking-wider text-faint">Símbolo</span>
            <select value={simbolo} onChange={(e) => setSimbolo(e.target.value)} className="rounded border border-line bg-surface-2 px-2 py-1.5 text-xs text-gray-200">
              {SIMBOLOS.map((s) => <option key={s} value={s}>{s.replace('USDT', '')}</option>)}
            </select>
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-[10px] uppercase tracking-wider text-faint">Timeframe</span>
            <select value={tfId} onChange={(e) => setTfId(e.target.value)} className="rounded border border-line bg-surface-2 px-2 py-1.5 text-xs text-gray-200">
              {TFS.map((o) => <option key={o.id} value={o.id}>{o.t}</option>)}
            </select>
          </label>
          <div className="flex items-center gap-1" role="group" aria-label="Controles de reproducción">
            <button type="button" className="lt-btn" onClick={() => ir(0)} disabled={!n} aria-label="Al primer cuadro">⏮</button>
            <button type="button" className="lt-btn" onClick={() => ir(i - 1)} disabled={!n || i <= 0} aria-label="Un cuadro atrás">◀</button>
            <button type="button" className="lt-btn" onClick={() => setJugando((j) => !j)} disabled={!n || i >= n - 1}>{jugando ? 'Pausa' : 'Reproducir'}</button>
            <button type="button" className="lt-btn" onClick={() => ir(i + 1)} disabled={!n || i >= n - 1} aria-label="Un cuadro adelante">▶</button>
            <button type="button" className="lt-btn" onClick={() => ir(n - 1)} disabled={!n || i >= n - 1} aria-label="Al último cuadro">⏭</button>
          </div>
          <label className="flex flex-col gap-1">
            <span className="text-[10px] uppercase tracking-wider text-faint">Velocidad</span>
            <select value={vel} onChange={(e) => setVel(Number(e.target.value))} className="rounded border border-line bg-surface-2 px-2 py-1.5 text-xs text-gray-200">
              {VELOCIDADES.map((o) => <option key={o.v} value={o.v}>{o.t}</option>)}
            </select>
          </label>
        </div>
        <input
          type="range" min={0} max={Math.max(0, n - 1)} value={Math.min(i, Math.max(0, n - 1))}
          onChange={(e) => { setJugando(false); setI(Number(e.target.value)); }}
          disabled={!n} aria-label="Instante de la repetición" style={{ width: '100%', marginTop: 12 }}
        />
        <p className="mt-1 text-[11px] text-faint">
          {cuadros === null ? 'Cargando…' : sinCuadros
            ? 'Todavía no hay cuadros intradía para este símbolo. Se generan con qa/replay_intradia.py y se suben a la VM.'
            : cuadro
              ? <>Estado calculado con los datos hasta el <span className="text-gray-300">{etiquetaInstante(cuadro.t)}</span> · cuadro {i + 1} de {n}
                {cuadro.precio != null && <> · precio {precio(cuadro.precio)}</>}
                {fuente && <> · interés abierto: {fuente.api_desde ? `API desde ${fuente.api_desde}` : ''}{fuente.api_desde && fuente.vision_hasta ? ' y ' : ''}{fuente.vision_hasta ? `Binance Vision hasta ${fuente.vision_hasta}` : ''}</>}</>
              : 'Cargando cuadro…'}
        </p>
      </Card>

      <Card>
        <div ref={contenedor} style={{ width: '100%', height: 520 }} data-testid="grafico-repeticion-intradia" />
      </Card>

      <Card title="Paredes más fuertes en ese instante" icon="liquidity">
        {!mapa ? (
          <p className="text-sm text-faint">{cuadros === null ? 'Cargando…' : 'Sin cuadro para mostrar.'}</p>
        ) : (
          <div className="grid gap-4" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))' }}>
            <ListaParedes titulo="Arriba del precio (shorts)" lista={paredes.arriba} />
            <ListaParedes titulo="Abajo del precio (longs)" lista={paredes.abajo} />
          </div>
        )}
        <p className="mt-3 text-[11px] text-faint">Hasta ±10% del precio de ese instante; USD estimados por el modelo, sumados todos los apalancamientos.</p>
      </Card>
    </div>
  );
}
