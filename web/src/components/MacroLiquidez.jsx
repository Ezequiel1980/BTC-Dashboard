import { useEffect, useRef, useState } from 'react';
import { createChart, LineSeries } from 'lightweight-charts';
import { Card } from './shell/AppShell.jsx';
import Badge from './ui/Badge.jsx';
import KpiCard, { KpiGrid } from './ui/KpiCard.jsx';
import { resumenCot, tramo } from '../lib/macroContexto.js';

/**
 * Macro y liquidez: liquidez neta de la Fed, presión de efectivo en el mercado de fondeo, curva de tasas y posiciones de la CFTC en los
 * futuros CME de BTC y ETH, con historia. Lo escribe contexto_macro.py (/api/macro-contexto.json).
 *
 * ES CONTEXTO, NO UNA SEÑAL: no se validó contra el retorno de BTC ni alimenta el régimen del informe.
 */
const THEME = { bg: '#12141c', grid: '#1e222d', text: '#8b90a3', border: '#272b38', linea: '#5b8def' };
const TRAMOS = [{ id: '1y', t: '1 año' }, { id: '3y', t: '3 años' }, { id: 'todo', t: 'Desde 2021' }];

const t2 = (v) => (v == null ? '—' : `${v.toFixed(2)} T`);                     // T = billones en español (1e12, trillion): igual que el informe
const sgn = (v, d = 2) => (v == null ? '—' : `${v >= 0 ? '+' : '−'}${Math.abs(v).toFixed(d)}`);
const n0 = (v) => (v == null ? '—' : v.toLocaleString('es-ES'));
const sn0 = (v) => (v == null ? '—' : `${v >= 0 ? '+' : '−'}${Math.abs(v).toLocaleString('es-ES')}`);
const pc = (v, d = 1) => (v == null ? '—' : `${v >= 0 ? '+' : '−'}${Math.abs(v * 100).toFixed(d)}%`);

function GraficoLiquidez({ serie }) {
  const cont = useRef(null);
  const chartRef = useRef(null);
  const lineaRef = useRef(null);

  useEffect(() => {
    const chart = createChart(cont.current, {
      autoSize: true,
      layout: { background: { color: THEME.bg }, textColor: THEME.text, attributionLogo: false },
      grid: { vertLines: { color: THEME.grid }, horzLines: { color: THEME.grid } },
      rightPriceScale: { borderColor: THEME.border },
      timeScale: { borderColor: THEME.border },
    });
    lineaRef.current = chart.addSeries(LineSeries, {
      color: THEME.linea, lineWidth: 2, priceFormat: { type: 'custom', formatter: (p) => `${p.toFixed(2)} T` },
    });
    chartRef.current = chart;
    return () => { chart.remove(); chartRef.current = lineaRef.current = null; };
  }, []);

  useEffect(() => {
    lineaRef.current?.setData(serie.map((x) => ({ time: x.fecha, value: x.neta_t })));
    chartRef.current?.timeScale().fitContent();
  }, [serie]);

  return <div ref={cont} style={{ width: '100%', height: 320 }} data-testid="grafico-liquidez" />;
}

