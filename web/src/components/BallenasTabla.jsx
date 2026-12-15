import { Fragment, useMemo, useState } from 'react';
import { Card } from './shell/AppShell.jsx';
import Estado from './lt/Estado.jsx';
import Frescura from './lt/Frescura.jsx';
import { fmtUsd, fmtPnl, fmtPx, snapshotIso } from '../lib/ballenasVista.js';
import { marcasPorActivo, filaBallena, ordenarFilas, filtrarEstilo, flechaSesgo, resumenPorTramo, filtrarTramo, TRAMOS_TAMANO, MIN_BALLENAS_TRAMO } from '../lib/ballenasTabla.js';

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
    <span className="flex w-28 items-center" aria-hidden="true">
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

/** Color de la flecha de sesgo; la etiqueta de texto siempre va al lado. */
const colorSesgo = (pctLargo) => (pctLargo == null || (pctLargo > 40 && pctLargo < 60) ? 'text-dim' : pctLargo >= 60 ? 'lt-pos' : 'lt-neg');

/**
 * ¿Los grandes piensan distinto que los chicos? Una fila por tramo de dinero abierto por ballena. El clic en un tramo
 * filtra la tabla de abajo. Cuando hay pocas cuentas en el tramo se marca, sin inventar un nivel de confianza.
 */
