import { useEffect, useMemo, useRef, useState } from 'react';
import AppShell, { Card } from '../components/shell/AppShell.jsx';
import { InformeHero, Seccion, Metricas, Metrica, num } from '../components/lt/InformeLectura.jsx';
import SignalChecklist from '../components/cycle/SignalChecklist.jsx';
import GexProfile from '../components/cycle/GexProfile.jsx';
import Estado from '../components/lt/Estado.jsx';
import { useMarketSync } from '../hooks/useMarketSync.js';
import {
  REGIMES, floorSignals, topSignals, classifyRegime, toSignalInput, loadPrevRegime, savePrevRegime, explicarFondo, explicarEstructura,
} from '../lib/cycleSignals.js';
import { fmt, pct } from '../lib/informeReadings.js';
import { sondear } from '../lib/sondeo.js';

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
        const r = await fetch('/api/ciclo.json', { cache: 'no-cache' });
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
    const parar = sondear(load, POLL_MS);
    return () => { alive = false; parar(); };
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
  const fmtDM = (x) => (x ? x.split('-').reverse().slice(0, 2).join('/') : '—');
  const fondoTxt = explicarFondo(m.fondo, fmtDM);
  const estructuraTxt = explicarEstructura(m.estructura, fmtDM);
  const hashLabel =
    oc.hashState === 'cross' ? '✚ Cruce alcista' : oc.hashState === 'above' ? 'SMA30 > SMA60 · sana' : 'Capitulación de mineros';

  const nFloor = floor.filter(([, on]) => on).length;
  const nTop = top.filter(([, on]) => on).length;
  const hora = new Date(d.updatedAt).toLocaleTimeString('es-AR', { hour: '2-digit', minute: '2-digit' });
  const tonoVar = (v) => (v == null ? undefined : v >= 0 ? 'pos' : 'neg');
  const miradas = [
    {
      clave: 'fondo', titulo: 'Tendencia de fondo',
      actual: ({ up: 'alcista', down: 'bajista' }[regime?.trend] ?? 'sin definir') + (fondoTxt?.revision ? ', en revisión' : ''),
      si: fondoTxt?.linea,
    },
    ...(estructuraTxt ? [{ clave: 'estructura', titulo: 'Estructura de precio', actual: estructuraTxt.actual, si: estructuraTxt.linea }] : []),
    { clave: 'suelo', titulo: 'Señales de suelo', actual: `${nFloor} / ${floor.length}` },
    { clave: 'techo', titulo: 'Señales de techo', actual: `${nTop} / ${top.length}` },
  ];
  if (fondoTxt?.revision) miradas.push({ clave: 'rev', titulo: 'En revisión', actual: '', si: fondoTxt.revision, tono: 'warn' });
  if (regime?.reg && prev?.reg && prev.reg !== regime.reg) {
    miradas.push({ clave: 'cambio', titulo: 'Cambió el régimen', actual: `${prev.reg} → ${regime.reg}`, tono: 'warn' });
  }
  const nota = `${regime?.reg ? regime.note : `INDETERMINADO — ${regime?.note ?? ''}`}${!regime?.reg && prev?.reg ? ` Se mantiene la última postura determinada: ${prev.reg}.` : ''}`;
  const contexto = [
    `Actualizado ${hora}`,
    `Drivers — Mayer ${m.mayer != null ? m.mayer.toFixed(3) : '—'} · NUPL ${oc.nupl != null ? oc.nupl.toFixed(3) : '—'}${oc.stale ? ` (NUPL/MVRV/Z del ${(oc.fetchedAt || '').slice(0, 10)}: la fuente gratuita no respondió)` : ''}`,
    'R1 y R3 salen de contar señales de suelo y de techo (4 o más); R2 y R4 de la tendencia de fondo',
  ].join(' · ');
  const fuentes = Object.entries(d.sources ?? {});

  return (
    <div className="space-y-4">
      <InformeHero
        idPrefijo="ciclo"
        rotuloIzq="Régimen de ciclo"
        rotuloDer="Cómo se llegó a esta lectura"
        regimen={{
          status: regime?.reg ?? 'Indeterminado',
          sub: regime?.reg ? REGIMES[regime.reg] : (prev?.reg ? `última postura: ${prev.reg}` : undefined),
          color: regime?.reg ? 'var(--warn)' : 'var(--accent)',
          note: nota,
        }}
        miradas={miradas}
        contexto={contexto}
      />
      {oc.stale && <p className="lt-seccion__aviso" role="note">On-chain desactualizado: la fuente gratuita no respondió.</p>}

      <ol className="lt-regimenes" aria-label="Regímenes de ciclo">
        {Object.entries(REGIMES).map(([key, label]) => {
          const active = regime?.reg === key;
          const lastKnown = !regime?.reg && prev?.reg === key;
          return (
            <li key={key} aria-current={active ? 'true' : undefined} data-ultimo={lastKnown ? '' : undefined}>
              <b>{key}</b>{label}{lastKnown && <span className="lt-sr"> (última postura conocida)</span>}
            </li>
          );
        })}
      </ol>

      <div className="lt-informe-cuerpo">
        <div className="lt-seccion-doble">
          <Seccion titulo="Señales de suelo macro" indice={1}>
            <SignalChecklist title="Suelo" signals={floor} tone="bull" />
          </Seccion>
          <Seccion titulo="Señales de techo parabólico" indice={2}>
            <SignalChecklist title="Techo" signals={top} tone="bear" />
          </Seccion>
        </div>

        <Seccion titulo="Precio y tendencia" indice={3}>
          <Metricas>
            <Metrica rotulo="BTC / USD" valor={m.price != null ? `$${num(m.price)}` : null}
              nota={m.chg24h != null ? `${m.chg24h >= 0 ? '▲' : '▼'} ${pct(m.chg24h, 2)} en 24 h` : null} tono={tonoVar(m.chg24h)} />
            <Metrica rotulo="Mayer multiple" valor={m.mayer != null ? num(m.mayer, 3) : null} ayuda={GLOSARIO.mayer}
              nota={m.mayer != null ? (m.mayer < 0.8 ? 'zona de suelo' : m.mayer > 2.4 ? 'zona de techo' : 'zona media') : null} />
            <Metrica rotulo="SMA 200 d" valor={m.sma200 ? `$${num(m.sma200)}` : null} />
            <Metrica rotulo="WMA 200 sem." valor={m.wma200 ? `$${num(m.wma200)}` : null} ayuda={GLOSARIO.wma}
              nota={m.wmaDist != null ? `${pct(m.wmaDist, 1)} arriba` : null} />
            <Metrica rotulo="RSI" valor={m.rsi != null ? num(m.rsi, 1) : null} ayuda={GLOSARIO.rsi}
              nota={m.rsi != null ? (m.rsi > 80 ? 'sobrecompra extrema' : m.rsi < 30 ? 'sobreventa' : 'zona media') : null} />
          </Metricas>
        </Seccion>

        <Seccion titulo="On-chain" indice={4}>
          <Metricas>
            <Metrica rotulo="MVRV Z-Score" valor={oc.z != null ? num(oc.z, 3) : null} ayuda={GLOSARIO.mvrv} vieja={!!oc.stale} />
            <Metrica rotulo="MVRV" valor={oc.mvrv != null ? num(oc.mvrv, 3) : null} vieja={!!oc.stale} />
            <Metrica rotulo="NUPL" valor={oc.nupl != null ? num(oc.nupl, 3) : null} ayuda={GLOSARIO.nupl} vieja={!!oc.stale} />
            <Metrica rotulo="Realized price" valor={oc.realizedPrice ? `$${num(oc.realizedPrice)}` : null} ayuda={GLOSARIO.realized}
              nota={s?.rpDist != null ? `${pct(s.rpDist, 1)} ${s.rpDist >= 0 ? 'sobre' : 'bajo'}` : null} />
            <Metrica rotulo="Puell multiple" valor={oc.puell != null ? num(oc.puell, 3) : null} ayuda={GLOSARIO.puell} />
            <Metrica rotulo="Hash ribbon" valor={hashLabel} ayuda={GLOSARIO.hash} nota={oc.hashState === 'cross' ? 'señal de recuperación' : null} tono={oc.hashState === 'cross' ? 'pos' : undefined} />
          </Metricas>
        </Seccion>

        <Seccion titulo="Derivados y sentimiento" indice={5}>
          <Metricas>
            <Metrica rotulo="Funding" valor={f.fundingPct != null ? `${num(f.fundingPct, 4)}%` : null} ayuda={GLOSARIO.funding} />
            <Metrica rotulo="Open interest" valor={f.oiBtc != null ? num(f.oiBtc) : null} unidad="BTC"
              nota={f.oiUsd != null ? `$${num(f.oiUsd / 1e9, 2)} B` : null} />
            <Metrica rotulo="OI / market cap" valor={f.oiPctOfMc != null ? `${num(f.oiPctOfMc, 3)}%` : null} ayuda={GLOSARIO.oi}
              nota={f.oiPctOfMc != null && f.oiPctOfMc > 1.2 ? 'apalancamiento excesivo' : null} />
            <Metrica rotulo="DVOL" valor={dv.dvol != null ? num(dv.dvol, 1) : null} />
            <Metrica rotulo="Put/Call" valor={dv.putCall != null ? num(dv.putCall, 2) : null} />
            <Metrica rotulo="Miedo y codicia" valor={d.fng?.value != null ? String(d.fng.value) : null} nota={d.fng?.label} />
          </Metricas>
        </Seccion>

        <Seccion titulo="Gamma exposure (Deribit, estimado)" indice={6}>
          {d.gex ? (
            <>
              <Metricas>
                <Metrica rotulo="GEX neto (por 1% de mov.)" valor={fmtCompactUsd(d.gex.net_gex_usd)}
                  nota={d.gex.net_gex_usd >= 0 ? 'cadena completa: largos' : 'cadena completa: cortos'} tono={d.gex.net_gex_usd >= 0 ? 'pos' : 'neg'} />
                <Metrica rotulo="Gamma de calls" valor={fmtCompactUsd(d.gex.call_gex_usd)} />
                <Metrica rotulo="Gamma de puts" valor={fmtCompactUsd(d.gex.put_gex_usd)} />
                <Metrica rotulo="Flip de gamma" valor={d.gex.flip_price ? `$${num(d.gex.flip_price)}` : null}
                  nota={d.gex.flip_price && m.price
                    ? `precio ${pct((m.price / d.gex.flip_price - 1) * 100)} del flip · hoy: MM ${m.price < d.gex.flip_price ? 'cortos' : 'largos'} gamma`
                    : null}
                  tono={d.gex.flip_price && m.price ? (m.price < d.gex.flip_price ? 'neg' : 'pos') : undefined} />
              </Metricas>
              <GexProfile profile={d.gex.profile} spot={m.price} />
              <p className="lt-seccion__pie">
                {d.gex.n_instruments} instrumentos con open interest. Convención de signo tomada de SPX, sin validar para BTC.
              </p>
              <details className="lt-explica">
                <summary>Qué significa y qué límites tiene</summary>
                <p><b>GEX.</b> {GLOSARIO.gex}</p>
                <p><b>Flip de gamma.</b> {GLOSARIO.gexFlip}</p>
              </details>
            </>
          ) : (
            <Estado tipo="vacio" compacto titulo="Sin datos de opciones todavía" texto="El colector aún no publicó la cadena de opciones." />
          )}
        </Seccion>

        <Seccion titulo="Macro" indice={7}>
          <Metricas>
            <Metrica rotulo="UST 10Y" valor={d.macro?.us10y != null ? `${num(d.macro.us10y, 2)}%` : null} />
            <Metrica rotulo="Fed funds rate" valor={d.macro?.ffr != null ? `${num(d.macro.ffr, 2)}%` : null} />
            <Metrica rotulo="DXY (proxy Fed)" valor={d.macro?.dxyProxy != null ? num(d.macro.dxyProxy, 1) : null} />
          </Metricas>
          {fuentes.length > 0 && (
            <p className="lt-seccion__pie">
              Fuentes: {fuentes.map(([k, v], i) => (
                <span key={k}>{i > 0 && ' · '}{k} <span aria-label={v === 'ok' ? 'ok' : 'falló'} className={v === 'ok' ? 'lt-pos' : 'lt-neg'}>{v === 'ok' ? '✓' : '✕'}</span></span>
              ))}
            </p>
          )}
        </Seccion>
      </div>
    </div>
  );
}

export default function CyclePage() {
  return (
    <AppShell title="BTC Cycle Terminal" activeHref="/contexto/">
      <CycleContent />
    </AppShell>
  );
}
