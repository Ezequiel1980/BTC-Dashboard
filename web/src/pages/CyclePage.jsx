import { useEffect, useMemo, useRef, useState } from 'react';
import AppShell, { Card } from '../components/shell/AppShell.jsx';
import KpiCard, { KpiGrid } from '../components/ui/KpiCard.jsx';
import Badge from '../components/ui/Badge.jsx';
import SignalChecklist from '../components/cycle/SignalChecklist.jsx';
import GexProfile from '../components/cycle/GexProfile.jsx';
import Icon from '../components/ui/Icon.jsx';
import Estado from '../components/lt/Estado.jsx';
import { useMarketSync } from '../hooks/useMarketSync.js';
import {
  REGIMES, floorSignals, topSignals, classifyRegime, toSignalInput, loadPrevRegime, savePrevRegime, explicarFondo,
} from '../lib/cycleSignals.js';
import { fmt, pct } from '../lib/informeReadings.js';

const POLL_MS = 5 * 60 * 1000;

const GLOSARIO = {
  mayer: 'Precio dividido la media móvil de 200 días. Por debajo de 0,8 marcó suelos históricos; por encima de 2,4, techos parabólicos.',
  rsi: 'Índice de fuerza relativa. Por encima de 80 en marco semanal indica sobrecompra extrema.',
  mvrv: 'Valor de mercado sobre valor realizado, normalizado en desvíos estándar (Z-Score). Negativo = el mercado cotiza bajo lo que pagaron los holders.',
  nupl: 'Ganancia o pérdida no realizada del conjunto de holders. Por debajo de 0 es capitulación; por encima de 0,75, euforia.',
  puell: 'Ingresos diarios de los mineros contra su promedio anual. Valores bajos indican estrés de minería, que históricamente coincidió con suelos.',
  hash: 'Cruce de las medias de hashrate (30 vs 60 días). El cruce alcista tras una capitulación de mineros fue señal de compra histórica.',
  realized: 'Precio promedio al que se movió por última vez cada bitcoin. Piso psicológico de ciclo.',
  oi: 'Open Interest de Binance como porcentaje de la capitalización de mercado. Por encima de 1,2% indica apalancamiento excesivo.',
  funding: 'Lo que pagan los longs a los shorts cada 8 horas. Negativo puede ser base de un short squeeze.',
  wma: 'Distancia a la media móvil ponderada de 200 semanas, un piso histórico que BTC casi nunca perforó.',
  gex:
    'Gamma Exposure estimada desde la cadena de opciones de Deribit (Black-Scholes con la IV que publica cada instrumento, no hay fuente que dé el GEX de BTC ya calculado). Positivo = bajo la convención de signo (calls suman, puts restan) los market makers estarían netos largos gamma y tienden a comprar caídas / vender subas, amortiguando el movimiento. Negativo = lo contrario, tienden a acelerarlo. OJO: esa convención de signo viene de años de backtesting en SPX (SqueezeMetrics) y en BTC NO está validada — buena parte del open interest de Deribit es institucional (basis trades), no flujo minorista comprando calls como en el caso que originó la convención. Tratar como mapa de posicionamiento, no como señal con edge medido.',
  gexFlip:
    'Precio de BTC en el que el GEX neto de TODA la cadena cambiaría de signo: se recalcula el gamma de cada opción a precios hipotéticos y se busca el cruce por cero más cercano al precio actual (bajo la misma convención de signo de arriba). Compara el PRECIO ACTUAL contra este nivel, no contra el neto de toda la cadena: por debajo del flip, el posicionamiento local sería neto corto gamma (los dealers cubrirían a favor del movimiento, amplificándolo); por encima, neto largo (cubrirían en contra, amortiguándolo). No es un nivel con memoria de precio como un soporte real.',
};

const fmtCompactUsd = (n) => {
  if (n == null) return '—';
  const abs = Math.abs(n);
  const sign = n < 0 ? '-' : '';
  if (abs >= 1e9) return `${sign}$${(abs / 1e9).toFixed(2)}B`;
  if (abs >= 1e6) return `${sign}$${(abs / 1e6).toFixed(1)}M`;
  if (abs >= 1e3) return `${sign}$${(abs / 1e3).toFixed(0)}K`;
  return `${sign}$${abs.toFixed(0)}`;
};

