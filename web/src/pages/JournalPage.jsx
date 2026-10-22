import { useCallback, useEffect, useMemo, useState } from 'react';
import AppShell, { Card } from '../components/shell/AppShell.jsx';
import KpiCard, { KpiGrid } from '../components/ui/KpiCard.jsx';
import Badge from '../components/ui/Badge.jsx';
import { useMarketSync } from '../hooks/useMarketSync.js';

/** nginx proxea /api/journal/* al contenedor trading-journal en 127.0.0.1:8091. */
const API = '/api/journal';

const POLL_MS = 60 * 1000;

const PERIODS = [
  { id: 'all', label: 'Todo el historial' },
  { id: 'today', label: 'Hoy' },
  { id: 'week', label: 'Esta semana' },
  { id: 'month', label: 'Mes actual' },
  { id: 'quarter', label: 'Trimestre' },
  { id: 'year', label: 'Año' },
  { id: '30d', label: 'Últimos 30 días' },
];

const TABS = [
  { id: 'summary', label: 'Resumen' },
  { id: 'trades', label: 'Operaciones' },
  { id: 'accounts', label: 'Cuentas' },
];

const fmtUsd = (v) =>
  v == null
    ? '—'
    : `${v >= 0 ? '+' : '−'}${Math.abs(v).toLocaleString('es-ES', {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      })} USDT`;

/** Precio: sin signo ni unidad, que son otra cosa que un resultado. */
const fmtPrice = (v) =>
  v == null ? '—' : v.toLocaleString('es-ES', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

const fmtPct = (v) => (v == null ? '—' : `${(v * 100).toFixed(1)}%`);

/** R con signo, que es como se lee un resultado contra el riesgo asumido. */
const fmtR = (v) => (v == null ? '—' : `${v >= 0 ? '+' : '−'}${Math.abs(v).toFixed(2)}R`);

/**
 * Texto de cada alerta de disciplina. Las claves las define plan.py; el texto
 * vive acá para no atar el backend a la redacción.
 */
const ALERTAS = {
  sin_stop: { label: 'SIN STOP', tone: 'bear' },
  stop_no_respetado: { label: 'STOP NO RESPETADO', tone: 'bear' },
  fuera_de_plan: { label: 'FUERA DE PLAN', tone: 'warn' },
  aguanto_de_mas: { label: 'AGUANTÓ DE MÁS', tone: 'warn' },
  sin_checklist_btc: { label: 'SIN CHEQUEAR BTC', tone: 'muted' },
};

function fmtDuration(sec) {
  if (sec == null) return '—';
  if (sec < 60) return `${sec} s`;
  if (sec < 3600) return `${Math.floor(sec / 60)} min`;
  if (sec < 86400) {
    const h = Math.floor(sec / 3600);
    const m = Math.floor((sec % 3600) / 60);
    return m ? `${h} h ${m} min` : `${h} h`;
  }
  const d = Math.floor(sec / 86400);
  const h = Math.floor((sec % 86400) / 3600);
  return h ? `${d} d ${h} h` : `${d} d`;
}

/** Los timestamps vienen en UTC sin sufijo: hay que marcarlo o el browser los
 *  interpreta como hora local y corre todo el calendario. */
const fmtDate = (ts) =>
  ts ? new Date(`${ts.replace(' ', 'T')}Z`).toLocaleString('es-ES', { dateStyle: 'short', timeStyle: 'short' }) : '—';

const pnlTone = (v) => (v > 0 ? 'text-bull' : v < 0 ? 'text-bear' : 'text-faint');

export default function JournalPage() {
  useMarketSync();

  const [tab, setTab] = useState('summary');
  const [period, setPeriod] = useState('all');
  const [accountId, setAccountId] = useState('');

  const [health, setHealth] = useState(null);
  const [summary, setSummary] = useState(null);
  const [tradesData, setTradesData] = useState(null);
  const [filterValues, setFilterValues] = useState(null);
  const [err, setErr] = useState(null);
  const [loading, setLoading] = useState(true);

  // Filtros de la bandeja de operaciones. Separados del período/cuenta, que
  // son globales a toda la página.
  const [filters, setFilters] = useState({
    status: '', side: '', outcome: '', symbol: '', strategy: '', mindset: '', confidence: '',
  });

  const [editing, setEditing] = useState(null);

  const query = useMemo(() => {
    const p = new URLSearchParams({ period });
    if (accountId) p.set('account_id', accountId);
    return p;
  }, [period, accountId]);

  const load = useCallback(async () => {
    try {
      const tradeQuery = new URLSearchParams(query);
      for (const [k, v] of Object.entries(filters)) {
        if (v) tradeQuery.set(k, v);
      }

      const [h, s, t, f] = await Promise.all([
        fetch(`${API}/health`).then((r) => r.json()),
        fetch(`${API}/summary?${query}`).then((r) => r.json()),
        fetch(`${API}/trades?${tradeQuery}`).then((r) => r.json()),
        fetch(`${API}/filters`).then((r) => r.json()),
      ]);
      setHealth(h);
      setSummary(s);
      setTradesData(t);
      setFilterValues(f);
      setErr(null);
    } catch (e) {
      setErr(e.message);
    } finally {
      setLoading(false);
    }
  }, [query, filters]);

  useEffect(() => {
    load();
    const id = window.setInterval(load, POLL_MS);
    return () => window.clearInterval(id);
  }, [load]);

  const connected = health?.credentials;
  const hasTrades = (health?.trades ?? 0) > 0;

  return (
    <AppShell title="Trading Journal" activeHref="/journal/">
      <div className="mx-auto flex max-w-[1180px] flex-col gap-4">
        <nav className="flex items-center gap-1.5">
          {TABS.map((t) => (
            <button
              key={t.id}
              onClick={() => setTab(t.id)}
              className={`rounded-lg px-3 py-1.5 text-xs font-medium transition-colors ${
                tab === t.id
                  ? 'bg-surface-3 text-gray-100'
                  : 'text-gray-500 hover:text-gray-300'
              }`}
            >
              {t.label}
            </button>
          ))}
        </nav>

        {err && (
          <Card>
            <p className="text-sm text-bear">No se pudo leer el journal: {err}</p>
          </Card>
        )}

        {!loading && !connected && <NoAccount health={health} />}

        <GlobalFilters
          period={period}
          onPeriod={setPeriod}
          accountId={accountId}
          onAccount={setAccountId}
          accounts={health?.accounts ?? []}
          timezone={health?.timezone}
        />

        {tab === 'summary' && (
          <SummaryTab summary={summary} loading={loading} hasTrades={hasTrades} />
        )}

        {tab === 'trades' && (
          <TradesTab
            data={tradesData}
            filters={filters}
            onFilters={setFilters}
            values={filterValues}
            onReview={setEditing}
          />
        )}

        {tab === 'accounts' && <AccountsTab health={health} onSynced={load} />}
      </div>

      {editing && (
        <ReviewModal
          trade={editing}
          values={filterValues}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null);
            load();
          }}
        />
      )}
    </AppShell>
  );
}

/**
 * Estado inicial honesto: sin cuenta conectada el journal no tiene nada que
 * medir, y decirlo con las instrucciones a mano es más útil que mostrar una
 * grilla de ceros que parece un historial de operaciones perdedoras.
 */
function NoAccount({ health }) {
  return (
    <Card title="Todavía no hay ninguna cuenta conectada" icon="broadcast">
      <p className="text-sm text-dim">
        El journal lee el historial de posiciones cerradas por API. Mientras no haya
        credenciales, la página funciona pero no tiene operaciones que mostrar.
      </p>
      <ol className="mt-3 list-decimal space-y-1.5 pl-5 text-sm text-gray-400">
        <li>
          En Bitunix, creá una API key con permiso de <strong className="text-gray-200">sólo lectura</strong>.
          Sin trading y sin retiros: este servicio nunca manda órdenes.
        </li>
        <li>
          Cargala en el <code className="rounded bg-surface-3 px-1 text-[11px]">.env</code> del
          servicio en la VM, como <code className="rounded bg-surface-3 px-1 text-[11px]">JOURNAL_BITUNIX_API_KEY</code> y{' '}
          <code className="rounded bg-surface-3 px-1 text-[11px]">JOURNAL_BITUNIX_SECRET_KEY</code>.
        </li>
        <li>
          Reiniciá el contenedor. El primer sync trae{' '}
          {health?.backfill_days ?? 365} días de historial y después se actualiza solo.
        </li>
      </ol>
    </Card>
  );
}