function TramosTamano({ tramos, activo, onElegir }) {
  return (
    <div className="mb-4">
      <p className="lt-section-label mb-1">Por tamaño de ballena</p>
      <div className="lt-table-wrap">
        <table className="lt-table lt-table--compact">
          <thead>
            <tr>
              <th>Dinero abierto por ballena</th>
              <th className="is-num">Ballenas</th>
              <th className="is-num">Dinero abierto</th>
              <th>Sesgo del tramo</th>
            </tr>
          </thead>
          <tbody>
            {tramos.map((t) => {
              const vacio = t.n === 0;
              return (
                <tr key={t.id} className={activo === t.id ? 'is-selected' : ''}>
                  <td>
                    <button
                      type="button"
                      className="lt-sort"
                      disabled={vacio}
                      aria-pressed={activo === t.id}
                      title={vacio ? 'No hay ballenas en este tramo' : activo === t.id ? 'Quitar el filtro' : 'Filtrar la tabla de abajo por este tramo'}
                      onClick={() => onElegir(activo === t.id ? null : t.id)}
                    >
                      {t.t}
                    </button>
                  </td>
                  <td className="tabular is-num">
                    {t.n}
                    {t.pocas && <span className="ml-1.5 text-[length:var(--fs-2xs)] text-faint" title={`Menos de ${MIN_BALLENAS_TRAMO} ballenas: el sesgo del tramo es el de pocas cuentas`}>pocas</span>}
                  </td>
                  <td className="tabular is-num">{vacio ? '—' : fmtUsd(t.abierto)}</td>
                  <td>
                    {vacio ? (
                      <span className="lt-muted">sin ballenas</span>
                    ) : (
                      <span className="inline-flex items-center gap-2">
                        <span className={`tabular text-[length:var(--fs-xs)] ${colorSesgo(t.pctLargo)}`}>
                          <span aria-hidden="true">{t.flecha}</span> {t.sesgo} · {Math.round(t.pctLargo)} % largo
                        </span>
                        <BarraSesgo pctLargo={t.pctLargo} />
                      </span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

/** Posiciones de una ballena, de mayor a menor, con una barra de tamaño relativo a la mayor. Sin tabla anidada. */
function PosicionesDe({ f }) {
  const ps = [...f.positions].sort((a, b) => (b.position_value_usd || 0) - (a.position_value_usd || 0));
  const max = Math.max(1, ...ps.map((p) => p.position_value_usd || 0));
  return (
    <div className="px-3 py-2">
      <p className="mb-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-[length:var(--fs-xs)] text-dim">
        <span className="inline-flex items-center gap-2">
          Sesgo <span className={`tabular ${colorSesgo(f.pctLargo)}`}>{f.pctLargo == null ? '—' : `${Math.round(f.pctLargo)} % largo`}</span>
          <BarraSesgo pctLargo={f.pctLargo} />
        </span>
        <span>Exposición <span className="tabular text-txt">{x(f.exposicion)}</span></span>
        <span>{ps.length} {ps.length === 1 ? 'posición' : 'posiciones'}</span>
      </p>
      <div className="overflow-x-auto">
        <div className="min-w-[560px]" role="table" aria-label={`Posiciones de ${fmtAddr(f.wallet)}`}>
          <div role="row" className="grid grid-cols-[5rem_4rem_minmax(8rem,1fr)_6rem_6rem_3.5rem_6rem] gap-x-3 pb-1 text-[length:var(--fs-2xs)] text-faint">
            <span role="columnheader">Activo</span>
            <span role="columnheader">Lado</span>
            <span role="columnheader">Tamaño</span>
            <span role="columnheader" className="text-right">Entrada</span>
            <span role="columnheader" className="text-right">Liquidación</span>
            <span role="columnheader" className="text-right">Apal.</span>
            <span role="columnheader" className="text-right">PnL no real.</span>
          </div>
          {ps.map((p) => {
            const usd = p.position_value_usd || 0;
            return (
              <div key={p.coin} role="row" className="grid min-h-8 grid-cols-[5rem_4rem_minmax(8rem,1fr)_6rem_6rem_3.5rem_6rem] items-center gap-x-3 border-t border-line/50 text-[length:var(--fs-xs)]">
                <span role="cell" className="font-semibold">{p.coin}</span>
                <span role="cell" className={p.szi >= 0 ? 'lt-pos' : 'lt-neg'}>{p.szi >= 0 ? 'largo' : 'corto'}</span>
                <span role="cell" className="flex items-center gap-2">
                  <span className="tabular w-16 shrink-0 text-right">{fmtUsd(usd)}</span>
                  <span className="h-1 flex-1 rounded-full bg-surface-3" aria-hidden="true">
                    <span className="lt-ancho block h-1 rounded-full bg-[color:var(--tx-muted)]" style={{ width: `${(usd / max) * 100}%` }} />
                  </span>
                </span>
                <span role="cell" className="tabular text-right lt-muted">{fmtPx(p.entry_px)}</span>
                <span role="cell" className="tabular text-right lt-muted">{fmtPx(p.liquidation_px)}</span>
                <span role="cell" className="tabular text-right lt-muted">{p.leverage != null ? `${p.leverage.toFixed(0)}x` : '—'}</span>
                <span role="cell" className={`tabular text-right ${(p.unrealized_pnl || 0) >= 0 ? 'lt-pos' : 'lt-neg'}`}>{fmtPnl(p.unrealized_pnl)}</span>
              </div>
            );
          })}
        </div>
      </div>
    </div>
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
  const [tramo, setTramo] = useState(null);

  const filas = useMemo(() => {
    const wallets = data?.wallets ?? [];
    const marcas = marcasPorActivo(wallets);
    return wallets.map((w) => filaBallena(w, marcas));
  }, [data]);
  const delEstilo = useMemo(() => filtrarEstilo(filas, estilo), [filas, estilo]);
  const tramos = useMemo(() => resumenPorTramo(delEstilo), [delEstilo]);
  const filtradas = useMemo(() => filtrarTramo(delEstilo, tramo), [delEstilo, tramo]);
  const ordenadas = useMemo(() => ordenarFilas(filtradas, orden.clave, orden.dir), [filtradas, orden]);
  const visibles = ordenadas.slice(0, pagina * POR_PAGINA);

  const cambiarOrden = (clave) => {
    setPagina(1);
    setOrden((o) => (o.clave === clave ? { clave, dir: o.dir === 'asc' ? 'desc' : 'asc' } : { clave, dir: clave === 'liq' ? 'asc' : 'desc' }));
  };
  const elegirTramo = (id) => { setTramo(id); setPagina(1); };
  const tramoTxt = tramo ? TRAMOS_TAMANO.find((t) => t.id === tramo)?.t : null;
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
              <button key={e.v} type="button" className="lt-seg__btn" aria-pressed={estilo === e.v} onClick={() => { setEstilo(e.v); setPagina(1); setTramo(null); }}>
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
          <TramosTamano tramos={tramos} activo={tramo} onElegir={elegirTramo} />
          <p className="mb-2 text-[length:var(--fs-xs)] text-dim">
            {tramoTxt && <>Tramo «{tramoTxt}» · <button type="button" className="text-info hover:underline" onClick={() => elegirTramo(null)}>quitar filtro</button> · </>}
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
                    <Th clave="pnlHistorico" orden={orden} onOrden={cambiarOrden} num title="PnL acumulado en todo su historial, si el tracker lo tiene (las cuentas de la muestra ampliada no)">PnL histórico</Th>
                  </tr>
                </thead>
                <tbody>
                  {visibles.map((f) => {
                    const abierta = abiertas.has(f.wallet);
                    return (
                      <Fragment key={f.wallet}>
                        <tr className="[&>td]:h-9">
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
                            {f.pctLargo == null ? (
                              <span className="lt-muted">—</span>
                            ) : (
                              <span className={`tabular text-[length:var(--fs-xs)] ${colorSesgo(f.pctLargo)}`}>
                                <span aria-hidden="true">{flechaSesgo(f.sesgo)}</span> {f.sesgo} · {Math.round(f.pctLargo)} % largo
                              </span>
                            )}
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
                          <td className={`tabular is-num ${f.pnlHistorico == null ? 'lt-muted' : f.pnlHistorico >= 0 ? 'lt-pos' : 'lt-neg'}`}>{fmtPnl(f.pnlHistorico)}</td>
                        </tr>
                        {abierta && (
                          <tr>
                            <td colSpan={8} className="bg-surface-2/40 p-0">
                              <PosicionesDe f={f} />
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
