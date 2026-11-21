import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { CandlestickSeries, createChart } from 'lightweight-charts';
import LtShell from '../components/lt/LtShell.jsx';
import { Card } from '../components/shell/AppShell.jsx';
import { EventosPrimitive } from '../lib/eventosPrimitive.js';
import { expandirEventos } from '../lib/eventosMapa.js';
import { perfilDesde } from '../lib/perfilEventos.js';
import { fmtCorto } from '../lib/mapaSimple.js';
import {
  cierresPorColumna, columnaDeFecha, cortarEnColumna, fechaDeColumna, paredesCercanas, velasDiarias,
} from '../lib/repeticion.js';

/**
 * Repetición del mapa de largo plazo (1D): cómo estaba el mapa al cierre de cada día.
 *
 * AYUDA VISUAL para estudiar la forma del mapa sin conocer el futuro; no mide ninguna estrategia ni predice. El estado de cada día sale de
 * cortar el mapa largo en esa columna (ver lib/repeticion.js): no se usa nada posterior. Salvedades: el exponente de la caída por cierres
 * se calibró con el interés abierto de hoy, y la grilla se recorta alrededor del precio de ese día sólo para poder dibujarla.
 */
const SIMBOLOS = ['BTCUSDT', 'ETHUSDT', 'SOLUSDT', 'XRPUSDT', 'BNBUSDT', 'HYPEUSDT', 'AAVEUSDT', 'ARBUSDT', 'NEARUSDT', 'RUNEUSDT', 'ZECUSDT', 'XAUTUSDT'];
const VENTANAS = [{ d: 60, t: '60 días' }, { d: 120, t: '120 días' }, { d: 365, t: '1 año' }];
const VELOCIDADES = [{ v: 1, t: '1 día/s' }, { v: 3, t: '3 días/s' }, { v: 8, t: '8 días/s' }];
const THEME = { bg: '#12141c', grid: '#1e222d', text: '#8b90a3', border: '#272b38', up: '#26a69a', down: '#ef5350' };
const RANGO_PCT = 0.25;

const pct = (v) => `${v >= 0 ? '+' : '−'}${Math.abs(v * 100).toFixed(1)}%`;
const usd = (v) => (v == null ? '—' : `$${fmtCorto(v)}`);
const precio = (v) => (v == null ? '—' : v.toLocaleString('en-US', { maximumFractionDigits: v < 10 ? 4 : 2 }));

