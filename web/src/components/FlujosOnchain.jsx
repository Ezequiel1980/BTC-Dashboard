import { useEffect, useMemo, useState } from 'react';
import { Card } from './shell/AppShell.jsx';
import Badge from './ui/Badge.jsx';
import { CLASE, aplicarBase, cantidadAplicable, netoPorClase } from '../lib/flujosFiltros.js';

/**
 * FlujosOnchain — cómo se mueve el dinero on-chain (estilo Whale Alert), con filtros.
 *
 * Los datos son las últimas 48 h de movimientos grandes (flujos_colector.py) y TODO el filtrado ocurre acá, en el
 * navegador. Dos columnas: a la izquierda el feed filtrado; a la derecha "Movimientos clave": el neto con exchanges
 * por clase de activo y lo más grande de cada tipo (entradas, salidas, mint, burn, tesorería, Hyperliquid).
 *
 * Reglas de lectura (a propósito):
 *  - Sin colores de alcista/bajista. Que entre plata a un exchange se suele leer como "más oferta potencial", pero
 *    no está verificado acá y la misma plata puede ser munición para comprar. El texto lo dice.
 *  - BTC nativo NO está cubierto (sólo WBTC en Ethereum): "BTC" acá es WBTC.
 *  - "Ventana" cuenta desde la hora del dato (`generado`), no desde el reloj del navegador.
 */

const NOMBRE_CLASE = { stable: 'Stablecoins', BTC: 'BTC (nativo y WBTC)', ETH: 'ETH' };

const TIPOS = [
  { id: 'entrada_exchange', texto: 'entra a exchange', tono: 'info' },
  { id: 'salida_exchange', texto: 'sale de exchange', tono: 'info' },
  { id: 'entre_exchanges', texto: 'entre exchanges', tono: 'muted' },
  { id: 'mint', texto: 'mint', tono: 'info' },
  { id: 'burn', texto: 'burn', tono: 'info' },
  { id: 'tesoreria', texto: 'tesorería', tono: 'muted' },
  { id: 'deposito_hyperliquid', texto: 'depósito a Hyperliquid', tono: 'info' },
  { id: 'retiro_hyperliquid', texto: 'retiro de Hyperliquid', tono: 'info' },
  { id: 'btc_dormidas', texto: 'monedas dormidas', tono: 'warn' },
  { id: 'btc_consolidacion', texto: 'consolidación', tono: 'muted' },
  { id: 'btc_reparto', texto: 'reparto', tono: 'muted' },
  { id: 'transferencia', texto: 'transferencia', tono: 'muted' },
];
const TIPO = Object.fromEntries(TIPOS.map((t) => [t.id, t]));
const SENALES = ['entrada_exchange', 'salida_exchange', 'mint', 'burn', 'tesoreria', 'deposito_hyperliquid', 'retiro_hyperliquid', 'btc_dormidas'];

const ACTIVOS = [
  { id: 'todos', texto: 'Todos' },
  { id: 'stable', texto: 'Stablecoins' },
  { id: 'BTC', texto: 'BTC (nativo y WBTC)' },
  { id: 'ETH', texto: 'ETH' },
  { id: 'USDT', texto: 'USDT' },
  { id: 'USDC', texto: 'USDC' },
];
const VENTANAS = [1, 6, 24, 48];
const MONTOS = [
  { v: 0, t: 'sin mínimo' }, { v: 10e6, t: '≥ $10M' }, { v: 25e6, t: '≥ $25M' }, { v: 50e6, t: '≥ $50M' },
  { v: 100e6, t: '≥ $100M' }, { v: 250e6, t: '≥ $250M' },
];

// Se guardan los tipos OCULTOS y no los visibles: así un tipo nuevo (como los de BTC) aparece encendido para quien ya
// tenía filtros guardados, en vez de quedar apagado sin que nadie lo haya apagado.
const FILTROS_INICIALES = {
  ventana: 24, activo: 'todos', ocultos: [], minUsd: 0, minCantidad: '', exchange: '', ocultarAnonimas: false,
};
const NO_SENALES = TIPOS.map((t) => t.id).filter((id) => !SENALES.includes(id));
const PRESETS = [
  { id: 'todo', texto: 'Todo', f: FILTROS_INICIALES },
  { id: 'senales', texto: 'Sólo lo que importa', f: { ...FILTROS_INICIALES, ocultos: NO_SENALES, ocultarAnonimas: true } },
  { id: 'btceth', texto: 'BTC y ETH', f: { ...FILTROS_INICIALES, activo: 'btceth' } },
];
const CLAVE = 'liq_flujos_filtros_v2';