function GlobalFilters({ period, onPeriod, accountId, onAccount, accounts, timezone }) {
  return (
    <Card>
      <div className="flex flex-wrap items-end gap-4">
        <Field label="Cuenta">
          <select
            value={accountId}
            onChange={(e) => onAccount(e.target.value)}
            className="rounded border border-line bg-surface-2 px-2 py-1.5 text-xs text-gray-200"
          >
            <option value="">Todos los exchanges</option>
            {accounts.map((a) => (
              <option key={a.id} value={a.id}>
                {a.label} ({a.trades})
              </option>
            ))}
          </select>
        </Field>

        <Field label="Período">
          <select
            value={period}
            onChange={(e) => onPeriod(e.target.value)}
            className="rounded border border-line bg-surface-2 px-2 py-1.5 text-xs text-gray-200"
          >
            {PERIODS.map((p) => (
              <option key={p.id} value={p.id}>
                {p.label}
              </option>
            ))}
          </select>
        </Field>

        {timezone && (
          <span className="ml-auto text-[11px] text-faint">
            Zona horaria activa: <span className="text-gray-400">{timezone}</span>
          </span>
        )}
      </div>
    </Card>
  );
}

function Field({ label, children }) {
  return (
    <label className="flex flex-col gap-1">
      <span className="text-[10px] uppercase tracking-wider text-faint">{label}</span>
      {children}
    </label>
  );
}

// ── Resumen ────────────────────────────────────────────────────────────────

function SummaryTab({ summary, loading, hasTrades }) {
  if (loading) return <Card><p className="text-sm text-faint">Cargando…</p></Card>;
  if (!summary || summary.empty) {
    return (
      <Card>
        <p className="text-sm text-faint">
          {hasTrades
            ? 'No hay operaciones cerradas en el período elegido.'
            : 'Sin operaciones todavía.'}
        </p>
      </Card>
    );
  }

  const s = summary;

  return (
    <div className="flex flex-col gap-4">
      <Card title="Rendimiento principal" icon="gamma">
        <KpiGrid min={170}>
          <KpiCard
            label="P&L neto total"
            value={fmtUsd(s.pnl_total)}
            status={`${s.trades} operaciones cerradas`}
            statusTone={s.pnl_total >= 0 ? 'bull' : 'bear'}
            info="Es el 'Beneficio/Pérdida Realizada' del exchange, sin retocar: ya trae las comisiones adentro. En Costos está el desglose entre lo que hizo el precio y lo que se fue en fees."
          />
          <KpiCard label="P&L neto medio" value={fmtUsd(s.pnl_avg)} status="por operación" />
          <KpiCard
            label="Win rate"
            value={fmtPct(s.win_rate)}
            status={`${s.wins} ganadas · ${s.losses} perdidas · ${s.breakeven} en cero`}
            info="Los break-even no cuentan de ningún lado: el win rate es sobre las operaciones que terminaron ganando o perdiendo."
          />
          <KpiCard
            label="Profit factor"
            value={s.profit_factor == null ? 'sin pérdidas' : `${s.profit_factor}×`}
            empty={s.profit_factor == null}
            status="beneficio bruto / pérdida bruta"
            info="Sin ninguna operación perdedora el cociente no existe — se dice así en vez de mostrar un infinito."
          />
        </KpiGrid>
      </Card>

      <Card title="Actividad" icon="flows">
        <KpiGrid min={170}>
          <KpiCard
            label="Contrato más operado"
            value={s.top_symbol?.symbol ?? '—'}
            status={s.top_symbol ? `${s.top_symbol.trades} op · ${fmtUsd(s.top_symbol.pnl)}` : null}
          />
          <KpiCard
            label="Tiempo medio en mercado"
            value={fmtDuration(s.avg_duration_sec)}
            status="cierre menos apertura"
          />
          <KpiCard label="Ganadora media" value={fmtUsd(s.avg_win)} empty={s.avg_win == null} />
          <KpiCard label="Perdedora media" value={fmtUsd(s.avg_loss)} empty={s.avg_loss == null} />
          <KpiCard
            label="Payoff"
            value={s.payoff == null ? '—' : `${s.payoff}×`}
            empty={s.payoff == null}
            info="Ganancia media dividida por pérdida media, en valor absoluto."
          />
        </KpiGrid>
      </Card>

      <Card title="Disciplina: ¿se hizo lo que estaba planeado?" icon="broadcast">
        <KpiGrid min={170}>
          <KpiCard
            label="Resultado en R"
            value={fmtR(s.r_total)}
            status={s.r_value ? `1R = ${s.r_value} USDT` : null}
            statusTone={(s.r_total ?? 0) >= 0 ? 'bull' : 'bear'}
            info="Todo medido contra el riesgo por operación. Es la única unidad en la que dos operaciones de tamaño distinto se comparan."
          />
          <KpiCard
            label="Expectativa por operación"
            value={fmtR(s.expectativa?.media)}
            status={
              s.expectativa?.ic95
                ? `IC 95%: ${fmtR(s.expectativa.ic95[0])} a ${fmtR(s.expectativa.ic95[1])}`
                : null
            }
            info="Si el intervalo cruza el cero, el resultado es compatible con no tener ninguna ventaja: todavía no se puede afirmar que el sistema gane ni que pierda."
          />
          <KpiCard
            label="¿Es afirmable?"
            value={
              s.expectativa?.significativo === true
                ? 'Sí'
                : s.expectativa?.significativo === false
                  ? 'Todavía no'
                  : '—'
            }
            status={
              s.expectativa?.suficiente_muestra === false
                ? `muestra chica (n=${s.expectativa?.n})`
                : `n=${s.expectativa?.n}`
            }
            statusTone={s.expectativa?.significativo ? 'bull' : 'muted'}
          />
          <KpiCard
            label="Drawdown máximo"
            value={fmtR(-(s.equity_r?.drawdown_max_r ?? 0))}
            status={s.equity_r?.drawdown_fecha ? `hasta ${s.equity_r.drawdown_fecha.slice(0, 10)}` : null}
            statusTone="bear"
          />
        </KpiGrid>

        {s.alertas && Object.keys(s.alertas).length > 0 && (
          <div className="mt-4">
            <p className="mb-2 text-[10px] uppercase tracking-wider text-faint">
              Cuánto costó cada regla rota
            </p>
            <div className="flex flex-col gap-1.5">
              {Object.entries(s.alertas)
                .sort((a, b) => a[1].pnl - b[1].pnl)
                .map(([clave, v]) => (
                  <div
                    key={clave}
                    className="flex flex-wrap items-center justify-between gap-2 rounded border border-line-soft bg-surface-2 px-3 py-2 text-xs"
                  >
                    <Badge tone={ALERTAS[clave]?.tone ?? 'muted'}>
                      {ALERTAS[clave]?.label ?? clave}
                    </Badge>
                    <span className="text-dim">{v.trades} operaciones</span>
                    <span className={`font-mono tabular-nums ${pnlTone(v.pnl)}`}>
                      {fmtUsd(v.pnl)} · {fmtR(v.r)}
                    </span>
                  </div>
                ))}
            </div>
          </div>
        )}

        {s.cumplimiento && <Cumplimiento datos={s.cumplimiento} comparacion={s.plan_vs_no_plan} />}
      </Card>

      {s.equity_r?.puntos?.length > 1 && (
        <Card title="Curva de equity en R" icon="gamma">
          <EquityR datos={s.equity_r} />
        </Card>
      )}

      {s.histograma_r?.cubetas?.length > 0 && (
        <Card title="Distribución de resultados" icon="liquidity">
          <HistogramaR datos={s.histograma_r} />
        </Card>
      )}

      <Card title="Cuánto fue el precio y cuánto fueron las comisiones" icon="derivatives">
        <div className="flex flex-col gap-1.5 text-sm">
          <Row
            label="P&L antes de comisiones (lo que hizo el precio)"
            value={<span className={pnlTone(s.gross_pnl)}>{fmtUsd(s.gross_pnl)}</span>}
          />
          <Row
            label="Comisiones de negociación"
            value={<span className="text-bear">{fmtUsd(-Math.abs(s.fees_total))}</span>}
          />
          {s.fee_taker_total != null && (
            <>
              <Row
                label="— de las cuales, taker"
                value={<span className="text-bear">{fmtUsd(-Math.abs(s.fee_taker_total))}</span>}
              />
              <Row
                label="— de las cuales, maker"
                value={<span className="text-dim">{fmtUsd(-Math.abs(s.fee_maker_total))}</span>}
              />
            </>
          )}
          <Row
            label="Funding"
            value={<span className={pnlTone(s.funding_total)}>{fmtUsd(s.funding_total)}</span>}
          />
          <div className="my-1 border-t border-line-soft" />
          <Row
            label="P&L neto — igual al del exchange"
            value={<span className={`font-semibold ${pnlTone(s.pnl_total)}`}>{fmtUsd(s.pnl_total)}</span>}
          />
        </div>

        {s.ahorro_si_todo_maker > 0 && (
          <p className="mt-3 rounded border border-bull/25 bg-bull/5 p-2.5 text-[11px] leading-relaxed text-dim">
            Entrando siempre con órdenes límite que descansen en el libro, esas comisiones
            habrían sido{' '}
            <strong className="text-gray-200">{fmtUsd(s.ahorro_si_todo_maker)}</strong> más baratas:
            el resultado pasaría de {fmtUsd(s.pnl_total)} a{' '}
            <strong className={pnlTone(s.pnl_total + s.ahorro_si_todo_maker)}>
              {fmtUsd(s.pnl_total + s.ahorro_si_todo_maker)}
            </strong>
            . {s.fees_sin_desglose > 0 && `(${s.fees_sin_desglose} operaciones no se pudieron desglosar.)`}
          </p>
        )}

        {s.fees_total > 0 && (
          <p className="mt-3 rounded border border-line-soft bg-surface-2 p-2.5 text-[11px] leading-relaxed text-dim">
            Las comisiones explican{' '}
            <strong className="text-gray-200">
              {Math.abs(s.pnl_total) > 0
                ? `${((s.fees_total / Math.abs(s.pnl_total)) * 100).toFixed(0)}%`
                : '—'}
            </strong>{' '}
            del resultado, en valor absoluto.
            {s.flipped_by_fees > 0 && (
              <>
                {' '}
                <strong className="text-gray-200">{s.flipped_by_fees}</strong>{' '}
                {s.flipped_by_fees === 1 ? 'operación ganaba' : 'operaciones ganaban'} antes de
                comisiones y {s.flipped_by_fees === 1 ? 'terminó' : 'terminaron'} en pérdida
                {s.wins_gross != null && ` (${s.wins_gross} ganadoras en bruto contra ${s.wins} netas)`}.
              </>
            )}
          </p>
        )}
      </Card>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Rachas" icon="broadcast">
          <div className="flex flex-col gap-2.5 text-sm">
            <Row
              label="Racha actual"
              value={
                s.streaks.current === 0 ? (
                  <span className="text-faint">ninguna</span>
                ) : (
                  <Badge tone={s.streaks.current > 0 ? 'bull' : 'bear'}>
                    {s.streaks.current > 0 ? 'Ganadora' : 'Perdedora'} · {Math.abs(s.streaks.current)}
                  </Badge>
                )
              }
            />
            <Row label="Mayor racha ganadora" value={s.streaks.best_win} />
            <Row label="Mayor racha perdedora" value={s.streaks.worst_loss} />
            <p className="mt-1 text-[11px] text-faint">
              Una operación cerrada en cero corta la racha: no la continúa ni la invierte.
            </p>
          </div>
        </Card>

        <Card title="Rendimiento por duración" icon="liquidity">
          <BarList rows={s.by_duration} />
        </Card>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Rendimiento por día de apertura" icon="derivatives">
          <BarList rows={s.by_weekday} />
        </Card>
        <Card title="Rendimiento por hora de apertura" icon="derivatives">
          <BarList rows={s.by_hour} />
        </Card>
      </div>

      <Card title="Calendario de rendimiento" icon="macro">
        <Calendar days={s.calendar} />
      </Card>
    </div>
  );
}

