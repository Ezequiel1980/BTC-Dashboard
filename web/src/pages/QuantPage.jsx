import { useCallback, useEffect, useMemo, useState } from 'react';
import AppShell, { Card } from '../components/shell/AppShell.jsx';
import KpiCard, { KpiGrid } from '../components/ui/KpiCard.jsx';
import Badge from '../components/ui/Badge.jsx';
import Icon from '../components/ui/Icon.jsx';
import { useMarketSync } from '../hooks/useMarketSync.js';
import { evaluar } from '../lib/signalScorecard.js';

const POLL_MS = 5 * 60 * 1000;

/** nginx proxea /api/hl/* al servicio de Hyperliquid en 127.0.0.1:8088. */
const API = '/api/hl';
/** nginx proxea /api/hlpaper/* al simulador en 127.0.0.1:8089. */
const PAPER_API = '/api/hlpaper';

const GLOSARIO = {
  score:
    'Divergence score de Hyperliquid: compara el funding y el open interest de cada activo contra su propia media de 7 días. Positivo = funding anormalmente alto para su norma, o sea longs pagando de más (lectura contraria: bajista). Negativo = shorts amontonados. Está SIN CALIBRAR: nadie midió todavía si predice algo — para eso existe justamente esta tabla.',
  forward:
    'Qué hizo el precio 1, 4 y 24 horas después de cada score. Es la materia prima para responder "¿el score sirve?", pero todavía NO es el backtest: falta comparar contra la tasa base (qué habría dado el azar) y medir significancia.',
  estados:
    'Una celda sin número no siempre significa lo mismo. "pending" = el horizonte todavía no transcurrió, se resuelve solo con el tiempo. "missing" = el horizonte ya pasó pero no hay snapshot (el colector estuvo caído esa hora), no se resuelve nunca. Ninguno de los dos es 0: un 0 sería un retorno real.',
  historia:
    'El score necesita 24 ciclos horarios de historia antes de emitirse, y cada horizonte necesita su propio tiempo para resolverse. La tabla se llena sola: primero aparecen filas, después las columnas de izquierda a derecha.',
  paper:
    'Simulación de trades sin dinero real ni claves de ningún tipo: entra contrario al score cuando |score| ≥ 0.6 y sale a las +4h, el mismo horizonte que la tabla de arriba. Sirve para juntar evidencia de si la señal tiene algún valor antes de arriesgar plata real — no es, ni pretende ser, una cuenta operando.',
  relativo:
    'El retorno de la posición menos la mediana de lo que hizo el mercado líquido en la misma ventana. El PnL crudo mezcla dos cosas: si elegimos bien y hacia dónde fue el mercado. Con pocos días de historia el segundo domina — en la v1, el 82% de las entradas fueron short y el mercado bajó, así que el PnL se veía bien sin que el score aportara nada. Esta columna descuenta eso.',
  significancia:
    'Test de permutación: se barajan los scores entre los activos DE CADA CICLO y se recalcula el resultado, miles de veces. Eso preserva exactamente la deriva del mercado y la correlación entre activos, así que lo único a prueba es si el score eligió bien qué activo y en qué dirección. El p-valor es la probabilidad de ver un resultado así de extremo si el score no sirviera para nada.',
};

const fmtPct = (v) => `${v >= 0 ? '+' : ''}${v.toFixed(2)}%`;
/** Precisión adaptada al orden de magnitud: BTC no necesita 6 decimales y un
 * altcoin de $0.014 los necesita para no verse como "$0.00". */
const fmtVol = (v) =>
  v == null
    ? '—'
    : v >= 1e9
      ? `$${(v / 1e9).toFixed(1)}B`
      : v >= 1e6
        ? `$${(v / 1e6).toFixed(0)}M`
        : v >= 1e3
          ? `$${(v / 1e3).toFixed(0)}K`
          : `$${v.toFixed(0)}`;