/** Contenido sin shell, para montarlo como pestaña en /contexto/. */
export function CycleContent() {
  useMarketSync();
  const [d, setD] = useState(null);
  const [err, setErr] = useState(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let alive = true;
    const load = async () => {
      try {
        const r = await fetch('/api/ciclo.json', { cache: 'no-store' });
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        const json = await r.json();
        if (alive) { setD(json); setErr(null); }
      } catch (e) {
        if (alive) setErr(e.message);
      } finally {
        if (alive) setLoading(false);
      }
    };
    load();
    const id = window.setInterval(load, POLL_MS);
    return () => { alive = false; window.clearInterval(id); };
  }, []);

  const s = useMemo(() => (d ? toSignalInput(d) : null), [d]);
  const floor = useMemo(() => (s ? floorSignals(s) : []), [s]);
  const top = useMemo(() => (s ? topSignals(s) : []), [s]);

  // El régimen previo se lee una sola vez (la histéresis lo necesita) y se
  // guarda cuando se determina uno nuevo. Con useRef y no useState: cambiarlo
  // no debe disparar un render, sólo alimentar el próximo cálculo.
  const prevRef = useRef(null);
  if (prevRef.current === null) prevRef.current = loadPrevRegime() ?? undefined;

  const regime = useMemo(() => {
    if (!s) return null;
    const ns = floor.filter(([, on]) => on).length;
    const nt = top.filter(([, on]) => on).length;
    return classifyRegime(ns, nt, s.mayer, s.nupl, prevRef.current, s.fondo);
  }, [s, floor, top]);

  const prev = prevRef.current;
  useEffect(() => {
    if (regime?.reg) {
      prevRef.current = { reg: regime.reg, trend: regime.trend };
      savePrevRegime(prevRef.current);
    }
  }, [regime]);

  if (loading && !d) {
    return <Estado tipo="cargando" titulo="Cargando el ciclo…" filas={6} />;
  }
  if (!d) {
    return (
      <>
        <Card title="Ciclo"><Estado tipo="error" compacto titulo="No se pudo cargar el ciclo" texto="La lectura se vuelve a intentar sola." detalle={err} /></Card>
      </>
    );
  }

  const m = d.market ?? {};
  const oc = d.onchain ?? {};
  const f = d.futures ?? {};
  const dv = d.derivs ?? {};
  const fondoTxt = explicarFondo(m.fondo, (x) => (x ? x.split('-').reverse().slice(0, 2).join('/') : '—'));
  const hashLabel =
    oc.hashState === 'cross' ? '✚ Cruce alcista' : oc.hashState === 'above' ? 'SMA30 > SMA60 · sana' : 'Capitulación de mineros';

  return (
    <>
      <div className="space-y-4">
        <span className="text-[length:var(--fs-2xs)] text-faint">
          Actualizado {new Date(d.updatedAt).toLocaleTimeString('es-AR', { hour: '2-digit', minute: '2-digit' })}
        </span>

        {/* ── Régimen: el veredicto arriba ── */}
        <Card icon="regime" title="Régimen de ciclo">
          <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
            {Object.entries(REGIMES).map(([key, label]) => {
              const active = regime?.reg === key;
              // Indeterminado: se resalta en azul la ÚLTIMA postura conocida,
              // en vez de dejar las cuatro apagadas como si no supiéramos nada.
              const lastKnown = !regime?.reg && prev?.reg === key;
              return (
                <div
                  key={key}
                  className={`rounded-lg border p-3 transition-colors ${
                    active ? 'border-warn/50 bg-warn-soft' : lastKnown ? 'border-info/40 bg-info-soft' : 'border-line-soft bg-surface-2'
                  }`}
                >
                  <div className={`font-display text-sm font-bold ${active ? 'text-warn' : lastKnown ? 'text-info' : 'text-faint'}`}>
                    {key}
                  </div>
                  <div className={`mt-0.5 text-[length:var(--fs-2xs)] leading-snug ${active || lastKnown ? 'text-txt' : 'text-faint'}`}>
                    {label}
                  </div>
                </div>
              );
            })}
          </div>

          <div className="mt-3 flex flex-wrap items-center gap-2">
            {!regime?.reg && <Badge tone="info">INDETERMINADO</Badge>}
            {regime?.reg && prev?.reg && prev.reg !== regime.reg && (
              <Badge tone="warn" className="gap-1">
                <Icon name="warning" className="h-3 w-3" /> cambió desde {prev.reg}
              </Badge>
            )}
            <Badge tone="muted">tendencia de fondo: {{ up: 'alcista', down: 'bajista' }[regime?.trend] ?? 'sin definir'}</Badge>
            {fondoTxt?.revision && <Badge tone="warn">en revisión</Badge>}
            {oc.stale && <Badge tone="warn">on-chain desactualizado</Badge>}
          </div>

          <p className="mt-2 text-[length:var(--fs-2xs)] leading-relaxed text-dim">
            {regime?.reg ? regime.note : `INDETERMINADO — ${regime?.note ?? ''}`}
            {!regime?.reg && prev?.reg && ` Se mantiene la última postura determinada: ${prev.reg}.`}
          </p>
          {fondoTxt && <p className="mt-1.5 text-[length:var(--fs-2xs)] leading-relaxed text-dim">{fondoTxt.linea}</p>}
          {fondoTxt?.revision && <p className="mt-1 text-[length:var(--fs-2xs)] leading-relaxed text-warn">{fondoTxt.revision}</p>}
          <p className="mt-1.5 text-[length:var(--fs-2xs)] text-faint">
            Drivers — Mayer {m.mayer != null ? m.mayer.toFixed(3) : '—'} · NUPL {oc.nupl != null ? oc.nupl.toFixed(3) : '—'}
            {oc.stale && ` (NUPL/MVRV/Z del ${(oc.fetchedAt || '').slice(0, 10)}: la fuente gratuita no respondió)`}.
            {' '}R1 y R3 salen de contar señales de suelo y de techo (4 o más); R2 y R4 de la tendencia de fondo.
          </p>
        </Card>

        {/* ── Checklists auto-evaluados ── */}
        <div className="grid gap-4 lg:grid-cols-2">
          <Card icon="chevronDown" title="Señales de suelo macro">
            <SignalChecklist title="Suelo" signals={floor} tone="bull" />
          </Card>
          <Card icon="chevronUp" title="Señales de techo parabólico">
            <SignalChecklist title="Techo" signals={top} tone="bear" />
          </Card>
        </div>

        <Card icon="price" title="Precio y tendencia">
          <KpiGrid>
            <KpiCard label="BTC / USD" value={`$${fmt(m.price)}`} delta={m.chg24h} />
            <KpiCard label="Mayer Multiple" value={m.mayer?.toFixed(3) ?? '—'} info={GLOSARIO.mayer}
              delta={m.mayer != null ? (m.mayer < 0.8 ? 'zona de suelo' : m.mayer > 2.4 ? 'zona de techo' : 'zona media') : null} />
            <KpiCard label="SMA 200d" value={m.sma200 ? `$${fmt(m.sma200)}` : '—'} />
            <KpiCard label="WMA 200 sem." value={m.wma200 ? `$${fmt(m.wma200)}` : '—'} info={GLOSARIO.wma}
              delta={m.wmaDist != null ? `${pct(m.wmaDist, 1)} arriba` : null} />
            <KpiCard label="RSI" value={m.rsi?.toFixed(1) ?? '—'} info={GLOSARIO.rsi}
              delta={m.rsi != null ? (m.rsi > 80 ? 'sobrecompra extrema' : m.rsi < 30 ? 'sobreventa' : 'zona media') : null} />
          </KpiGrid>
        </Card>

        <Card icon="onchain" title="On-chain">
          <KpiGrid>
            <KpiCard label="MVRV Z-Score" value={oc.z?.toFixed(3) ?? '—'} info={GLOSARIO.mvrv} />
            <KpiCard label="MVRV" value={oc.mvrv?.toFixed(3) ?? '—'} />
            <KpiCard label="NUPL" value={oc.nupl?.toFixed(3) ?? '—'} info={GLOSARIO.nupl} />
            <KpiCard label="Realized Price" value={oc.realizedPrice ? `$${fmt(oc.realizedPrice)}` : '—'}
              info={GLOSARIO.realized}
              delta={s?.rpDist != null ? `${pct(s.rpDist, 1)} ${s.rpDist >= 0 ? 'sobre' : 'bajo'}` : null} />
            <KpiCard label="Puell Multiple" value={oc.puell?.toFixed(3) ?? '—'} info={GLOSARIO.puell} />
            <KpiCard label="Hash Ribbon" value={hashLabel} info={GLOSARIO.hash}
              status={oc.hashState === 'cross' ? 'señal' : null} statusTone="bull" />
          </KpiGrid>
        </Card>

        <Card icon="derivatives" title="Derivados y sentimiento">
          <KpiGrid>
            <KpiCard label="Funding" value={f.fundingPct != null ? `${f.fundingPct.toFixed(4)}%` : '—'} info={GLOSARIO.funding} />
            <KpiCard label="Open Interest" value={fmt(f.oiBtc)} unit="BTC"
              delta={f.oiUsd != null ? `$${fmt(f.oiUsd / 1e9, 2)}B` : null} />
            <KpiCard label="OI / Market Cap" value={f.oiPctOfMc != null ? `${f.oiPctOfMc.toFixed(3)}%` : '—'} info={GLOSARIO.oi}
              delta={f.oiPctOfMc != null && f.oiPctOfMc > 1.2 ? 'apalancamiento excesivo' : null} />
            <KpiCard label="DVOL" value={dv.dvol?.toFixed(1) ?? '—'} />
            <KpiCard label="Put/Call" value={dv.putCall?.toFixed(2) ?? '—'} />
            <KpiCard label="Fear & Greed" value={d.fng?.value ?? '—'} status={d.fng?.label} statusTone="muted" />
          </KpiGrid>
        </Card>

        <Card icon="gamma" title="Gamma Exposure (Deribit, estimado)">
          {d.gex ? (
            <>
              <KpiGrid>
                <KpiCard
                  label="GEX neto (por 1% mov.)"
                  value={fmtCompactUsd(d.gex.net_gex_usd)}
                  info={GLOSARIO.gex}
                  status={d.gex.net_gex_usd >= 0 ? 'chain completo: largos' : 'chain completo: cortos'}
                  statusTone={d.gex.net_gex_usd >= 0 ? 'bull' : 'bear'}
                />
                <KpiCard label="Gamma de calls" value={fmtCompactUsd(d.gex.call_gex_usd)} />
                <KpiCard label="Gamma de puts" value={fmtCompactUsd(d.gex.put_gex_usd)} />
                <KpiCard
                  label="Flip de gamma"
                  value={d.gex.flip_price ? `$${fmt(d.gex.flip_price)}` : '—'}
                  info={GLOSARIO.gexFlip}
                  delta={
                    d.gex.flip_price && m.price
                      ? `precio ${pct((m.price / d.gex.flip_price - 1) * 100)} del flip`
                      : null
                  }
                  status={
                    d.gex.flip_price && m.price
                      ? m.price < d.gex.flip_price
                        ? 'hoy: MM cortos gamma'
                        : 'hoy: MM largos gamma'
                      : null
                  }
                  statusTone={
                    d.gex.flip_price && m.price ? (m.price < d.gex.flip_price ? 'bear' : 'bull') : undefined
                  }
                />
              </KpiGrid>
              <GexProfile profile={d.gex.profile} spot={m.price} />
              <p className="mt-2 text-[length:var(--fs-2xs)] text-faint">
                {d.gex.n_instruments} instrumentos con open interest. Convención de signo tomada de SPX,
                sin validar para BTC — ver (?) de arriba.
              </p>
            </>
          ) : (
            <Estado tipo="vacio" compacto titulo="Sin datos de opciones todavía" texto="El colector aún no publicó la cadena de opciones." />
          )}
        </Card>

        <Card icon="macro" title="Macro">
          <KpiGrid>
            <KpiCard label="UST 10Y" value={d.macro?.us10y != null ? `${d.macro.us10y.toFixed(2)}%` : '—'} />
            <KpiCard label="Fed Funds Rate" value={d.macro?.ffr != null ? `${d.macro.ffr.toFixed(2)}%` : '—'} />
            <KpiCard label="DXY (proxy Fed)" value={d.macro?.dxyProxy?.toFixed(1) ?? '—'} />
          </KpiGrid>
        </Card>

        <Card title="Fuentes">
          <div className="flex flex-wrap gap-x-3 gap-y-1 text-[length:var(--fs-2xs)] text-faint">
            {Object.entries(d.sources ?? {}).map(([k, v]) => (
              <span key={k} className="inline-flex items-center gap-1">
                {k}
                <Icon name={v === 'ok' ? 'check' : 'x'} className={`h-3 w-3 ${v === 'ok' ? 'text-bull' : 'text-bear'}`} />
              </span>
            ))}
          </div>
        </Card>
      </div>
    </>
  );
}

export default function CyclePage() {
  return (
    <AppShell title="BTC Cycle Terminal" activeHref="/contexto/">
      <CycleContent />
    </AppShell>
  );
}