/**
 * Cumple / no cumple / sin plan.
 *
 * Tres columnas y no dos: una operación sin stop y target cargados no
 * incumplió el plan, simplemente no se sabe. Mezclarlas acusaría de
 * indisciplina a lo que es un dato que falta.
 */
function Cumplimiento({ datos, comparacion }) {
  const grupos = [
    { k: 'cumple', label: 'Cumple el plan', tone: 'bull' },
    { k: 'no_cumple', label: 'No lo cumple', tone: 'bear' },
    { k: 'sin_plan', label: 'Sin plan cargado', tone: 'muted' },
  ];

  const hayPlan = datos.cumple.trades + datos.no_cumple.trades > 0;

  return (
    <div className="mt-4">
      <p className="mb-2 text-[10px] uppercase tracking-wider text-faint">
        Cumplimiento del plan
      </p>

      <div className="grid gap-2 sm:grid-cols-3">
        {grupos.map(({ k, label, tone }) => {
          const g = datos[k];
          return (
            <div key={k} className="rounded-lg border border-line-soft bg-surface-2 p-3">
              <Badge tone={tone}>{label}</Badge>
              <p className={`mt-2 font-mono text-sm tabular-nums ${pnlTone(g.pnl)}`}>
                {fmtUsd(g.pnl)}
              </p>
              <p className="text-[11px] text-faint">
                {g.trades} op · {fmtR(g.r)}
                {g.win_rate != null && ` · ${fmtPct(g.win_rate)} ganadas`}
              </p>
            </div>
          );
        })}
      </div>

      {!hayPlan && (
        <p className="mt-2 text-[11px] leading-relaxed text-faint">
          Todavía ninguna operación tiene el plan cargado. Se carga al revisar cada una
          —stop, target y setup—, o se marca "entré sin stop", que cuenta como fuera de
          plan. A partir de ahí esta tabla se calcula sola.
        </p>
      )}

      {hayPlan && comparacion?.intervalos_se_solapan === true && (
        <p className="mt-2 text-[11px] leading-relaxed text-faint">
          Los intervalos de confianza de los dos grupos se solapan: con los datos que hay
          todavía no se puede afirmar que respetar el plan cambie el resultado.
        </p>
      )}
      {hayPlan && comparacion?.diferencia_afirmable && (
        <p className="mt-2 text-[11px] leading-relaxed text-bull">
          La diferencia entre cumplir y no cumplir el plan ya es afirmable con estos datos.
        </p>
      )}
    </div>
  );
}

/** Equity acumulada en R. SVG a mano: son pocos puntos y no vale traer una
 *  librería de gráficos para una línea. */
function EquityR({ datos }) {
  const pts = datos.puntos;
  const W = 760;
  const H = 180;
  const pad = 8;

  const valores = pts.map((p) => p.acumulado);
  const min = Math.min(0, ...valores);
  const max = Math.max(0, ...valores);
  const span = max - min || 1;

  const x = (i) => pad + (i / Math.max(1, pts.length - 1)) * (W - 2 * pad);
  const y = (v) => pad + (1 - (v - min) / span) * (H - 2 * pad);

  const d = pts.map((p, i) => `${i === 0 ? 'M' : 'L'} ${x(i).toFixed(1)} ${y(p.acumulado).toFixed(1)}`).join(' ');
  const cero = y(0);

  return (
    <div>
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full" style={{ height: 180 }}>
        <line x1={pad} y1={cero} x2={W - pad} y2={cero} stroke="#3a3f52" strokeWidth="1" strokeDasharray="3 3" />
        <path d={d} fill="none" stroke={datos.r_final >= 0 ? '#26a69a' : '#ef5350'} strokeWidth="1.6" />
      </svg>
      <div className="flex flex-wrap gap-x-6 gap-y-1 text-[11px] text-faint">
        <span>final <strong className={pnlTone(datos.r_final)}>{fmtR(datos.r_final)}</strong></span>
        <span>pico {fmtR(datos.r_pico)}</span>
        <span>caída máxima desde el pico <strong className="text-bear">{fmtR(-datos.drawdown_max_r)}</strong></span>
        <span className="ml-auto">{pts.length} operaciones</span>
      </div>
    </div>
  );
}

/** Histograma de R. Lo que importa mirar es la cola izquierda: muchas pérdidas
 *  de poco más de 1R son dimensionamiento; una sola de 11R es disciplina. */
