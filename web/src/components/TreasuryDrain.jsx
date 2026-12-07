import { useEffect, useMemo, useRef, useState } from 'react';
import * as echarts from 'echarts/core';
import { BarChart, LineChart } from 'echarts/charts';
import { GridComponent, TooltipComponent } from 'echarts/components';
import { CanvasRenderer } from 'echarts/renderers';
import { Card } from './shell/AppShell.jsx';
import { RANGOS, agrupar, efectos, modoDe, rebasar, recortar, totales } from '../lib/treasuryDrain.js';

echarts.use([BarChart, LineChart, GridComponent, TooltipComponent, CanvasRenderer]);

/**
 * Drenaje del Tesoro: emisión neta diaria de bonos (Notes + Bonds) y letras (Bills), como efecto sobre la liquidez. Lo escribe
 * treasury_drain.py (/api/treasury-drain.json). ES CONTEXTO, NO UNA SEÑAL: sin proyecciones, no validado contra el retorno de BTC.
 */
const BARRAS = [
  { id: 'bonosSale', t: 'Bonos: drena', color: '#f59e0b' },
  { id: 'bonosVuelve', t: 'Bonos: devuelve', color: '#fcd34d' },
  { id: 'letrasSale', t: 'Letras: drena', color: '#ef4444' },
  { id: 'letrasVuelve', t: 'Letras: devuelve', color: '#22c55e' },
  { id: 'rrp', t: 'Letras pagadas con RRP (no mueven liquidez, estimado)', color: '#6b7280' },
];
const LINEAS = [
  { id: 'btc', t: 'Bitcoin', color: '#f7931a' }, { id: 'sp500', t: 'S&P 500', color: '#60a5fa' }, { id: 'nasdaq', t: 'Nasdaq', color: '#a78bfa' },
  { id: 'oro', t: 'Oro', color: '#eab308' }, { id: 'petroleo', t: 'Petróleo', color: '#94a3b8' },
];
const KEY = 'lt.treasuryDrain.v1';
const leer = () => { try { return JSON.parse(localStorage.getItem(KEY)) ?? {}; } catch { return {}; } };

const mm = (v) => `${v >= 0 ? '+' : '−'}${Math.abs(v).toLocaleString('es-ES', { maximumFractionDigits: 0 })} mm`;

