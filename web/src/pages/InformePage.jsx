import { useEffect, useState } from 'react';
import AppShell, { Card } from '../components/shell/AppShell.jsx';
import { toneForStatus } from '../components/ui/Badge.jsx';
import { InformeHero, Seccion, Metricas, Metrica, BloqueGrafico, num, dinero } from '../components/lt/InformeLectura.jsx';
import Estado from '../components/lt/Estado.jsx';
import BarSeriesChart from '../components/charts/BarSeriesChart.jsx';
import ZoneLineChart from '../components/charts/ZoneLineChart.jsx';
import { useMarketSync } from '../hooks/useMarketSync.js';
import { sondear } from '../lib/sondeo.js';
import {
  fmt, pct, nuplPhase, fundingReading, mvrvReading, dvolReading, putCallReading,
  fngReading, us10yReading, chgReading, realizedDistance, etfStaleness, queMirar, GLOSARIO, SOURCE_NAMES, sourceOk,
} from '../lib/informeReadings.js';

const POLL_MS = 30 * 60 * 1000;

/** Contenido sin shell, para montarlo como pestaña en /contexto/. */
export function InformeContent() {
  useMarketSync();
  const [d, setD] = useState(null);
  const [err, setErr] = useState(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let alive = true;
    const load = async () => {
      try {
        const r = await fetch('/api/informe.json', { cache: 'no-cache' });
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

  if (loading && !d) {
    return <Estado tipo="cargando" titulo="Cargando el informe…" filas={6} />;
  }
  if (!d) {
    return (
      <>
        <Card title="Informe"><Estado tipo="error" compacto titulo="No se pudo cargar el informe" texto="El archivo se regenera cada hora; la lectura se vuelve a intentar sola." detalle={err} /></Card>
      </>
    );
  }

  const oc = d.onchain ?? {};
  const dv = d.derivs ?? {};
  const fg = d.fng ?? {};
  const nl = d.net_liquidity;
  const etf = d.etf_flows;
  // null si el dato de hoy esta bien, o el texto de aviso si no se
  // actualizo (ver etfStaleness): un solo aviso por seccion, con la fecha.
  const etfStale = etf ? etfStaleness(etf) : null;
  const nf = d.newsflow;
  const rpDist = realizedDistance(d.price, oc.realizedPrice);
  const faltan = d.missing_sources ?? [];
  const hora = new Date(d.generated_at).toLocaleTimeString('es-AR', { hour: '2-digit', minute: '2-digit' });
  const contexto = [
    `Informe del ${d.date_art} · generado ${hora}`,
    faltan.length
      ? `${faltan.length} fuente${faltan.length > 1 ? 's' : ''} sin dato: ${faltan.map((k) => SOURCE_NAMES[k] ?? k).join(', ')}`
      : 'todas las fuentes al día',
    'Contexto de mercado, no una recomendación ni una predicción',
  ].join(' · ');
  const tonoVar = (v) => (v == null ? undefined : v >= 0 ? 'pos' : 'neg');
  const flecha = (v) => (v == null ? null : `${v >= 0 ? '▲' : '▼'} ${pct(v, 2)}`);

  return (
    <div className="space-y-4">
      <InformeHero
        regimen={{ status: d.regime?.regime, note: d.regime?.note }}
        miradas={queMirar(d)}
        contexto={contexto}
      />

      <div className="lt-informe-cuerpo">
        <Seccion titulo="Precio y derivados" indice={1}>
          <Metricas>
            <Metrica rotulo="BTC / USD" valor={d.price != null ? `$${num(d.price)}` : null} ayuda={GLOSARIO.price}
              nota={d.chg24h != null ? `${flecha(d.chg24h)} en 24 h` : null} tono={tonoVar(d.chg24h)} />
            <Metrica rotulo="Open interest" valor={d.funding?.oiBtc != null ? num(d.funding.oiBtc) : null} unidad="BTC" ayuda={GLOSARIO.oi} />
            <Metrica rotulo="Funding" valor={d.funding?.fundingPct != null ? `${num(d.funding.fundingPct, 4)}%` : null}
              nota={fundingReading(d.funding?.fundingPct)} ayuda={GLOSARIO.funding} />
            <Metrica rotulo="Long/short" valor={d.long_short?.ratio != null ? num(d.long_short.ratio, 2) : null} ayuda={GLOSARIO.ls} />
            <Metrica rotulo="DVOL" valor={dv.dvol != null ? num(dv.dvol, 1) : null} nota={dvolReading(dv.dvol)} ayuda={GLOSARIO.dvol} />
            <Metrica rotulo="Put/Call" valor={dv.putCall != null ? num(dv.putCall, 2) : null} nota={putCallReading(dv.putCall)} ayuda={GLOSARIO.putCall} />
            <Metrica rotulo="Volumen spot 24 h" valor={d.spot_volume?.volume24h != null ? num(d.spot_volume.volume24h) : null} unidad="BTC" ayuda={GLOSARIO.spotVol}
              nota={d.spot_volume?.volume24h != null && d.spot_volume?.volume30d != null
                ? (d.spot_volume.volume24h > d.spot_volume.volume30d / 30 ? 'sobre el promedio de 30 días' : 'bajo el promedio de 30 días')
                : null} />
          </Metricas>
        </Seccion>

        <div className="lt-seccion-doble">
          <Seccion titulo="Macro" indice={2}>
            <Metricas>
              <Metrica rotulo="Liquidez neta Fed" valor={nl ? `$${num(nl.value_t, 2)}` : null} unidad={nl ? 'T' : null} ayuda={GLOSARIO.netLiq}
                nota={nl ? (nl.direction === 'expandiendo' ? '▲ expandiendo' : nl.direction === 'contrayendo' ? '▼ contrayendo' : '≈ estable') : 'sin dato'} />
              <Metrica rotulo="UST 10Y" valor={d.macro?.us10y != null ? num(d.macro.us10y, 2) : null} unidad={d.macro?.us10y != null ? '%' : null}
                nota={us10yReading(d.macro?.us10y)} ayuda={GLOSARIO.us10y} />
              <Metrica rotulo="DXY (proxy Fed)" valor={d.macro?.dxyProxy != null ? num(d.macro.dxyProxy, 1) : null} ayuda={GLOSARIO.dxy} />
              {d.cot && (
                <Metrica rotulo="COT CME · fondos apalancados" valor={num(d.cot.net)} unidad="contratos" ayuda={GLOSARIO.cot}
                  nota={`${d.cot.net > 0 ? 'netos comprados' : 'netos vendidos'} · dato al ${d.cot.report_date}`} />
              )}
            </Metricas>
            {nl?.as_of && <p className="lt-seccion__pie">Dato al {nl.as_of}: WALCL/TGA es semanal y RRP diario, manda el más viejo.</p>}
            {nl && !nl.sane && <p className="lt-seccion__aviso" role="note">Revisar unidades de la liquidez neta.</p>}
          </Seccion>

          <Seccion titulo="Ciclo on-chain" indice={3}>
            <Metricas>
              <Metrica rotulo="MVRV-Z" valor={oc.mvrvZ != null ? num(oc.mvrvZ, 2) : null} nota={mvrvReading(oc.mvrvZ)} ayuda={GLOSARIO.mvrv} />
              <Metrica rotulo="NUPL" valor={oc.nupl != null ? num(oc.nupl, 2) : null} nota={nuplPhase(oc.nupl)} ayuda={GLOSARIO.nupl} />
              <Metrica rotulo="Realized price" valor={oc.realizedPrice ? `$${num(oc.realizedPrice)}` : null} ayuda={GLOSARIO.realized}
                nota={rpDist != null ? `${pct(rpDist, 1)} ${rpDist >= 0 ? 'sobre' : 'bajo'} el piso` : null} />
            </Metricas>
            {oc.manual && <p className="lt-seccion__aviso" role="note">Realized price cargado a mano, no automático.</p>}
          </Seccion>
        </div>

        <Seccion titulo="Flujos y sentimiento" indice={4}
          aviso={etfStale ? `ETF: ${etfStale}.` : null}>
          <Metricas>
            <Metrica rotulo={etfStale ? 'ETF spot, último dato' : 'ETF spot, hoy'} vieja={!!etfStale} ayuda={GLOSARIO.etfDaily}
              valor={etf ? dinero(etf.daily_net_inflow_usd / 1e6, 1) : null} unidad={etf ? 'M' : null}
              tono={etf ? tonoVar(etf.daily_net_inflow_usd) : undefined} />
            <Metrica rotulo="ETF spot, semana" vieja={!!etfStale} ayuda={GLOSARIO.etfWeek}
              valor={etf ? dinero(etf.weekly_net_inflow_usd / 1e6, 1) : null} unidad={etf ? 'M' : null}
              nota={etf ? `${etf.positive_days_last7}/7 ruedas positivas · ${etf.sostenido ? 'sostenido' : 'no sostenido'}` : null} />
            <Metrica rotulo="AUM total ETF" vieja={!!etfStale} ayuda={GLOSARIO.aum}
              valor={etf ? `$${num(etf.total_net_assets_usd / 1e9, 2)}` : null} unidad={etf ? 'B' : null}
              nota={etf ? `dato al ${etf.date}` : null} />
            <Metrica rotulo="Miedo y codicia" valor={fg.value != null ? String(fg.value) : null} ayuda={GLOSARIO.fng}
              nota={fngReading(fg.value)} serie={(d.fng_history ?? []).slice(-40)} />
          </Metricas>

          {(d.etf_history?.length > 1 || d.fng_history?.length > 1) && (
            <div className="lt-graficos-par">
              {d.etf_history?.length > 1 && (
                <BloqueGrafico titulo="Flujo diario ETF spot BTC" rango={`${d.etf_history[0].date} → ${d.etf_history.at(-1).date}`}>
                  <BarSeriesChart data={d.etf_history} valueKey="net_inflow_usd"
                    format={(v) => `${dinero(v / 1e6, 1)} M`} />
                </BloqueGrafico>
              )}
              {d.fng_history?.length > 1 && (
                <BloqueGrafico titulo="Índice miedo y codicia" rango={`${d.fng_history[0].date} → ${d.fng_history.at(-1).date}`}
                  leyenda={[['#ff5252', 'Miedo extremo'], ['#ffb300', 'Miedo'], ['#8a97ab', 'Neutral'], ['#00e676', 'Codicia']]}>
                  <ZoneLineChart data={d.fng_history} />
                </BloqueGrafico>
              )}
            </div>
          )}
        </Seccion>

        {nf?.items?.length > 0 && (
          <Seccion titulo={`Noticias de las últimas 24 h · balance ${String(nf.balance ?? '').toLowerCase()}`} indice={5}
            aviso={nf.tension_ejecutivo_fed ? 'Tensión entre el Ejecutivo y la Fed.' : null}>
            <ul className="lt-news">
              {nf.items.map((it, i) => {
                const t = toneForStatus(it.tag);
                return (
                  <li key={i}>
                    <span className={`lt-news__tag${t === 'bear' ? ' lt-news__tag--neg' : t === 'bull' ? ' lt-news__tag--pos' : ''}`}>{it.tag}</span>
                    <span>
                      <strong>{it.figure}:</strong>{' '}
                      {it.link
                        ? <a href={it.link} target="_blank" rel="noopener noreferrer">{it.headline_es || it.headline}</a>
                        : (it.headline_es || it.headline)}{' '}
                      <span className="lt-news__fuente">({it.source})</span>
                    </span>
                  </li>
                );
              })}
            </ul>
            <p className="lt-seccion__pie">
              {nf.balance_single_figure ? 'El balance se apoya en una sola voz. ' : ''}{GLOSARIO.newsflow}
            </p>
          </Seccion>
        )}
      </div>
    </div>
  );
}

export default function InformePage() {
  return (
    <AppShell title="Informe diario" activeHref="/contexto/">
      <InformeContent />
    </AppShell>
  );
}
