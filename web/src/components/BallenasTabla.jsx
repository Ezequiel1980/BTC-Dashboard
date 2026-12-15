import { Fragment, useMemo, useState } from 'react';
import { Card } from './shell/AppShell.jsx';
import Estado from './lt/Estado.jsx';
import Frescura from './lt/Frescura.jsx';
import { fmtUsd, fmtPnl, fmtPx, snapshotIso } from '../lib/ballenasVista.js';
import { marcasPorActivo, filaBallena, ordenarFilas, filtrarEstilo } from '../lib/ballenasTabla.js';

const EXPLORER = 'https://app.hyperliquid.xyz/explorer/address/';
const POR_PAGINA = 25;
const fmtAddr = (a) => (a ? `${a.slice(0, 6)}…${a.slice(-4)}` : '—');
const x = (v) => (v == null ? '—' : `${v.toFixed(1).replace('.', ',')}x`);
const pct1 = (v) => `${(v * 100).toFixed(1).replace('.', ',')} %`;

const ESTILOS = [
  { v: 'direccional', t: 'Direccionales' },
  { v: 'carry', t: 'Carry' },
  { v: 'todas', t: 'Todas' },
];

/** Barra de dos tramos (largo / corto). La proporción también está en texto en la celda. */
function BarraSesgo({ pctLargo }) {
  if (pctLargo == null) return <span className="lt-muted">—</span>;
  return (
    <span className="flex w-20 items-center" aria-hidden="true">
      <span className="lt-ancho h-1.5 bg-bull" style={{ width: `${pctLargo}%` }} />
      <span className="lt-ancho h-1.5 bg-bear" style={{ width: `${100 - pctLargo}%` }} />
    </span>
  );
}

/**
 * Cuánto falta para liquidarse: la barra se llena a medida que el precio se acerca (escala 0-50 %), y el texto da
 * la distancia exacta. Ámbar a menos de 10 %, rojo a menos de 3 %.
 */
function BarraLiq({ dist }) {
  const lleno = Math.max(0, 1 - Math.min(dist, 0.5) / 0.5) * 100;
  const color = dist < 0.03 ? 'var(--neg)' : dist < 0.1 ? 'var(--warn)' : 'var(--tx-muted)';
  return (
    <span className="mt-0.5 block h-1 w-16 rounded-full bg-surface-3" aria-hidden="true">
      <span className="lt-ancho block h-1 rounded-full" style={{ width: `${lleno}%`, background: color }} />
    </span>
  );
}

function Th({ clave, orden, onOrden, num, title, children }) {
  const activo = orden.clave === clave;
  return (
    <th className={num ? 'is-num' : ''} aria-sort={activo ? (orden.dir === 'asc' ? 'ascending' : 'descending') : 'none'} title={title}>
      <button type="button" className="lt-sort" onClick={() => onOrden(clave)}>
        {children}
        {activo && <span aria-hidden="true">{orden.dir === 'asc' ? '▲' : '▼'}</span>}
      </button>
    </th>
  );
}

/**
 * Una fila por ballena que sigue el tracker, con lo que mira un trader de cohortes: equity, sesgo, valor abierto y
 * exposición, PnL no realizado, la posición más cerca de liquidarse y el PnL histórico. Se ordena por cualquier
 * columna y cada fila se abre para ver sus posiciones. Todo sale del snapshot propio del tracker.
 *
 * @param r  { data, error } del recurso /muestra-posiciones (o /positions)
 */