export default function TreasuryDrain() {
  const [d, setD] = useState(null);
  const [error, setError] = useState(null);
  const inicial = useMemo(leer, []);
  const [rango, setRango] = useState(inicial.rango ?? '1y');
  const [barras, setBarras] = useState(inicial.barras ?? Object.fromEntries(BARRAS.map((b) => [b.id, true])));
  const [lineas, setLineas] = useState(inicial.lineas ?? { btc: true });
  const caja = useRef(null);
  const ch = useRef(null);

  useEffect(() => {
    let vivo = true;
    fetch('/api/treasury-drain.json', { cache: 'no-store' })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then((j) => vivo && setD(j))
      .catch((e) => vivo && setError(String(e.message ?? e)));
    return () => { vivo = false; };
  }, []);
  useEffect(() => { try { localStorage.setItem(KEY, JSON.stringify({ rango, barras, lineas })); } catch { /* sin almacenamiento */ } }, [rango, barras, lineas]);

  const r = RANGOS.find((x) => x.id === rango) ?? RANGOS[2];
  const g = useMemo(() => (d?.dias ? agrupar(recortar(d.dias, r.dias), modoDe(r)) : []), [d, r]);
  const tot = useMemo(() => totales(g), [g]);

  useEffect(() => {
    if (!caja.current || !g.length) return undefined;
    ch.current ??= echarts.init(caja.current, null, { renderer: 'canvas' });
    const fechas = g.map((x) => x.fecha);
    const ef = efectos(g);
    const series = [
      ...BARRAS.filter((b) => barras[b.id]).map((b) => ({
        name: b.t, type: 'bar', stack: 'liq', data: ef[b.id].map((v) => (v === 0 ? null : Math.round(v * 100) / 100)), itemStyle: { color: b.color }, barMaxWidth: 10,
      })),
      ...LINEAS.filter((l) => lineas[l.id] && d.comparacion?.[l.id]).map((l) => ({
        name: l.t, type: 'line', yAxisIndex: 1, showSymbol: false, connectNulls: true, lineStyle: { width: 1.6, color: l.color }, itemStyle: { color: l.color },
        data: rebasar(d.comparacion[l.id], fechas),
      })),
    ];
    ch.current.setOption({
      animation: false, backgroundColor: 'transparent',
      grid: { left: 52, right: 52, top: 12, bottom: 28 },
      tooltip: { trigger: 'axis', backgroundColor: 'rgba(14,16,24,0.95)', borderColor: '#2f3446', textStyle: { color: '#d6dae6', fontSize: 11 } },
      xAxis: { type: 'category', data: fechas, axisLabel: { color: '#8b90a3', fontSize: 10 }, axisLine: { lineStyle: { color: '#272b38' } }, axisTick: { show: false } },
      yAxis: [
        { type: 'value', name: 'miles de millones USD', nameTextStyle: { color: '#6f7a93', fontSize: 10 }, axisLabel: { color: '#8b90a3', fontSize: 10 }, splitLine: { lineStyle: { color: '#1e222d' } } },
        { type: 'value', scale: true, name: 'base 100', nameTextStyle: { color: '#6f7a93', fontSize: 10 }, axisLabel: { color: '#8b90a3', fontSize: 10 }, splitLine: { show: false } },
      ],
      series,
    }, { replaceMerge: ['series'] });
    ch.current.resize();
  }, [g, d, barras, lineas]);
  useEffect(() => {
    const f = () => ch.current?.resize();
    window.addEventListener('resize', f);
    return () => { window.removeEventListener('resize', f); ch.current?.dispose(); ch.current = null; };
  }, []);

  const interruptor = (est, set, item) => (
    <button key={item.id} type="button" aria-pressed={!!est[item.id]} onClick={() => set((s) => ({ ...s, [item.id]: !s[item.id] }))}
      className={`flex items-center gap-1.5 rounded border px-2 py-1 text-[11px] ${est[item.id] ? 'border-[#3a4054] text-slate-200' : 'border-[#272b38] text-slate-500'}`}>
      <span className="inline-block h-2.5 w-2.5 rounded-sm" style={{ background: est[item.id] ? item.color : 'transparent', border: `1px solid ${item.color}` }} />{item.t}
    </button>
  );

  return (
    <Card title="Drenaje del Tesoro: bonos y letras" icon="liquidity"
      actions={d?.desactualizado ? <span className="text-[10px] text-warn">datos desactualizados</span> : null}>
      {error && <p className="text-sm text-bear">No se pudo cargar: {error}</p>}
      {!d && !error && <p className="text-sm text-faint">Cargando…</p>}
      {d && !g.length && <p className="text-sm text-faint">Sin datos.</p>}
      {d && g.length > 0 && (
        <>
          <div className="mb-2 flex flex-wrap items-center gap-1" role="group" aria-label="Rango">
            {RANGOS.map((o) => (
              <button key={o.id} type="button" className={`lt-btn${rango === o.id ? ' is-active' : ''}`} aria-pressed={rango === o.id} onClick={() => setRango(o.id)}>{o.t}</button>
            ))}
            <span className="ml-2 text-[11px] text-slate-500">barras por {modoDe(r) === 'dia' ? 'día' : 'semana'} · hasta {g[g.length - 1].fecha}</span>
          </div>
          <div className="mb-2 flex flex-wrap gap-1">{BARRAS.map((b) => interruptor(barras, setBarras, b))}</div>
          <div className="mb-2 flex flex-wrap gap-1">{LINEAS.map((l) => interruptor(lineas, setLineas, l))}</div>
          <div ref={caja} style={{ width: '100%', height: 340 }} data-testid="treasury-drain-chart" />
          <p className="mt-2 text-[12px] text-slate-400">
            En el tramo: bonos {mm(-tot.bonos)} · letras {mm(-tot.letras)} (de ellas {mm(-tot.rrp)} cubiertas con RRP, sin efecto sobre la liquidez). Negativo = el Tesoro absorbe efectivo; positivo = lo devuelve.
          </p>
          <p className="mt-1 text-[11px] leading-relaxed text-slate-500">
            Es la emisión neta (emisiones − vencimientos) del Estado diario del Tesoro: cuando el Tesoro coloca más deuda de la que vence, el efectivo sale del sistema hacia su cuenta en la Fed (TGA).
            Las letras compradas con efectivo que estaba en el RRP no restan reservas; esa parte es una estimación diaria. Las líneas se rebasan a 100 al inicio del tramo (eje derecho).
            {' '}{d.aviso}
          </p>
        </>
      )}
    </Card>
  );
}
