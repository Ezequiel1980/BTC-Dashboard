import { useEffect, useState } from 'react';
import AppShell, { Card } from '../components/shell/AppShell.jsx';
import KpiCard, { KpiGrid } from '../components/ui/KpiCard.jsx';
import Badge, { StatusBadge, toneForStatus } from '../components/ui/Badge.jsx';
import Icon from '../components/ui/Icon.jsx';
import BarSeriesChart from '../components/charts/BarSeriesChart.jsx';
import ZoneLineChart from '../components/charts/ZoneLineChart.jsx';
import { useMarketSync } from '../hooks/useMarketSync.js';
import {
  fmt, pct, nuplPhase, fundingReading, mvrvReading, dvolReading, putCallReading,
  fngReading, us10yReading, chgReading, realizedDistance, etfStaleness, GLOSARIO, SOURCE_NAMES, sourceOk,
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
        const r = await fetch('/api/informe.json', { cache: 'no-store' });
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

  if (loading && !d) {
    return <p className="p-8 text-center text-xs text-dim">cargando…</p>;
  }
  if (!d) {
    return (
      <>
        <Card title="Error"><p className="text-xs text-bear">No se pudo cargar data.json ({err}). El cron corre cada hora.</p></Card>
      </>
    );
  }

  const oc = d.onchain ?? {};
  const dv = d.derivs ?? {};
  const fg = d.fng ?? {};
  const nl = d.net_liquidity;
  const etf = d.etf_flows;
  // null si el dato de hoy esta bien, o el texto de aviso si no se
  // actualizo. Ver el comentario de etfStaleness: esto es lo que hizo que
  // 14 dias de un bloqueo de Cloudflare pasaran desapercibidos, porque el
  // rotulo decia "hoy" sin mirar la fecha real del dato.
  const etfStale = etf ? etfStaleness(etf) : null;
  const nf = d.newsflow;
  const rpDist = realizedDistance(d.price, oc.realizedPrice);

  return (
    <>
      <div className="space-y-4">
        <div className="flex flex-wrap items-center gap-3">
          <span className="text-[11px] text-faint">
            Informe del {d.date_art} · generado{' '}
            {new Date(d.generated_at).toLocaleTimeString('es-AR', { hour: '2-digit', minute: '2-digit' })}
          </span>
          {d.degraded && (
            <Badge tone="bear" className="gap-1">
              <Icon name="warning" className="h-3 w-3" /> DEGRADADO — {(d.missing_sources ?? []).length} fuente(s) sin dato
            </Badge>
          )}
        </div>

        {/* ── Veredicto arriba: es lo que se busca primero ── */}
        <div className="grid gap-4 lg:grid-cols-2">
          <Card icon="regime" title="Régimen">
            <StatusBadge status={d.regime?.regime} size="lg" />
            <p className="mt-3 text-[11.3px] leading-relaxed text-dim">{d.regime?.note}</p>
          </Card>
          <Card icon="gamma" title="Tesis ($40k–$50k piso)">
            <StatusBadge status={d.tesis?.status} size="lg" />
            <p className="mt-3 text-[11.3px] leading-relaxed text-dim">{d.tesis?.note}</p>
            {d.tesis?.newsflow_note && (
              <p className="mt-2 flex items-start gap-1.5 text-[11.3px] leading-relaxed text-warn">
                <Icon name="megaphone" className="mt-0.5 h-3.5 w-3.5 shrink-0" /> {d.tesis.newsflow_note}
              </p>
            )}
          </Card>
        </div>

        <Card icon="price" title="Precio y derivados">
          <KpiGrid>
            <KpiCard label="BTC / USD" value={`$${fmt(d.price)}`} delta={d.chg24h} info={GLOSARIO.price}
              status={chgReading(d.chg24h)} statusTone="muted" />
            <KpiCard label="Open Interest" value={fmt(d.funding?.oiBtc)} unit="BTC" info={GLOSARIO.oi} />
            <KpiCard label="Funding" value={d.funding?.fundingPct != null ? `${d.funding.fundingPct.toFixed(4)}%` : '—'}
              delta={fundingReading(d.funding?.fundingPct)} info={GLOSARIO.funding} />
            <KpiCard label="L/S Ratio" value={d.long_short?.ratio?.toFixed(2) ?? '—'} info={GLOSARIO.ls} />
            <KpiCard label="DVOL" value={dv.dvol?.toFixed(1) ?? '—'} delta={dvolReading(dv.dvol)} info={GLOSARIO.dvol} />
            <KpiCard label="Put/Call" value={dv.putCall?.toFixed(2) ?? '—'} delta={putCallReading(dv.putCall)} info={GLOSARIO.putCall} />
            <KpiCard label="Vol. spot 24h" value={fmt(d.spot_volume?.volume24h)} unit="BTC" info={GLOSARIO.spotVol}
              delta={d.spot_volume?.volume24h != null && d.spot_volume?.volume30d != null
                ? (d.spot_volume.volume24h > d.spot_volume.volume30d / 30 ? 'sobre el promedio 30d' : 'bajo el promedio 30d')
                : null} />
          </KpiGrid>
        </Card>

        <Card icon="macro" title="Macro">
          <KpiGrid>
            <KpiCard label="Liquidez Neta Fed" value={nl ? `$${fmt(nl.value_t, 2)}` : '—'} unit={nl ? 'T' : null}
              empty={!nl} info={GLOSARIO.netLiq}
              delta={nl ? (nl.direction === 'expandiendo' ? '↑ expandiendo' : nl.direction === 'contrayendo' ? '↓ contrayendo' : '≈ estable') : 'sin dato'}
              status={nl && !nl.sane ? 'revisar unidades' : null} statusTone="bear" />
            <KpiCard label="UST 10Y" value={d.macro?.us10y?.toFixed(2) ?? '—'} unit={d.macro?.us10y != null ? '%' : null}
              delta={us10yReading(d.macro?.us10y)} info={GLOSARIO.us10y} />
            <KpiCard label="DXY (proxy Fed)" value={d.macro?.dxyProxy?.toFixed(1) ?? '—'} info={GLOSARIO.dxy} />
          </KpiGrid>
          {nl?.as_of && (
            <p className="mt-3 text-[10.5px] text-faint">
              Dato al {nl.as_of} — WALCL/TGA es semanal y RRP diario: manda el más viejo.
            </p>
          )}
        </Card>

        <Card icon="onchain" title="Ciclo on-chain">
          <KpiGrid>
            <KpiCard label="MVRV-Z" value={oc.mvrvZ?.toFixed(2) ?? '—'} delta={mvrvReading(oc.mvrvZ)} info={GLOSARIO.mvrv} />
            <KpiCard label="NUPL" value={oc.nupl?.toFixed(2) ?? '—'} delta={nuplPhase(oc.nupl)} info={GLOSARIO.nupl} />
            <KpiCard label="Realized Price" value={oc.realizedPrice ? `$${fmt(oc.realizedPrice)}` : '—'}
              info={GLOSARIO.realized}
              delta={rpDist != null ? `${pct(rpDist, 1)} ${rpDist >= 0 ? 'sobre' : 'bajo'} el piso` : null}
              status={oc.manual ? 'valor manual' : null} statusTone="warn" />
          </KpiGrid>
        </Card>

        <Card icon="flows" title="Flujos y sentimiento">
          <KpiGrid>
            <KpiCard label={etfStale ? 'ETF spot, último dato' : 'ETF spot, hoy'}
              empty={!etf} info={GLOSARIO.etfDaily}
              value={etf ? `${etf.daily_net_inflow_usd >= 0 ? '+' : ''}$${fmt(etf.daily_net_inflow_usd / 1e6, 1)}` : '—'}
              unit={etf ? 'M' : null}
              delta={etfStale}
              status={etfStale ? 'sin actualizar' : null} statusTone="warn" />
            <KpiCard label="ETF spot, semana" empty={!etf} info={GLOSARIO.etfWeek}
              value={etf ? `${etf.weekly_net_inflow_usd >= 0 ? '+' : ''}$${fmt(etf.weekly_net_inflow_usd / 1e6, 1)}` : '—'}
              unit={etf ? 'M' : null}
              delta={etf ? `${etf.positive_days_last7}/7 ruedas positivas` : null}
              status={etfStale ? 'sin actualizar' : (etf ? (etf.sostenido ? 'sostenido' : 'no sostenido') : null)}
              statusTone={etfStale ? 'warn' : (etf?.sostenido ? 'bull' : 'warn')} />
            <KpiCard label="AUM total ETF" empty={!etf} info={GLOSARIO.aum}
              value={etf ? `$${fmt(etf.total_net_assets_usd / 1e9, 2)}` : '—'} unit={etf ? 'B' : null}
              delta={etf ? `dato al ${etf.date}` : null}
              status={etfStale ? 'sin actualizar' : null} statusTone="warn" />
            <KpiCard label="Fear & Greed" value={fg.value ?? '—'} delta={fngReading(fg.value)} info={GLOSARIO.fng}
              status={fg.label} statusTone="muted"
              spark={(d.fng_history ?? []).slice(-40)} sparkTone="warn" />
          </KpiGrid>

          {d.etf_history?.length > 1 && (
            <ChartBlock
              title="Flujo diario ETF spot BTC"
              range={`${d.etf_history[0].date} → ${d.etf_history.at(-1).date}`}
            >
              <BarSeriesChart data={d.etf_history} valueKey="net_inflow_usd"
                format={(v) => `${v >= 0 ? '+' : ''}$${(v / 1e6).toFixed(1)}M`} />
            </ChartBlock>
          )}

          {d.fng_history?.length > 1 && (
            <ChartBlock
              title="Índice Miedo & Codicia"
              range={`${d.fng_history[0].date} → ${d.fng_history.at(-1).date}`}
              legend={[['#ff5252', 'Miedo extremo'], ['#ffb300', 'Miedo'], ['#8a97ab', 'Neutral'], ['#00e676', 'Codicia']]}
            >
              <ZoneLineChart data={d.fng_history} />
            </ChartBlock>
          )}
        </Card>

        {d.cot && (
          <Card icon="macro" title="COT CME (semanal, sólo lunes)">
            <KpiGrid>
              <KpiCard label="Leveraged funds, neto" value={fmt(d.cot.net)} unit="contratos" info={GLOSARIO.cot}
                delta={d.cot.change_weekly} deltaSuffix="" status={d.cot.net > 0 ? 'netos comprados' : 'netos vendidos'}
                statusTone={d.cot.net > 0 ? 'bull' : 'bear'} />
            </KpiGrid>
            <p className="mt-3 text-[10.5px] text-faint">Dato al {d.cot.report_date}.</p>
          </Card>
        )}

        {nf?.items?.length > 0 && (
          <Card
            icon="megaphone"
            title="Newsflow (24h)"
            actions={
              <>
                <Badge tone={toneForStatus(nf.balance)}>{nf.balance}</Badge>
                {nf.balance_single_figure && <Badge tone="warn">una sola voz</Badge>}
                {nf.tension_ejecutivo_fed && (
                  <Badge tone="bear" className="gap-1">
                    <Icon name="warning" className="h-3 w-3" /> tensión Ejecutivo-Fed
                  </Badge>
                )}
              </>
            }
          >
            <div className="space-y-2.5">
              {nf.items.map((it, i) => (
                <div key={i} className="flex flex-wrap items-baseline gap-2 text-[11.5px] leading-relaxed">
                  <Badge tone={toneForStatus(it.tag)}>{it.tag}</Badge>
                  <span className="font-semibold text-txt">{it.figure}:</span>
                  {it.link ? (
                    <a href={it.link} target="_blank" rel="noopener noreferrer"
                      className="border-b border-dotted border-faint text-txt hover:border-info hover:text-info">
                      {it.headline_es || it.headline}
                    </a>
                  ) : (
                    <span>{it.headline_es || it.headline}</span>
                  )}
                  <span className="text-[10.5px] text-faint">({it.source})</span>
                </div>
              ))}
            </div>
            <p className="mt-4 border-t border-line-soft pt-3 text-[11px] text-dim">{GLOSARIO.newsflow}</p>
          </Card>
        )}

        <Card title="Fuentes">
          <div className="flex flex-wrap gap-x-3 gap-y-1 text-[10.5px] text-faint">
            {Object.entries(d.sources ?? {}).map(([k, v]) => (
              <span key={k} className="inline-flex items-center gap-1">
                {SOURCE_NAMES[k] ?? k}
                <Icon name={sourceOk(v) ? 'check' : 'x'} className={`h-3 w-3 ${sourceOk(v) ? 'text-bull' : 'text-bear'}`} />
              </span>
            ))}
          </div>
          {d.missing_sources?.length > 0 && (
            <div className="mt-2 flex flex-wrap gap-1.5">
              {d.missing_sources.map((k) => (
                <Badge key={k} tone="bear">{SOURCE_NAMES[k] ?? k}: sin dato</Badge>
              ))}
            </div>
          )}
        </Card>
      </div>
    </>
  );
}

function ChartBlock({ title, range, legend, children }) {
  return (
    <div className="mt-4">
      <div className="mb-1.5 flex justify-between text-[10px] uppercase tracking-wider text-faint">
        <span>{title}</span>
        <span>{range}</span>
      </div>
      {children}
      {legend && (
        <div className="mt-1.5 flex flex-wrap gap-3 text-[10px] text-faint">
          {legend.map(([color, label]) => (
            <span key={label} className="inline-flex items-center gap-1.5">
              <i className="inline-block h-2 w-2 rounded-sm" style={{ background: color }} />
              {label}
            </span>
          ))}
        </div>
      )}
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