function SerieSpread({ serie }) {
  // SVG simple: una línea con el cero marcado. Sin librería: son ~270 puntos sin interacción.
  if (!serie?.length) return null;
  const w = 640;
  const h = 90;
  const vals = serie.map((x) => x[1]);
  const lo = Math.min(0, ...vals);
  const hi = Math.max(0, ...vals);
  const y = (v) => h - ((v - lo) / (hi - lo || 1)) * (h - 8) - 4;
  const d = serie.map((x, i) => `${i ? 'L' : 'M'}${((i / (serie.length - 1)) * w).toFixed(1)},${y(x[1]).toFixed(1)}`).join(' ');
  return (
    <svg viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" role="img" aria-label="SOFR menos IORB, últimos 12 meses" style={{ width: '100%', height: 90 }}>
      <line x1="0" x2={w} y1={y(0)} y2={y(0)} stroke={THEME.grid} strokeDasharray="4 3" vectorEffect="non-scaling-stroke" />
      <path d={d} fill="none" stroke={THEME.linea} strokeWidth="1.6" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

function CotTabla({ mercado, simbolo }) {
  const r = resumenCot(mercado);
  if (!r) return <p className="text-sm text-faint">Sin datos del COT.</p>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-xs">
        <thead>
          <tr className="text-[9.5px] uppercase tracking-wider text-faint">
            <th className="px-2 pb-1 text-left font-semibold">Categoría</th>
            <th className="px-2 pb-1 text-right font-semibold">Largos</th>
            <th className="px-2 pb-1 text-right font-semibold">Cortos</th>
            <th className="px-2 pb-1 text-right font-semibold">Neto</th>
            <th className="px-2 pb-1 text-right font-semibold">Cambio sem.</th>
            <th className="px-2 pb-1 text-right font-semibold">Neto / interés abierto</th>
            <th className="px-2 pb-1 text-right font-semibold" title="Dónde está el neto/OI de hoy dentro de toda la historia mostrada">Percentil histórico</th>
          </tr>
        </thead>
        <tbody>
          {r.filas.map((f) => (
            <tr key={f.clave} className="border-t border-line-soft">
              <td className="px-2 py-1.5 text-gray-200" title={f.nota}>{f.nombre}</td>
              <td className="tabular px-2 py-1.5 text-right text-dim">{n0(f.largos)}</td>
              <td className="tabular px-2 py-1.5 text-right text-dim">{n0(f.cortos)}</td>
              <td className={`tabular px-2 py-1.5 text-right font-semibold ${f.neto >= 0 ? 'text-bull' : 'text-bear'}`}>{sn0(f.neto)}</td>
              <td className="tabular px-2 py-1.5 text-right text-dim">{sn0(f.cambioSemanal)}</td>
              <td className="tabular px-2 py-1.5 text-right text-dim">{pc(f.netoPctOi)}</td>
              <td className="tabular px-2 py-1.5 text-right text-dim">{f.percentil == null ? '—' : `${f.percentil.toFixed(0)}%`}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-2 text-[10.5px] text-faint">
        {simbolo} · reporte del {r.fecha} (martes; se publica el viernes) · interés abierto {n0(r.oi)} contratos · {r.semanas} semanas de historia.
        Contratos CME de futuros solos, {mercado.contrato}. Cada categoría se compara sólo con su propia historia: el neto de una no se resta del de otra.
      </p>
    </div>
  );
}

export default function MacroLiquidez() {
  const [d, setD] = useState(null);
  const [error, setError] = useState(null);
  const [cual, setCual] = useState('3y');
  const [mercado, setMercado] = useState('BTC');

  useEffect(() => {
    let vivo = true;
    fetch('/api/macro-contexto.json', { cache: 'no-store' })
      .then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
      .then((j) => { if (vivo) setD(j); })
      .catch((e) => { if (vivo) setError(e.message); });
    return () => { vivo = false; };
  }, []);

  if (error) return <Card><p className="text-sm text-bear">No se pudo cargar el contexto macro: {error}</p></Card>;
  if (!d) return <Card><p className="text-sm text-faint">Cargando…</p></Card>;

  const liq = d.liquidez_neta;
  const res = liq?.resumen;
  const ta = d.tasas;
  const mercados = d.cot?.mercados ?? {};
  const serie = tramo(liq?.serie ?? [], cual);
  const desact = (s) => s?.desactualizado && <Badge tone="warn" size="sm">desactualizado</Badge>;

  return (
    <div className="flex flex-col gap-4">
      <Card>
        <p className="text-sm text-gray-300">{d.aviso}</p>
        <p className="mt-1 text-[11px] text-faint">Generado el {d.generado_at} UTC. Fuentes: FRED (Reserva Federal de St. Louis) y CFTC, series públicas.</p>
        {d.errores && <p className="mt-1 text-[11px] text-warn">Algunas fuentes fallaron en la última corrida: {Object.keys(d.errores).join(', ')}.</p>}
      </Card>

      <Card title="Liquidez neta de la Fed" icon="liquidity" actions={desact(liq)}>
        {!res ? <p className="text-sm text-faint">Sin datos.</p> : (
          <>
            <KpiGrid min={170}>
              <KpiCard label="Liquidez neta" value={t2(res.neta_t)} status={`dato del ${res.as_of}`} info="Activos de la Fed (WALCL) − cuenta del Tesoro (WTREGEN) − reverse repo (RRPONTSYD), en billones de dólares (T = 10^12). Se publica por semana (miércoles)." />
              <KpiCard label="Cambio 4 semanas" value={`${sgn(res.cambio_4s_t, 3)} T`} status={res.direccion_4s ?? undefined} statusTone={res.cambio_4s_t > 0 ? 'bull' : res.cambio_4s_t < 0 ? 'bear' : undefined} />
              <KpiCard label="Cambio 13 semanas" value={res.cambio_13s_t == null ? '—' : `${sgn(res.cambio_13s_t, 3)} T`} empty={res.cambio_13s_t == null} />
              <KpiCard label="Balance de la Fed" value={t2(res.componentes.walcl_t)} />
              <KpiCard label="Cuenta del Tesoro" value={t2(res.componentes.tga_t)} />
              <KpiCard label="Reverse repo" value={t2(res.componentes.rrp_t)} />
            </KpiGrid>
            <div className="mb-2 mt-4 flex gap-1" role="group" aria-label="Tramo del gráfico">
              {TRAMOS.map((o) => (
                <button key={o.id} type="button" className={`lt-btn${cual === o.id ? ' is-active' : ''}`} aria-pressed={cual === o.id} onClick={() => setCual(o.id)}>{o.t}</button>
              ))}
            </div>
            <GraficoLiquidez serie={serie} />
            {!res.en_rango_sano && <p className="mt-2 text-[11px] text-warn">El valor cae fuera del rango esperado (3–9 T): revisar las unidades antes de usarlo.</p>}
          </>
        )}
      </Card>

      <Card title="Mercado de fondeo y tasas" icon="derivatives" actions={desact(ta)}>
        {!ta ? <p className="text-sm text-faint">Sin datos.</p> : (
          <>
            <KpiGrid min={170}>
              <KpiCard label="SOFR − IORB" value={`${sgn(ta.spread_sofr_iorb_pb, 1)} pb`} status={`SOFR ${ta.sofr}% · IORB ${ta.iorb}%`} info="Cuánto paga el mercado de repos por encima de lo que la Fed paga a los bancos por sus reservas. Valores altos y persistentes indican escasez de efectivo." />
              <KpiCard label="Bono a 2 años" value={ta.us2y == null ? '—' : `${ta.us2y}%`} empty={ta.us2y == null} />
              <KpiCard label="Bono a 10 años" value={ta.us10y == null ? '—' : `${ta.us10y}%`} empty={ta.us10y == null} />
              <KpiCard label="Curva 10 − 2" value={ta.curva_10_2_pb == null ? '—' : `${sgn(ta.curva_10_2_pb, 0)} pb`} status={`dato del ${ta.fecha}`} empty={ta.curva_10_2_pb == null} />
            </KpiGrid>
            <h3 className="mb-1 mt-4 text-[11px] uppercase tracking-wider text-faint">SOFR − IORB, últimos 12 meses (puntos básicos)</h3>
            <SerieSpread serie={ta.serie_spread_pb} />
          </>
        )}
      </Card>

      <Card
        title="Posicionamiento CME (CFTC)"
        icon="flows"
        actions={<div className="flex items-center gap-2">{desact(d.cot)}{Object.keys(mercados).map((k) => (
          <button key={k} type="button" className={`lt-btn${mercado === k ? ' is-active' : ''}`} aria-pressed={mercado === k} onClick={() => setMercado(k)}>{k}</button>
        ))}</div>}
      >
        {mercados[mercado] ? <CotTabla mercado={mercados[mercado]} simbolo={mercado} /> : <p className="text-sm text-faint">Sin datos del COT.</p>}
      </Card>
    </div>
  );
}
