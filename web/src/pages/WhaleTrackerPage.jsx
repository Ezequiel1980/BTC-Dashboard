import { useCallback, useEffect, useState } from 'react';
import AppShell, { Card } from '../components/shell/AppShell.jsx';
import KpiCard, { KpiGrid } from '../components/ui/KpiCard.jsx';
import Badge from '../components/ui/Badge.jsx';
import Icon from '../components/ui/Icon.jsx';
import FlujosOnchain from '../components/FlujosOnchain.jsx';
import PerfilHyperliquid from '../components/PerfilHyperliquid.jsx';
import Estado from '../components/lt/Estado.jsx';
import Frescura from '../components/lt/Frescura.jsx';
import { useMarketSync } from '../hooks/useMarketSync.js';
import { fmtUsd, fmtPnl, fmtPx, snapshotIso, lecturaActivo, consensoValido, posicionesValidas } from '../lib/ballenasVista.js';

const POLL_MS = 60 * 1000;

/** nginx proxea /api/hlwhale/* al contenedor hyperliquid-whale-tracker en 127.0.0.1:8090. */
const API = '/api/hlwhale';

const EXPLORER_ADDRESS_URL_BASE = 'https://app.hyperliquid.xyz/explorer/address/';

const GLOSARIO = {
  carry:
    'Libro con casi todo el dinero de un solo lado y muchas posiciones distintas. No son N opiniones direccionales: es carry de funding — vender el perpetuo para cobrar la tasa, normalmente cubierto con spot que desde acá no se ve. En la medición del 9/9/2026 estas mesas habían cobrado $108M de funding mientras PERDÍAN $138M en precio (el dato vivo está en la tarjeta de carry). Contarlas como "consenso bajista" sería leer una señal que no existe.',
  directional:
    'Libros mixtos o chicos, donde un corto sí puede ser una postura direccional real. Es el grupo que se lee como contexto, y aun así conviene chequear cuántas ballenas distintas lo sostienen.',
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

const fmtAddr = (a) => (a ? `${a.slice(0, 6)}…${a.slice(-4)}` : '—');
const fmtTurnover = (v) => (v == null ? 'sin dato' : `${v.toFixed(1).replace('.', ',')}x`);
const fmtTs = (epochMs) => {
  if (!epochMs) return '—';
  const d = new Date(epochMs);
  return d.toISOString().replace('T', ' ').slice(0, 19) + ' UTC';
};

const STYLE_TONE = { normal: 'info', high_frequency: 'muted' };
const STYLE_LABEL = { normal: 'discrecional', high_frequency: 'alta frecuencia' };

/**
 * Pide un recurso y devuelve { ok, data, error }. Un 200 que no tiene la forma esperada (`validar`) cuenta como
 * error: nginx devuelve el index.html con 200 cuando falta una ruta, y eso no es dato.
 */
async function pedir(url, opciones, validar) {
  try {
    const r = await fetch(url, opciones);
    if (!r.ok) return { ok: false, error: `HTTP ${r.status}` };
    const data = await r.json();
    if (validar && !validar(data)) return { ok: false, error: 'la respuesta no tiene la forma esperada' };
    return { ok: true, data };
  } catch (e) {
    return { ok: false, error: e?.message || 'sin conexión' };
  }
}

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
  // Cada recurso guarda { data, error }: si una actualización falla se conserva la última lectura buena y se avisa.
  const [res, setRes] = useState({});
  const [health, setHealth] = useState(null);
  const [errHealth, setErrHealth] = useState(null);
  const [loading, setLoading] = useState(true);
  const [onlyFlagged, setOnlyFlagged] = useState(true);
  const [styleFilter, setStyleFilter] = useState('');

  const load = useCallback(async () => {
    // Sólo se pide lo que la pestaña muestra: antes cada una disparaba los nueve endpoints.
    const quiere = (v) => !vista || vista === v;
    const pedidos = {};
    if (quiere('ballenas')) {
      pedidos.consensus = pedir(`${API}/consensus?limit=15`, undefined, consensoValido);
      pedidos.positions = pedir(`${API}/positions`, undefined, posicionesValidas);
      // Curadas + muestra ampliada (cuentas grandes seguidas sólo por sus posiciones): alimenta el mapa de liquidación real. Si falta, se usa /positions.
      pedidos.muestra = pedir(`${API}/muestra-posiciones`, undefined, posicionesValidas);
      pedidos.ranking = pedir(`${API}/ranking`);
    }
    if (quiere('flujos')) pedidos.flujos = pedir('/api/flujos.json', { cache: 'no-store' });
    if (quiere('actividad')) {
      pedidos.wallets = pedir(`${API}/wallets`);
      pedidos.alerts = pedir(`${API}/alerts?limit=30`);
      pedidos.fills = pedir(`${API}/fills?limit=100&only_flagged=${onlyFlagged}`);
    }
    const [h, ...resto] = await Promise.all([pedir(`${API}/health`), ...Object.values(pedidos)]);
    if (h.ok) {
      setHealth(h.data);
      setErrHealth(null);
    } else {
      setErrHealth(h.error);
    }
    setRes((prev) => {
      const sig = { ...prev };
      Object.keys(pedidos).forEach((k, i) => {
        const r = resto[i];
        sig[k] = r.ok ? { data: r.data, error: null } : { data: prev[k]?.data ?? null, error: r.error };
      });
      return sig;
    });
    setLoading(false);
  }, [onlyFlagged, vista]);

  useEffect(() => {
    load();
    const id = window.setInterval(load, POLL_MS);
    return () => window.clearInterval(id);
  }, [load]);

  const shell = (children) => <>{children}</>;

  if (loading && !health) {
    return shell(<Skeleton />);
  }

  if (errHealth && !health) {
    return shell(
      <Card icon="broadcast" title="Whale Tracker">
        <Estado tipo="error" compacto titulo="No se pudo consultar el Whale Tracker" detalle={errHealth} onReintentar={load} />
        <p className="mt-2 text-[length:var(--fs-2xs)] text-faint">
          Corre en un contenedor aparte. Verificá con:{' '}
          <code className="rounded bg-surface-3 px-1.5 py-0.5">docker ps | grep hyperliquid-whale-tracker</code>
        </p>
      </Card>
    );
  }

  const consenso = res.consensus ?? {};
  const posiciones = res.positions ?? {};
  const muestra = res.muestra?.data?.wallets?.length ? res.muestra : null;
  const wallets = res.wallets?.data?.wallets ?? [];
  const visibleWallets = styleFilter ? wallets.filter((w) => w.trading_style === styleFilter) : wallets;
  const alerts = res.alerts?.data?.alerts ?? [];
  const fills = res.fills?.data?.fills ?? [];

  return shell(
    <div className="space-y-4">
      <p className="text-[length:var(--fs-xs)] text-dim">
        Sólo lectura. Contexto de research sobre lo que posiciona el dinero grande en Hyperliquid: no son señales de compra ni de venta.
      </p>

      {ver('ballenas') && <ResumenActivos r={consenso} onReintentar={load} />}

      {ver('ballenas') && (
        <PerfilHyperliquid
          data={muestra?.data ?? posiciones.data}
          error={muestra ? res.muestra.error : posiciones.error}
          onReintentar={load}
        />
      )}

      {ver('ballenas') && <ConsensusCard r={consenso} onReintentar={load} />}

      {ver('flujos') && <FlujosOnchain data={res.flujos?.data ?? null} />}

      {ver('ballenas') && <PosicionesCard r={posiciones} onReintentar={load} />}

      {ver('ballenas') && <RankingCard r={res.ranking ?? {}} onReintentar={load} />}

      {ver('actividad') && <StatusBar health={health} />}

      {ver('actividad') && (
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
          cobrando la tasa de funding, cubiertas con spot que desde acá no se ve — en la medición del 9/9/2026 cobraron
          $108M de funding mientras perdían $138M en precio. Por eso el consenso separa los dos grupos y nunca los suma: si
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

/** Estado de una tarjeta que lee un recurso: error sin dato previo, o la última lectura con aviso. */
function avisoRecurso(r, onReintentar, titulo) {
  if (!r?.error) return null;
  return (
    <Estado
      tipo="error"
      compacto
      titulo={r.data ? `${titulo}: no se pudo actualizar, se muestra la última lectura` : `${titulo}: no se pudo consultar`}
      detalle={r.error}
      onReintentar={onReintentar}
    />
  );
}

const PORCION_POSICIONES = 10;

/**
 * Las ballenas que operan de verdad y lo que tienen abierto AHORA. Sin market makers: esos ganan por
 * spread y su libro (largo y corto casi iguales) no dice hacia dónde van. Orden: direccionales primero,
 * y dentro de cada grupo, mayor exposición. Se muestran las primeras y el resto bajo demanda.
 */
function PosicionesCard({ r, onReintentar }) {
  const [todas, setTodas] = useState(false);
  const data = r?.data;
  // Primero las que apuestan a una dirección; las de carry (corto en perpetuos cubierto con spot, para
  // cobrar funding) al final y marcadas: su "corto de $276M" no es una apuesta bajista.
  const wallets = [...(data?.wallets ?? [])].sort(
    (a, b) => (a.book_style === 'carry') - (b.book_style === 'carry'),
  );
  const visibles = todas ? wallets : wallets.slice(0, PORCION_POSICIONES);
  const aviso = avisoRecurso(r, onReintentar, 'Posiciones');
  return (
    <Card
      icon="flows"
      title="Ballenas y sus posiciones"
      actions={
        <>
          <span className="lt-meta-time">{wallets.length} con posiciones abiertas</span>
          {data?.snapshot_at && <Frescura iso={snapshotIso(data.snapshot_at)} cadaMin={15} etiqueta="snapshot" />}
        </>
      }
    >
      {aviso}
      {wallets.length === 0 ? (
        !r?.error && <Estado tipo="vacio" compacto titulo="Todavía no hay un snapshot de posiciones" texto="El tracker lo arma cada 15 minutos; aparece solo en el próximo ciclo." />
      ) : (
        <div className="space-y-2">
          {visibles.map((w) => {
            const total = (w.long_usd || 0) + (w.short_usd || 0);
            const sesgo = total ? ((w.long_usd || 0) / total) * 100 : 50;
            const pnl = w.unrealized_pnl || 0;
            return (
              <details key={w.wallet} className="rounded-md border border-line-soft bg-surface-2/40 px-3 py-2">
                <summary className="flex cursor-pointer flex-wrap items-center gap-x-4 gap-y-1 text-[length:var(--fs-xs)]">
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
                  <span className="flex items-center gap-2" title={`Largo ${fmtUsd(w.long_usd)} · Corto ${fmtUsd(w.short_usd)}`}>
                    <span className="flex w-24 items-center">
                      <span className="lt-ancho h-1.5 bg-bull" style={{ width: `${sesgo}%` }} />
                      <span className="lt-ancho h-1.5 bg-bear" style={{ width: `${100 - sesgo}%` }} />
                    </span>
                    <span className="tabular text-dim">{Math.round(sesgo)}% largo</span>
                  </span>
                  <span className={`tabular font-semibold ${pnl >= 0 ? 'text-bull' : 'text-bear'}`}>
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
          {wallets.length > PORCION_POSICIONES && (
            <button type="button" className="lt-btn lt-btn--sm" onClick={() => setTodas((v) => !v)} aria-expanded={todas}>
              {todas ? `Mostrar sólo las primeras ${PORCION_POSICIONES}` : `Ver las ${wallets.length - PORCION_POSICIONES} restantes`}
            </button>
          )}
        </div>
      )}
      <p className="mt-3 text-[length:var(--fs-2xs)] text-faint">
        Sólo wallets discrecionales: los market makers (alta frecuencia) están excluidos. Primero las direccionales y al final las de carry.
      </p>
    </Card>
  );
}

const fmtBps = (v) => (v == null ? '—' : `${v >= 0 ? '+' : '−'}${Math.abs(v).toFixed(0)}`);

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
 *
 * Es información de método más que de lectura de mercado, por eso va al final y con cuatro columnas;
 * el detalle completo queda bajo un desplegable.
 */
function RankingCard({ r, onReintentar }) {
  const data = r?.data;
  const wallets = data?.wallets ?? [];
  const obs = data?.en_observacion ?? [];
  const v = veredictoPersistencia(data?.persistencia);
  const p = data?.persistencia;
  const nSignificativas = wallets.filter((w) => w.significativa).length;
  const aviso = avisoRecurso(r, onReintentar, 'Ranking');
  return (
    <Card
      icon="flows"
      title="Ranking: ¿quién acierta sus entradas?"
      actions={<span className="lt-meta-time">{wallets.length} con datos · {obs.length} en observación</span>}
    >
      {aviso}
      {wallets.length === 0 ? (
        !r?.error && <Estado tipo="vacio" compacto titulo="Todavía no se calculó el ranking" texto="Se actualiza cada hora." />
      ) : (
        <>
          <p className="mb-3 text-[length:var(--fs-sm)] text-txt">
            {nSignificativas === 0
              ? 'Ninguna wallet se distingue del azar todavía.'
              : `${nSignificativas} de ${wallets.length} wallets superan el azar, corrigiendo por mirar a tantas a la vez.`}
          </p>
          <div className="lt-table-wrap">
            <table className="lt-table lt-table--compact">
              <thead>
                <tr>
                  <th>Wallet</th>
                  <th className="is-num">Días</th>
                  <th className="is-num" title="Ventaja a 24 h tras entrar, en puntos básicos (0,01%), descontando lo que rinde entrar a ciegas">Ventaja 24 h</th>
                  <th title="Significativa = supera el azar aun corrigiendo por mirar a tantas ballenas a la vez">Confianza</th>
                </tr>
              </thead>
              <tbody>
                {wallets.map((w) => (
                  <tr key={w.wallet}>
                    <td>
                      <a href={`${EXPLORER_ADDRESS_URL_BASE}${w.wallet}`} target="_blank" rel="noreferrer"
                         className="font-semibold text-info hover:underline">{fmtAddr(w.wallet)}</a>
                    </td>
                    <td className="tabular is-num lt-muted">{w.dias_24h}</td>
                    <td className={`tabular is-num font-semibold ${w.ventaja_24h_bps>= 0 ? 'lt-pos' : 'lt-neg'}`}>{fmtBps(w.ventaja_24h_bps)} pb</td>
                    <td className="lt-muted">
                      {w.significativa
                        ? (w.dias_24h >= 20 ? 'significativa' : 'significativa, pocos días')
                        : 'no distinguible del azar'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <details className="mt-3">
            <summary className="cursor-pointer text-[length:var(--fs-xs)] text-dim">Ver todas las columnas</summary>
            <div className="lt-table-wrap mt-2">
              <table className="lt-table lt-table--compact">
                <thead>
                  <tr>
                    <th>#</th>
                    <th>Wallet</th>
                    <th className="is-num">Ventaja 4 h</th>
                    <th className="is-num" title="Ventaja en la 1ª y en la 2ª mitad de sus días: si las dos son positivas, no fue una sola racha">1ª / 2ª mitad</th>
                    <th className="is-num" title="Cierres con ganancia sobre cierres totales">Acierto</th>
                    <th className="is-num">PnL neto</th>
                  </tr>
                </thead>
                <tbody>
                  {wallets.map((w) => (
                    <tr key={w.wallet}>
                      <td className="tabular lt-muted">{w.posicion}</td>
                      <td className="font-semibold">{fmtAddr(w.wallet)}</td>
                      <td className={`tabular is-num ${w.ventaja_4h_bps>= 0 ? 'lt-pos' : 'lt-neg'}`}>{fmtBps(w.ventaja_4h_bps)} pb</td>
                      <td className="tabular is-num lt-muted">{fmtBps(w.h1_bps)} / {fmtBps(w.h2_bps)} pb</td>
                      <td className="tabular is-num lt-muted">{w.acierto_cierres_pct != null ? `${w.acierto_cierres_pct}%` : '—'}</td>
                      <td className={`tabular is-num ${(w.pnl_neto || 0)>= 0 ? 'lt-pos' : 'lt-neg'}`}>{fmtPnl(w.pnl_neto)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>

          <div className="mt-3 rounded-md border border-line-soft bg-surface-2/40 p-3 text-[length:var(--fs-xs)]">
            <p className="font-semibold">¿Sirve seguir a las primeras?</p>
            <p className="mt-1 text-dim">{v.texto}</p>
            {p?.disponible && (
              <p className="mt-1 text-[length:var(--fs-2xs)] text-faint">
                Ordenadas sólo con la primera mitad de la ventana, las {p.top_k} mejores tuvieron {fmtBps(p.top_h2_bps)} pb
                en la segunda; el promedio de las {p.n} ballenas fue {fmtBps(p.todas_h2_bps)} pb
                (correlación entre mitades {p.correlacion_mitades != null ? String(p.correlacion_mitades).replace('.', ',') : '—'}).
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

/** Ayuda en línea: un botón (teclado y táctil) que abre el texto; antes era sólo un `title` que pedía mouse. */
function Info({ text }) {
  const [abierto, setAbierto] = useState(false);
  return (
    <>
      <button
        type="button"
        className="ml-1 cursor-help text-faint"
        aria-expanded={abierto}
        aria-label="Qué significa"
        title={text}
        onClick={() => setAbierto((v) => !v)}
        style={{ minWidth: 20, minHeight: 20 }}
      >
        (?)
      </button>
      {abierto && (
        <span
          role="note"
          className="mt-1 block text-[length:var(--fs-2xs)] font-normal normal-case leading-relaxed tracking-normal text-dim"
          style={{ maxWidth: 320, whiteSpace: 'normal' }}
        >
          {text}
        </span>
      )}
    </>
  );
}

const sentido = (l) => (l.lado === 'parejo' ? 'parejo' : `${l.pct}% ${l.lado}`);

/**
 * Lo primero que se ve: qué hace el dinero direccional en BTC y ETH ahora. Un número por activo, con el
 * tamaño de la muestra (cuántas ballenas y cuánto dinero) y la concentración al lado, y la frescura del dato.
 * Es el consenso de las ballenas que sigue el tracker, NO todo Hyperliquid. Carry aparte, nunca sumado.
 */
function ResumenActivos({ r, onReintentar }) {
  const data = r?.data;
  const aviso = avisoRecurso(r, onReintentar, 'Consenso');
  const asset = (coin) => (data?.assets ?? []).find((a) => a.coin === coin);
  return (
    <Card
      icon="derivatives"
      title="Qué hace el dinero grande en BTC y ETH"
      actions={data?.snapshot_at && <Frescura iso={snapshotIso(data.snapshot_at)} cadaMin={15} etiqueta="snapshot" />}
    >
      {aviso}
      {!data ? (
        !r?.error && <Estado tipo="cargando" filas={2} />
      ) : (
        <>
          <div className="grid gap-3 sm:grid-cols-2">
            {['BTC', 'ETH'].map((coin) => {
              const l = lecturaActivo(asset(coin));
              return (
                <div key={coin} className="rounded-[var(--r-lg)] border border-line-soft bg-surface-2 p-3.5">
                  <p className="lt-section-label">{coin} · direccional</p>
                  {!l ? (
                    <p className="mt-2 text-[length:var(--fs-sm)] text-dim">Ninguna ballena direccional tiene posiciones abiertas en {coin} ahora.</p>
                  ) : (
                    <>
                      <p className="tabular mt-1 text-[length:var(--fs-2xl)] font-semibold text-txt">{sentido(l)}</p>
                      <SideBar longUsd={asset(coin).dir_long_usd} shortUsd={asset(coin).dir_short_usd} />
                      <p className="mt-2 text-[length:var(--fs-xs)] text-dim">
                        {l.nTotal} ballena{l.nTotal === 1 ? '' : 's'} ({l.nLargo} larga{l.nLargo === 1 ? '' : 's'}, {l.nCorto} corta{l.nCorto === 1 ? '' : 's'}) · {fmtUsd(l.total)}
                      </p>
                      <p className="mt-0.5 text-[length:var(--fs-xs)] text-faint">
                        {l.unaSolaBallena
                          ? `Una sola ballena sostiene el ${l.topPct}%: no es un consenso.`
                          : l.topPct != null ? `La mayor concentra el ${l.topPct}% del dinero.` : ''}
                        {l.carryUsd > 0 ? ` Carry aparte: ${fmtUsd(l.carryUsd)}.` : ''}
                      </p>
                    </>
                  )}
                </div>
              );
            })}
          </div>
          <p className="mt-3 text-[length:var(--fs-2xs)] text-faint">
            Muestra: las ballenas con libros mixtos que sigue el tracker, no todo Hyperliquid. Los libros de carry (cortos cubiertos con
            spot, para cobrar funding) van aparte y no se suman a la dirección. Es contexto, no una señal.
          </p>
        </>
      )}
    </Card>
  );
}

/**
 * Todos los activos: qué están posicionando las ballenas, por activo.
 *
 * El carry va SEPARADO del direccional a propósito y nunca sumado — ver el
 * docstring de app/positions.py en el backend. Mezclarlos mostraría "98%
 * corto en BTC" cuando eso es una mesa cobrando funding, no una apuesta
 * bajista; es la lectura equivocada más cara que podría inducir este panel.
 */
function ConsensusCard({ r, onReintentar }) {
  const data = r?.data;
  const aviso = avisoRecurso(r, onReintentar, 'Consenso');
  if (!data) {
    return (
      <Card icon="derivatives" title="Todos los activos">
        {aviso ?? <Estado tipo="vacio" compacto titulo="Todavía no corrió ningún snapshot de posiciones" texto="Se llena solo en el próximo ciclo." />}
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
    <Card icon="derivatives" title="Todos los activos">
      {aviso}
      {/* Qué hace cada grupo, para no confundir carry con dirección. */}
      <div className="grid gap-2.5 sm:grid-cols-2">
        <div className="rounded-[var(--r-lg)] border border-line-soft bg-surface-2 p-3.5">
          <div className="mb-1.5 flex items-center gap-1.5">
            <span className="lt-section-label">Direccional (libros mixtos)</span>
            <Info text={GLOSARIO.directional} />
          </div>
          <div className="flex items-baseline gap-2">
            <span className="tabular text-[length:var(--fs-xl)] font-semibold text-txt">
              {dirPctShort == null ? '—' : `${dirPctShort.toFixed(0)}% corto`}
            </span>
            <span className="text-[length:var(--fs-xs)] text-faint">
              {dir.n_wallets} ballena{dir.n_wallets === 1 ? '' : 's'} · {fmtUsd(dirTotal)}
            </span>
          </div>
          <SideBar longUsd={dir.long_usd} shortUsd={dir.short_usd} />
          <p className="mt-1.5 text-[length:var(--fs-xs)] text-faint">
            PnL de precio:{' '}
            <b className={dir.unrealized_pnl >= 0 ? 'text-bull' : 'text-bear'}>{fmtPnl(dir.unrealized_pnl)}</b>
          </p>
        </div>

        <div className="rounded-[var(--r-lg)] border border-line-soft bg-surface-2 p-3.5 opacity-75">
          <div className="mb-1.5 flex items-center gap-1.5">
            <span className="lt-section-label">Carry de funding: no es dirección</span>
            <Info text={GLOSARIO.carry} />
          </div>
          <div className="flex items-baseline gap-2">
            <span className="tabular text-[length:var(--fs-xl)] font-semibold text-dim">
              {fmtUsd((carry.long_usd || 0) + (carry.short_usd || 0))}
            </span>
            <span className="text-[length:var(--fs-xs)] text-faint">
              {carry.n_wallets} mesa{carry.n_wallets === 1 ? '' : 's'}
            </span>
          </div>
          <p className="mt-2 text-[length:var(--fs-xs)] leading-relaxed text-faint">
            Cobraron <b className="text-bull">{fmtPnl(carry.funding_collected)}</b> de funding mientras perdían{' '}
            <b className="text-bear">{fmtPnl(carry.unrealized_pnl)}</b> en precio. Están cortas para cobrar la
            tasa, no porque esperen una caída.
          </p>
        </div>
      </div>

      {!assets.length ? (
        <p className="py-6 text-center text-[length:var(--fs-xs)] text-faint">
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
                const l = lecturaActivo(a);
                return (
                  <tr key={a.coin}>
                    <td className="font-semibold text-txt">{a.coin}</td>
                    <td style={{ minWidth: 160 }}>
                      <SideBar longUsd={a.dir_long_usd} shortUsd={a.dir_short_usd} />
                      <span className="mt-0.5 block text-[length:var(--fs-xs)] text-faint">{sentido(l)}</span>
                    </td>
                    <td className="tabular is-num lt-muted">{fmtUsd(a.dir_total_usd)}</td>
                    <td className="tabular is-cat lt-muted">
                      <span className="text-bull">{a.dir_n_long} {a.dir_n_long === 1 ? 'larga' : 'largas'}</span>
                      <span className="text-faint"> · </span>
                      <span className="text-bear">{a.dir_n_short} {a.dir_n_short === 1 ? 'corta' : 'cortas'}</span>
                    </td>
                    <td>
                      {l.unaSolaBallena ? (
                        <Badge tone="warn" size="sm">1 sola ballena</Badge>
                      ) : (
                        <span className="tabular text-[length:var(--fs-xs)] text-faint">
                          {l.topPct == null ? '—' : `la mayor: ${l.topPct}%`}
                        </span>
                      )}
                    </td>
                    <td className="tabular is-num lt-muted">
                      {l.carryUsd > 0 ? fmtUsd(l.carryUsd) : '—'}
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

/** Barra largo/corto: la proporción se lee de un vistazo, sin hacer la cuenta (el texto la repite al lado). */
function SideBar({ longUsd = 0, shortUsd = 0 }) {
  const total = (longUsd || 0) + (shortUsd || 0);
  if (total <= 0) return <div className="h-1.5 rounded-full bg-surface-3" />;
  const longPct = (longUsd / total) * 100;
  return (
    <div className="flex h-1.5 overflow-hidden rounded-full bg-surface-3" role="img" aria-label={`Largo ${Math.round(longPct)}%, corto ${Math.round(100 - longPct)}%`}>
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
