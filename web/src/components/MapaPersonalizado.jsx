import { useEffect, useMemo, useRef, useState } from 'react';
import { CandlestickSeries, createChart } from 'lightweight-charts';
import { Card } from './shell/AppShell.jsx';
import { EventosPrimitive } from '../lib/eventosPrimitive.js';
import { expandirEventos } from '../lib/eventosMapa.js';
import { velasDiarias } from '../lib/repeticion.js';
import { TIERS } from '../lib/mapaSimple.js';
import {
  CONFIG_POR_DEFECTO, LIMITE_CELDAS, borrarDisposicion, cargarDisposiciones, contarCeldas, filtrarPorLiquidezMinima, guardarDisposicion, normalizarConfig,
} from '../lib/mapaAvanzado.js';

/**
 * Mapa de calor PERSONALIZABLE: el mismo mapa por eventos que ya calcula el modelo, con controles de VISTA que se recuerdan entre visitas y se pueden guardar como
 * disposiciones con nombre. Nada de esto cambia el modelo: sólo qué celdas se dibujan y cómo se colorean.
 */
const SIMBOLOS = ['BTCUSDT', 'ETHUSDT', 'SOLUSDT', 'XRPUSDT', 'BNBUSDT', 'HYPEUSDT', 'AAVEUSDT', 'ARBUSDT', 'NEARUSDT', 'RUNEUSDT', 'ZECUSDT', 'XAUTUSDT'];
const TFS = ['5m', '15m', '1h', '4h'];
const FUSIONES = [1, 2, 3, 4, 6, 8];
const VENTANA_VELAS = { '5m': 144, '15m': 120, '1h': 120, '4h': 90 };
const MIN_USD_OPCIONES = [0, 50_000, 100_000, 250_000, 500_000, 1_000_000, 2_500_000, 5_000_000];
const THEME = { bg: '#12141c', grid: '#1e222d', text: '#8b90a3', border: '#272b38', up: '#26a69a', down: '#ef5350' };
const fmtUsd = (v) => (v >= 1e6 ? `${v / 1e6}M` : v >= 1e3 ? `${v / 1e3}K` : `${v}`);
const almacen = () => { try { return window.localStorage; } catch { return null; } };

