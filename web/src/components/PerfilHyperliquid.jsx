import { useEffect, useMemo, useState } from 'react';
import { Card } from './shell/AppShell.jsx';
import Estado from './lt/Estado.jsx';
import Frescura from './lt/Frescura.jsx';
import { snapshotIso } from '../lib/ballenasVista.js';
import { fmtCorto } from '../lib/mapaSimple.js';
import { activosDisponibles, perfilReal } from '../lib/perfilHyperliquid.js';

const EXPLORER = 'https://app.hyperliquid.xyz/explorer/address/';
const RANGOS = [{ v: 0.2, t: '±20%' }, { v: 0.4, t: '±40%' }, { v: 0.6, t: '±60%' }];

const usd = (v) => `$${fmtCorto(v ?? 0)}`;
const px = (v) => (v == null ? '—' : v.toLocaleString('es-AR', { maximumFractionDigits: v < 10 ? 4 : 2 }));
const addr = (a) => `${a.slice(0, 6)}…${a.slice(-4)}`;
const pct = (v) => `${v >= 0 ? '+' : '−'}${Math.abs(v * 100).toFixed(1).replace('.', ',')} %`;

/**
 * Dónde se liquidarían las posiciones REALES que el Whale Tracker sigue en Hyperliquid (precio de liquidación informado por el exchange).
 * Es una muestra de wallets, no todo Hyperliquid, y no se compara en magnitud con el mapa inferido de Binance.
 *
 * @param data        respuesta de /api/hlwhale/muestra-posiciones (o /positions)
 * @param error       texto del error si la última consulta falló (se conserva la última lectura buena)
 * @param onReintentar vuelve a pedir los datos
 */