const fmtUsd = (v) =>
  v == null ? '—' : Math.abs(v) >= 1e9 ? `$${(v / 1e9).toFixed(2)}B` : Math.abs(v) >= 1e6 ? `$${(v / 1e6).toFixed(1)}M` : `$${(v / 1e3).toFixed(0)}K`;
const fmtHora = (t) => (t ? `${t.slice(5, 10)} ${t.slice(11, 16)} UTC` : '—');
const extremo = (nombre, dir) => nombre || (dir ? `${dir.slice(0, 6)}…${dir.slice(-4)}` : '—');
const EXPLORADOR_TX = { ethereum: 'https://etherscan.io/tx/', arbitrum: 'https://arbiscan.io/tx/', bitcoin: 'https://mempool.space/tx/' };
const fmtCant = (v, activo) => (v >= 1000 ? Math.round(v).toLocaleString('es-AR') : v.toFixed(activo === 'WBTC' ? 2 : 1));

function cargarFiltros() {
  try {
    const j = JSON.parse(localStorage.getItem(CLAVE) || 'null');
    return j ? { ...FILTROS_INICIALES, ...j } : FILTROS_INICIALES;
  } catch {
    return FILTROS_INICIALES;
  }
}

function Fila({ e, compacta }) {
  const t = TIPO[e.tipo] ?? TIPO.transferencia;
  return (
    <tr className="border-t border-line-soft hover:bg-surface-3">
      <td className="tabular px-2 py-1.5 text-dim">{fmtHora(e.t)}</td>
      <td className="px-2 py-1.5 font-semibold">{e.activo}</td>
      <td className="tabular px-2 py-1.5 text-right">
        <a href={`${EXPLORADOR_TX[e.cadena] ?? ''}${e.tx}`} target="_blank" rel="noreferrer" className="text-info hover:underline"
           title={`${fmtCant(e.monto, e.activo)} ${e.activo}`}>
          {fmtUsd(e.usd)}
        </a>
        {!compacta && ['BTC', 'WBTC', 'ETH'].includes(e.activo) && <span className="ml-1 text-[10px] text-faint">{fmtCant(e.monto, e.activo)}</span>}
      </td>
      <td className="px-2 py-1.5 text-dim">
        <span className={e.de_nombre ? 'text-ink' : ''}>{extremo(e.de_nombre, e.de)}</span>
        {' → '}
        <span className={e.a_nombre ? 'text-ink' : ''}>{extremo(e.a_nombre, e.a)}</span>
      </td>
      {!compacta && (
        <td className="px-2 py-1.5">
          <Badge tone={t.tono} size="sm" title={e.n_entradas ? `${e.n_entradas} entradas → ${e.n_salidas} salidas` : undefined}>
            {t.texto}{e.edad_anios ? ` · ${String(e.edad_anios).replace('.', ',')} años` : ''}
          </Badge>
        </td>
      )}
    </tr>
  );
}

function Selector({ valor, onChange, opciones, etiqueta }) {
  return (
    <label className="flex flex-col gap-0.5 text-[10px] uppercase tracking-wider text-faint">
      {etiqueta}
      <select value={valor} onChange={(e) => onChange(e.target.value)}
              className="rounded-md border border-line bg-surface-2 px-2 py-1 text-[11px] normal-case tracking-normal text-dim focus:border-info focus:outline-none">
        {opciones.map((o) => <option key={o.v ?? o.id} value={o.v ?? o.id}>{o.t ?? o.texto}</option>)}
      </select>
    </label>
  );
}