const fmtPrice = (v) => {
  if (v == null) return '—';
  if (v >= 100) return `$${v.toFixed(2)}`;
  if (v >= 1) return `$${v.toFixed(3)}`;
  return `$${v.toFixed(6)}`;
};

export default function QuantPage() {
  useMarketSync();
  const [data, setData] = useState(null);
  const [health, setHealth] = useState(null);
  const [err, setErr] = useState(null);
  const [loading, setLoading] = useState(true);
  const [coin, setCoin] = useState('');
  // El filtro de volumen se aplica en el navegador, no en el endpoint: así se
  // puede ver de un vistazo cuántas filas quedan afuera ("mostrando X de Y")
  // en vez de que la tabla esconda datos en silencio.
  const [minVol, setMinVol] = useState(0);
  const [paper, setPaper] = useState(null);
  const [paperPositions, setPaperPositions] = useState(null);
  const [sig, setSig] = useState(null);

  const load = useCallback(async () => {
    try {
      const qs = coin ? `?limit=200&coin=${encodeURIComponent(coin)}` : '?limit=200';
      const [fr, hl] = await Promise.all([
        fetch(`${API}/forward-returns${qs}`).then((r) => {
          if (!r.ok) throw new Error(`HTTP ${r.status}`);
          return r.json();
        }),
        fetch(`${API}/health`).then((r) => (r.ok ? r.json() : null)).catch(() => null),
      ]);
      setData(fr);
      setHealth(hl);
      setErr(null);
    } catch (e) {
      setErr(e.message);
    } finally {
      setLoading(false);
    }

    // El simulador de paper trading es un servicio aparte: si está caído no
    // tiene que tirar abajo la tabla de retorno forward, que sí cargó arriba.
    try {
      const [summary, positions, significance] = await Promise.all([
        fetch(`${PAPER_API}/summary`).then((r) => (r.ok ? r.json() : null)),
        fetch(`${PAPER_API}/positions?limit=300`).then((r) => (r.ok ? r.json() : null)),
        fetch(`${PAPER_API}/significance`).then((r) => (r.ok ? r.json() : null)).catch(() => null),
      ]);
      setPaper(summary);
      setPaperPositions(positions?.positions ?? []);
      setSig(significance);
    } catch {
      setPaper(null);
      setPaperPositions(null);
      setSig(null);
    }
  }, [coin]);

  useEffect(() => {
    load();
    const id = window.setInterval(load, POLL_MS);
    return () => window.clearInterval(id);
  }, [load]);

  const shell = (children) => (
    <AppShell title="Quant · Retorno forward" activeHref="/quant/">
      {children}
    </AppShell>
  );

  if (loading && !data) {
    return shell(<p className="p-8 text-center text-xs text-dim">cargando…</p>);
  }

  if (err && !data) {
    return shell(
      <Card icon="gamma" title="Error">
        <p className="text-xs text-bear">
          No se pudo consultar el servicio de Hyperliquid ({err}).
        </p>
        <p className="mt-2 text-[11px] text-faint">
          Corre en un contenedor aparte. Verificá con:{' '}
          <code className="rounded bg-surface-3 px-1.5 py-0.5">docker ps | grep hyperliquid</code>
        </p>
      </Card>
    );
  }

  const cycles = health?.snapshots?.cycles ?? 0;
  const needed = data?.min_samples ?? 24;
  const pct = Math.min(100, Math.round((cycles / 168) * 100));
  const coins = [...new Set((data?.rows ?? []).map((r) => r.coin))].sort();
  const visibleRows = (data?.rows ?? []).filter((r) => (r.day_ntl_vlm ?? 0) >= minVol);

  return shell(
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <span className="text-[11px] text-faint">
          {data?.now ? `Evaluado a las ${data.now} UTC` : ''}
        </span>
        <Badge tone="warn">paso 1 · sin calibrar</Badge>
      </div>

      <Card
        icon="price"
        title="Paper trading"
        actions={<Badge tone="warn">simulado · sin dinero real</Badge>}
      >
        {!paper ? (
          <p className="p-4 text-center text-xs text-dim">
            No se pudo consultar el simulador. Corre en un contenedor aparte —{' '}
            <code className="rounded bg-surface-3 px-1.5 py-0.5">docker ps | grep hyperliquid-paper-trader</code>
          </p>
        ) : paper.n_open === 0 && paper.n_closed === 0 ? (
          <div className="py-8 text-center">
            <p className="text-[12.5px] font-semibold text-dim">Todavía no se abrió ninguna posición simulada</p>
            <p className="mx-auto mt-2 max-w-[62ch] text-[11.3px] leading-relaxed text-faint">
              Se abre sola apenas algún activo cruza |score| ≥ 0.6 con historia suficiente. Puede tardar
              un rato — no hay nada que arreglar.
            </p>
          </div>
        ) : (
          <>
            <KpiGrid>
              <KpiCard label="Abiertas" value={paper.n_open} info={GLOSARIO.paper} />
              <KpiCard label="Cerradas" value={paper.n_closed} info={GLOSARIO.paper} />
              <KpiCard
                label="PnL no realizado (abiertas)"
                value={paper.open_unrealized_pnl_usd == null ? '—' : `${paper.open_unrealized_pnl_usd >= 0 ? '+' : ''}$${paper.open_unrealized_pnl_usd.toFixed(2)}`}
                empty={paper.n_open === 0}
                info="Valuado al precio actual de cada activo. Cambia en cada consulta — no es un resultado final hasta que la posición cierre a las +4h."
              />
              <KpiCard
                label="PnL realizado (cerradas)"
                value={paper.total_pnl_usd == null ? '—' : `${paper.total_pnl_usd >= 0 ? '+' : ''}$${paper.total_pnl_usd.toFixed(2)}`}
                empty={paper.n_closed === 0}
              />
              <KpiCard
                label="Retorno vs mercado"
                value={
                  paper.avg_market_relative_pnl_pct == null
                    ? '—'
                    : fmtPct(paper.avg_market_relative_pnl_pct)
                }
                empty={paper.avg_market_relative_pnl_pct == null}
                info={GLOSARIO.relativo}
              />
              <KpiCard
                label="Win rate"
                value={paper.win_rate_pct == null ? '—' : `${paper.win_rate_pct.toFixed(0)}%`}
                empty={paper.win_rate_pct == null}
                delta={paper.avg_pnl_pct == null ? null : paper.avg_pnl_pct}
                deltaSuffix=" pnl prom."
              />
              <KpiCard
                label="Sin dato (colector caído)"
                value={paper.n_expired_missing_price}
                empty={paper.n_expired_missing_price === 0}
              />
            </KpiGrid>

            {paperPositions?.length > 0 && (
              <>
                <p className="mt-3 text-[10px] text-faint">
                  Mostrando {paperPositions.length} de{' '}
                  {paper.n_open + paper.n_closed + paper.n_expired_missing_price} — más reciente primero,
                  con scroll.
                </p>
                <div className="mt-1.5 max-h-[420px] overflow-y-auto overflow-x-auto rounded-lg border border-line-soft">
                <table className="w-full text-[11.5px]">
                  <thead className="sticky top-0 z-10 bg-surface-2">
                    <tr className="text-[9.5px] uppercase tracking-wider text-faint">
                      <th className="px-2 pb-2 pt-2 text-left font-semibold">Activo</th>
                      <th className="px-2 pb-2 pt-2 text-left font-semibold">Lado</th>
                      <th className="px-2 pb-2 pt-2 text-left font-semibold">Entrada (UTC)</th>
                      <th className="px-2 pb-2 pt-2 text-right font-semibold">Precio entrada</th>
                      <th className="px-2 pb-2 pt-2 text-right font-semibold">Score</th>
                      <th className="px-2 pb-2 pt-2 text-left font-semibold">Estado</th>
                      <th className="px-2 pb-2 pt-2 text-right font-semibold">Precio salida / actual</th>
                      <th className="px-2 pb-2 pt-2 text-right font-semibold">PnL</th>
                      <th className="px-2 pb-2 pt-2 text-right font-semibold">PnL %</th>
                    </tr>
                  </thead>
                  <tbody>
                    {paperPositions.map((p) => (
                      <tr key={p.id} className="border-t border-line-soft hover:bg-surface-3">
                        <td className="px-2 py-1.5 font-semibold text-txt">{p.coin}</td>
                        <td className={`px-2 py-1.5 ${p.direction === 'long' ? 'text-bull' : 'text-bear'}`}>
                          {p.direction}
                        </td>
                        <td className="tabular px-2 py-1.5 text-faint">{p.entry_ts}</td>
                        <td className="tabular px-2 py-1.5 text-right text-dim">{fmtPrice(p.entry_price)}</td>
                        <td
                          className={`tabular px-2 py-1.5 text-right ${
                            p.entry_score > 0 ? 'text-bear' : p.entry_score < 0 ? 'text-bull' : 'text-dim'
                          }`}
                          title="Positivo = longs amontonados (bajista, se abrió corto). Negativo = shorts amontonados (alcista, se abrió largo)."
                        >
                          {p.entry_score.toFixed(3)}
                        </td>
                        <td className="px-2 py-1.5">
                          <Badge
                            tone={p.status === 'open' ? 'info' : p.status === 'expired_missing_price' ? 'warn' : 'muted'}
                            size="sm"
                          >
                            {p.status === 'open' ? 'abierta' : p.status === 'expired_missing_price' ? 'sin dato' : 'cerrada'}
                          </Badge>
                        </td>
                        <td className="tabular px-2 py-1.5 text-right text-dim">
                          {fmtPrice(p.status === 'open' ? p.mark_px : p.exit_price)}
                        </td>
                        <PnlCell position={p} />
                      </tr>
                    ))}
                  </tbody>
                </table>
                </div>
              </>
            )}
          </>
        )}
      </Card>

      {sig && <SignificanceCard sig={sig} />}

      <Card icon="gamma" title="Estado de la recolección">
        <KpiGrid>
          <KpiCard
            label="Ciclos de historia"
            value={cycles}
            info={GLOSARIO.historia}
            delta={`${pct}% de los 7 días`}
          />
          <KpiCard
            label="Snapshots evaluables"
            value={data?.count ?? 0}
            info={GLOSARIO.forward}
            delta={data?.count ? null : `hacen falta ${needed} ciclos`}
            empty={!data?.count}
          />
          {(data?.horizons ?? []).map((h) => {
            const t = data.tally[`h${h}`] ?? { ok: 0, pending: 0, missing: 0 };
            return (
              <KpiCard
                key={h}
                label={`Horizonte +${h}h`}
                value={t.ok}
                unit="resueltos"
                empty={!t.ok && !t.pending && !t.missing}
                info={GLOSARIO.estados}
                delta={`${t.pending} pending · ${t.missing} missing`}
                status={t.missing > 0 ? `${t.missing} sin dato` : null}
                statusTone="warn"
              />
            );
          })}
        </KpiGrid>
      </Card>

      <Card
        icon="price"
        title="Retorno forward por snapshot"
        actions={
          <div className="flex flex-wrap gap-2">
            <select
              value={minVol}
              onChange={(e) => setMinVol(Number(e.target.value))}
              className="rounded-md border border-line bg-surface-2 px-2 py-1 text-[11px] text-dim focus:border-info focus:outline-none"
              title="En activos ilíquidos el z-score del funding mide ruido: su desvío de referencia es diminuto, así que un score extremo ahí no significa lo mismo que en BTC."
            >
              <option value={0}>todo volumen</option>
              <option value={1000000}>≥ $1M/día</option>
              <option value={10000000}>≥ $10M/día</option>
              <option value={50000000}>≥ $50M/día</option>
            </select>
            {coins.length > 0 && (
              <select
                value={coin}
                onChange={(e) => setCoin(e.target.value)}
                className="rounded-md border border-line bg-surface-2 px-2 py-1 text-[11px] text-dim focus:border-info focus:outline-none"
              >
                <option value="">todos los activos</option>
                {coins.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
            )}
          </div>
        }
      >
        {!data?.rows?.length ? (
          <EmptyState needed={needed} cycles={cycles} />
        ) : !visibleRows.length ? (
          <p className="py-8 text-center text-[11.5px] text-faint">
            Ningún snapshot supera ese piso de volumen. Los {data.rows.length} que hay son de activos
            más chicos.
          </p>
        ) : (
          <>
            {minVol > 0 && (
              <p className="mb-2 text-[10px] text-faint">
                Mostrando {visibleRows.length} de {data.rows.length} — el resto son de activos por
                debajo del piso de volumen.
              </p>
            )}
            <div className="overflow-x-auto">
              <table className="w-full text-[11.5px]">
                <thead>
                  <tr className="text-[9.5px] uppercase tracking-wider text-faint">
                    <th className="px-2 pb-2 text-left font-semibold">Activo</th>
                    <th className="px-2 pb-2 text-left font-semibold">Timestamp (UTC)</th>
                    <th className="px-2 pb-2 text-right font-semibold">Vol 24h</th>
                    <th className="px-2 pb-2 text-right font-semibold">Score</th>
                    {data.horizons.map((h) => (
                      <th key={h} className="px-2 pb-2 text-right font-semibold">
                        Retorno +{h}h
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {visibleRows.map((r, i) => (
                    <tr key={`${r.coin}-${r.ts}-${i}`} className="border-t border-line-soft hover:bg-surface-3">
                      <td className="tabular px-2 py-1.5 font-semibold text-txt">{r.coin}</td>
                      <td className="tabular px-2 py-1.5 text-faint">{r.ts}</td>
                      <td
                        className={`tabular px-2 py-1.5 text-right ${
                          (r.day_ntl_vlm ?? 0) < 10000000 ? 'text-faint' : 'text-dim'
                        }`}
                        title="Volumen notional de 24h. Por debajo de ~$10M el funding no está bien arbitrado y su z-score mide sobre todo ruido."
                      >
                        {fmtVol(r.day_ntl_vlm)}
                      </td>
                      <td
                        className={`tabular px-2 py-1.5 text-right font-semibold ${
                          r.score > 0 ? 'text-bear' : r.score < 0 ? 'text-bull' : 'text-dim'
                        }`}
                        title="Positivo = longs amontonados (bajista). Negativo = shorts amontonados (alcista)."
                      >
                        {r.score == null ? '—' : r.score.toFixed(3)}
                      </td>
                      {data.horizons.map((h) => (
                        <ReturnCell key={h} cell={r.returns[`h${h}`]} />
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 border-t border-line-soft pt-3 text-[10px] text-faint">
              <span>
                <span className="italic text-faint">pending</span> — el horizonte no transcurrió; se
                resuelve solo
              </span>
              <span>
                <span className="italic text-warn">missing</span> — colector caído esa hora; no se
                resuelve nunca
              </span>
              <span>
                <b className="text-dim">0.00%</b> es un retorno real, no un dato faltante
              </span>
              <span className="ml-auto">tolerancia ±{data.tolerance_min} min</span>
            </div>
          </>
        )}
      </Card>


      <ScorecardScore data={data} />

      <Card icon="regime" title="Cómo leer esto">
        <p className="text-[11.3px] leading-relaxed text-dim">
          Esta tabla existe para responder una sola pregunta:{' '}
          <b className="text-txt">¿el divergence score anticipa movimiento de precio?</b> La tabla
          de arriba la contesta con el mismo marco que el resto del terminal: acierto contra{' '}
          <b className="text-txt">tasa base</b> —qué habría dado mirar el precio sin el score—, con
          el n efectivo y el p-valor al lado. Sin ese contraste, un 60% de aciertos puede ser
          exactamente lo que da el azar.
        </p>
        <p className="mt-2 text-[11.3px] leading-relaxed text-dim">
          Los pesos del score, el umbral de ±0.6 y los horizontes son puntos de partida razonables,{' '}
          <b className="text-txt">no resultados de un backtest</b>. Calibrarlos antes de tener datos
          sería ajustar a ruido.
        </p>
      </Card>
    </div>
  );
}

/**
 * El divergence score contra la tasa base, por horizonte.
 *
 * ACIERTO: el score apunta a una dirección (positivo = suba) y el precio se
 * mueve hacia ese lado en el horizonte.
 *
 * TASA BASE: qué fracción de TODAS las observaciones se movió hacia arriba,
 * sin mirar el score. Es la pregunta que faltaba: si el 56% de las veces el
 * precio sube pase lo que pase, un score que acierta 55% apuntando arriba no
 * aporta nada — está perdiendo contra no hacer nada.
 *
 * La tasa base se calcula sobre los MISMOS datos y se pondera por la mezcla
 * de direcciones del score, para que cada horizonte se mida contra el azar de
 * los lados que el score eligió.
 */
function ScorecardScore({ data }) {
  const porHorizonte = useMemo(() => {
    const filas = data?.rows ?? [];
    if (!filas.length) return [];

    return (data.horizons ?? []).map((h) => {
      const clave = `h${h}`;
      const usables = filas.filter(
        (f) => f.returns?.[clave]?.state === 'ok' && typeof f.returns[clave].pct === 'number'
          && typeof f.score === 'number' && f.score !== 0
      );
      if (!usables.length) return { h, vacio: true };

      // Tasa base: cuántas veces subió el precio, sin mirar el score.
      const subas = usables.filter((f) => f.returns[clave].pct > 0).length;
      const baseSuba = subas / usables.length;

      const eventos = usables.map((f) => {
        const arriba = f.score > 0;
        const subio = f.returns[clave].pct > 0;
        return {
          acierto: arriba === subio,
          direccion: arriba ? 'long' : 'short',
          fecha: String(f.ts ?? '').slice(0, 10),
        };
      });

      // Ponderada por la mezcla de lados: a un score que apunta arriba le
      // corresponde la tasa de subas; a uno que apunta abajo, la de bajas.
      const nLong = eventos.filter((e) => e.direccion === 'long').length;
      const mezcla = nLong / eventos.length;
      const base = baseSuba * mezcla + (1 - baseSuba) * (1 - mezcla);

      return { h, ...evaluar(eventos, base, `${h}h`) };
    });
  }, [data]);

  if (!porHorizonte.length) return null;

  const TONO = { edge_probable: 'bull', sin_edge: 'bear', sin_evidencia: 'muted' };
  const TEXTO = {
    edge_probable: 'EDGE PROBABLE',
    sin_edge: 'SIN EDGE',
    sin_evidencia: 'SIN EVIDENCIA',
  };

  return (
    <Card icon="gamma" title="¿El score supera al azar?">
      <div className="grid gap-2.5 sm:grid-cols-3">
        {porHorizonte.map((r) =>
          r.vacio ? (
            <div key={r.h} className="rounded-xl border border-line-soft bg-surface-2 p-3.5">
              <span className="text-[9.5px] uppercase tracking-wider text-faint">+{r.h}h</span>
              <p className="mt-2 text-xs text-faint">sin datos resueltos</p>
            </div>
          ) : (
            <div key={r.h} className="rounded-xl border border-line-soft bg-surface-2 p-3.5">
              <div className="mb-2 flex items-center justify-between gap-2">
                <span className="text-[9.5px] uppercase tracking-wider text-faint">+{r.h}h</span>
                <Badge tone={TONO[r.veredicto] ?? 'muted'} size="sm">
                  {TEXTO[r.veredicto] ?? r.veredicto}
                </Badge>
              </div>

              <div className="flex items-baseline gap-2">
                <span className="tabular font-display text-[19px] font-bold text-txt">
                  {(r.acierto * 100).toFixed(1)}%
                </span>
                <span className="text-[11px] text-faint">
                  vs {(r.tasa_base * 100).toFixed(1)}% base
                </span>
              </div>

              <p
                className={`mt-0.5 text-[11px] ${r.diferencia > 0 ? 'text-bull' : 'text-bear'}`}
              >
                {r.diferencia > 0 ? '+' : ''}
                {(r.diferencia * 100).toFixed(1)} puntos
              </p>

              <p className="mt-1.5 text-[10px] leading-relaxed text-faint">
                n={r.n} ({r.n_efectivo} independientes)
                {r.p_valor != null && ` · p=${r.p_valor.toFixed(3)}`}
              </p>
            </div>
          )
        )}
      </div>

      <p className="mt-3 text-[11px] leading-relaxed text-faint">
        La tasa base es cuánto habría acertado mirando sólo el precio, sin el score, sobre estas
        mismas observaciones. El n efectivo agrupa los scores del mismo día y dirección: veinte
        señales de una misma tarde comparten el mismo movimiento y no son veinte pruebas.
      </p>
    </Card>
  );
}

/**
 * ¿El resultado se explica por el score o por la deriva del mercado?
 *
 * Los tres veredictos se muestran distinto A PROPÓSITO, con el mismo criterio
 * que los estados de la tabla de retorno forward: "sin muestra" (todavía no se
 * puede afirmar nada) y "sin evidencia" (se midió y no hay señal) son
 * afirmaciones distintas, y mostrarlas igual sería mentir por omisión.
 */
function SignificanceCard({ sig }) {
  const TONE = { significativo: 'bull', sin_evidencia: 'warn', sin_muestra: 'muted' };
  const LABEL = {
    significativo: 'significativo',
    sin_evidencia: 'sin evidencia',
    sin_muestra: 'sin muestra suficiente',
  };

  const Block = ({ title, r }) => (
    <div className="rounded-xl border border-line-soft bg-surface-2 p-3.5">
      <div className="mb-2 flex items-center justify-between gap-2">
        <span className="text-[9.5px] uppercase tracking-wider text-faint">{title}</span>
        <Badge tone={TONE[r.verdict] ?? 'muted'} size="sm">{LABEL[r.verdict] ?? r.verdict}</Badge>
      </div>
      <div className="flex items-baseline gap-3">
        <span
          className={`tabular font-display text-[19px] font-bold ${
            r.observed_mean_pct > 0 ? 'text-bull' : r.observed_mean_pct < 0 ? 'text-bear' : 'text-dim'
          }`}
        >
          {r.observed_mean_pct == null ? '—' : fmtPct(r.observed_mean_pct)}
        </span>
        <span className="tabular text-[11px] text-faint">
          {r.p_value == null ? 'p —' : `p = ${r.p_value.toFixed(3)}`}
        </span>
      </div>
      <p className="mt-1.5 text-[10.5px] leading-relaxed text-faint">{r.reason}</p>
      <p className="mt-1 text-[10px] text-faint">
        {r.n_trades} trades en <b className="text-dim">{r.n_cycles}</b> ciclos independientes
        {r.n_cycles < r.min_cycles && ` (hacen falta ${r.min_cycles})`}
      </p>
    </div>
  );

  return (
    <Card icon="gamma" title="¿El score sirve?" actions={<Badge tone="muted">test de permutación</Badge>}>
      <div className="grid gap-2.5 sm:grid-cols-2">
        <Block title="PnL crudo" r={sig.raw} />
        <Block title="Descontando el mercado" r={sig.market_relative} />
      </div>
      <p className="mt-3 text-[10.5px] leading-relaxed text-faint">{sig.note}</p>
    </Card>
  );
}

/**
 * PnL de una posición: REALIZADO (cerrada) si ya terminó, NO REALIZADO
 * (abierta) si sigue corriendo — la tilde "~" en las abiertas es la única
 * marca visual de que ese número todavía puede cambiar, a diferencia del de
 * una cerrada que ya es definitivo.
 */
function PnlCell({ position: p }) {
  const isOpen = p.status === 'open';
  const usd = isOpen ? p.unrealized_pnl_usd : p.pnl_usd;
  const pct = isOpen ? p.unrealized_pnl_pct : p.pnl_pct;
  const prefix = isOpen ? '~' : '';
  const title = isOpen
    ? 'No realizado: valuado al precio actual, cambia hasta que la posición cierre a las +4h'
    : undefined;
  const tone = (v) => (v > 0 ? 'text-bull' : v < 0 ? 'text-bear' : 'text-faint');
  return (
    <>
      <td className={`tabular px-2 py-1.5 text-right font-semibold ${tone(usd)}`} title={title}>
        {usd == null ? '—' : `${prefix}${usd >= 0 ? '+' : ''}$${usd.toFixed(2)}`}
      </td>
      <td className={`tabular px-2 py-1.5 text-right font-semibold ${tone(pct)}`} title={title}>
        {pct == null ? '—' : `${prefix}${fmtPct(pct)}`}
      </td>
    </>
  );
}

/**
 * Una celda de retorno. Los tres estados tienen que ser distinguibles de un
 * vistazo Y de un 0.00% real: los no-numéricos van en itálica y sin el peso
 * de un número, para que el ojo no los lea como valores.
 */
function ReturnCell({ cell }) {
  if (!cell) {
    return <td className="px-2 py-1.5 text-right text-[10.5px] italic text-faint">—</td>;
  }
  if (cell.state === 'ok') {
    const v = cell.pct;
    return (
      <td
        className={`tabular px-2 py-1.5 text-right font-semibold ${
          v > 0 ? 'text-bull' : v < 0 ? 'text-bear' : 'text-dim'
        }`}
        title={cell.at ? `medido en ${cell.at} UTC` : undefined}
      >
        {fmtPct(v)}
      </td>
    );
  }
  const isPending = cell.state === 'pending';
  return (
    <td
      className={`px-2 py-1.5 text-right text-[10.5px] italic ${isPending ? 'text-faint' : 'text-warn'}`}
      title={cell.reason || ''}
    >
      {cell.state}
    </td>
  );
}

/**
 * Estado vacío explicativo. Es el que se ve durante el primer día entero, así
 * que tiene que dejar claro que está juntando datos, no roto.
 */
function EmptyState({ needed, cycles }) {
  const faltan = Math.max(0, needed - cycles);
  return (
    <div className="py-8 text-center">
      <Icon name="chevronUp" className="mx-auto h-6 w-6 text-faint" />
      <p className="mt-3 text-[12.5px] font-semibold text-dim">Todavía no hay scores evaluables</p>
      <p className="mx-auto mt-2 max-w-[62ch] text-[11.3px] leading-relaxed text-faint">
        El score necesita <b className="text-dim">{needed} ciclos horarios</b> de historia antes de
        emitirse, y van <b className="text-dim">{cycles}</b>
        {faltan > 0 && (
          <>
            {' '}
            — faltan <b className="text-dim">{faltan}</b> (≈{faltan} h)
          </>
        )}
        . Después, cada horizonte necesita su propio tiempo: +1h se resuelve a la hora, +24h al día
        siguiente.
      </p>
      <p className="mx-auto mt-2 max-w-[62ch] text-[11px] text-faint">
        Se llena solo. No hay nada que arreglar.
      </p>
    </div>
  );
}
