import { useCallback, useEffect, useState } from 'react';
import AppShell, { Card } from '../components/shell/AppShell.jsx';
import KpiCard, { KpiGrid } from '../components/ui/KpiCard.jsx';
import Badge from '../components/ui/Badge.jsx';
import Icon from '../components/ui/Icon.jsx';
import FlujosOnchain from '../components/FlujosOnchain.jsx';
import PerfilHyperliquid from '../components/PerfilHyperliquid.jsx';
import Estado from '../components/lt/Estado.jsx';
import { useMarketSync } from '../hooks/useMarketSync.js';

const POLL_MS = 60 * 1000;

/** nginx proxea /api/hlwhale/* al contenedor hyperliquid-whale-tracker en 127.0.0.1:8090. */
const API = '/api/hlwhale';

const EXPLORER_ADDRESS_URL_BASE = 'https://app.hyperliquid.xyz/explorer/address/';

const GLOSARIO = {
  carry:
    'Libro con casi todo el dinero de un solo lado y muchas posiciones distintas. No son N opiniones direccionales: es carry de funding — vender el perpetuo para cobrar la tasa, normalmente cubierto con spot que desde acá no se ve. Medido en vivo: estas mesas cobraron $108M de funding mientras PERDÍAN $138M en precio. Contarlas como "consenso bajista" sería leer una señal que no existe.',
  directional:
    'Libros mixtos o chicos, donde un corto sí puede ser una postura direccional real. Este es el grupo que vale mirar como señal — y aun así, siempre chequeando cuántas ballenas distintas lo sostienen.',
  concentracion:
    'Qué porcentaje del dinero direccional en ese activo viene de UNA sola ballena. Con 90%+ no hay consenso: hay una wallet grande y el resto mirando.',
  turnover:
    'Volumen operado en el último mes dividido por el capital de la cuenta. Un trader discrecional normal no rota muchas veces su capital en un mes; un market maker/bot sí, porque gana por spread en vez de por dirección. Medido en vivo (2026-09-09): sólo 2 de 30 wallets del top superaban 50x, con un salto claro frente al resto — ese es el umbral que separa "high_frequency" de "normal".',
  large:
    'El fill supera el piso absoluto en USD O el piso relativo al capital de esa wallet (lo que sea más bajo de los dos) — así no se pierden movimientos grandes de una wallet chica del top, ni movimientos grandes relativos de una wallet gigante.',
  biasFlip:
    'El fill invierte el signo de la posición neta en ese activo (de largo a corto o viceversa). Abrir una posición nueva desde cero no cuenta como flip — no hay sesgo previo que invertir.',
  hft:
    'Wallets clasificadas como "alta frecuencia" (turnover mensual por encima del umbral) quedan visibles acá pero NO se pollean sus fills — su volumen de microtrading de spread no es la señal que interesa seguir, y pollearlas gastaría recursos en datos que nunca van a alertar.',
};

const fmtUsd = (v) =>
  v == null ? '—' : Math.abs(v) >= 1e9 ? `$${(v / 1e9).toFixed(2)}B` : Math.abs(v) >= 1e6 ? `$${(v / 1e6).toFixed(1)}M` : Math.abs(v) >= 1e3 ? `$${(v / 1e3).toFixed(0)}K` : `$${v.toFixed(0)}`;
const fmtAddr = (a) => (a ? `${a.slice(0, 6)}…${a.slice(-4)}` : '—');
const fmtPnl = (v) => (v == null ? '—' : `${v >= 0 ? '+' : ''}${fmtUsd(v)}`);
const fmtTurnover = (v) => (v == null ? 'sin dato' : `${v.toFixed(1)}x`);
const fmtTs = (epochMs) => {
  if (!epochMs) return '—';
  const d = new Date(epochMs);
  return d.toISOString().replace('T', ' ').slice(0, 19) + ' UTC';
};

const STYLE_TONE = { normal: 'info', high_frequency: 'muted' };
const STYLE_LABEL = { normal: 'discrecional', high_frequency: 'alta frecuencia' };

/**
 * Esqueleto mientras cargan los cinco endpoints del tracker.
 *
 * Un "cargando…" centrado durante varios segundos no dice si la página está
 * funcionando o colgada. El esqueleto muestra la FORMA de lo que viene, así
 * la espera se lee como carga y no como falla — y de paso evita el salto de
 * layout cuando los datos llegan.
 */