function HistogramaR({ datos }) {
  const max = Math.max(...datos.cubetas.map((c) => c.n), 1);

  return (
    <div className="flex items-end gap-0.5" style={{ height: 150 }}>
      {datos.cubetas.map((c) => {
        const alto = (c.n / max) * 120;
        const perdida = c.desde < 0;
        return (
          <div key={c.desde} className="flex flex-1 flex-col items-center justify-end gap-1" title={`${c.n} operaciones entre ${c.desde}R y ${c.hasta}R`}>
            {c.n > 0 && <span className="text-[9px] text-faint">{c.n}</span>}
            <div
              className={`w-full rounded-sm ${perdida ? 'bg-bear/70' : 'bg-bull/70'}`}
              style={{ height: Math.max(c.n > 0 ? 2 : 0, alto) }}
            />
            <span className="text-[8px] text-faint">{c.desde}</span>
          </div>
        );
      })}
    </div>
  );
}

function Row({ label, value }) {
  return (
    <div className="flex items-center justify-between gap-3">
      <span className="text-dim">{label}</span>
      <span className="font-mono tabular-nums text-gray-200">{value}</span>
    </div>
  );
}

/**
 * Lista de tramos con barra proporcional. La barra mide el VALOR ABSOLUTO del
 * P&L contra el tramo más grande: el signo ya lo dice el color y el número, y
 * una barra que se encoge con las pérdidas haría ver chico justo lo que más
 * importa mirar.
 */
function BarList({ rows }) {
  if (!rows?.length) return <p className="text-sm text-faint">Sin datos en el período.</p>;

  const max = Math.max(...rows.map((r) => Math.abs(r.pnl)), 1);

  return (
    <div className="grid gap-2 sm:grid-cols-2">
      {rows.map((r) => (
        <div key={r.label} className="rounded-lg border border-line-soft bg-surface-2 p-2.5">
          <div className="flex items-baseline justify-between gap-2">
            <span className="text-[11px] text-dim">{r.label}</span>
            <span className="text-[10px] text-faint">{r.trades} op</span>
          </div>
          <div className={`mt-0.5 font-mono text-sm tabular-nums ${pnlTone(r.pnl)}`}>
            {fmtUsd(r.pnl)}
          </div>
          <div className="mt-1.5 h-1 overflow-hidden rounded-full bg-surface-3">
            <div
              className={`h-full rounded-full ${r.pnl >= 0 ? 'bg-bull' : 'bg-bear'}`}
              style={{ width: `${(Math.abs(r.pnl) / max) * 100}%` }}
            />
          </div>
        </div>
      ))}
    </div>
  );
}

/** Calendario mensual con el P&L de cada día y el total por semana. */
function Calendar({ days }) {
  const byDate = useMemo(() => new Map((days ?? []).map((d) => [d.date, d])), [days]);

  const [month, setMonth] = useState(() => {
    const last = days?.length ? days[days.length - 1].date : null;
    return last ? last.slice(0, 7) : new Date().toISOString().slice(0, 7);
  });

  if (!days?.length) return <p className="text-sm text-faint">Sin operaciones en el período.</p>;

  const [y, m] = month.split('-').map(Number);
  const first = new Date(Date.UTC(y, m - 1, 1));
  const daysInMonth = new Date(Date.UTC(y, m, 0)).getUTCDate();
  // getUTCDay: 0 = domingo. La grilla arranca en lunes.
  const offset = (first.getUTCDay() + 6) % 7;

  const cells = [];
  for (let i = 0; i < offset; i++) cells.push(null);
  for (let d = 1; d <= daysInMonth; d++) {
    cells.push(`${month}-${String(d).padStart(2, '0')}`);
  }
  while (cells.length % 7 !== 0) cells.push(null);

  const weeks = [];
  for (let i = 0; i < cells.length; i += 7) weeks.push(cells.slice(i, i + 7));

  const shift = (delta) => {
    const dt = new Date(Date.UTC(y, m - 1 + delta, 1));
    setMonth(dt.toISOString().slice(0, 7));
  };

  return (
    <div>
      <div className="mb-3 flex items-center justify-between">
        <button onClick={() => shift(-1)} className="rounded border border-line px-2 py-1 text-xs text-gray-400 hover:text-gray-200">
          ←
        </button>
        <span className="text-xs font-medium text-gray-300">
          {first.toLocaleDateString('es-ES', { month: 'long', year: 'numeric', timeZone: 'UTC' })}
        </span>
        <button onClick={() => shift(1)} className="rounded border border-line px-2 py-1 text-xs text-gray-400 hover:text-gray-200">
          →
        </button>
      </div>

      <div className="grid grid-cols-8 gap-1 text-[10px]">
        {['Lun', 'Mar', 'Mié', 'Jue', 'Vie', 'Sáb', 'Dom', 'Semana'].map((d) => (
          <div key={d} className="px-1 py-0.5 uppercase tracking-wider text-faint">
            {d}
          </div>
        ))}

        {weeks.map((week, wi) => {
          const total = week.reduce((acc, date) => acc + (byDate.get(date)?.pnl ?? 0), 0);
          const ops = week.reduce((acc, date) => acc + (byDate.get(date)?.trades ?? 0), 0);
          return [
            ...week.map((date, di) => {
              const day = date ? byDate.get(date) : null;
              return (
                <div
                  key={`${wi}-${di}`}
                  className={`min-h-[52px] rounded border p-1 ${
                    day
                      ? day.pnl >= 0
                        ? 'border-bull/25 bg-bull/5'
                        : 'border-bear/25 bg-bear/5'
                      : 'border-line-soft bg-surface-2/40'
                  }`}
                >
                  {date && <div className="text-faint">{Number(date.slice(-2))}</div>}
                  {day && (
                    <>
                      <div className={`font-mono text-[10px] tabular-nums ${pnlTone(day.pnl)}`}>
                        {fmtUsd(day.pnl)}
                      </div>
                      <div className="text-[9px] text-faint">
                        {day.trades} op{day.win_rate != null && ` · ${fmtPct(day.win_rate)}`}
                      </div>
                    </>
                  )}
                </div>
              );
            }),
            <div key={`${wi}-total`} className="min-h-[52px] rounded border border-line bg-surface-3/40 p-1">
              <div className="text-faint">Total</div>
              {ops > 0 && (
                <>
                  <div className={`font-mono text-[10px] tabular-nums ${pnlTone(total)}`}>
                    {fmtUsd(total)}
                  </div>
                  <div className="text-[9px] text-faint">{ops} op</div>
                </>
              )}
            </div>,
          ];
        })}
      </div>
    </div>
  );
}

// ── Operaciones ────────────────────────────────────────────────────────────