export default function BallenasTabla({ r, onReintentar }) {
  const data = r?.data;
  const [estilo, setEstilo] = useState('direccional');
  const [orden, setOrden] = useState({ clave: 'abierto', dir: 'desc' });
  const [abiertas, setAbiertas] = useState(() => new Set());
  const [pagina, setPagina] = useState(1);

  const filas = useMemo(() => {
    const wallets = data?.wallets ?? [];
    const marcas = marcasPorActivo(wallets);
    return wallets.map((w) => filaBallena(w, marcas));
  }, [data]);
  const filtradas = useMemo(() => filtrarEstilo(filas, estilo), [filas, estilo]);
  const ordenadas = useMemo(() => ordenarFilas(filtradas, orden.clave, orden.dir), [filtradas, orden]);
  const visibles = ordenadas.slice(0, pagina * POR_PAGINA);

  const cambiarOrden = (clave) => {
    setPagina(1);
    setOrden((o) => (o.clave === clave ? { clave, dir: o.dir === 'asc' ? 'desc' : 'asc' } : { clave, dir: clave === 'liq' ? 'asc' : 'desc' }));
  };
  const alternar = (w) => setAbiertas((s) => { const n = new Set(s); if (n.has(w)) n.delete(w); else n.add(w); return n; });
  const nCarry = filas.filter((f) => f.carry).length;

  return (
    <Card
      icon="flows"
      title="Ballenas, una por una"
      actions={
        <>
          <div className="lt-seg" role="group" aria-label="Qué libros mostrar">
            {ESTILOS.map((e) => (
              <button key={e.v} type="button" className="lt-seg__btn" aria-pressed={estilo === e.v} onClick={() => { setEstilo(e.v); setPagina(1); }}>
                {e.t}
              </button>
            ))}
          </div>
          {data?.snapshot_at && <Frescura iso={snapshotIso(data.snapshot_at)} cadaMin={15} etiqueta="snapshot" />}
        </>
      }
    >
      {r?.error && (
        <Estado
          tipo="error"
          compacto
          titulo={data ? 'Ballenas: no se pudo actualizar, se muestra la última lectura' : 'Ballenas: no se pudo consultar'}
          detalle={r.error}
          onReintentar={onReintentar}
        />
      )}
      {!filas.length ? (
        !r?.error && <Estado tipo="vacio" compacto titulo="Todavía no hay un snapshot de posiciones" texto="El tracker lo arma cada 15 minutos; aparece solo en el próximo ciclo." />
      ) : (
        <>
          <p className="mb-2 text-[length:var(--fs-xs)] text-dim">
            {ordenadas.length} de {filas.length} {filas.length === 1 ? 'ballena con posiciones abiertas' : 'ballenas con posiciones abiertas'}
            {estilo === 'direccional' && nCarry > 0 ? ` · ${nCarry} de carry ocultas (cortos cubiertos con spot, no son una apuesta)` : ''}.
          </p>
          {!ordenadas.length ? (
            <Estado tipo="vacio" compacto titulo="Ninguna ballena en este grupo" texto="Probá con otro grupo arriba." />
          ) : (
            <div className="lt-table-wrap">
              <table className="lt-table lt-table--compact">
                <thead>
                  <tr>
                    <th>Wallet</th>
                    <Th clave="equity" orden={orden} onOrden={cambiarOrden} num title="Capital de la cuenta en perpetuos">Equity</Th>
                    <Th clave="sesgo" orden={orden} onOrden={cambiarOrden} title="Qué parte del dinero abierto está largo. Muy largo 80 % o más, largo 60 %, parejo 40-60 %, corto 20-40 %, muy corto menos de 20 %.">Sesgo</Th>
                    <Th clave="abierto" orden={orden} onOrden={cambiarOrden} num title="Suma de las posiciones abiertas (largo + corto)">Abierto</Th>
                    <Th clave="exposicion" orden={orden} onOrden={cambiarOrden} num title="Valor abierto dividido por el equity: 2x = tiene abierto el doble de su capital">Exposición</Th>
                    <Th clave="upnl" orden={orden} onOrden={cambiarOrden} num title="Ganancia o pérdida de las posiciones abiertas, sin realizar">PnL no real.</Th>
                    <Th clave="liq" orden={orden} onOrden={cambiarOrden} title="La posición más cerca de liquidarse, con la distancia al precio de liquidación (sobre una marca estimada)">Liq. más cercana</Th>
                    <Th clave="mayor" orden={orden} onOrden={cambiarOrden} num title="Su posición abierta más grande">Mayor posición</Th>
                    <Th clave="pnlHistorico" orden={orden} onOrden={cambiarOrden} num title="PnL acumulado en todo su historial, si el tracker lo tiene (las cuentas de la muestra ampliada no)">PnL histórico</Th>
                  </tr>
                </thead>
                <tbody>
                  {visibles.map((f) => {
                    const abierta = abiertas.has(f.wallet);
                    return (
                      <Fragment key={f.wallet}>
                        <tr>
                          <td>
                            <button
                              type="button"
                              className="lt-sort mr-1"
                              aria-expanded={abierta}
                              aria-label={`${abierta ? 'Ocultar' : 'Ver'} las posiciones de ${fmtAddr(f.wallet)}`}
                              onClick={() => alternar(f.wallet)}
                            >
                              <span aria-hidden="true">{abierta ? '▾' : '▸'}</span>
                            </button>
                            <a href={`${EXPLORER}${f.wallet}`} target="_blank" rel="noreferrer" className="font-semibold text-info hover:underline">
                              {fmtAddr(f.wallet)}
                            </a>
                            {f.carry && <span className="ml-2 text-[length:var(--fs-2xs)] text-faint">carry · cubierta</span>}
                          </td>
                          <td className="tabular is-num">{fmtUsd(f.equity)}</td>
                          <td>
                            <span className="text-[length:var(--fs-xs)] text-txt">{f.sesgo}</span>
                            <span className="ml-1.5 tabular text-[length:var(--fs-2xs)] text-faint">{f.pctLargo == null ? '' : `${Math.round(f.pctLargo)} % largo`}</span>
                            <BarraSesgo pctLargo={f.pctLargo} />
                          </td>
                          <td className="tabular is-num">{fmtUsd(f.abierto)}</td>
                          <td className="tabular is-num lt-muted">{x(f.exposicion)}</td>
                          <td className={`tabular is-num ${(f.upnl || 0) >= 0 ? 'lt-pos' : 'lt-neg'}`}>{fmtPnl(f.upnl)}</td>
                          <td>
                            {f.liq ? (
                              <>
                                <span className="tabular text-[length:var(--fs-xs)]">{f.liq.coin} {f.liq.lado} · {pct1(f.liq.dist)}</span>
                                <BarraLiq dist={f.liq.dist} />
                              </>
                            ) : (
                              <span className="lt-muted">sin dato</span>
                            )}
                          </td>
                          <td className="is-num">
                            {f.mayor ? (
                              <span className="tabular text-[length:var(--fs-xs)]">{f.mayor.coin} {f.mayor.lado} {fmtUsd(f.mayor.usd)}</span>
                            ) : '—'}
                          </td>
                          <td className={`tabular is-num ${f.pnlHistorico == null ? 'lt-muted' : f.pnlHistorico >= 0 ? 'lt-pos' : 'lt-neg'}`}>{fmtPnl(f.pnlHistorico)}</td>
                        </tr>
                        {abierta && (
                          <tr>
                            <td colSpan={9} className="bg-surface-2/40">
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
                                  {f.positions.map((p) => (
                                    <tr key={p.coin}>
                                      <td className="font-semibold">{p.coin}</td>
                                      <td className={p.szi >= 0 ? 'lt-pos' : 'lt-neg'}>{p.szi >= 0 ? 'largo' : 'corto'}</td>
                                      <td className="tabular is-num">{fmtUsd(p.position_value_usd)}</td>
                                      <td className="tabular is-num lt-muted">{fmtPx(p.entry_px)}</td>
                                      <td className="tabular is-num lt-muted">{fmtPx(p.liquidation_px)}</td>
                                      <td className="tabular is-num lt-muted">{p.leverage != null ? `${p.leverage.toFixed(0)}x` : '—'}</td>
                                      <td className={`tabular is-num ${(p.unrealized_pnl || 0) >= 0 ? 'lt-pos' : 'lt-neg'}`}>{fmtPnl(p.unrealized_pnl)}</td>
                                    </tr>
                                  ))}
                                </tbody>
                              </table>
                            </td>
                          </tr>
                        )}
                      </Fragment>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
          {ordenadas.length > visibles.length && (
            <button type="button" className="lt-btn lt-btn--sm mt-3" onClick={() => setPagina((p) => p + 1)}>
              Ver {Math.min(POR_PAGINA, ordenadas.length - visibles.length)} más
            </button>
          )}
        </>
      )}
      <p className="mt-3 text-[length:var(--fs-2xs)] leading-relaxed text-faint">
        Son las ballenas que sigue el tracker (curadas y una muestra de cuentas grandes), no todo Hyperliquid, y sin market makers. El sesgo es la
        proporción del dinero abierto que está largo: describe cómo está posicionada la cuenta hoy, no hacia dónde va el precio. La distancia a la
        liquidación usa un precio de marca estimado (entrada + PnL / tamaño), así que es aproximada.
      </p>
    </Card>
  );
}