export default function RepeticionPage() {
  const [simbolo, setSimbolo] = useState('BTCUSDT');
  const [tf, setTf] = useState(null);
  const [velas, setVelas] = useState([]);
  const [error, setError] = useState(null);
  const [cargando, setCargando] = useState(true);
  const [cut, setCut] = useState(0);
  const [jugando, setJugando] = useState(false);
  const [vel, setVel] = useState(1);
  const [ventana, setVentana] = useState(120);

  const contenedor = useRef(null);
  const chartRef = useRef(null);
  const serieRef = useRef(null);
  const primRef = useRef(null);

  // ── datos ──
  useEffect(() => {
    let vivo = true;
    setCargando(true);
    setError(null);
    setJugando(false);
    Promise.all([
      fetch(`/api/liq-eventos-${simbolo}LARGO.json`, { cache: 'no-store' }),
      fetch(`/api/velas-${simbolo}-1d.json`),
    ])
      .then(async ([a, b]) => {
        if (!a.ok) throw new Error(`mapa largo de ${simbolo}: HTTP ${a.status}`);
        if (!b.ok) throw new Error(`velas diarias de ${simbolo}: HTTP ${b.status}`);
        const mapa = await a.json();
        const t = mapa?.timeframes?.['1d'];
        if (!t?.times?.length) throw new Error('el archivo no trae el mapa 1D');
        return [t, velasDiarias(await b.json())];
      })
      .then(([t, v]) => {
        if (!vivo) return;
        setTf(t);
        setVelas(v);
        setCut(t.times.length - 1);
        setCargando(false);
      })
      .catch((e) => {
        if (!vivo) return;
        setTf(null);
        setVelas([]);
        setError(e.message);
        setCargando(false);
      });
    return () => { vivo = false; };
  }, [simbolo]);

  const nCols = tf?.times?.length ?? 0;
  const cierres = useMemo(() => (tf ? cierresPorColumna(tf.times, velas) : []), [tf, velas]);
  const precioCorte = cierres[cut] ?? null;

  const tfCorte = useMemo(
    () => (tf && precioCorte ? cortarEnColumna(tf, cut, { precioRef: precioCorte, rangoPct: RANGO_PCT }) : null),
    [tf, cut, precioCorte],
  );
  const mapa = useMemo(() => (tfCorte ? expandirEventos(tfCorte) : null), [tfCorte]);
  const paredes = useMemo(() => paredesCercanas(tfCorte ? perfilDesde(tfCorte) : null, { n: 5, maxDistPct: 0.15 }), [tfCorte]);

  // ── el gráfico, una sola vez ──
  useEffect(() => {
    const chart = createChart(contenedor.current, {
      autoSize: true,
      layout: { background: { color: THEME.bg }, textColor: THEME.text, attributionLogo: false },
      grid: { vertLines: { color: THEME.grid }, horzLines: { color: THEME.grid } },
      rightPriceScale: { borderColor: THEME.border },
      timeScale: { borderColor: THEME.border, rightOffset: 10 },
    });
    const serie = chart.addSeries(CandlestickSeries, {
      upColor: THEME.up, downColor: THEME.down, borderUpColor: THEME.up, borderDownColor: THEME.down,
      wickUpColor: THEME.up, wickDownColor: THEME.down,
    });
    const prim = new EventosPrimitive();
    prim.setEscala('apal');          // la curva absoluta se calculó con los 365 días: delataría el futuro
    prim.setEscalaAbs(null);
    serie.attachPrimitive(prim);
    chartRef.current = chart;
    serieRef.current = serie;
    primRef.current = prim;
    return () => {
      chart.remove();
      chartRef.current = serieRef.current = primRef.current = null;
    };
  }, []);

  // ── lo que se ve en el día elegido ──
  useEffect(() => {
    const serie = serieRef.current;
    const prim = primRef.current;
    if (!serie || !prim) return;
    if (!tf) {
      serie.setData([]);
      prim.setData(null);
      prim.setVelas(null);
      return;
    }
    const hasta = Math.floor(Date.parse(tf.times[cut]) / 1000);
    const visibles = velas.filter((v) => v.time <= hasta);
    serie.setData(visibles);
    prim.setVelas(new Map(visibles.map((v) => [v.time, [v.low, v.high]])));
    prim.setData(mapa);
    const n = visibles.length;
    chartRef.current?.timeScale().setVisibleLogicalRange({ from: Math.max(0, n - 1 - ventana), to: n - 1 + 10 });
  }, [tf, velas, cut, mapa, ventana]);

  // ── reproducción ──
  useEffect(() => {
    if (!jugando) return undefined;
    const id = window.setInterval(() => {
      setCut((c) => {
        if (c >= nCols - 1) { setJugando(false); return c; }
        return c + 1;
      });
    }, 1000 / vel);
    return () => window.clearInterval(id);
  }, [jugando, vel, nCols]);

  const ir = useCallback((c) => setCut(Math.max(0, Math.min(nCols - 1, c))), [nCols]);

  useEffect(() => {
    const tecla = (e) => {
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLSelectElement) return;
      if (e.key === 'ArrowLeft') ir(cut - 1);
      else if (e.key === 'ArrowRight') ir(cut + 1);
      else if (e.key === ' ') { e.preventDefault(); setJugando((j) => !j); }
    };
    window.addEventListener('keydown', tecla);
    return () => window.removeEventListener('keydown', tecla);
  }, [cut, ir]);

  const fecha = tf ? fechaDeColumna(tf.times, cut) : null;
  const previo = cierres[cut - 1];
  const varDia = precioCorte && previo ? precioCorte / previo - 1 : null;
  const esHoy = nCols > 0 && cut === nCols - 1;

  return (
    <LtShell title="Repetición del mapa" activeHref="/repeticion/">
      <div style={{ display: 'flex', flexDirection: 'column', gap: 'var(--sp-4)' }}>
        <header className="lt-page__head">
          <div style={{ maxWidth: '86ch' }}>
            <h2 className="lt-page__title">Repetición del mapa de largo plazo</h2>
            <p className="lt-page__sub" style={{ lineHeight: 1.6 }}>
              Cómo estaba el mapa 1D al cierre de cada día, sin mirar lo que vino después. Es una ayuda visual para estudiar su forma:
              no mide ninguna estrategia ni predice. El exponente de caída por cierres se calibró con el interés abierto de hoy, así que no
              es exactamente lo que se habría visto entonces.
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
              <span className="text-[10px] uppercase tracking-wider text-faint">Ir a la fecha</span>
              <input
                type="date"
                value={fecha ?? ''}
                min={tf ? fechaDeColumna(tf.times, 0) : undefined}
                max={tf ? fechaDeColumna(tf.times, nCols - 1) : undefined}
                onChange={(e) => { const c = tf ? columnaDeFecha(tf.times, e.target.value) : -1; if (c >= 0) ir(c); }}
                className="rounded border border-line bg-surface-2 px-2 py-1 text-xs text-gray-200"
              />
            </label>
            <div className="flex items-center gap-1" role="group" aria-label="Controles de reproducción">
              <button type="button" className="lt-btn" onClick={() => ir(0)} disabled={!nCols} aria-label="Al primer día">⏮</button>
              <button type="button" className="lt-btn" onClick={() => ir(cut - 1)} disabled={!nCols || cut <= 0} aria-label="Un día atrás">◀</button>
              <button type="button" className="lt-btn" onClick={() => setJugando((j) => !j)} disabled={!nCols || esHoy}>{jugando ? 'Pausa' : 'Reproducir'}</button>
              <button type="button" className="lt-btn" onClick={() => ir(cut + 1)} disabled={!nCols || esHoy} aria-label="Un día adelante">▶</button>
              <button type="button" className="lt-btn" onClick={() => ir(nCols - 1)} disabled={!nCols || esHoy} aria-label="Al último día">⏭</button>
            </div>
            <label className="flex flex-col gap-1">
              <span className="text-[10px] uppercase tracking-wider text-faint">Velocidad</span>
              <select value={vel} onChange={(e) => setVel(Number(e.target.value))} className="rounded border border-line bg-surface-2 px-2 py-1.5 text-xs text-gray-200">
                {VELOCIDADES.map((o) => <option key={o.v} value={o.v}>{o.t}</option>)}
              </select>
            </label>
            <label className="flex flex-col gap-1">
              <span className="text-[10px] uppercase tracking-wider text-faint">Ventana</span>
              <select value={ventana} onChange={(e) => setVentana(Number(e.target.value))} className="rounded border border-line bg-surface-2 px-2 py-1.5 text-xs text-gray-200">
                {VENTANAS.map((o) => <option key={o.d} value={o.d}>{o.t}</option>)}
              </select>
            </label>
          </div>
          <input
            type="range"
            min={0}
            max={Math.max(0, nCols - 1)}
            value={cut}
            onChange={(e) => { setJugando(false); setCut(Number(e.target.value)); }}
            disabled={!nCols}
            aria-label="Día de la repetición"
            style={{ width: '100%', marginTop: 12 }}
          />
          <p className="mt-1 text-[11px] text-faint">
            {cargando ? 'Cargando…' : fecha
              ? <>Estado al cierre del <span className="text-gray-300">{fecha}</span> (UTC){esHoy ? ' · último día disponible' : ''} · cierre {precio(precioCorte)}{varDia != null && <> ({pct(varDia)} en el día)</>} · teclado: ← → y espacio</>
              : 'Sin datos.'}
          </p>
        </Card>

        <div className="grid gap-4" style={{ gridTemplateColumns: 'minmax(0, 1fr)' }}>
          <Card>
            <div ref={contenedor} style={{ width: '100%', height: 520 }} data-testid="grafico-repeticion" />
          </Card>

          <Card title="Paredes más fuertes al cierre de ese día" icon="liquidity">
            {!mapa ? (
              <p className="text-sm text-faint">{cargando ? 'Cargando…' : precioCorte == null ? 'No hay vela de cierre de ese día (el símbolo tiene menos historia de precios): sin precio de referencia no se dibuja el mapa.' : 'Sin liquidez dibujable en ese día.'}</p>
            ) : (
              <div className="grid gap-4" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))' }}>
                <ListaParedes titulo="Arriba del precio (shorts)" lista={paredes.arriba} />
                <ListaParedes titulo="Abajo del precio (longs)" lista={paredes.abajo} />
              </div>
            )}
            <p className="mt-3 text-[11px] text-faint">
              Hasta ±15% del precio de ese día. Los valores son USD estimados por el modelo, sumados todos los apalancamientos.
            </p>
          </Card>
        </div>
      </div>
    </LtShell>
  );
}

function ListaParedes({ titulo, lista }) {
  return (
    <div>
      <h3 className="mb-2 text-[11px] uppercase tracking-wider text-faint">{titulo}</h3>
      {!lista.length ? (
        <p className="text-sm text-faint">Nada dentro del rango.</p>
      ) : (
        <table className="w-full text-xs">
          <thead>
            <tr className="text-left text-faint">
              <th className="py-1 font-normal">Precio</th>
              <th className="font-normal">Distancia</th>
              <th className="text-right font-normal">Liquidez</th>
            </tr>
          </thead>
          <tbody>
            {lista.map((w) => (
              <tr key={w.fila} className="border-t border-line">
                <td className="py-1 text-gray-200">{precio(w.precio)}</td>
                <td className="text-gray-400">{pct(w.dist)}</td>
                <td className="text-right text-gray-200">{usd(w.total)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