export default function MapaPersonalizado({ datos, cfg, setCfg }) {
  const [velas, setVelas] = useState([]);
  const [disposiciones, setDisposiciones] = useState(() => cargarDisposiciones(almacen()));
  const [nombre, setNombre] = useState('');
  const [aviso, setAviso] = useState(null);
  const contenedor = useRef(null);
  const serieRef = useRef(null);
  const chartRef = useRef(null);
  const primRef = useRef(null);
  const cambiar = (parcial) => setCfg((c) => normalizarConfig({ ...c, ...parcial }));

  // velas del timeframe elegido
  useEffect(() => {
    let vivo = true;
    fetch(`/api/velas-${cfg.simbolo}-${cfg.tf}.json`).then((r) => (r.ok ? r.json() : [])).catch(() => []).then((c) => { if (vivo) setVelas(velasDiarias(c)); });
    return () => { vivo = false; };
  }, [cfg.simbolo, cfg.tf]);

  const tf = datos?.timeframes?.[cfg.tf] ?? null;
  const completo = useMemo(
    () => (tf ? expandirEventos(tf, { niveles: cfg.niveles, sides: cfg.lados, fusion: cfg.fusion, edadMaxHoras: cfg.edadHoras }) : null),
    [tf, cfg.niveles, cfg.lados, cfg.fusion, cfg.edadHoras],
  );
  const { mapa, quitadas } = useMemo(() => filtrarPorLiquidezMinima(completo, cfg.minUsd), [completo, cfg.minUsd]);
  const celdas = contarCeldas(mapa);
  const demasiado = celdas > LIMITE_CELDAS;

  // el gráfico, una sola vez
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

  useEffect(() => {
    const serie = serieRef.current;
    const prim = primRef.current;
    if (!serie || !prim) return;
    serie.setData(velas);
    prim.setVelas(new Map(velas.map((v) => [v.time, [v.low, v.high]])));
    prim.setEscala(cfg.escala === 'abs' && !tf?.escala_abs?.v?.length ? 'apal' : cfg.escala);
    prim.setEscalaAbs(tf?.escala_abs ?? null);
    prim.setUmbral(cfg.umbralQ);
    prim.setOpacity(cfg.opacidad);
    prim.setData(mapa);
  }, [velas, mapa, tf, cfg.escala, cfg.umbralQ, cfg.opacidad]);

  // se encuadra al cambiar de símbolo/timeframe (no en cada cambio de filtro: eso movería la vista al jugar con los controles)
  useEffect(() => {
    const n = velas.length;
    if (n) chartRef.current?.timeScale().setVisibleLogicalRange({ from: Math.max(0, n - 1 - (VENTANA_VELAS[cfg.tf] ?? 120)), to: n - 1 + 14 });
  }, [velas.length, cfg.simbolo, cfg.tf]); // eslint-disable-line react-hooks/exhaustive-deps

  const guardar = () => {
    const r = guardarDisposicion(almacen(), nombre, cfg);
    if (r.ok) { setDisposiciones(r.disposiciones); setAviso(`Disposición "${nombre.trim().slice(0, 40)}" guardada.`); setNombre(''); } else setAviso(r.motivo);
  };

  const sel = 'rounded border border-line bg-surface-2 px-2 py-1.5 text-xs text-gray-200';
  const lbl = 'text-[10px] uppercase tracking-wider text-faint';
  const alternar = (campo, valor, todos) => {
    const actuales = cfg[campo];
    const nuevos = actuales.includes(valor) ? actuales.filter((v) => v !== valor) : [...actuales, valor];
    cambiar({ [campo]: todos.filter((t) => nuevos.includes(t)) });          // si queda vacío, normalizarConfig lo devuelve a todos
  };

  return (
    <div className="flex flex-col gap-4">
      <Card>
        <div className="flex flex-wrap items-end gap-4">
          <label className="flex flex-col gap-1"><span className={lbl}>Timeframe</span>
            <select value={cfg.tf} onChange={(e) => cambiar({ tf: e.target.value })} className={sel}>{TFS.map((t) => <option key={t} value={t}>{t}</option>)}</select></label>
          <fieldset className="flex flex-col gap-1"><legend className={lbl}>Apalancamientos</legend>
            <div className="flex gap-2">{TIERS.map((t) => (
              <label key={t} className="flex items-center gap-1 text-xs text-gray-300"><input type="checkbox" checked={cfg.niveles.includes(t)} onChange={() => alternar('niveles', t, TIERS)} />{t}</label>
            ))}</div></fieldset>
          <fieldset className="flex flex-col gap-1"><legend className={lbl}>Lados</legend>
            <div className="flex gap-2">{[['long', 'Longs'], ['short', 'Shorts']].map(([id, t]) => (
              <label key={id} className="flex items-center gap-1 text-xs text-gray-300"><input type="checkbox" checked={cfg.lados.includes(id)} onChange={() => alternar('lados', id, ['long', 'short'])} />{t}</label>
            ))}</div></fieldset>
          <label className="flex flex-col gap-1"><span className={lbl} title="Suma filas de precio vecinas en una: el pool se lee como una zona">Agrupamiento de filas</span>
            <select value={cfg.fusion} onChange={(e) => cambiar({ fusion: Number(e.target.value) })} className={sel}>{FUSIONES.map((f) => <option key={f} value={f}>{f === 1 ? 'sin agrupar' : `×${f}`}</option>)}</select></label>
          <label className="flex flex-col gap-1"><span className={lbl} title="Las celdas con menos liquidez que esto no se dibujan">Liquidez mínima por celda</span>
            <select value={MIN_USD_OPCIONES.includes(cfg.minUsd) ? cfg.minUsd : 'otro'} onChange={(e) => cambiar({ minUsd: e.target.value === 'otro' ? cfg.minUsd : Number(e.target.value) })} className={sel}>
              {MIN_USD_OPCIONES.map((v) => <option key={v} value={v}>{v === 0 ? 'sin mínimo' : `$${fmtUsd(v)}`}</option>)}
              {!MIN_USD_OPCIONES.includes(cfg.minUsd) && <option value="otro">${fmtUsd(cfg.minUsd)}</option>}
            </select></label>
          <label className="flex flex-col gap-1"><span className={lbl} title="Sólo pools nacidos en las últimas N horas (0 = todos)">Antigüedad (h)</span>
            <input type="number" min={0} max={720} value={cfg.edadHoras} onChange={(e) => cambiar({ edadHoras: e.target.value })} className={`${sel} w-24`} /></label>
        </div>
        <div className="mt-3 flex flex-wrap items-end gap-4">
          <label className="flex flex-col gap-1"><span className={lbl}>Umbral de color: {Math.round(cfg.umbralQ * 100)}% de lo visible queda sin pintar</span>
            <input type="range" min={0} max={0.9} step={0.05} value={cfg.umbralQ} onChange={(e) => cambiar({ umbralQ: Number(e.target.value) })} /></label>
          <label className="flex flex-col gap-1"><span className={lbl}>Opacidad: {Math.round(cfg.opacidad * 100)}%</span>
            <input type="range" min={0.1} max={1} step={0.05} value={cfg.opacidad} onChange={(e) => cambiar({ opacidad: Number(e.target.value) })} /></label>
          <label className="flex flex-col gap-1"><span className={lbl}>Escala de color</span>
            <select value={cfg.escala} onChange={(e) => cambiar({ escala: e.target.value })} className={sel}>
              <option value="abs">absoluta (percentil sobre 28 días)</option><option value="apal">por apalancamiento</option><option value="global">global</option></select></label>
          <button type="button" className="lt-btn" onClick={() => setCfg(normalizarConfig({ ...CONFIG_POR_DEFECTO, simbolo: cfg.simbolo }))}>Restaurar valores por defecto</button>
        </div>
      </Card>

      <Card title="Disposiciones guardadas" icon="gamma">
        <div className="flex flex-wrap items-end gap-3">
          <label className="flex flex-col gap-1"><span className={lbl}>Nombre</span>
            <input value={nombre} onChange={(e) => setNombre(e.target.value)} maxLength={40} placeholder="p. ej. Shorts grandes 4h" className={`${sel} w-56`} /></label>
          <button type="button" className="lt-btn" onClick={guardar}>Guardar la disposición actual</button>
          {aviso && <span className="text-[11px] text-faint" role="status">{aviso}</span>}
        </div>
        {Object.keys(disposiciones).length === 0 ? (
          <p className="mt-2 text-[11px] text-faint">Todavía no guardaste ninguna. La última configuración se recuerda sola.</p>
        ) : (
          <ul className="mt-3 flex flex-wrap gap-2">
            {Object.entries(disposiciones).map(([n, c]) => (
              <li key={n} className="flex items-center gap-1 rounded border border-line-soft bg-surface-2 px-2 py-1 text-xs text-gray-300">
                <button type="button" className="text-info hover:underline" onClick={() => setCfg(normalizarConfig({ ...c, simbolo: cfg.simbolo }))} title={`${c.tf} · ${c.niveles.join(' ')} · ${c.lados.join('+')} · ×${c.fusion} · mín $${fmtUsd(c.minUsd)}`}>{n}</button>
                <button type="button" aria-label={`Borrar ${n}`} className="text-faint hover:text-bear" onClick={() => setDisposiciones(borrarDisposicion(almacen(), n))}>×</button>
              </li>
            ))}
          </ul>
        )}
      </Card>

      {demasiado && (
        <Card><p className="text-sm text-warn" role="alert">
          Demasiados datos: hay {celdas.toLocaleString('es-AR')} celdas (más de {LIMITE_CELDAS.toLocaleString('es-AR')}) y el gráfico puede ir lento. Subí el agrupamiento de filas
          o la liquidez mínima por celda.
        </p></Card>
      )}

      <Card>
        <div ref={contenedor} style={{ width: '100%', height: 560 }} data-testid="grafico-mapa-personalizado" />
        <p className="mt-2 text-[11px] text-faint">
          {tf ? <>{celdas.toLocaleString('es-AR')} celdas dibujadas{quitadas > 0 && ` (${quitadas.toLocaleString('es-AR')} ocultas por la liquidez mínima)`} · modelo generado {datos?.generado_at ?? '—'} · valores en USD estimados.</>
            : datos ? `El mapa de ${cfg.simbolo} no trae el timeframe ${cfg.tf}.` : 'Cargando el mapa…'}
          {' '}Los controles son de vista: no cambian el modelo.
        </p>
      </Card>
    </div>
  );
}

export { SIMBOLOS };