export default function PerfilHyperliquid({ data, error = null, onReintentar }) {
  const wallets = data?.wallets ?? [];
  const nMuestra = wallets.filter((w) => w.origen === 'muestra').length;      // sólo viene con /muestra-posiciones
  const nCuradas = wallets.length - nMuestra;
  const activos = useMemo(() => activosDisponibles(wallets), [wallets]);
  const [coin, setCoin] = useState(null);
  const [carry, setCarry] = useState(false);
  const [rango, setRango] = useState(0.4);
  const [sel, setSel] = useState(null);

  // Si el activo elegido ya no existe (o todavía no hay uno), se cae al de más exposición.
  const elegido = activos.some((a) => a.coin === coin) ? coin : (activos.find((a) => a.coin === 'BTC') ?? activos[0])?.coin ?? null;
  useEffect(() => { setSel(null); }, [elegido, carry, rango]);

  const perfil = useMemo(
    () => (elegido ? perfilReal(wallets, elegido, { incluirCarry: carry, rangoPct: rango, bins: 40 }) : null),
    [wallets, elegido, carry, rango],
  );
  const detalle = perfil && sel != null ? perfil.filas[sel] : null;

  return (
    <Card
      icon="liquidity"
      title="Mapa de liquidación real (Hyperliquid)"
      actions={
        <>
          {perfil && <span className="lt-meta-time">muestra de {perfil.muestra.wallets} {perfil.muestra.wallets === 1 ? 'wallet' : 'wallets'}</span>}
          {data?.snapshot_at && <Frescura iso={snapshotIso(data.snapshot_at)} cadaMin={15} etiqueta="snapshot" />}
        </>
      }
    >
      {error && (
        <Estado
          tipo="error"
          compacto
          titulo={wallets.length ? 'No se pudo actualizar, se muestra la última lectura' : 'No se pudo consultar el mapa de liquidación real'}
          detalle={error}
          onReintentar={onReintentar}
        />
      )}
      {!activos.length ? (
        !error && <Estado tipo="vacio" compacto titulo="Todavía no hay un snapshot de posiciones" texto="El tracker lo arma cada 15 minutos; aparece solo en el próximo ciclo." />
      ) : (
        <>
          <div className="mb-3 flex flex-wrap items-end gap-4">
            <label className="flex flex-col gap-1">
              <span className="lt-section-label">Activo</span>
              <select value={elegido ?? ''} onChange={(e) => setCoin(e.target.value)} className="rounded border border-line bg-surface-2 px-2 py-1.5 text-[length:var(--fs-xs)] text-txt">
                {activos.map((a) => <option key={a.coin} value={a.coin}>{a.coin} · {usd(a.usd)}</option>)}
              </select>
            </label>
            <label className="flex flex-col gap-1">
              <span className="lt-section-label">Rango de precio</span>
              <select value={rango} onChange={(e) => setRango(Number(e.target.value))} className="rounded border border-line bg-surface-2 px-2 py-1.5 text-[length:var(--fs-xs)] text-txt">
                {RANGOS.map((r) => <option key={r.v} value={r.v}>{r.t}</option>)}
              </select>
            </label>
            <label className="flex items-center gap-2 text-[length:var(--fs-xs)] text-dim">
              <input type="checkbox" checked={carry} onChange={(e) => setCarry(e.target.checked)} />
              incluir libros de carry (cubiertos)
            </label>
          </div>

          {!perfil ? (
            <Estado tipo="vacio" compacto titulo={`Sin posiciones para ${elegido}`} texto="No hay posiciones con precio de referencia para este activo con el filtro actual." />
          ) : (
            <>
              <div className="text-[length:var(--fs-2xs)] text-dim">
                Precio de marca estimado <span className="text-txt">{px(perfil.marca)}</span> · en pantalla {usd(perfil.incluidas.usd)} en {perfil.incluidas.n} posiciones
                {' '}· clic en una fila para ver el detalle
              </div>
              <div className="mt-2" role="list" aria-label={`Liquidaciones de ${elegido} por precio`}>
                {perfil.filas.map((f, i) => {
                  const total = f.long + f.short;
                  const w = perfil.maxUsd ? (total / perfil.maxUsd) * 100 : 0;
                  const lw = total ? (f.long / total) * w : 0;
                  const sw = total ? (f.short / total) * w : 0;
                  const sobreMarca = f.desde <= perfil.marca && perfil.marca < f.hasta;
                  return (
                    <div
                      key={f.desde}
                      role="listitem"
                      onClick={() => f.n && setSel(sel === i ? null : i)}
                      onKeyDown={(e) => { if (f.n && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); setSel(sel === i ? null : i); } }}
                      tabIndex={f.n ? 0 : undefined}
                      aria-label={f.n ? `${px((f.desde + f.hasta) / 2)}: ${usd(total)} en ${f.n} posiciones. Enter para ver el detalle` : undefined}
                      className={`flex items-center gap-2 text-[length:var(--fs-2xs)] ${f.n ? 'cursor-pointer hover:bg-surface-2/60' : ''} ${sel === i ? 'bg-surface-2' : ''}`}
                      style={{ height: 15, borderTop: sobreMarca ? '1px dashed var(--accent)' : 'none' }}
                    >
                      <span className="tabular w-20 shrink-0 text-right text-faint">{px((f.desde + f.hasta) / 2)}</span>
                      <span className="tabular w-16 shrink-0 text-right text-faint">{pct((f.desde + f.hasta) / 2 / perfil.marca - 1)}</span>
                      <span className="flex h-[10px] flex-1 items-center">
                        <span className="lt-ancho h-full bg-bull" style={{ width: `${lw}%` }} />
                        <span className="lt-ancho h-full bg-bear" style={{ width: `${sw}%` }} />
                        {total > 0 && <span className="tabular ml-2 text-dim">{usd(total)}</span>}
                      </span>
                    </div>
                  );
                })}
              </div>
              <div className="lt-legend mt-2">
                <span className="lt-legend__item text-bull"><span className="lt-legend__swatch lt-legend__swatch--box" /><span className="text-dim">largos que se liquidan ahí</span></span>
                <span className="lt-legend__item text-bear"><span className="lt-legend__swatch lt-legend__swatch--box" /><span className="text-dim">cortos que se liquidan ahí</span></span>
                <span className="lt-legend__item text-dim"><span className="lt-legend__swatch lt-legend__swatch--dashed" />precio de marca estimado</span>
              </div>

              {detalle && (
                <div className="mt-3 overflow-x-auto rounded-md border border-line-soft p-2">
                  <div className="mb-1 text-[length:var(--fs-2xs)] text-dim">
                    Liquidación entre {px(detalle.desde)} y {px(detalle.hasta)} · {detalle.n} {detalle.n === 1 ? 'posición' : 'posiciones'}
                  </div>
                  <table className="lt-table lt-table--compact">
                    <thead>
                      <tr>
                        <th>Wallet</th>
                        <th>Lado</th>
                        <th className="is-num">Tamaño</th>
                        <th className="is-num">Entrada</th>
                        <th className="is-num">Liquidación</th>
                        <th className="is-num">Apal.</th>
                      </tr>
                    </thead>
                    <tbody>
                      {detalle.posiciones.map((p) => (
                        <tr key={`${p.wallet}-${p.liq}-${p.usd}`}>
                          <td><a className="text-info hover:underline" href={`${EXPLORER}${p.wallet}`} target="_blank" rel="noreferrer">{addr(p.wallet)}</a>{p.carry && <span className="ml-1 text-faint">carry</span>}</td>
                          <td className={`${p.lado === 'long' ? 'lt-pos' : 'lt-neg'}`}>{p.lado === 'long' ? 'largo' : 'corto'}</td>
                          <td className="tabular is-num">{usd(p.usd)}</td>
                          <td className="tabular is-num lt-muted">{px(p.entrada)}</td>
                          <td className="tabular is-num lt-muted">{px(p.liq)}</td>
                          <td className="tabular is-num lt-muted">{p.apal != null ? `${p.apal.toFixed(0)}x` : '—'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}

              <p className="mt-3 text-[length:var(--fs-2xs)] text-faint">
                Son las posiciones abiertas de las wallets que sigue el tracker, con el precio de liquidación que informa Hyperliquid: una muestra,
                no todo el exchange; no se compara en magnitud con el mapa inferido de Binance.
                {nMuestra > 0 && ` La muestra suma ${nCuradas} wallets curadas y ${nMuestra} cuentas grandes seguidas sólo por sus posiciones (elegidas por tamaño, no por desempeño).`}
                {perfil.excluidas.carry.n > 0 && ` Fuera por ser carry (cortos cubiertos con spot): ${perfil.excluidas.carry.n} posiciones, ${usd(perfil.excluidas.carry.usd)}.`}
                {perfil.excluidas.sinLiq.n > 0 && ` Sin precio de liquidación informado: ${perfil.excluidas.sinLiq.n}, ${usd(perfil.excluidas.sinLiq.usd)}.`}
                {perfil.excluidas.fueraRango.n > 0 && ` Fuera del rango elegido: ${perfil.excluidas.fueraRango.n}, ${usd(perfil.excluidas.fueraRango.usd)}.`}
              </p>
            </>
          )}
        </>
      )}
    </Card>
  );
}
