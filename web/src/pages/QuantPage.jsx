import { useCallback, useEffect, useState } from 'react';
import AppShell, { Card } from '../components/shell/AppShell.jsx';
import KpiCard, { KpiGrid } from '../components/ui/KpiCard.jsx';
import Badge from '../components/ui/Badge.jsx';
import Icon from '../components/ui/Icon.jsx';
import { useMarketSync } from '../hooks/useMarketSync.js';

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
};

const fmtPct = (v) => `${v >= 0 ? '+' : ''}${v.toFixed(2)}%`;
/** Precisión adaptada al orden de magnitud: BTC no necesita 6 decimales y un
 * altcoin de $0.014 los necesita para no verse como "$0.00". */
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
  const [paper, setPaper] = useState(null);
  const [paperPositions, setPaperPositions] = useState(null);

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
      const [summary, positions] = await Promise.all([
        fetch(`${PAPER_API}/summary`).then((r) => (r.ok ? r.json() : null)),
        fetch(`${PAPER_API}/positions?limit=300`).then((r) => (r.ok ? r.json() : null)),
      ]);
      setPaper(summary);
      setPaperPositions(positions?.positions ?? []);
    } catch {
      setPaper(null);
      setPaperPositions(null);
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

  return shell(
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <span className="text-[11px] text-faint">
          {data?.now ? `Evaluado a las ${data.now} UTC` : ''}
        </span>
        <Badge tone="warn">paso 1 · sin calibrar</Badge>
      </div>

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
          coins.length > 0 && (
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
          )
        }
      >
        {!data?.rows?.length ? (
          <EmptyState needed={needed} cycles={cycles} />
        ) : (
          <>
            <div className="overflow-x-auto">
              <table className="w-full text-[11.5px]">
                <thead>
                  <tr className="text-[9.5px] uppercase tracking-wider text-faint">
                    <th className="px-2 pb-2 text-left font-semibold">Activo</th>
                    <th className="px-2 pb-2 text-left font-semibold">Timestamp (UTC)</th>
                    <th className="px-2 pb-2 text-right font-semibold">Score</th>
                    {data.horizons.map((h) => (
                      <th key={h} className="px-2 pb-2 text-right font-semibold">
                        Retorno +{h}h
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {data.rows.map((r, i) => (
                    <tr key={`${r.coin}-${r.ts}-${i}`} className="border-t border-line-soft hover:bg-surface-3">
                      <td className="tabular px-2 py-1.5 font-semibold text-txt">{r.coin}</td>
                      <td className="tabular px-2 py-1.5 text-faint">{r.ts}</td>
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

      <Card icon="regime" title="Cómo leer esto">
        <p className="text-[11.3px] leading-relaxed text-dim">
          Esta tabla existe para responder una sola pregunta:{' '}
          <b className="text-txt">¿el divergence score anticipa movimiento de precio?</b> Todavía no
          la responde. Muestra la materia prima —qué hizo el precio después de cada score— pero{' '}
          <b className="text-txt">no compara contra la tasa base</b>: cuánto se habría movido el
          precio de todas formas, sin mirar el score. Sin ese contraste, un 60% de aciertos puede ser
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