function Skeleton() {
  // Mismo esqueleto del sistema (lt-skel): su pulso se apaga con el interruptor "Movimiento" y con prefers-reduced-motion.
  const barra = (ancho, alto, extra = {}) => <span className="lt-skel" style={{ width: ancho, height: alto, ...extra }} />;
  return (
    <div className="flex flex-col gap-4" role="status" aria-busy="true" aria-live="polite">
      <span className="lt-sr">Cargando…</span>
      <div className="grid gap-2.5" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))' }} aria-hidden="true">
        {Array.from({ length: 4 }).map((_, i) => (
          <div key={i} className="lt-card" style={{ padding: 'var(--sp-4)', gap: 'var(--sp-2)' }}>
            {barra(64, 8)}
            {barra(96, 20, { marginTop: 'var(--sp-1)' })}
            {barra(80, 8)}
          </div>
        ))}
      </div>

      {Array.from({ length: 2 }).map((_, i) => (
        <div key={i} className="lt-card" style={{ padding: 'var(--sp-5)', gap: 'var(--sp-4)' }} aria-hidden="true">
          {barra(160, 10)}
          <div className="flex flex-col gap-2">
            {Array.from({ length: 5 }).map((__, j) => (
              <span key={j} className="lt-skel" style={{ width: '100%', height: 32, opacity: 1 - j * 0.15 }} />
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}

/** El contenido sin el shell, para montarlo como pestaña en /smart-money/. */
/**
 * `vista` reparte las tarjetas entre las pestañas de Smart Money:
 *   ballenas   consenso, ranking, posiciones y wallets seguidas
 *   flujos     dinero on-chain (estilo Whale Alert)
 *   actividad  estado del servicio, alertas, fills y cómo leer
 * Sin `vista` se muestra todo, como antes.
 */
export function WhaleTrackerContent({ vista } = {}) {
  const ver = (v) => !vista || vista === v;
  useMarketSync();
  const [health, setHealth] = useState(null);
  const [walletsData, setWalletsData] = useState(null);
  const [alertsData, setAlertsData] = useState(null);
  const [fillsData, setFillsData] = useState(null);
  const [consensusData, setConsensusData] = useState(null);
  const [positionsData, setPositionsData] = useState(null);
  const [muestraData, setMuestraData] = useState(null);
  const [rankingData, setRankingData] = useState(null);
  const [flujos, setFlujos] = useState(null);
  const [err, setErr] = useState(null);
  const [loading, setLoading] = useState(true);
  const [onlyFlagged, setOnlyFlagged] = useState(true);
  const [styleFilter, setStyleFilter] = useState('');

  const load = useCallback(async () => {
    try {
      const [h, w, a, f, c, p, rk, fl, mu] = await Promise.all([
        fetch(`${API}/health`).then((r) => {
          if (!r.ok) throw new Error(`HTTP ${r.status}`);
          return r.json();
        }),
        fetch(`${API}/wallets`).then((r) => (r.ok ? r.json() : null)),
        fetch(`${API}/alerts?limit=30`).then((r) => (r.ok ? r.json() : null)),
        fetch(`${API}/fills?limit=100&only_flagged=${onlyFlagged}`).then((r) => (r.ok ? r.json() : null)),
        fetch(`${API}/consensus?limit=15`).then((r) => (r.ok ? r.json() : null)),
        fetch(`${API}/positions`).then((r) => (r.ok ? r.json() : null)),
        fetch(`${API}/ranking`).then((r) => (r.ok ? r.json() : null)),
        fetch('/api/flujos.json', { cache: 'no-store' }).then((r) => (r.ok ? r.json() : null)).catch(() => null),
        // Curadas + muestra ampliada (cuentas grandes seguidas sólo por sus posiciones): alimenta el mapa de liquidación real. Si falta, se usa /positions.
        fetch(`${API}/muestra-posiciones`).then((r) => (r.ok ? r.json() : null)).catch(() => null),
      ]);
      setHealth(h);
      setWalletsData(w);
      setAlertsData(a);
      setFillsData(f);
      setConsensusData(c);
      setPositionsData(p);
      setMuestraData(mu);
      setRankingData(rk);
      setFlujos(fl);
      setErr(null);
    } catch (e) {
      setErr(e.message);
    } finally {
      setLoading(false);
    }
  }, [onlyFlagged]);

  useEffect(() => {
    load();
    const id = window.setInterval(load, POLL_MS);
    return () => window.clearInterval(id);
  }, [load]);

  const shell = (children) => <>{children}</>;

  if (loading && !health) {
    return shell(<Skeleton />);
  }

  if (err && !health) {
    return shell(
      <Card icon="broadcast" title="Whale Tracker">
        <Estado tipo="error" compacto titulo="No se pudo consultar el Whale Tracker" detalle={err} />
        <p className="mt-2 text-[length:var(--fs-2xs)] text-faint">
          Corre en un contenedor aparte. Verificá con:{' '}
          <code className="rounded bg-surface-3 px-1.5 py-0.5">docker ps | grep hyperliquid-whale-tracker</code>
        </p>
      </Card>
    );
  }

  const wallets = walletsData?.wallets ?? [];
  const visibleWallets = styleFilter ? wallets.filter((w) => w.trading_style === styleFilter) : wallets;
  const alerts = alertsData?.alerts ?? [];
  const fills = fillsData?.fills ?? [];

  return shell(
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <span className="text-[length:var(--fs-2xs)] text-faint">
          {health?.recent_runs?.[0]?.ts ? `Último ciclo: ${health.recent_runs[0].ts} UTC` : ''}
        </span>
        <Badge tone="warn">sólo lectura · material de research, no señales de compra</Badge>
      </div>

      {ver('ballenas') && <ConsensusCard data={consensusData} />}

      {ver('flujos') && <FlujosOnchain data={flujos} />}

      {ver('ballenas') && <RankingCard data={rankingData} />}

      {ver('ballenas') && <PerfilHyperliquid data={muestraData?.wallets?.length ? muestraData : positionsData} />}

      {ver('ballenas') && <PosicionesCard data={positionsData} />}

      {ver('actividad') && <StatusBar health={health} />}

      {ver('ballenas') && (
      <Card
        icon="flows"
        title="Wallets trackeadas"
        actions={
          <select
            value={styleFilter}
            onChange={(e) => setStyleFilter(e.target.value)}
            className="rounded-md border border-line bg-surface-2 px-2 py-1 text-[length:var(--fs-2xs)] text-dim focus:border-info focus:outline-none"
          >
            <option value="">todas</option>
            <option value="normal">sólo discrecionales</option>
            <option value="high_frequency">sólo alta frecuencia</option>
          </select>
        }
      >
        <div className="lt-table-wrap">
          <table className="lt-table lt-table--compact">
            <thead>
              <tr>
                <th>Rank</th>
                <th>Wallet</th>
                <th className="is-num">PnL histórico</th>
                <th className="is-num">Capital</th>
                <th className="is-num">
                  Turnover mensual <Info text={GLOSARIO.turnover} />
                </th>
                <th>
                  Estilo <Info text={GLOSARIO.hft} />
                </th>
              </tr>
            </thead>
            <tbody>
              {visibleWallets.map((w) => {
                const isHft = w.trading_style === 'high_frequency';
                return (
                  <tr key={w.address} className={`${isHft ? 'opacity-60' : ''}`}>
                    <td className="tabular lt-muted">#{w.rank}</td>
                    <td>
                      <a
                        href={`${EXPLORER_ADDRESS_URL_BASE}${w.address}`}
                        target="_blank"
                        rel="noreferrer"
                        className="font-semibold text-info hover:underline"
                      >
                        {fmtAddr(w.address)}
                      </a>
                    </td>
                    <td className="tabular is-num font-semibold lt-pos">{fmtPnl(w.pnl_alltime)}</td>
                    <td className="tabular is-num lt-muted">{fmtUsd(w.account_value)}</td>
                    <td className="tabular is-num lt-muted">{fmtTurnover(w.month_turnover)}</td>
                    <td>
                      <Badge tone={STYLE_TONE[w.trading_style] ?? 'muted'} size="sm">
                        {STYLE_LABEL[w.trading_style] ?? 'sin clasificar'}
                      </Badge>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <p className="mt-3 text-[length:var(--fs-2xs)] text-faint">
          Mostrando {visibleWallets.length} de {wallets.length} — las de "alta frecuencia" se ven atenuadas: siguen
          visibles pero no se pollean sus fills.
        </p>
      </Card>
      )}

      {ver('actividad') && (<>
      <Card icon="megaphone" title="Alertas enviadas" actions={<Badge tone="muted">últimas {alerts.length}</Badge>}>
        {!alerts.length ? (
          <div className="py-8 text-center">
            <Icon name="megaphone" className="mx-auto h-6 w-6 text-faint" />
            <p className="mt-3 text-[length:var(--fs-xs)] font-semibold text-dim">Todavía no se envió ninguna alerta</p>
            <p className="mx-auto mt-2 max-w-[62ch] text-[length:var(--fs-2xs)] leading-relaxed text-faint">
              Se dispara sola cuando alguna wallet trackeada mueve más del umbral configurado o invierte su sesgo en
              un activo. No hay nada que arreglar mientras tanto.
            </p>
          </div>
        ) : (
          <div className="lt-table-wrap">
            <table className="lt-table lt-table--compact">
              <thead>
                <tr>
                  <th>Hora</th>
                  <th>Wallet</th>
                  <th>Activo</th>
                  <th>Motivo</th>
                  <th className="is-num">Notional</th>
                  <th>Envío</th>
                </tr>
              </thead>
              <tbody>
                {alerts.map((a) => (
                  <tr key={a.id}>
                    <td className="tabular lt-muted">{a.sent_at}</td>
                    <td className="font-semibold text-info">{fmtAddr(a.wallet)}</td>
                    <td className="text-txt">{a.coin}</td>
                    <td className="lt-muted">{a.reason}</td>
                    <td className="tabular is-num lt-muted">{fmtUsd(a.notional_usd)}</td>
                    <td>
                      <Badge tone={a.sent_ok ? 'bull' : 'bear'} size="sm">
                        {a.sent_ok ? 'enviada' : 'falló'}
                      </Badge>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Card
        icon="price"
        title="Fills recientes"
        actions={
          <label className="flex items-center gap-1.5 text-[length:var(--fs-2xs)] text-dim">
            <input
              type="checkbox"
              checked={onlyFlagged}
              onChange={(e) => setOnlyFlagged(e.target.checked)}
              className="accent-warn"
            />
            sólo grandes / cambio de sesgo
          </label>
        }
      >
        {!fills.length ? (
          <p className="py-8 text-center text-[length:var(--fs-2xs)] text-faint">
            Sin fills {onlyFlagged ? 'grandes o con cambio de sesgo' : ''} todavía en esta ventana.
          </p>
        ) : (
          <div className="max-h-[420px] overflow-y-auto overflow-x-auto rounded-lg border border-line-soft">
            <table className="lt-table lt-table--compact">
              <thead className="sticky top-0 z-10 bg-surface-2">
                <tr>
                  <th>Hora</th>
                  <th>Wallet</th>
                  <th>Activo</th>
                  <th>Lado</th>
                  <th className="is-num">Notional</th>
                  <th className="is-num">PnL cerrado</th>
                  <th>Flags</th>
                </tr>
              </thead>
              <tbody>
                {fills.map((f) => (
                  <tr key={f.id}>
                    <td className="tabular lt-muted">{fmtTs(f.fill_time)}</td>
                    <td className="font-semibold text-info">{fmtAddr(f.wallet)}</td>
                    <td className="text-txt">{f.coin}</td>
                    <td className="lt-muted">{f.dir || (f.side === 'B' ? 'compra' : 'venta')}</td>
                    <td className="tabular is-num lt-muted">{fmtUsd(f.notional_usd)}</td>
                    <td className={`tabular is-num ${ f.closed_pnl> 0 ? 'lt-pos' : f.closed_pnl < 0 ? 'lt-neg' : 'lt-muted' }`}>
                      {f.closed_pnl ? fmtPnl(f.closed_pnl) : '—'}
                    </td>
                    <td>
                      <div className="flex flex-wrap gap-1">
                        {!!f.is_large && (
                          <Badge tone="warn" size="sm" title={GLOSARIO.large}>
                            grande
                          </Badge>
                        )}
                        {!!f.is_bias_flip && (
                          <Badge tone="warn" size="sm" title={GLOSARIO.biasFlip}>
                            cambio de sesgo
                          </Badge>
                        )}
                        {!f.is_large && !f.is_bias_flip && <span className="text-[length:var(--fs-2xs)] text-faint">—</span>}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Card icon="regime" title="Cómo leer esto">
        <p className="text-[length:var(--fs-2xs)] leading-relaxed text-dim">
          Este panel identifica automáticamente a los traders más rentables de Hyperliquid (vía su leaderboard
          oficial) y avisa por Telegram cuando alguno mueve una posición grande o invierte su sesgo en un activo. Es{' '}
          <b className="text-txt">material de research para decisión humana, no una señal de compra</b>. El servicio
          es de sólo lectura: no firma transacciones, no tiene wallet, no toca claves privadas.
        </p>
        <p className="mt-2 text-[length:var(--fs-2xs)] leading-relaxed text-dim">
          El punto más importante del panel:{' '}
          <b className="text-txt">la mayor parte del dinero corto NO es una apuesta bajista</b>. Son mesas de carry
          cobrando la tasa de funding, cubiertas con spot que desde acá no se ve — se midió que cobraron $108M de
          funding mientras perdían $138M en precio. Por eso el consenso separa los dos grupos y nunca los suma: si
          los mezclara, BTC aparecería "98% corto" cuando lo direccional real es bastante más parejo.
        </p>
        <p className="mt-2 text-[length:var(--fs-2xs)] leading-relaxed text-dim">
          Las wallets de alta frecuencia (market makers) quedan visibles pero no se pollean ni entran al consenso —
          su libro es inventario, ni carry ni dirección. Y ojo con la columna de concentración: varios "100% corto"
          son una sola ballena, no un consenso.
        </p>
      </Card>
      </>)}
    </div>
  );
}

const fmtPx = (v) =>
  v == null ? '—' : v >= 100 ? v.toLocaleString('en-US', { maximumFractionDigits: 0 }) : v >= 1 ? v.toFixed(2) : v.toPrecision(3);

/**
 * Las ballenas que operan de verdad y lo que tienen abierto AHORA. Sin market makers: esos ganan por
 * spread y su libro (largo y corto casi iguales) no dice hacia dónde van. Orden: mayor exposición.
 */
function PosicionesCard({ data }) {
  // Primero las que apuestan a una dirección; las de carry (corto en perpetuos cubierto con spot, para
  // cobrar funding) al final y marcadas: su "corto de $276M" no es una apuesta bajista.
  const wallets = [...(data?.wallets ?? [])].sort(
    (a, b) => (a.book_style === 'carry') - (b.book_style === 'carry'),
  );
  return (
    <Card
      icon="flows"
      title="Ballenas y sus posiciones"
      actions={<Badge tone="muted">{wallets.length} con posiciones abiertas</Badge>}
    >
      {wallets.length === 0 ? (
        <p className="text-xs text-dim">Todavía no hay un snapshot de posiciones.</p>
      ) : (
        <div className="space-y-2">
          {wallets.map((w) => {
            const total = (w.long_usd || 0) + (w.short_usd || 0);
            const sesgo = total ? ((w.long_usd || 0) / total) * 100 : 50;
            return (
              <details key={w.wallet} className="rounded-md border border-line-soft bg-surface-2/40 px-3 py-2">
                <summary className="flex cursor-pointer flex-wrap items-center gap-x-4 gap-y-1 text-[length:var(--fs-2xs)]">
                  <a
                    href={`${EXPLORER_ADDRESS_URL_BASE}${w.wallet}`}
                    target="_blank"
                    rel="noreferrer"
                    onClick={(e) => e.stopPropagation()}
                    className="font-semibold text-info hover:underline"
                  >
                    {fmtAddr(w.wallet)}
                  </a>
                  <span className="tabular text-dim">cuenta {fmtUsd(w.perps_account_value)}</span>
                  <span className="tabular text-dim">expuesta {fmtUsd(total)}</span>
                  <span className="flex w-28 items-center" title={`Largo ${fmtUsd(w.long_usd)} · Corto ${fmtUsd(w.short_usd)}`}>
                    <span className="lt-ancho h-1.5 bg-bull" style={{ width: `${sesgo}%` }} />
                    <span className="lt-ancho h-1.5 bg-bear" style={{ width: `${100 - sesgo}%` }} />
                  </span>
                  <span className={`tabular font-semibold ${(w.unrealized_pnl || 0) >= 0 ? 'text-bull' : 'text-bear'}`}>
                    {fmtPnl(w.unrealized_pnl)} no realizado
                  </span>
                  <span className="text-faint">{w.n_positions} posiciones</span>
                  {w.book_style === 'carry' && (
                    <Badge
                      tone="muted"
                      size="sm"
                      title="Cortos en perpetuos cubiertos con spot para cobrar funding: no es una apuesta a que el precio baje."
                    >
                      carry · cubierta
                    </Badge>
                  )}
                </summary>
                <div className="mt-2 overflow-x-auto">
                  <table className="lt-table lt-table--compact">
                    <thead>
                      <tr>
                        <th>Activo</th>
                        <th>Lado</th>
                        <th className="is-num">Tamaño</th>
                        <th className="is-num">Entrada</th>
                        <th className="is-num">Liquidación</th>
                        <th className="is-num">Apal.</th>
                        <th className="is-num">PnL no real.</th>
                      </tr>
                    </thead>
                    <tbody>
                      {w.positions.map((p) => (
                        <tr key={p.coin}>
                          <td className="font-semibold">{p.coin}</td>
                          <td className={`${p.szi>= 0 ? 'lt-pos' : 'lt-neg'}`}>{p.szi >= 0 ? 'largo' : 'corto'}</td>
                          <td className="tabular is-num">{fmtUsd(p.position_value_usd)}</td>
                          <td className="tabular is-num lt-muted">{fmtPx(p.entry_px)}</td>
                          <td className="tabular is-num lt-muted">{fmtPx(p.liquidation_px)}</td>
                          <td className="tabular is-num lt-muted">{p.leverage != null ? `${p.leverage.toFixed(0)}x` : '—'}</td>
                          <td className={`tabular is-num ${(p.unrealized_pnl || 0)>= 0 ? 'lt-pos' : 'lt-neg'}`}>{fmtPnl(p.unrealized_pnl)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </details>
            );
          })}
        </div>
      )}
      <p className="mt-3 text-[length:var(--fs-2xs)] text-faint">
        Sólo wallets discrecionales: los market makers (alta frecuencia) están excluidos. Snapshot cada 15 minutos
        {data?.snapshot_at ? ` · último ${data.snapshot_at} UTC` : ''}.
      </p>
    </Card>
  );
}

const fmtBps = (v) => (v == null ? '—' : `${v >= 0 ? '+' : ''}${v.toFixed(0)}`);

/** Lo que dice la prueba de persistencia, en una frase y sin forzarla. */
function veredictoPersistencia(p) {
  if (!p?.disponible) return { tono: 'muted', texto: 'Todavía no hay datos para saber si las mejores se mantienen.' };
  const mejora = p.top_h2_bps - p.todas_h2_bps;
  if (mejora > 25 && (p.correlacion_mitades ?? 0) > 0.3) {
    return { tono: 'bull', texto: 'Hay señal de persistencia: las mejores de la primera mitad siguieron mejor que el resto en la segunda.' };
  }
  return {
    tono: 'warn',
    texto: 'Todavía no se puede afirmar que las mejores se mantengan: las que lideraban la primera mitad no rindieron claramente más que el resto en la segunda.',
  };
}

/**
 * Qué ballenas aciertan sus entradas. La ventaja es el movimiento del precio DESPUÉS de entrar (a favor de
 * la dirección elegida) menos lo que rinde entrar a ciegas en esa moneda y dirección: así estar corto
 * mientras todo cae no cuenta como talento.
 */
function RankingCard({ data }) {
  const wallets = data?.wallets ?? [];
  const obs = data?.en_observacion ?? [];
  const v = veredictoPersistencia(data?.persistencia);
  const p = data?.persistencia;
  return (
    <Card
      icon="flows"
      title="Ranking: ¿quién acierta sus entradas?"
      actions={<Badge tone="muted">{wallets.length} con datos · {obs.length} en observación</Badge>}
    >
      {wallets.length === 0 ? (
        <p className="text-xs text-dim">Todavía no se calculó el ranking (se actualiza cada hora).</p>
      ) : (
        <>
          <div className="lt-table-wrap">
            <table className="lt-table lt-table--compact">
              <thead>
                <tr>
                  <th>#</th>
                  <th>Wallet</th>
                  <th className="is-num">Días</th>
                  <th className="is-num" title="Ventaja a 24 h tras entrar, en puntos básicos (0,01%), descontando lo que rinde entrar a ciegas">Ventaja 24 h</th>
                  <th className="is-num">Ventaja 4 h</th>
                  <th className="is-num" title="Ventaja en la 1ª y en la 2ª mitad de sus días: si las dos son positivas, no fue una sola racha">1ª / 2ª mitad</th>
                  <th className="is-num" title="Cierres con ganancia sobre cierres totales">Acierto</th>
                  <th className="is-num">PnL neto</th>
                  <th title="Significativa = supera el azar aun corrigiendo por mirar a tantas ballenas a la vez">Confianza</th>
                </tr>
              </thead>
              <tbody>
                {wallets.map((w) => (
                  <tr key={w.wallet}>
                    <td className="tabular lt-muted">{w.posicion}</td>
                    <td>
                      <a href={`${EXPLORER_ADDRESS_URL_BASE}${w.wallet}`} target="_blank" rel="noreferrer"
                         className="font-semibold text-info hover:underline">{fmtAddr(w.wallet)}</a>
                    </td>
                    <td className="tabular is-num lt-muted">{w.dias_24h}</td>
                    <td className={`tabular is-num font-semibold ${w.ventaja_24h_bps>= 0 ? 'lt-pos' : 'lt-neg'}`}>{fmtBps(w.ventaja_24h_bps)} pb</td>
                    <td className={`tabular is-num ${w.ventaja_4h_bps>= 0 ? 'lt-pos' : 'lt-neg'}`}>{fmtBps(w.ventaja_4h_bps)}</td>
                    <td className="tabular is-num lt-muted">{fmtBps(w.h1_bps)} / {fmtBps(w.h2_bps)}</td>
                    <td className="tabular is-num lt-muted">{w.acierto_cierres_pct != null ? `${w.acierto_cierres_pct}%` : '—'}</td>
                    <td className={`tabular is-num ${(w.pnl_neto || 0)>= 0 ? 'lt-pos' : 'lt-neg'}`}>{fmtPnl(w.pnl_neto)}</td>
                    <td>
                      {w.significativa
                        ? <Badge tone={w.dias_24h >= 20 ? 'bull' : 'warn'} size="sm">{w.dias_24h >= 20 ? 'significativa' : 'significativa, pocos días'}</Badge>
                        : <Badge tone="muted" size="sm">no distinguible del azar</Badge>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="mt-3 rounded-md border border-line-soft bg-surface-2/40 p-3 text-[length:var(--fs-2xs)]">
            <p className="font-semibold">¿Sirve seguir a las primeras?</p>
            <p className="mt-1 text-dim">{v.texto}</p>
            {p?.disponible && (
              <p className="mt-1 text-[length:var(--fs-2xs)] text-faint">
                Ordenadas sólo con la primera mitad de la ventana, las {p.top_k} mejores tuvieron {fmtBps(p.top_h2_bps)} pb
                en la segunda; el promedio de las {p.n} ballenas fue {fmtBps(p.todas_h2_bps)} pb
                (correlación entre mitades {p.correlacion_mitades ?? '—'}).
              </p>
            )}
          </div>
        </>
      )}
      {obs.length > 0 && (
        <p className="mt-3 text-[length:var(--fs-2xs)] text-faint">
          En observación (menos de {data?.min_dias ?? 8} días medibles desde que se las sigue): {obs.length} ballenas.
          Entran al ranking solas cuando junten datos.
        </p>
      )}
      <p className="mt-2 text-[length:var(--fs-2xs)] text-faint">
        Ventana: {data?.ventana?.desde ?? '—'} a {data?.ventana?.hasta ?? '—'}. Sólo cuentan las entradas hechas
        DESPUÉS de empezar a seguir a cada wallet (antes fue elegida por haber ganado: eso mediría el filtro, no
        la habilidad). Orden por el límite inferior de la ventaja a 24 h: pocas entradas no alcanzan para subir.
        pb = puntos básicos (100 pb = 1%). Material de research, no una recomendación.
      </p>
    </Card>
  );
}

function Info({ text }) {
  return (
    <span className="ml-1 inline-block cursor-help text-faint" title={text}>
      (?)
    </span>
  );
}

/**
 * La vista principal: qué están posicionando las ballenas, por activo.
 *
 * El carry va SEPARADO del direccional a propósito y nunca sumado — ver el
 * docstring de app/positions.py en el backend. Mezclarlos mostraría "98%
 * corto en BTC" cuando eso es una mesa cobrando funding, no una apuesta
 * bajista; es la lectura equivocada más cara que podría inducir este panel.
 */
function ConsensusCard({ data }) {
  if (!data) {
    return (
      <Card icon="derivatives" title="Consenso por activo">
        <p className="text-xs text-dim">No se pudo consultar el consenso.</p>
      </Card>
    );
  }
  if (!data.snapshot_at) {
    return (
      <Card icon="derivatives" title="Consenso por activo">
        <p className="py-6 text-center text-[length:var(--fs-2xs)] text-faint">
          Todavía no corrió ningún snapshot de posiciones. Se llena solo en el próximo ciclo.
        </p>
      </Card>
    );
  }

  const books = data.books ?? {};
  const dir = books.directional ?? { n_wallets: 0, long_usd: 0, short_usd: 0, unrealized_pnl: 0 };
  const carry = books.carry ?? { n_wallets: 0, long_usd: 0, short_usd: 0, funding_collected: 0, unrealized_pnl: 0 };
  const flat = books.flat ?? { n_wallets: 0 };

  const dirTotal = (dir.long_usd || 0) + (dir.short_usd || 0);
  const dirPctShort = dirTotal > 0 ? (dir.short_usd / dirTotal) * 100 : null;
  const assets = (data.assets ?? []).filter((a) => a.dir_total_usd > 0);

  return (
    <Card
      icon="derivatives"
      title="Consenso por activo"
      actions={<Badge tone="muted">{data.snapshot_at} UTC</Badge>}
    >
      {/* Titular: qué hace cada grupo, para no confundir carry con dirección. */}
      <div className="grid gap-2.5 sm:grid-cols-2">
        <div className="rounded-[var(--r-lg)] border border-line-soft bg-surface-2 p-3.5">
          <div className="mb-1.5 flex items-center gap-1.5">
            <span className="text-[length:var(--fs-2xs)] uppercase tracking-wider text-faint">
              Direccional — la señal que importa
            </span>
            <Info text={GLOSARIO.directional} />
          </div>
          <div className="flex items-baseline gap-2">
            <span className="tabular font-display text-[length:var(--fs-xl)] font-bold text-txt">
              {dirPctShort == null ? '—' : `${dirPctShort.toFixed(0)}% corto`}
            </span>
            <span className="text-[length:var(--fs-2xs)] text-faint">
              {dir.n_wallets} ballena{dir.n_wallets === 1 ? '' : 's'} · {fmtUsd(dirTotal)}
            </span>
          </div>
          <SideBar longUsd={dir.long_usd} shortUsd={dir.short_usd} />
          <p className="mt-1.5 text-[length:var(--fs-2xs)] text-faint">
            PnL de precio:{' '}
            <b className={dir.unrealized_pnl >= 0 ? 'text-bull' : 'text-bear'}>{fmtPnl(dir.unrealized_pnl)}</b>
          </p>
        </div>

        <div className="rounded-[var(--r-lg)] border border-line-soft bg-surface-2 p-3.5 opacity-75">
          <div className="mb-1.5 flex items-center gap-1.5">
            <span className="text-[length:var(--fs-2xs)] uppercase tracking-wider text-faint">
              Carry de funding — NO es señal direccional
            </span>
            <Info text={GLOSARIO.carry} />
          </div>
          <div className="flex items-baseline gap-2">
            <span className="tabular font-display text-[length:var(--fs-xl)] font-bold text-dim">
              {fmtUsd((carry.long_usd || 0) + (carry.short_usd || 0))}
            </span>
            <span className="text-[length:var(--fs-2xs)] text-faint">
              {carry.n_wallets} mesa{carry.n_wallets === 1 ? '' : 's'}
            </span>
          </div>
          <p className="mt-2 text-[length:var(--fs-2xs)] leading-relaxed text-faint">
            Cobraron <b className="text-bull">{fmtPnl(carry.funding_collected)}</b> de funding mientras perdían{' '}
            <b className="text-bear">{fmtPnl(carry.unrealized_pnl)}</b> en precio. Están cortas para cobrar la
            tasa, no porque esperen una caída.
          </p>
        </div>
      </div>

      {!assets.length ? (
        <p className="py-6 text-center text-[length:var(--fs-2xs)] text-faint">
          Ninguna ballena direccional tiene posiciones abiertas en este momento
          {flat.n_wallets ? ` (${flat.n_wallets} están planas)` : ''}.
        </p>
      ) : (
        <div className="mt-4 overflow-x-auto">
          <table className="lt-table lt-table--compact">
            <thead>
              <tr>
                <th>Activo</th>
                <th>Posicionamiento direccional</th>
                <th className="is-num">Dinero</th>
                <th className="is-cat">Ballenas</th>
                <th>
                  Concentración <Info text={GLOSARIO.concentracion} />
                </th>
                <th className="is-num">
                  Carry (aparte) <Info text={GLOSARIO.carry} />
                </th>
              </tr>
            </thead>
            <tbody>
              {assets.map((a) => {
                const pct = a.dir_pct_short;
                const concentrado = a.top_wallet_share != null && a.top_wallet_share >= 0.9;
                const carryUsd = (a.carry_long_usd || 0) + (a.carry_short_usd || 0);
                return (
                  <tr key={a.coin}>
                    <td className="font-semibold text-txt">{a.coin}</td>
                    <td style={{ minWidth: 160 }}>
                      <SideBar longUsd={a.dir_long_usd} shortUsd={a.dir_short_usd} />
                      <span className="mt-0.5 block text-[length:var(--fs-2xs)] text-faint">
                        {pct == null ? '—' : pct >= 0.5 ? `${(pct * 100).toFixed(0)}% corto` : `${((1 - pct) * 100).toFixed(0)}% largo`}
                      </span>
                    </td>
                    <td className="tabular is-num lt-muted">{fmtUsd(a.dir_total_usd)}</td>
                    <td className="tabular is-cat lt-muted">
                      <span className="text-bull">{a.dir_n_long}L</span>
                      <span className="text-faint"> / </span>
                      <span className="text-bear">{a.dir_n_short}S</span>
                    </td>
                    <td>
                      {concentrado ? (
                        <Badge tone="warn" size="sm">1 sola ballena</Badge>
                      ) : (
                        <span className="tabular text-[length:var(--fs-2xs)] text-faint">
                          {a.top_wallet_share == null ? '—' : `top ${(a.top_wallet_share * 100).toFixed(0)}%`}
                        </span>
                      )}
                    </td>
                    <td className="tabular is-num lt-muted">
                      {carryUsd > 0 ? fmtUsd(carryUsd) : '—'}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      <p className="mt-3 text-[length:var(--fs-2xs)] leading-relaxed text-faint">
        {flat.n_wallets > 0 && `${flat.n_wallets} ballenas del top están planas (sin posiciones abiertas). `}
        Sólo se ven las posiciones de perpetuos: si una mesa está cubierta con spot, esa pata no aparece acá — otro
        motivo para no leer los cortos de carry como una apuesta a la baja.
      </p>
    </Card>
  );
}

/** Barra largo/corto: la proporción se lee de un vistazo, sin hacer la cuenta. */
function SideBar({ longUsd = 0, shortUsd = 0 }) {
  const total = (longUsd || 0) + (shortUsd || 0);
  if (total <= 0) return <div className="h-1.5 rounded-full bg-surface-3" />;
  const longPct = (longUsd / total) * 100;
  return (
    <div className="flex h-1.5 overflow-hidden rounded-full bg-surface-3">
      <div className="lt-ancho bg-bull" style={{ width: `${longPct}%` }} title={`Largo ${fmtUsd(longUsd)}`} />
      <div className="lt-ancho bg-bear" style={{ width: `${100 - longPct}%` }} title={`Corto ${fmtUsd(shortUsd)}`} />
    </div>
  );
}

function StatusBar({ health }) {
  if (!health) {
    return (
      <Card icon="broadcast" title="Estado">
        <p className="text-xs text-dim">No se pudo consultar /api/health.</p>
      </Card>
    );
  }

  const runsByJob = {};
  for (const r of health.recent_runs ?? []) {
    if (!runsByJob[r.job]) runsByJob[r.job] = r; // ya viene ordenado DESC por ts
  }
  const jobLabel = { leaderboard_refresh: 'Leaderboard', fills_poll: 'Polling de fills' };

  return (
    <Card icon="broadcast" title="Estado">
      <KpiGrid>
        <KpiCard label="Wallets activas" value={health.wallets?.active ?? 0} delta={`${health.wallets?.total ?? 0} en total`} />
        <KpiCard
          label="Alta frecuencia (excluidas)"
          value={health.wallets?.high_frequency_excluded ?? 0}
          empty={!health.wallets?.high_frequency_excluded}
          info={GLOSARIO.hft}
        />
        {Object.entries(jobLabel).map(([job, label]) => {
          const r = runsByJob[job];
          return (
            <KpiCard
              key={job}
              label={label}
              value={r?.ts ?? '—'}
              status={r ? (r.ok ? 'ok' : 'error') : 'sin corridas'}
              statusTone={r?.ok ? 'bull' : 'bear'}
              delta={r?.detail}
              empty={!r}
            />
          );
        })}
        <KpiCard
          label="Umbral de alerta"
          value={health.config ? fmtUsd(health.config.min_notional_usd) : '—'}
          delta={health.config ? `o ${(health.config.min_notional_pct_of_account * 100).toFixed(0)}% del capital` : null}
        />
      </KpiGrid>
    </Card>
  );
}

export default function WhaleTrackerPage() {
  return (
    <AppShell title="Whale Tracker · Hyperliquid" activeHref="/smart-money/">
      <WhaleTrackerContent />
    </AppShell>
  );
}