export default function FlujosOnchain({ data }) {
  const [f, setF] = useState(cargarFiltros);
  const [verTodos, setVerTodos] = useState(false);
  useEffect(() => {
    try { localStorage.setItem(CLAVE, JSON.stringify(f)); } catch { /* sin storage, funciona igual */ }
  }, [f]);
  const set = (k) => (v) => setF((p) => ({ ...p, [k]: v }));

  const eventos = data?.eventos ?? [];
  const referencia = data?.generado ?? new Date().toISOString();
  const exchanges = useMemo(
    () => [...new Set(eventos.flatMap((e) => [e.de_nombre, e.a_nombre]).filter(Boolean))].sort(),
    [eventos],
  );
  const base = useMemo(() => aplicarBase(eventos, f, referencia), [eventos, f, referencia]);
  const lista = useMemo(() => base.filter((e) => !f.ocultos.includes(e.tipo)), [base, f.ocultos]);
  const porTipo = useMemo(() => {
    const c = {};
    for (const e of base) c[e.tipo] = (c[e.tipo] || 0) + 1;
    return c;
  }, [base]);
  const neto = useMemo(() => netoPorClase(base), [base]);
  const clave = useMemo(() => {
    const top = (tipo) => base.filter((e) => e.tipo === tipo).sort((a, b) => b.usd - a.usd).slice(0, 5);
    return [
      { id: 'entrada_exchange', titulo: 'Entradas a exchanges' }, { id: 'salida_exchange', titulo: 'Salidas de exchanges' },
      { id: 'mint', titulo: 'Mint' }, { id: 'burn', titulo: 'Burn' }, { id: 'tesoreria', titulo: 'Tesorería' },
      { id: 'deposito_hyperliquid', titulo: 'Depósitos a Hyperliquid' }, { id: 'retiro_hyperliquid', titulo: 'Retiros de Hyperliquid' },
    ].map((c) => ({ ...c, items: top(c.id) }));
  }, [base]);

  if (!data) {
    return (
      <Card icon="flows" title="Flujos de dinero on-chain">
        <p className="text-xs text-dim">Todavía no hay datos de flujos.</p>
      </Card>
    );
  }

  const unico = cantidadAplicable(f.activo);
  const alternarTipo = (id) => set('ocultos')(f.ocultos.includes(id) ? f.ocultos.filter((x) => x !== id) : [...f.ocultos, id]);
  const escondidosPorTipo = base.length - lista.length;
  const filas = verTodos ? lista : lista.slice(0, 40);
  const activosOpc = f.activo === 'btceth' ? [...ACTIVOS, { id: 'btceth', texto: 'BTC y ETH' }] : ACTIVOS;

  return (
    <Card
      icon="flows"
      title="Flujos de dinero on-chain"
      actions={<Badge tone="muted">{lista.length} de {eventos.length} movimientos · últimas {data.horas_en_pagina ?? 48} h</Badge>}
    >
      {/* Filtros */}
      <div className="mb-3 rounded-md border border-line-soft bg-surface-2/40 p-3">
        <div className="mb-2 flex flex-wrap items-center gap-1.5">
          <span className="mr-1 text-[10px] uppercase tracking-wider text-faint">Vistas</span>
          {PRESETS.map((p) => (
            <button key={p.id} type="button" onClick={() => setF(p.f)}
                    className="rounded-md border border-line px-2 py-0.5 text-[11px] text-dim hover:border-info hover:text-ink">
              {p.texto}
            </button>
          ))}
        </div>
        <div className="flex flex-wrap items-end gap-3">
          <Selector etiqueta="Ventana" valor={f.ventana} onChange={(v) => set('ventana')(Number(v))}
                    opciones={VENTANAS.map((h) => ({ v: h, t: `${h} h` }))} />
          <Selector etiqueta="Activo" valor={f.activo} onChange={set('activo')} opciones={activosOpc} />
          <Selector etiqueta="Monto" valor={f.minUsd} onChange={(v) => set('minUsd')(Number(v))} opciones={MONTOS} />
          <label className="flex flex-col gap-0.5 text-[10px] uppercase tracking-wider text-faint"
                 title="En unidades del activo elegido (BTC, ETH, USDT...). Con Todos o con BTC y ETH juntos no se puede: serían unidades distintas.">
            Cantidad mín. {unico ? `(${f.activo === 'BTC' ? 'WBTC' : f.activo === 'stable' ? 'USD' : f.activo})` : ''}
            <input type="number" min="0" disabled={!unico} value={f.minCantidad} onChange={(e) => set('minCantidad')(e.target.value)}
                   placeholder={unico ? 'unidades' : 'elegí un activo'}
                   className="w-28 rounded-md border border-line bg-surface-2 px-2 py-1 text-[11px] normal-case tracking-normal text-dim disabled:opacity-40 focus:border-info focus:outline-none" />
          </label>
          <Selector etiqueta="Exchange" valor={f.exchange} onChange={set('exchange')}
                    opciones={[{ v: '', t: 'todos' }, ...exchanges.map((x) => ({ v: x, t: x }))]} />
          <label className="flex items-center gap-1.5 pb-1 text-[11px] text-dim">
            <input type="checkbox" checked={f.ocultarAnonimas} onChange={(e) => set('ocultarAnonimas')(e.target.checked)} />
            ocultar transferencias entre direcciones sin etiqueta
          </label>
        </div>
        <div className="mt-2 flex flex-wrap items-center gap-1.5">
          <span className="mr-1 text-[10px] uppercase tracking-wider text-faint">Tipos</span>
          {TIPOS.map((t) => {
            const on = !f.ocultos.includes(t.id);
            return (
              <button key={t.id} type="button" onClick={() => alternarTipo(t.id)}
                      className={`rounded-full border px-2 py-0.5 text-[10.5px] ${on ? 'border-info/50 bg-info/10 text-ink' : 'border-line text-faint line-through'}`}>
                {t.texto}{porTipo[t.id] ? ` (${porTipo[t.id]})` : ''}
              </button>
            );
          })}
        </div>
      </div>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_340px]">
        {/* Feed */}
        <div className="overflow-x-auto">
          <table className="w-full text-[11.5px]">
            <thead>
              <tr className="text-[9.5px] uppercase tracking-wider text-faint">
                <th className="px-2 pb-2 text-left font-semibold">Hora</th>
                <th className="px-2 pb-2 text-left font-semibold">Activo</th>
                <th className="px-2 pb-2 text-right font-semibold">Monto</th>
                <th className="px-2 pb-2 text-left font-semibold">Movimiento</th>
                <th className="px-2 pb-2 text-left font-semibold">Tipo</th>
              </tr>
            </thead>
            <tbody>
              {filas.map((e) => <Fila key={e.id} e={e} />)}
              {filas.length === 0 && (
                <tr>
                  <td colSpan={5} className="px-2 py-6 text-center text-dim">
                    {escondidosPorTipo > 0 ? (
                      <>
                        Hay {escondidosPorTipo} movimiento{escondidosPorTipo === 1 ? '' : 's'} en esta ventana, pero los filtros de <b>tipo</b> los
                        ocultan (los tipos tachados de arriba).{' '}
                        <button type="button" onClick={() => set('ocultos')([])} className="text-info hover:underline">Mostrar todos los tipos</button>
                      </>
                    ) : (
                      'Ningún movimiento cumple estos filtros. Probá con una ventana más larga o sin monto mínimo.'
                    )}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
          {lista.length > 40 && (
            <button type="button" onClick={() => setVerTodos((v) => !v)} className="mt-2 text-[11px] text-info hover:underline">
              {verTodos ? 'ver menos' : `ver los ${lista.length} movimientos`}
            </button>
          )}
        </div>

        {/* Movimientos clave */}
        <aside className="space-y-3">
          <div className="rounded-md border border-line-soft bg-surface-2/40 p-3 text-[11.5px]">
            <p className="font-semibold">Neto con exchanges · {f.ventana} h</p>
            {Object.keys(neto).length === 0 ? (
              <p className="mt-1 text-dim">Sin entradas ni salidas con estos filtros.</p>
            ) : (
              <ul className="mt-1.5 space-y-1.5">
                {['BTC', 'ETH', 'stable'].filter((c) => neto[c]).map((c) => {
                  const n = neto[c].entra - neto[c].sale;
                  return (
                    <li key={c}>
                      <div className="flex justify-between gap-2">
                        <span className="font-semibold">{NOMBRE_CLASE[c]}</span>
                        <span className="tabular font-semibold">{n >= 0 ? '+' : '−'}{fmtUsd(Math.abs(n))}</span>
                      </div>
                      <div className="text-[10.5px] text-dim">
                        entran {fmtUsd(neto[c].entra)} ({neto[c].nEntra}) · salen {fmtUsd(neto[c].sale)} ({neto[c].nSale})
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
            <p className="mt-2 text-[10px] leading-snug text-faint">
              Positivo = llegó más a exchanges de lo que salió. Se suele leer como más oferta potencial (o, en stablecoins,
              munición para comprar); acá no está verificado que anticipe el precio. En BTC nativo todavía no hay etiquetas de exchanges: sólo cuentan WBTC y las direcciones que se etiqueten.
            </p>
          </div>

          {clave.map((c) => (
            <div key={c.id} className="rounded-md border border-line-soft bg-surface-2/40 p-3">
              <p className="mb-1 text-[11px] font-semibold">{c.titulo}</p>
              {c.items.length === 0 ? (
                <p className="text-[10.5px] text-faint">nada en la ventana</p>
              ) : (
                <table className="w-full text-[11px]"><tbody>{c.items.map((e) => <Fila key={e.id} e={e} compacta />)}</tbody></table>
              )}
            </div>
          ))}
        </aside>
      </div>

      <p className="mt-3 text-[10px] text-faint">
        {data.cobertura?.nota} Cadenas: Ethereum (USDT, USDC, WBTC, ETH), Arbitrum (bridge de Hyperliquid) y Bitcoin nativo. En Bitcoin se ve el tamaño y la
        antigüedad de lo que se mueve, no de quién es (sin etiquetas): el monto puede incluir cambio. Una entrada a un exchange no es una venta: es plata que quedó donde se puede vender. Datos al {fmtHora(data.generado)}.
      </p>
    </Card>
  );
}