function TradesTab({ data, filters, onFilters, values, onReview }) {
  const set = (k) => (e) => onFilters({ ...filters, [k]: e.target.value });
  const trades = data?.trades ?? [];
  const total = (data?.pending_review ?? 0) + (data?.reviewed ?? 0);
  const progress = total ? (data.reviewed / total) : 0;

  return (
    <div className="flex flex-col gap-4">
      <KpiGrid min={190}>
        <KpiCard label="Pendientes de revisar" value={data?.pending_review ?? '—'} />
        <KpiCard label="Revisadas" value={data?.reviewed ?? '—'} />
        <KpiCard
          label="Progreso de revisión"
          value={fmtPct(progress)}
          status={total ? `${data.reviewed} de ${total}` : null}
        />
      </KpiGrid>

      <Card title="Filtros" icon="liquidity">
        <div className="flex flex-wrap items-end gap-3">
          <Field label="Estado">
            <Select value={filters.status} onChange={set('status')} options={[
              { v: '', l: 'Todos' }, { v: 'pending', l: 'Pendientes' }, { v: 'reviewed', l: 'Revisadas' },
            ]} />
          </Field>
          <Field label="Dirección">
            <Select value={filters.side} onChange={set('side')} options={[
              { v: '', l: 'LONG y SHORT' }, { v: 'LONG', l: 'LONG' }, { v: 'SHORT', l: 'SHORT' },
            ]} />
          </Field>
          <Field label="Resultado">
            <Select value={filters.outcome} onChange={set('outcome')} options={[
              { v: '', l: 'Todos' }, { v: 'win', l: 'Ganadoras' },
              { v: 'loss', l: 'Perdedoras' }, { v: 'breakeven', l: 'En cero' },
            ]} />
          </Field>
          <Field label="Símbolo">
            <input
              value={filters.symbol}
              onChange={set('symbol')}
              placeholder="BTCUSDT"
              className="w-28 rounded border border-line bg-surface-2 px-2 py-1.5 text-xs text-gray-200 placeholder:text-faint"
            />
          </Field>
          <Field label="Estrategia">
            <Select value={filters.strategy} onChange={set('strategy')} options={[
              { v: '', l: 'Todas' },
              ...(values?.strategies ?? []).map((s) => ({ v: s, l: s })),
            ]} />
          </Field>
          <Field label="Mentalidad">
            <Select value={filters.mindset} onChange={set('mindset')} options={[
              { v: '', l: 'Todas' },
              ...(values?.mindsets ?? []).map((s) => ({ v: s, l: s })),
            ]} />
          </Field>
          <Field label="Confianza">
            <Select value={filters.confidence} onChange={set('confidence')} options={[
              { v: '', l: 'Todas' },
              ...[1, 2, 3, 4, 5].map((n) => ({ v: String(n), l: String(n) })),
            ]} />
          </Field>
        </div>
      </Card>

      <Card
        title="Bandeja de operaciones"
        icon="flows"
        actions={<span className="text-[11px] text-faint">{trades.length} resultados</span>}
        bodyClassName="p-0"
      >
        {!trades.length ? (
          <p className="p-5 text-sm text-faint">Ninguna operación coincide con estos filtros.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-line-soft text-left text-[10px] uppercase tracking-wider text-faint">
                  <th className="px-4 py-2 font-medium">Exchange</th>
                  <th className="px-4 py-2 font-medium">Operación</th>
                  <th className="px-4 py-2 font-medium">Apertura / cierre</th>
                  <th className="px-4 py-2 font-medium">Duración</th>
                  <th className="px-4 py-2 font-medium">Entrada / salida</th>
                  <th className="px-4 py-2 text-right font-medium">P&L neto / bruto</th>
                  <th className="px-4 py-2 text-right font-medium">R</th>
                  <th className="px-4 py-2 font-medium">Disciplina</th>
                  <th className="px-4 py-2 font-medium">Estado</th>
                  <th className="px-4 py-2" />
                </tr>
              </thead>
              <tbody>
                {trades.map((t) => (
                  <tr key={t.id} className="border-b border-line-soft/50 last:border-0 hover:bg-surface-2/50">
                    <td className="px-4 py-2.5 text-dim">{t.exchange}</td>
                    <td className="px-4 py-2.5">
                      <div className="font-medium text-gray-200">{t.symbol}</div>
                      <span className={t.side === 'LONG' ? 'text-bull' : 'text-bear'}>
                        {t.side}
                        {t.leverage ? ` ${t.leverage}×` : ''}
                      </span>
                    </td>
                    <td className="px-4 py-2.5 text-dim">
                      <div>{fmtDate(t.opened_at)}</div>
                      <div className="text-faint">{fmtDate(t.closed_at)}</div>
                    </td>
                    <td className="px-4 py-2.5 text-dim">{fmtDuration(t.duration_sec)}</td>
                    <td className="px-4 py-2.5 font-mono tabular-nums text-dim">
                      <div>{fmtPrice(t.entry_price)}</div>
                      <div className="text-faint">{fmtPrice(t.close_price)}</div>
                    </td>
                    <td className="px-4 py-2.5 text-right font-mono tabular-nums">
                      <div className={pnlTone(t.net_pnl)}>{fmtUsd(t.net_pnl)}</div>
                      {/* Arriba el neto (idéntico al del exchange), abajo el
                          mismo resultado antes de comisiones: la distancia
                          entre los dos números es lo que costó operar. */}
                      <div className="text-faint" title="Antes de comisiones">
                        {fmtUsd(t.gross_pnl)}
                      </div>
                    </td>
                    <td className={`px-4 py-2.5 text-right font-mono tabular-nums ${pnlTone(t.r_real)}`}>
                      {fmtR(t.r_real)}
                      {t.rr_planeado != null && (
                        <div className="text-faint" title="R:R planeado">
                          plan {t.rr_planeado}:1
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-2.5">
                      {t.alertas?.length > 0 ? (
                        <div className="flex flex-wrap gap-1">
                          {t.alertas.map((a) => (
                            <Badge key={a} tone={ALERTAS[a]?.tone ?? 'muted'}>
                              {ALERTAS[a]?.label ?? a}
                            </Badge>
                          ))}
                        </div>
                      ) : (
                        <span className="text-faint">—</span>
                      )}
                    </td>
                    <td className="px-4 py-2.5">
                      <Badge tone={t.reviewed ? 'bull' : 'warn'}>
                        {t.reviewed ? 'Revisada' : 'Pendiente'}
                      </Badge>
                    </td>
                    <td className="px-4 py-2.5 text-right">
                      <button
                        onClick={() => onReview(t)}
                        className="rounded border border-line px-2 py-1 text-[11px] text-gray-300 transition-colors hover:bg-surface-3"
                      >
                        Revisar
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}

function Select({ value, onChange, options }) {
  return (
    <select
      value={value}
      onChange={onChange}
      className="rounded border border-line bg-surface-2 px-2 py-1.5 text-xs text-gray-200"
    >
      {options.map((o) => (
        <option key={o.v} value={o.v}>
          {o.l}
        </option>
      ))}
    </select>
  );
}

// ── Modal de revisión ──────────────────────────────────────────────────────

/**
 * Dos columnas, y la división es la idea entera del journal: a la izquierda lo
 * que dice el exchange (no se edita nunca), a la derecha lo que escribe quien
 * operó. Son dos tablas distintas en la base justamente para que un resync no
 * pueda pisar lo de la derecha ni la UI tocar lo de la izquierda.
 */
function ReviewModal({ trade, values, onClose, onSaved }) {
  const [form, setForm] = useState({
    notes: trade.notes ?? '',
    confidence: trade.confidence ?? null,
    mindset: trade.mindset ?? '',
    strategy: trade.strategy ?? '',
    tags: trade.tags ?? [],
    // El plan con el que se entró. Sin esto no hay forma de saber si la
    // operación respetó su propio stop ni si valía la pena tomarla.
    stop_planeado: trade.stop_planeado ?? '',
    target_planeado: trade.target_planeado ?? '',
    setup: trade.setup ?? '',
    checklist_btc: trade.checklist_btc ?? null,
    sin_stop: trade.sin_stop ?? false,
  });
  const [newTag, setNewTag] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    const onKey = (e) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      const r = await fetch(`${API}/trades/${encodeURIComponent(trade.id)}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          ...form,
          // Los <input type="number"> devuelven string; el backend espera
          // número o nulo, y "" no es ninguno de los dos.
          stop_planeado: form.stop_planeado === '' ? null : Number(form.stop_planeado),
          target_planeado: form.target_planeado === '' ? null : Number(form.target_planeado),
        }),
      });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      onSaved();
    } catch (e) {
      setError(e.message);
      setSaving(false);
    }
  };

  // R:R calculado en vivo, con la entrada REAL del exchange. Se muestra
  // mientras se escribe para no tener que guardar y volver a mirar.
  const rrEnVivo = (() => {
    const stop = Number(form.stop_planeado);
    const target = Number(form.target_planeado);
    const entrada = trade.entry_price;
    if (!stop || !target || !entrada) return null;
    const riesgo = Math.abs(entrada - stop);
    const premio = Math.abs(target - entrada);
    if (!riesgo || !premio) return null;
    // Stop y target tienen que estar en lados opuestos de la entrada.
    if ((stop < entrada) !== (target > entrada)) return 'lados';
    return premio / riesgo;
  })();

  const addTag = () => {
    const t = newTag.trim();
    if (t && !form.tags.includes(t)) setForm({ ...form, tags: [...form.tags, t] });
    setNewTag('');
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/70 p-4"
      onClick={onClose}
    >
      <div
        className="mt-8 w-full max-w-3xl rounded-xl border border-line bg-surface shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between border-b border-line-soft px-5 py-3">
          <div>
            <p className="text-[10px] uppercase tracking-wider text-bull">Operación verificada</p>
            <h2 className="font-display text-base font-bold text-gray-100">Revisar operación</h2>
          </div>
          <button onClick={onClose} className="text-xl leading-none text-faint hover:text-gray-200">
            ×
          </button>
        </div>

        <div className="grid gap-5 p-5 md:grid-cols-2">
          <div>
            <h3 className="mb-2.5 flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-dim">
              Datos verificados del exchange
            </h3>
            <p className="mb-3 text-[11px] text-faint">
              Son de sólo lectura: tus notas no los modifican.
            </p>
            <div className="grid grid-cols-2 gap-2 text-xs">
              <ReadOnly label="Exchange" value={trade.exchange} />
              <ReadOnly label="Contrato" value={trade.symbol} />
              <ReadOnly
                label="Dirección"
                value={trade.side}
                tone={trade.side === 'LONG' ? 'text-bull' : 'text-bear'}
              />
              <ReadOnly label="Apalancamiento" value={trade.leverage ? `${trade.leverage}×` : '—'} />
              <ReadOnly label="Apertura" value={fmtDate(trade.opened_at)} />
              <ReadOnly label="Cierre" value={fmtDate(trade.closed_at)} />
              <ReadOnly label="Duración" value={fmtDuration(trade.duration_sec)} />
              <ReadOnly label="Cantidad" value={trade.qty} />
              <ReadOnly label="Precio medio de entrada" value={fmtPrice(trade.entry_price)} />
              <ReadOnly label="Precio medio de salida" value={fmtPrice(trade.close_price)} />
              <ReadOnly label="Comisiones" value={fmtPrice(trade.fee)} />
              <ReadOnly label="Funding" value={fmtPrice(trade.funding)} />
            </div>
            {trade.alertas?.length > 0 && (
              <div className="mt-2 flex flex-wrap gap-1.5">
                {trade.alertas.map((a) => (
                  <Badge key={a} tone={ALERTAS[a]?.tone ?? 'muted'}>
                    {ALERTAS[a]?.label ?? a}
                  </Badge>
                ))}
              </div>
            )}

            <div className="mt-2 rounded-lg border border-line-soft bg-surface-2 p-3">
              <p className="text-[10px] uppercase tracking-wider text-faint">
                P&L neto {trade.r_real != null && `· ${fmtR(trade.r_real)}`}
              </p>
              <p className={`font-mono text-lg tabular-nums ${pnlTone(trade.net_pnl)}`}>
                {fmtUsd(trade.net_pnl)}
              </p>
              <p className="mt-0.5 text-[10px] text-faint">
                {fmtPrice(trade.gross_pnl)} de precio − {fmtPrice(Math.abs(trade.fee))} de
                comisiones{trade.funding ? ` + ${fmtPrice(trade.funding)} de funding` : ''}
              </p>
            </div>
          </div>

          <div>
            <h3 className="mb-2.5 text-[11px] font-semibold uppercase tracking-wider text-dim">
              Campos personales editables
            </h3>
            <p className="mb-3 rounded border border-line-soft bg-surface-2 p-2 text-[11px] text-faint">
              Al guardar cualquier anotación la operación queda marcada como revisada. Si vaciás
              todos los campos, vuelve a pendiente.
            </p>

            <div className="mb-3 rounded-lg border border-line-soft bg-surface-2/60 p-3">
              <p className="mb-2 text-[10px] uppercase tracking-wider text-faint">
                El plan con el que entraste
              </p>

              <label className="mb-2 flex cursor-pointer items-center gap-2 text-[11px] text-dim">
                <input
                  type="checkbox"
                  checked={Boolean(form.sin_stop)}
                  onChange={(e) =>
                    setForm({
                      ...form,
                      sin_stop: e.target.checked,
                      // Si no había stop, los precios planeados no aplican.
                      ...(e.target.checked ? { stop_planeado: '', target_planeado: '' } : {}),
                    })
                  }
                  className="accent-bear"
                />
                Entré <strong className="text-gray-300">sin stop definido</strong>
                <span className="text-faint">— cuenta como fuera de plan</span>
              </label>

              <div
                className={`grid grid-cols-2 gap-2 ${form.sin_stop ? 'pointer-events-none opacity-40' : ''}`}
              >
                <Field label="Stop planeado">
                  <input
                    type="number"
                    step="any"
                    value={form.stop_planeado}
                    onChange={(e) => setForm({ ...form, stop_planeado: e.target.value })}
                    placeholder="precio"
                    className="w-full rounded border border-line bg-surface-2 px-2 py-1.5 text-xs text-gray-200 placeholder:text-faint"
                  />
                </Field>
                <Field label="Target planeado">
                  <input
                    type="number"
                    step="any"
                    value={form.target_planeado}
                    onChange={(e) => setForm({ ...form, target_planeado: e.target.value })}
                    placeholder="precio"
                    className="w-full rounded border border-line bg-surface-2 px-2 py-1.5 text-xs text-gray-200 placeholder:text-faint"
                  />
                </Field>
              </div>

              {rrEnVivo === 'lados' ? (
                <p className="mt-1.5 text-[11px] text-bear">
                  El stop y el target quedaron del mismo lado de la entrada ({fmtPrice(trade.entry_price)}).
                </p>
              ) : rrEnVivo != null ? (
                <p className="mt-1.5 text-[11px] text-dim">
                  R:R ={' '}
                  <strong className={rrEnVivo >= 3 ? 'text-bull' : 'text-bear'}>
                    {rrEnVivo.toFixed(2)}:1
                  </strong>{' '}
                  {rrEnVivo < 3 && '— por debajo del mínimo de 3 que pide el plan'}
                </p>
              ) : (
                <p className="mt-1.5 text-[11px] text-faint">
                  Con los dos precios se calcula el R:R contra tu entrada real
                  ({fmtPrice(trade.entry_price)}).
                </p>
              )}

              <div className="mt-2.5 grid grid-cols-2 gap-2">
                <Field label="Setup">
                  <input
                    value={form.setup}
                    onChange={(e) => setForm({ ...form, setup: e.target.value })}
                    list="journal-setups"
                    placeholder="Ej. Barrido 15m"
                    className="w-full rounded border border-line bg-surface-2 px-2 py-1.5 text-xs text-gray-200 placeholder:text-faint"
                  />
                </Field>
                <datalist id="journal-setups">
                  {(values?.setups ?? []).map((v) => <option key={v} value={v} />)}
                </datalist>

                <Field label="¿Revisaste BTC antes?">
                  <div className="flex gap-1">
                    {[
                      { v: true, l: 'Sí' },
                      { v: false, l: 'No' },
                      { v: null, l: '—' },
                    ].map(({ v, l }) => (
                      <button
                        key={String(v)}
                        onClick={() => setForm({ ...form, checklist_btc: v })}
                        className={`flex-1 rounded border px-2 py-1 text-[11px] ${
                          form.checklist_btc === v
                            ? 'border-transparent bg-surface-3 text-gray-100'
                            : 'border-line text-gray-500'
                        }`}
                      >
                        {l}
                      </button>
                    ))}
                  </div>
                </Field>
              </div>
            </div>

            <Field label="Notas">
              <textarea
                value={form.notes}
                onChange={(e) => setForm({ ...form, notes: e.target.value })}
                maxLength={10000}
                rows={6}
                placeholder="Qué observaste, qué repetirías y qué cambiarías…"
                className="w-full rounded border border-line bg-surface-2 p-2 text-xs text-gray-200 placeholder:text-faint"
              />
            </Field>
            <p className="mb-3 text-right text-[10px] text-faint">{form.notes.length} / 10.000</p>

            <Field label="Confianza">
              <div className="flex gap-1">
                <button
                  onClick={() => setForm({ ...form, confidence: null })}
                  className={`rounded border px-2 py-1 text-[11px] ${
                    form.confidence == null
                      ? 'border-transparent bg-surface-3 text-gray-100'
                      : 'border-line text-gray-500'
                  }`}
                >
                  Sin valor
                </button>
                {[1, 2, 3, 4, 5].map((n) => (
                  <button
                    key={n}
                    onClick={() => setForm({ ...form, confidence: n })}
                    className={`w-7 rounded border py-1 text-[11px] ${
                      form.confidence === n
                        ? 'border-transparent bg-surface-3 text-gray-100'
                        : 'border-line text-gray-500'
                    }`}
                  >
                    {n}
                  </button>
                ))}
              </div>
            </Field>

            <div className="mt-3 grid gap-3">
              <Field label="Mentalidad">
                <input
                  value={form.mindset}
                  onChange={(e) => setForm({ ...form, mindset: e.target.value })}
                  list="journal-mindsets"
                  placeholder="Ej. Paciente"
                  className="w-full rounded border border-line bg-surface-2 px-2 py-1.5 text-xs text-gray-200 placeholder:text-faint"
                />
              </Field>
              <datalist id="journal-mindsets">
                {(values?.mindsets ?? []).map((m) => <option key={m} value={m} />)}
              </datalist>

              <Field label="Estrategia">
                <input
                  value={form.strategy}
                  onChange={(e) => setForm({ ...form, strategy: e.target.value })}
                  list="journal-strategies"
                  placeholder="Seleccioná o creá una etiqueta"
                  className="w-full rounded border border-line bg-surface-2 px-2 py-1.5 text-xs text-gray-200 placeholder:text-faint"
                />
              </Field>
              <datalist id="journal-strategies">
                {(values?.strategies ?? []).map((m) => <option key={m} value={m} />)}
              </datalist>

              <Field label="Etiquetas">
                <div className="flex gap-1.5">
                  <input
                    value={newTag}
                    onChange={(e) => setNewTag(e.target.value)}
                    onKeyDown={(e) => e.key === 'Enter' && (e.preventDefault(), addTag())}
                    placeholder="Nueva etiqueta"
                    className="flex-1 rounded border border-line bg-surface-2 px-2 py-1.5 text-xs text-gray-200 placeholder:text-faint"
                  />
                  <button
                    onClick={addTag}
                    className="rounded border border-line px-2.5 py-1 text-[11px] text-gray-300 hover:bg-surface-3"
                  >
                    Añadir
                  </button>
                </div>
              </Field>

              {form.tags.length > 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {form.tags.map((t) => (
                    <button
                      key={t}
                      onClick={() => setForm({ ...form, tags: form.tags.filter((x) => x !== t) })}
                      className="rounded-full border border-line bg-surface-2 px-2 py-0.5 text-[10px] text-gray-300 hover:border-bear hover:text-bear"
                      title="Quitar"
                    >
                      {t} ×
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>

        {error && <p className="px-5 pb-2 text-xs text-bear">No se pudo guardar: {error}</p>}

        <div className="flex justify-end gap-2 border-t border-line-soft px-5 py-3">
          <button onClick={onClose} className="rounded border border-line px-3 py-1.5 text-xs text-gray-400">
            Cancelar
          </button>
          <button
            onClick={save}
            disabled={saving}
            className="rounded bg-accent px-3 py-1.5 text-xs font-medium text-black disabled:opacity-50"
          >
            {saving ? 'Guardando…' : 'Guardar'}
          </button>
        </div>
      </div>
    </div>
  );
}

function ReadOnly({ label, value, tone = 'text-gray-200' }) {
  return (
    <div className="rounded border border-line-soft bg-surface-2 p-2">
      <p className="text-[9.5px] uppercase tracking-wider text-faint">{label}</p>
      <p className={`mt-0.5 break-all font-mono text-[11px] tabular-nums ${tone}`}>{value ?? '—'}</p>
    </div>
  );
}

// ── Cuentas ────────────────────────────────────────────────────────────────

/**
 * Alta de una cuenta.
 *
 * El secret se manda una vez y no vuelve nunca: el servidor lo guarda
 * cifrado y de ahí en más sólo devuelve la máscara de la api key. Por eso
 * el formulario no tiene modo "editar" — para cambiar una clave se borra
 * la cuenta y se agrega de nuevo, que es más corto que mantener un camino
 * de edición que tendría que recibir el secret otra vez igual.
 */
function AltaCuenta({ onAgregada }) {
  const [abierto, setAbierto] = useState(false);
  const [label, setLabel] = useState('');
  const [apiKey, setApiKey] = useState('');
  const [secret, setSecret] = useState('');
  const [guardando, setGuardando] = useState(false);
  const [error, setError] = useState(null);

  const limpiar = () => {
    setLabel('');
    setApiKey('');
    setSecret('');
    setError(null);
  };

  const guardar = async (e) => {
    e.preventDefault();
    setGuardando(true);
    setError(null);
    try {
      const r = await fetch(`${API}/cuentas`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          label: label.trim(),
          api_key: apiKey.trim(),
          secret_key: secret.trim(),
        }),
      });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) {
        setError(data.detail || `Error ${r.status}`);
        return;
      }
      limpiar();
      setAbierto(false);
      onAgregada(data);
    } catch (err) {
      setError(err.message);
    } finally {
      setGuardando(false);
    }
  };

  if (!abierto) {
    return (
      <button
        onClick={() => setAbierto(true)}
        className="rounded border border-line px-2.5 py-1 text-[11px] text-gray-300 hover:bg-surface-3"
      >
        + Agregar cuenta
      </button>
    );
  }

  return (
    <form
      onSubmit={guardar}
      className="mb-4 rounded-lg border border-line bg-surface-2 p-3"
    >
      <p className="mb-2 text-xs text-gray-200">Nueva cuenta de Bitunix</p>
      <div className="flex flex-col gap-2">
        <label className="flex flex-col gap-1">
          <span className="text-[10px] uppercase tracking-wider text-faint">
            Etiqueta
          </span>
          <input
            value={label}
            onChange={(e) => setLabel(e.target.value)}
            placeholder="Bitunix scalping"
            required
            maxLength={60}
            className="rounded border border-line bg-surface-3 px-2 py-1.5 text-xs text-gray-200"
          />
          <span className="text-[10px] text-faint">
            Con esta etiqueta se separan las operaciones de cada cuenta. Tiene
            que ser distinta de las que ya están.
          </span>
        </label>
        <label className="flex flex-col gap-1">
          <span className="text-[10px] uppercase tracking-wider text-faint">
            API key
          </span>
          <input
            value={apiKey}
            onChange={(e) => setApiKey(e.target.value)}
            autoComplete="off"
            spellCheck={false}
            required
            className="rounded border border-line bg-surface-3 px-2 py-1.5 font-mono text-xs text-gray-200"
          />
        </label>
        <label className="flex flex-col gap-1">
          <span className="text-[10px] uppercase tracking-wider text-faint">
            Secret key
          </span>
          {/*
            type=password para que no quede a la vista en una captura de
            pantalla ni en un screen share. No es seguridad —el valor está
            en el DOM igual— es higiene: es exactamente así como una clave
            termina pegada en un chat.
          */}
          <input
            type="password"
            value={secret}
            onChange={(e) => setSecret(e.target.value)}
            autoComplete="new-password"
            spellCheck={false}
            required
            className="rounded border border-line bg-surface-3 px-2 py-1.5 font-mono text-xs text-gray-200"
          />
        </label>
      </div>

      <p className="mt-2 text-[10px] leading-relaxed text-faint">
        Que sea de <strong className="text-gray-300">sólo lectura</strong>: sin
        trading y sin retiros. El journal nunca manda órdenes. La clave se
        prueba contra Bitunix antes de guardarse, y el secret queda cifrado —
        no vuelve a esta pantalla nunca más.
      </p>

      {error && <p className="mt-2 text-[11px] text-bear">{error}</p>}

      <div className="mt-3 flex gap-2">
        <button
          type="submit"
          disabled={guardando}
          className="rounded border border-line bg-surface-3 px-2.5 py-1 text-[11px] text-gray-200 hover:bg-surface-4 disabled:opacity-40"
        >
          {guardando ? 'Verificando la clave…' : 'Agregar y sincronizar'}
        </button>
        <button
          type="button"
          onClick={() => { limpiar(); setAbierto(false); }}
          className="rounded px-2.5 py-1 text-[11px] text-faint hover:text-gray-300"
        >
          Cancelar
        </button>
      </div>
    </form>
  );
}

function AccountsTab({ health, onSynced }) {
  const [syncing, setSyncing] = useState(false);
  const [result, setResult] = useState(null);

  // Configuradas que todavía no tienen fila en la base. Se cruzan por
  // etiqueta porque es la clave con la que el sync las da de alta.
  const sinSincronizar = (health?.cuentas_configuradas ?? []).filter(
    (c) => !(health?.accounts ?? []).some((a) => a.label === c.label),
  );

  // La config de cada cuenta por etiqueta, para saber de dónde viene y si
  // se puede borrar desde acá.
  const porEtiqueta = Object.fromEntries(
    (health?.cuentas_configuradas ?? []).map((c) => [c.label, c]),
  );

  const borrar = async (cred_id, label) => {
    // eslint-disable-next-line no-alert
    if (!window.confirm(
      `¿Quitar la clave de "${label}"?\n\n`
      + 'Las operaciones que ya trajo se quedan en el journal con sus '
      + 'anotaciones. Lo que se va es la credencial: esa cuenta deja de '
      + 'sincronizar.',
    )) return;
    await fetch(`${API}/cuentas/${cred_id}`, { method: 'DELETE' });
    onSynced();
  };

  const sync = async () => {
    setSyncing(true);
    setResult(null);
    try {
      const r = await fetch(`${API}/sync`, { method: 'POST' });
      setResult(await r.json());
      onSynced();
    } catch (e) {
      setResult({ ok: false, error: e.message });
    } finally {
      setSyncing(false);
    }
  };

  return (
    <Card
      title="Cuentas conectadas"
      icon="broadcast"
      actions={
        <div className="flex items-center gap-2">
          <AltaCuenta onAgregada={(d) => { setResult(d?.sync ?? null); onSynced(); }} />
          <button
            onClick={sync}
            disabled={syncing || !health?.credentials}
            className="rounded border border-line px-2.5 py-1 text-[11px] text-gray-300 hover:bg-surface-3 disabled:opacity-40"
          >
            {syncing ? 'Sincronizando…' : 'Sincronizar ahora'}
          </button>
        </div>
      }
    >
      <div className="mb-4 flex flex-wrap items-center gap-2 text-xs">
        <Badge tone={health?.credentials ? 'bull' : 'warn'}>
          {health?.credentials ? 'Credenciales cargadas' : 'Sin credenciales'}
        </Badge>
        {health?.sync_minutes && (
          <span className="text-faint">sincroniza cada {health.sync_minutes} min</span>
        )}
      </div>

      {/*
        Las cuentas CONFIGURADAS que todavía no sincronizaron nada.

        Antes la pantalla sólo listaba las cuentas de la base, que aparecen
        recién cuando un sync les trae operaciones. Al agregar una clave
        nueva la pantalla se veía exactamente igual que antes, así que no
        había forma de saber si la clave se había cargado — que es justo lo
        que uno quiere confirmar en ese momento.
      */}
      {sinSincronizar.length > 0 && (
        <div className="mb-3 flex flex-col gap-2">
          {sinSincronizar.map((c) => (
            <div
              key={c.variable}
              className="rounded-lg border border-dashed border-line bg-surface-2 p-3 text-xs"
            >
              <p className="text-gray-200">{c.label}</p>
              <p className="mt-0.5 text-faint">
                Configurada en <code className="text-gray-400">{c.variable}</code>, sin
                operaciones todavía. Aparece completa después del primer sync.
              </p>
            </div>
          ))}
        </div>
      )}

      {health?.cuentas_ilegibles?.length > 0 && (
        <p className="mb-3 rounded-lg border border-bear/40 bg-bear/5 p-3 text-[11px] text-bear">
          No se pueden leer las credenciales de{' '}
          {health.cuentas_ilegibles.join(', ')}: cambió la clave maestra
          (<code>JOURNAL_SECRET_KEY</code>) o se perdió el archivo{' '}
          <code>journal.key</code>. Hay que volver a cargarlas.
        </p>
      )}

      {health?.cuentas_en_conflicto?.length > 0 && (
        <p className="mb-3 rounded-lg border border-warn/40 bg-warn/5 p-3 text-[11px] text-warn">
          {health.cuentas_en_conflicto.join(', ')}: hay una cuenta con esa
          etiqueta en las variables de entorno y gana esa. La cargada acá no
          se sincroniza — ponele otra etiqueta.
        </p>
      )}

      {health?.cuentas_configuradas?.some((c) => c.origen === 'ui')
        && !health?.clave_en_el_entorno && (
        <p className="mb-3 text-[10px] leading-relaxed text-faint">
          Las claves cargadas acá se guardan cifradas con una clave maestra
          que vive en <code>journal.key</code>, al lado de la base. Para
          dejarla fuera del volumen, definí <code>JOURNAL_SECRET_KEY</code> en
          el entorno del servicio y volvé a cargar las cuentas.
        </p>
      )}

      {health?.cuentas_incompletas?.length > 0 && (
        <p className="mb-3 rounded-lg border border-bear/40 bg-bear/5 p-3 text-[11px] text-bear">
          Hay credenciales a medias: falta la API key o el secret de{' '}
          {health.cuentas_incompletas.join(', ')}. Esa cuenta no se sincroniza.
        </p>
      )}

      {!health?.accounts?.length && !sinSincronizar.length ? (
        <div className="text-sm text-faint">
          <p>Todavía no hay ninguna cuenta.</p>
          <p className="mt-2 text-xs">
            Agregala con <strong className="text-gray-300">+ Agregar cuenta</strong>,
            o por variables de entorno en el <code>.env</code> del servicio
            —la primera sin sufijo y las siguientes con <code>_2</code>,{' '}
            <code>_3</code>— si preferís que la clave no pase por el navegador.
          </p>
        </div>
      ) : (
        <div className="flex flex-col gap-2">
          {health.accounts.map((a) => (
            <div
              key={a.id}
              className="flex flex-wrap items-center gap-x-6 gap-y-1 rounded-lg border border-line-soft bg-surface-2 p-3 text-xs"
            >
              <div>
                <p className="text-[10px] uppercase tracking-wider text-faint">Cuenta</p>
                <p className="text-gray-200">{a.label}</p>
              </div>
              <div>
                <p className="text-[10px] uppercase tracking-wider text-faint">Exchange</p>
                <p className="text-gray-200">{a.exchange}</p>
              </div>
              <div>
                <p className="text-[10px] uppercase tracking-wider text-faint">Operaciones</p>
                <p className="font-mono tabular-nums text-gray-200">{a.trades}</p>
              </div>
              <div>
                <p className="text-[10px] uppercase tracking-wider text-faint">Último sync</p>
                <p className="text-gray-200">{fmtDate(a.last_sync_at)}</p>
              </div>
              <div>
                <p className="text-[10px] uppercase tracking-wider text-faint">Credencial</p>
                <p className="text-gray-200">
                  {porEtiqueta[a.label]
                    ? (porEtiqueta[a.label].origen === 'ui'
                        ? porEtiqueta[a.label].mask || 'cargada acá'
                        : porEtiqueta[a.label].variable)
                    : <span className="text-faint">sin credencial</span>}
                </p>
              </div>
              {/*
                El botón de borrar sólo aparece en las cuentas cargadas
                desde acá. Las de variables de entorno se sacan editando el
                .env y reiniciando: mostrarles un botón que no puede hacer
                eso sería mentirle al que lo aprieta.
              */}
              {porEtiqueta[a.label]?.origen === 'ui' && (
                <button
                  onClick={() => borrar(porEtiqueta[a.label].cred_id, a.label)}
                  className="ml-auto rounded border border-line px-2 py-0.5 text-[10px] text-faint hover:border-bear hover:text-bear"
                >
                  Quitar clave
                </button>
              )}
              {a.last_error && (
                <p className="w-full text-[11px] text-bear">Último error: {a.last_error}</p>
              )}
            </div>
          ))}
        </div>
      )}

      {result && (
        <div className="mt-3 text-xs">
          <p className={result.ok ? 'text-bull' : 'text-bear'}>
            {result.ok
              ? `Sync OK: ${result.received ?? 0} posiciones recibidas, ${result.new ?? 0} nuevas.`
              : `No se pudo sincronizar: ${result.error ?? 'alguna cuenta falló'}`}
          </p>
          {/*
            El detalle por cuenta. Con varias, el agregado no alcanza: un
            sync que trajo 40 operaciones puede tener una cuenta caída, y
            el total no lo dice.
          */}
          {result.cuentas?.length > 1 && (
            <ul className="mt-1 flex flex-col gap-0.5">
              {result.cuentas.map((c, i) => (
                <li key={c.cuenta ?? i} className={c.ok ? 'text-faint' : 'text-bear'}>
                  {c.cuenta ?? 'cuenta'}:{' '}
                  {c.ok ? `${c.received} recibidas, ${c.new} nuevas` : c.error}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </Card>
  );
}
