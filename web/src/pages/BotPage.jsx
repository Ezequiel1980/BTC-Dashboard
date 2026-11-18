import { Fragment, useEffect, useMemo, useState } from 'react';
import AppShell from '../components/shell/AppShell.jsx';
import BotonReanudar from '../components/BotonReanudar.jsx';

/**
 * Estado del LIQ-Bot.
 *
 * La página es deliberadamente de SÓLO LECTURA. No hay botón para frenar,
 * reanudar ni cambiar de modo, y no es por falta de tiempo: levantar el kill
 * switch tiene que ser un acto consciente, con la terminal abierta y mirando
 * por qué se disparó. Un botón "reanudar" a un click invita a apretarlo sin
 * leer, que es exactamente el comportamiento que el freno existe para
 * impedir.
 *
 * Lo que la página SÍ tiene que contestar, en este orden:
 *
 *   1. ¿Está operando o frenado?    arriba, grande, antes que nada
 *   2. ¿Qué tiene abierto?
 *   3. ¿Por qué no entró?           los rechazos agrupados
 *   4. ¿Sirve de algo?              el scorecard, que hoy dice que no se sabe
 *
 * El orden importa: el número de arriba no es el P&L. Si lo fuera, la página
 * invitaría a leer dos días buenos como una estrategia que funciona.
 */

const REFRESCO_MS = 30_000;

/** USD con separador de miles y dos decimales, o un guion si no hay dato. */
function fmtUsd(v) {
  if (v === null || v === undefined || Number.isNaN(v)) return '—';
  return `${Number(v).toLocaleString('es-AR', {
    minimumFractionDigits: 2, maximumFractionDigits: 2,
  })} USD`;
}

function Etiqueta({ children, tono = 'neutro', titulo }) {
  const tonos = {
    ok: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
    alerta: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
    malo: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
    neutro: 'bg-white/5 text-slate-300 border-white/10',
  };
  return (
    <span
      title={titulo}
      className={`inline-flex items-center rounded border px-2 py-0.5 text-xs font-medium ${tonos[tono]}`}
    >
      {children}
    </span>
  );
}

function Tarjeta({ titulo, children, nota }) {
  return (
    <section className="rounded-lg border border-white/10 bg-slate-900/40 p-4">
      <h2 className="mb-3 text-sm font-semibold uppercase tracking-wide text-slate-400">
        {titulo}
      </h2>
      {children}
      {nota && <p className="mt-3 text-xs leading-relaxed text-slate-500">{nota}</p>}
    </section>
  );
}

/** El veredicto del scorecard, con el color que le corresponde. */
function Veredicto({ v }) {
  const tono = v === 'edge_probable' ? 'ok'
    : v === 'sin_evidencia' ? 'alerta'
    : v === 'peor_que_azar' ? 'malo' : 'neutro';
  const texto = {
    edge_probable: 'EDGE PROBABLE',
    sin_evidencia: 'SIN EVIDENCIA',
    peor_que_azar: 'PEOR QUE EL AZAR',
  }[v] || (v || '—').toUpperCase();
  return <Etiqueta tono={tono}>{texto}</Etiqueta>;
}

/** Número en R con signo, o un guion. */
function fmtR(v, dec = 2) {
  if (v === null || v === undefined || Number.isNaN(v)) return '—';
  return `${v >= 0 ? '+' : ''}${Number(v).toFixed(dec)}R`;
}

function fmtPct(v, dec = 3) {
  if (v === null || v === undefined || Number.isNaN(v)) return '\u2014';
  return `${v >= 0 ? '+' : ''}${Number(v).toFixed(dec)}%`;
}

/** Oculto por BOT_PAGE_PUBLIC: el backend manda null, aca se ve el candado. */
function Oculto() {
  return (
    <span className="text-slate-600" title="oculto por BOT_PAGE_PUBLIC">
      &bull;&bull;&bull;
    </span>
  );
}

function Valor({ v, fmt = fmtUsd, publico }) {
  if (v === null || v === undefined) return publico ? <Oculto /> : <>&mdash;</>;
  return <>{fmt(v)}</>;
}

function Fila({ k, v }) {
  return (
    <div className="flex justify-between gap-3">
      <span className="text-slate-500">{k}</span>
      <span className="text-right text-slate-300">{v}</span>
    </div>
  );
}

function Lado({ v }) {
  return (
    <Etiqueta tono={v === 'long' ? 'ok' : 'malo'}>
      {v === 'long' ? 'LONG' : 'SHORT'}
    </Etiqueta>
  );
}

/**
 * Qué variantes habrían tomado el trade, como cuatro caracteres.
 *
 * Compacto a propósito: va en una celda de una tabla de 13 columnas, y
 * cuatro etiquetas completas la harían ilegible. El title de cada dígito
 * dice qué significa.
 */
function Variantes({ v, activa = 'V3' }) {
  if (!v || Object.keys(v).length === 0) {
    return <span className="text-slate-600">&mdash;</span>;
  }
  return (
    <span className="font-mono text-xs">
      {['V1', 'V2', 'V3', 'V4'].map((k) => (
        <span
          key={k}
          title={`${k}: ${v[k] ? 'habria entrado' : 'no'}`}
          className={
            v[k] ? (k === activa ? 'text-amber-300' : 'text-emerald-400') : 'text-slate-700'
          }
        >
          {v[k] ? k[1] : '\u00b7'}
        </span>
      ))}
    </span>
  );
}

/**
 * Curva de equity en SVG, sin librería de charts.
 *
 * Son dos polilíneas y un eje: sumar 60 KB de dependencia para eso no se
 * justifica, y una librería de charts traería su propio tema que habría que
 * pelear contra el del dashboard.
 */
function Curva({ datos, campo, color, etiqueta }) {
  if (!datos || datos.length < 2) {
    return (
      <p className="py-6 text-center text-xs text-slate-500">
        hacen falta al menos 2 trades cerrados
      </p>
    );
  }

  const W = 600;
  const H = 140;
  const P = 4;
  const vals = datos.map((d) => d[campo]);
  const min = Math.min(0, ...vals);
  const max = Math.max(0, ...vals);
  const rango = max - min || 1;
  const x = (i) => P + (i * (W - 2 * P)) / Math.max(datos.length - 1, 1);
  const y = (v) => H - P - ((v - min) / rango) * (H - 2 * P);
  const puntos = datos.map((d, i) => `${x(i)},${y(d[campo])}`).join(' ');
  const ultimo = vals[vals.length - 1];

  return (
    <div>
      <div className="mb-1 flex justify-between text-xs text-slate-500">
        <span>{etiqueta}</span>
        <span className={ultimo >= 0 ? 'text-emerald-300' : 'text-rose-300'}>
          {campo === 'r' ? fmtR(ultimo) : `${fmtUsd(ultimo)} USD`}
        </span>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full" preserveAspectRatio="none">
        <line
          x1={P} y1={y(0)} x2={W - P} y2={y(0)}
          stroke="currentColor" className="text-white/15" strokeDasharray="3 3"
        />
        <polyline points={puntos} fill="none" stroke={color} strokeWidth="1.5" />
      </svg>
    </div>
  );
}

/**
 * Curva de la cuenta, hora a hora. A diferencia de Curva, el eje NO incluye el cero: un saldo de 49.585
 * USDT que se mueve 200 quedaria plano. Se muestra el cambio contra el primer punto.
 */
function CurvaCuenta({ datos, campo, color, etiqueta }) {
  if (!datos || datos.length < 2) {
    return (
      <p className="py-6 text-center text-xs text-slate-500">
        el historial de la cuenta se arma de a un punto por hora; faltan datos
      </p>
    );
  }
  const W = 600;
  const H = 140;
  const P = 4;
  const vals = datos.map((d) => d[campo]);
  const min = Math.min(...vals);
  const max = Math.max(...vals);
  const rango = max - min || 1;
  const x = (i) => P + (i * (W - 2 * P)) / Math.max(datos.length - 1, 1);
  const y = (v) => H - P - ((v - min) / rango) * (H - 2 * P);
  const ultimo = vals[vals.length - 1];
  const cambio = ultimo - vals[0];
  // Un hueco de más de 3 h sin registros (el bot frenado no anotaba el saldo hasta 2026-11-15) no se une con una línea
  // sólida: se dibuja punteado, para que no parezca un dato.
  const ms = (t) => Date.parse(String(t).replace(' ', 'T') + ':00');
  const tramos = [[]];
  const huecos = [];
  datos.forEach((d, i) => {
    const prev = datos[i - 1];
    if (prev && ms(d.t) - ms(prev.t) > 3 * 3600_000) {
      huecos.push([i - 1, i]);
      tramos.push([]);
    }
    tramos[tramos.length - 1].push(`${x(i)},${y(d[campo])}`);
  });
  return (
    <div>
      <div className="mb-1 flex justify-between text-xs text-slate-500">
        <span>{etiqueta}</span>
        <span className={cambio >= 0 ? 'text-emerald-300' : 'text-rose-300'}>
          {fmtUsd(ultimo)} USD ({cambio >= 0 ? '+' : ''}{fmtUsd(cambio)})
        </span>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full" preserveAspectRatio="none">
        {tramos.map((t, k) => <polyline key={k} points={t.join(' ')} fill="none" stroke={color} strokeWidth="1.5" />)}
        {huecos.map(([a, b], k) => (
          <line key={`h${k}`} x1={x(a)} y1={y(datos[a][campo])} x2={x(b)} y2={y(datos[b][campo])}
                stroke={color} strokeWidth="1.2" strokeDasharray="3 3" strokeOpacity="0.55" />
        ))}
      </svg>
      {huecos.length > 0 && (
        <p className="mt-0.5 text-[10px] text-amber-300/70">
          Línea punteada: sin registros ({datos[huecos[0][0]].t} a {datos[huecos[0][1]].t}). La VM estuvo suspendida ~13 h
          (13-14/11) y el bot frenado no anotaba el saldo; desde el 15/11 sí.
        </p>
      )}
      <div className="mt-1 flex justify-between text-[10px] text-slate-600">
        <span>{datos[0].t}</span>
        <span>{datos[datos.length - 1].t}</span>
      </div>
    </div>
  );
}

/** Histograma de resultados en R, en cubetas de 0,5R. */
function Histograma({ datos }) {
  const entradas = Object.entries(datos || {});
  if (!entradas.length) {
    return <p className="py-6 text-center text-xs text-slate-500">sin trades cerrados</p>;
  }
  const max = Math.max(...entradas.map(([, n]) => n));
  return (
    <div className="flex items-end gap-1" style={{ height: 120 }}>
      {entradas.map(([cubeta, n]) => {
        const negativo = cubeta.startsWith('-') || cubeta.startsWith('\u2264');
        return (
          <div key={cubeta} className="flex flex-1 flex-col items-center gap-1">
            <span className="text-[10px] text-slate-400">{n}</span>
            <div
              className={`w-full rounded-t ${negativo ? 'bg-rose-500/40' : 'bg-emerald-500/40'}`}
              style={{ height: `${(n / max) * 80}px` }}
            />
            <span className="text-[9px] text-slate-500">{cubeta}</span>
          </div>
        );
      })}
    </div>
  );
}

/** Un corte del resultado: por setup, símbolo, lado o variante. */
function Corte({ titulo, datos }) {
  const filas = Object.entries(datos || {});
  if (!filas.length) return null;
  return (
    <div>
      <p className="mb-1 text-xs uppercase tracking-wide text-slate-500">{titulo}</p>
      <table className="w-full text-xs">
        <tbody className="text-slate-300">
          {filas.map(([k, m]) => (
            <tr key={k} className="border-t border-white/5">
              <td className="py-1 font-medium">{k}</td>
              <td className="py-1 text-right text-slate-500">n {m.n}</td>
              <td className="py-1 text-right">{m.acierto_pct}%</td>
              <td className={`py-1 text-right font-mono ${m.r_total >= 0 ? 'text-emerald-300' : 'text-rose-300'}`}>
                {fmtR(m.r_total)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Posiciones abiertas, leídas del exchange. */
function Posiciones({ ps, publico }) {
  if (!Array.isArray(ps)) return <p className="text-sm text-slate-500">no se pudieron leer</p>;
  if (!ps.length) return <p className="text-sm text-slate-500">Nada abierto.</p>;

  return (
    <div className="space-y-3">
      {ps.map((p, i) => (
        <div key={i} className="rounded border border-white/10 bg-black/20 p-3">
          <div className="mb-2 flex flex-wrap items-center gap-2">
            <span className="font-medium text-slate-100">{p.symbol}</span>
            <Lado v={p.side} />
            <Etiqueta tono="neutro">Setup {p.setup || '?'}</Etiqueta>
            <Variantes v={p.variantes} />
            {!p.conocida_por_el_bot && (
              <Etiqueta tono="malo" titulo="El bot no la abrio: deberia haber disparado el kill switch">
                DESCONOCIDA
              </Etiqueta>
            )}
            <span className="ml-auto flex gap-2">
              <Etiqueta tono={p.sl_nativo ? 'ok' : 'malo'}>
                {p.sl_nativo ? '\u2705 SL nativo' : '\u26a0\ufe0f SIN SL'}
              </Etiqueta>
              <Etiqueta tono={p.tp_nativo ? 'ok' : 'neutro'}>
                {p.tp_nativo ? '\u2705 TP nativo' : 'sin TP'}
              </Etiqueta>
            </span>
          </div>

          <div className="grid gap-x-6 gap-y-1 text-xs sm:grid-cols-3">
            <div className="space-y-0.5">
              <Fila k="entrada planeada" v={<Valor v={p.entrada_planeada} fmt={(x) => String(x)} publico={publico} />} />
              <Fila k="entrada real" v={<Valor v={p.entrada_real} fmt={(x) => String(x)} publico={publico} />} />
              <Fila
                k="slippage"
                v={
                  <span className={(p.slippage_entrada_pct ?? 0) > 0 ? 'text-rose-300' : 'text-emerald-300'}>
                    {fmtPct(p.slippage_entrada_pct, 4)}
                  </span>
                }
              />
              <Fila k="cantidad" v={<Valor v={p.cantidad} fmt={(x) => String(x)} publico={publico} />} />
            </div>
            <div className="space-y-0.5">
              <Fila k="nocional" v={<Valor v={p.nocional_usd} publico={publico} />} />
              <Fila k="margen" v={<Valor v={p.margen_usd} publico={publico} />} />
              <Fila k="precio actual" v={<Valor v={p.precio_actual} fmt={(x) => String(x)} publico={publico} />} />
              <Fila
                k="PnL"
                v={
                  <span className={(p.pnl_usd ?? 0) >= 0 ? 'text-emerald-300' : 'text-rose-300'}>
                    {fmtUsd(p.pnl_usd)} USD &middot; {fmtR(p.pnl_r)}
                  </span>
                }
              />
            </div>
            <div className="space-y-0.5">
              <Fila k="SL" v={<><Valor v={p.sl} fmt={(x) => String(x)} publico={publico} /> <span className="text-slate-500">({fmtPct(p.dist_sl_pct)})</span></>} />
              <Fila k="TP" v={<><Valor v={p.tp} fmt={(x) => String(x)} publico={publico} /> <span className="text-slate-500">({fmtPct(p.dist_tp_pct)})</span></>} />
              <Fila k="liquidacion" v={<><Valor v={p.liquidacion} fmt={(x) => String(x)} publico={publico} /> <span className="text-slate-500">({fmtPct(p.dist_liq_pct)})</span></>} />
              <Fila k="abierta" v={`${p.horas_abierta ?? '\u2014'} h \u00b7 sin cierre por tiempo: sale por el stop o el objetivo`} />
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}

function Pendientes({ os, publico }) {
  if (!Array.isArray(os) || !os.length) {
    return <p className="text-sm text-slate-500">Sin ordenes pendientes.</p>;
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="text-left text-xs uppercase text-slate-500">
            <th className="pb-2">Simbolo</th>
            <th className="pb-2">Lado</th>
            <th className="pb-2">Tipo</th>
            <th className="pb-2 text-right">Precio</th>
            <th className="pb-2 text-right">Cantidad</th>
            <th className="pb-2">Colocada</th>
            <th className="pb-2 text-right">Antiguedad</th>
            <th className="pb-2">Se cancela</th>
          </tr>
        </thead>
        <tbody className="text-slate-300">
          {os.map((o, i) => (
            <tr key={i} className="border-t border-white/5">
              <td className="py-1.5 font-medium">{o.symbol}</td>
              <td className="py-1.5"><Lado v={o.side} /></td>
              <td className="py-1.5 text-xs">{o.tipo}</td>
              <td className="py-1.5 text-right font-mono text-xs">
                <Valor v={o.precio} fmt={(x) => String(x)} publico={publico} />
              </td>
              <td className="py-1.5 text-right font-mono text-xs">
                <Valor v={o.cantidad} fmt={(x) => String(x)} publico={publico} />
              </td>
              <td className="py-1.5 text-xs text-slate-500">{o.creada_at}</td>
              <td className="py-1.5 text-right text-xs">{o.horas} h</td>
              <td className="py-1.5 text-xs text-slate-500">
                {o.vence_en_horas != null && o.vence_en_horas > 0
                  ? `en ${o.vence_en_horas} h`
                  : o.se_cancela}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** El detalle que se abre al hacer clic en una fila del historial. */
function DetalleTrade({ t, publico }) {
  const d = t.detalle || {};
  const sesgo = d.sesgo || {};
  const sym = sesgo.symbol || {};
  const btc = sesgo.btc || {};

  return (
    <div className="grid gap-4 text-xs sm:grid-cols-3">
      <div className="space-y-1">
        <p className="font-medium uppercase tracking-wide text-slate-400">Sesgo</p>
        <Fila k="simbolo 1h" v={`${sym['1h']?.sesgo ?? '\u2014'} (${sym['1h']?.dist_atr ?? '\u2014'} ATR)`} />
        <Fila
          k="simbolo 4h"
          v={`${sym['4h']?.sesgo ?? '\u2014'} (${sym['4h']?.dist_atr ?? '\u2014'} ATR)${sym['4h']?.fuerte ? ' FUERTE' : ''}`}
        />
        {btc['1h'] && <Fila k="BTC 1h" v={`${btc['1h'].sesgo} (${btc['1h'].dist_atr} ATR)`} />}
        {btc['4h'] && (
          <Fila k="BTC 4h" v={`${btc['4h'].sesgo} (${btc['4h'].dist_atr} ATR)${btc['4h'].fuerte ? ' FUERTE' : ''}`} />
        )}
        <Fila k="regimen informe" v={d.regimen_informe ?? '\u2014'} />
      </div>

      <div className="space-y-1">
        <p className="font-medium uppercase tracking-wide text-slate-400">Contexto</p>
        <Fila k="ATR 15m" v={d.atr?.atr_pct != null ? `${d.atr.atr_pct}%` : '\u2014'} />
        <Fila k="stop en ATR" v={d.atr?.stop_en_atr ?? '\u2014'} />
        <Fila k="stop ajustado" v={d.atr?.ajustado ? 'si' : 'no'} />
        <Fila k="nivel" v={<Valor v={d.nivel} fmt={(x) => String(x)} publico={publico} />} />
        <Fila k="nivel medido" v={d.nivel_medido === false ? 'NO (estimado)' : 'si'} />
        <Fila k="basis" v={d.basis != null ? `${(d.basis * 100).toFixed(4)}%` : '\u2014'} />
      </div>

      <div className="space-y-1">
        <p className="font-medium uppercase tracking-wide text-slate-400">Liquidez y evidencia</p>
        <Fila k="spread mediano" v={d.liquidez?.spread_pct != null ? `${d.liquidez.spread_pct}%` : '\u2014'} />
        <Fila
          k="profundidad"
          v={
            d.liquidez?.profundidad_peor_lado_usd != null
              ? `${(d.liquidez.profundidad_peor_lado_usd / 1e3).toFixed(0)}k / ${((d.liquidez.profundidad_requerida_usd || 0) / 1e3).toFixed(0)}k req`
              : '\u2014'
          }
        />
        <Fila k="scorecard" v={d.scorecard?.veredicto ?? '\u2014'} />
        <Fila k="n efectivo" v={d.scorecard?.n_efectivo ?? '\u2014'} />
        {(d.confluencias || []).length > 0 && (
          <div className="pt-1">
            {d.confluencias.map((c, i) => (
              <div key={i} className="text-slate-500">
                {typeof c === 'object'
                  ? `${c.nombre}: ${c.detalle}${c.suma ? '' : ' [no suma]'}`
                  : String(c)}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

/**
 * Historial con filtros. El detalle viene en el mismo JSON y no en otra
 * llamada: el archivo entero pesa menos que una petición más, y así el
 * detalle funciona aunque el bot esté caído.
 */
function Historial({ hs, publico, whitelist }) {
  const [filtros, setFiltros] = useState({ symbol: '', setup: '', side: '', desde: '' });
  const [abierta, setAbierta] = useState(null);

  const todos = Array.isArray(hs) ? hs : [];

  // Los simbolos que el bot opera HOY. El historial guarda lo que se opero
  // alguna vez, y despues de achicar la whitelist a BTC/ETH quedaron filas
  // de LTC, ADA y LINK que parecian operaciones en curso. Marcarlas es mas
  // util que esconderlas: la operacion existio y su resultado sigue
  // contando en el scorecard.
  const operables = useMemo(
    () => new Set(Array.isArray(whitelist) ? whitelist : []),
    [whitelist]
  );
  const fueraDeWhitelist = (sym) => operables.size > 0 && !operables.has(sym);
  const simbolos = useMemo(
    () => [...new Set(todos.map((t) => t.symbol).filter(Boolean))].sort(),
    [todos]
  );
  const setups = useMemo(
    () => [...new Set(todos.map((t) => t.setup).filter(Boolean))].sort(),
    [todos]
  );

  const filtrados = todos.filter((t) => {
    if (filtros.symbol && t.symbol !== filtros.symbol) return false;
    if (filtros.setup && t.setup !== filtros.setup) return false;
    if (filtros.side && t.side !== filtros.side) return false;
    if (filtros.desde && (t.cerrado || '') < filtros.desde) return false;
    return true;
  });

  const sel = (name) => (e) => setFiltros((f) => ({ ...f, [name]: e.target.value }));
  const cls = 'rounded border border-white/10 bg-slate-900 px-2 py-1 text-xs text-slate-300';

  if (!todos.length) {
    return <p className="text-sm text-slate-500">Todavia no hay trades cerrados.</p>;
  }

  return (
    <>
      <div className="mb-3 flex flex-wrap gap-2">
        <select className={cls} value={filtros.symbol} onChange={sel('symbol')}>
          <option value="">todos los simbolos</option>
          {simbolos.map((x) => <option key={x} value={x}>{x}</option>)}
        </select>
        <select className={cls} value={filtros.setup} onChange={sel('setup')}>
          <option value="">todos los setups</option>
          {setups.map((x) => <option key={x} value={x}>Setup {x}</option>)}
        </select>
        <select className={cls} value={filtros.side} onChange={sel('side')}>
          <option value="">los dos lados</option>
          <option value="long">long</option>
          <option value="short">short</option>
        </select>
        <input type="date" className={cls} value={filtros.desde} onChange={sel('desde')} title="desde" />
        <span className="self-center text-xs text-slate-500">
          {filtrados.length} de {todos.length}
        </span>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-xs uppercase text-slate-500">
              <th className="px-3 pb-2 whitespace-nowrap">Cerrado</th>
              <th className="px-3 pb-2 whitespace-nowrap">Simbolo</th>
              <th className="px-3 pb-2 whitespace-nowrap text-center">Setup</th>
              <th className="px-3 pb-2 whitespace-nowrap text-center">Lado</th>
              <th className="px-3 pb-2 whitespace-nowrap text-center">V</th>
              <th className="px-3 pb-2 whitespace-nowrap text-right">Entrada</th>
              <th className="px-3 pb-2 whitespace-nowrap text-right">Slip.</th>
              <th className="px-3 pb-2 whitespace-nowrap text-right">Salida</th>
              <th className="px-3 pb-2 whitespace-nowrap">Motivo</th>
              <th className="px-3 pb-2 whitespace-nowrap text-right">R:R</th>
              <th className="px-3 pb-2 whitespace-nowrap text-right">R</th>
              <th className="px-3 pb-2 whitespace-nowrap text-right">USD</th>
              <th className="px-3 pb-2 whitespace-nowrap text-right">Dur.</th>
            </tr>
          </thead>
          <tbody className="text-slate-300">
            {filtrados.map((t) => (
              <Fragment key={t.id}>
                <tr
                  onClick={() => setAbierta(abierta === t.id ? null : t.id)}
                  className="cursor-pointer border-t border-white/5 hover:bg-white/5"
                >
                  <td className="px-3 py-1.5 whitespace-nowrap text-xs text-slate-500">{t.cerrado || '\u2014'}</td>
                  <td className="px-3 py-1.5 whitespace-nowrap font-medium">
                    <span className={fueraDeWhitelist(t.symbol) ? 'text-slate-500' : ''}>
                      {t.symbol}
                    </span>
                    {fueraDeWhitelist(t.symbol) && (
                      // "fuera" y no "ya no se opera": la columna es angosta
                      // y el texto largo se partia en dos lineas pisando la
                      // de Setup. La explicacion entera va en el title.
                      <span
                        className="ml-1 whitespace-nowrap rounded bg-amber-500/10 px-1 text-[10px] text-amber-300/80"
                        title="fuera de la whitelist: el bot ya no opera este simbolo, la operacion es anterior al cambio"
                      >
                        fuera
                      </span>
                    )}
                    {t.virtual && (
                      <span className="ml-1 text-[10px] text-slate-500" title="virtual: no se ejecuto, se mide igual">
                        virt
                      </span>
                    )}
                  </td>
                  <td className="px-3 py-1.5 whitespace-nowrap text-center">{t.setup}</td>
                  <td className="px-3 py-1.5 whitespace-nowrap text-center"><Lado v={t.side} /></td>
                  <td className="px-3 py-1.5 whitespace-nowrap text-center"><Variantes v={t.variantes} /></td>
                  <td className="px-3 py-1.5 whitespace-nowrap text-right font-mono text-xs">
                    <Valor v={t.entrada_real ?? t.entrada_planeada} fmt={(x) => String(x)} publico={publico} />
                  </td>
                  <td className="px-3 py-1.5 whitespace-nowrap text-right font-mono text-xs">
                    {t.slippage_pct != null ? fmtPct(t.slippage_pct, 3) : '\u2014'}
                  </td>
                  <td className="px-3 py-1.5 whitespace-nowrap text-right font-mono text-xs">
                    <Valor v={t.salida} fmt={(x) => String(x)} publico={publico} />
                  </td>
                  <td className="min-w-[16rem] max-w-[30rem] whitespace-normal break-words px-3 py-1.5 text-xs leading-snug text-slate-500">{t.motivo_cierre || '\u2014'}</td>
                  <td className="px-3 py-1.5 whitespace-nowrap text-right text-xs">{t.rr_planeado ?? '\u2014'}</td>
                  <td className={`px-3 py-1.5 whitespace-nowrap text-right font-mono ${(t.r_multiple ?? 0) >= 0 ? 'text-emerald-300' : 'text-rose-300'}`}>
                    {t.r_multiple != null ? fmtR(t.r_multiple) : '\u2014'}
                  </td>
                  <td className="px-3 py-1.5 whitespace-nowrap text-right font-mono text-xs">
                    {t.pnl_usd != null ? fmtUsd(t.pnl_usd) : '\u2014'}
                  </td>
                  <td className="px-3 py-1.5 whitespace-nowrap text-right text-xs text-slate-500">
                    {t.duracion_horas != null ? `${t.duracion_horas}h` : '\u2014'}
                  </td>
                </tr>
                {abierta === t.id && (
                  <tr className="bg-black/30">
                    <td colSpan={13} className="whitespace-normal p-3">
                      <DetalleTrade t={t} publico={publico} />
                    </td>
                  </tr>
                )}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

/** Calidad de ejecución, con la alerta roja de stops faltantes. */
function Calidad({ c }) {
  if (!c || c.error) return <p className="text-sm text-slate-500">sin datos</p>;
  return (
    <>
      {c.alerta_sl && (
        <div className="mb-3 rounded border border-rose-500/40 bg-rose-500/15 p-3">
          <p className="text-sm font-medium text-rose-200">
            {c.sin_sl_nativo} posicion(es) SIN stop nativo en el exchange
          </p>
          <p className="mt-1 text-xs text-rose-100/80">
            {(c.sin_sl_nativo_symbols || []).join(', ')} &mdash; es la condicion 7
            del kill switch. Si el bot no esta frenado, hay un bug en el freno.
          </p>
        </div>
      )}
      <div className="grid gap-x-6 gap-y-1 text-xs sm:grid-cols-2">
        <Fila
          k="slippage de entrada (mediana)"
          v={c.slippage_entrada_pct?.mediana != null
            ? `${fmtPct(c.slippage_entrada_pct.mediana, 4)} \u00b7 n ${c.slippage_entrada_pct.n}`
            : 'sin datos todavia'}
        />
        <Fila
          k="ordenes limite llenadas"
          v={c.ordenes_limite?.pct_llenadas != null
            ? `${c.ordenes_limite.pct_llenadas}% (${c.ordenes_limite.llenadas} de ${c.ordenes_limite.llenadas + c.ordenes_limite.vencidas})`
            : '\u2014'}
        />
        <Fila k="ordenes vencidas sin llenar" v={c.ordenes_limite?.vencidas ?? 0} />
        <Fila k="ordenes rechazadas" v={c.fallidas ?? 0} />
        <Fila k="latencia a Bybit" v={c.latencia_ms != null ? `${c.latencia_ms} ms` : '\u2014'} />
        <Fila
          k="trades sin SL nativo"
          v={
            <span className={c.sin_sl_nativo ? 'text-rose-300' : 'text-emerald-300'}>
              {c.sin_sl_nativo ?? 0} {c.sin_sl_nativo ? '' : '\u2705'}
            </span>
          }
        />
      </div>
    </>
  );
}

/**
 * Las cuatro variantes de sesgo, con la activa marcada.
 *
 * Deliberadamente NO se ordena por expectativa. Con intervalos de confianza
 * que se solapan, una tabla ordenada por media se lee como un ranking y
 * elegir la primera es elegir ruido. Se ordena V1..V4 y la columna de
 * evidencia es la que dice si alguna ganó algo.
 */
function TablaVariantes({ v }) {
  if (!v || v.error) {
    return (
      <p className="text-sm text-slate-500">
        {v?.error ? `no se pudo calcular: ${v.error}` : 'sin datos'}
      </p>
    );
  }

  // La tabla principal es la regla de LIVE (sin cierre por tiempo): LIVE y lo posterior al corte. Lo anterior, resuelto con cierre por tiempo a las 24 h, va aparte.
  const filas = ['V1', 'V2', 'V3', 'V4'].map((k) => {
    const m = v.variantes?.[k] || {};
    return [k, m.por_regla?.sin_tiempo ? { ...m.por_regla.sin_tiempo, activa: m.activa } : m];
  });
  const filas24 = ['V1', 'V2', 'V3', 'V4'].map((k) => [k, v.variantes?.[k]?.por_regla?.['24h'] || {}]);
  const descripciones = {
    V1: 'sólo 4h a favor',
    V2: 'sólo 1h a favor',
    V3: '1h a favor, 4h no fuerte en contra',
    V4: '1h y 4h alineados',
  };

  return (
    <>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-xs uppercase text-slate-500">
              <th className="pb-2">Variante</th>
              <th className="pb-2 text-right">n</th>
              <th className="pb-2 text-right">Acierto</th>
              <th className="pb-2 text-right">Expectativa</th>
              <th className="pb-2">IC 95%</th>
              <th className="pb-2 text-right">DD máx</th>
              <th className="pb-2 text-right">Trades/sem</th>
              <th className="pb-2 text-right">Pend.</th>
            </tr>
          </thead>
          <tbody className="text-slate-300">
            {filas.map(([k, m]) => (
              <tr
                key={k}
                className={`border-t border-white/5 ${m.activa ? 'bg-amber-500/5' : ''}`}
              >
                <td className="py-1.5">
                  <span className="font-medium text-slate-200">{k}</span>
                  {m.activa && (
                    <span className="ml-2 rounded border border-amber-500/30 bg-amber-500/15 px-1.5 py-0.5 text-[10px] font-medium text-amber-300">
                      ACTIVA
                    </span>
                  )}
                  <div className="text-xs text-slate-500">{descripciones[k]}</div>
                </td>
                <td className="py-1.5 text-right font-mono">{m.n ?? 0}</td>
                <td className="py-1.5 text-right">
                  {m.acierto_pct != null ? `${m.acierto_pct}%` : '—'}
                </td>
                <td className="py-1.5 text-right font-mono">
                  {fmtR(m.expectativa_r, 3)}
                </td>
                <td className="py-1.5 text-xs">
                  {m.ic95 ? (
                    <span className={m.evidencia ? 'text-emerald-300' : 'text-slate-400'}>
                      [{m.ic95[0].toFixed(2)}, {m.ic95[1].toFixed(2)}]
                      {!m.evidencia && ' cruza 0'}
                    </span>
                  ) : (
                    <span className="text-slate-500">n&lt;10</span>
                  )}
                </td>
                <td className="py-1.5 text-right font-mono text-rose-300/80">
                  {m.drawdown?.maximo_r != null ? `${m.drawdown.maximo_r}R` : '—'}
                </td>
                <td className="py-1.5 text-right">{m.trades_por_semana ?? '—'}</td>
                <td className="py-1.5 text-right text-slate-500">
                  {v.pendientes?.[k] ?? 0}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {filas24.some(([, m]) => (m.n ?? 0) > 0) && (
        <div className="mt-4 rounded border border-white/10 bg-white/[0.02] p-3 text-xs text-slate-400">
          <p className="mb-1 uppercase tracking-wide text-slate-500">
            Regla de 24 h (colocados antes del {v.corte_regla_de_salida})
          </p>
          <p className="mb-2">
            Los virtuales y el paper anteriores al corte se resolvieron con cierre por tiempo a las 24 h; el bot LIVE no cierra por tiempo. Se muestran aparte para no mezclar dos reglas.
          </p>
          {filas24.map(([k, m]) =>
            (m.n ?? 0) > 0 ? (
              <p key={k} className="font-mono">
                {k}: n={m.n} · expectativa {fmtR(m.expectativa_r, 3)}
                {m.ic95 ? ` · IC95 [${m.ic95[0].toFixed(2)}, ${m.ic95[1].toFixed(2)}]` : ' · n<10'}
              </p>
            ) : null
          )}
        </div>
      )}

      {/* Desglose por setup, sólo de las variantes que tienen algo. */}
      {filas.some(([, m]) => Object.keys(m.por_setup || {}).length > 0) && (
        <div className="mt-4 space-y-2">
          <p className="text-xs uppercase tracking-wide text-slate-500">
            Por setup
          </p>
          {filas.map(([k, m]) =>
            Object.entries(m.por_setup || {}).map(([setup, sm]) => (
              <div key={`${k}-${setup}`} className="flex flex-wrap gap-x-3 text-xs text-slate-400">
                <span className="w-16 font-medium text-slate-300">
                  {k} · {setup}
                </span>
                <span>n {sm.n}</span>
                <span>acierto {sm.acierto_pct ?? '—'}%</span>
                <span>{fmtR(sm.expectativa_r, 3)}</span>
                {sm.ic95 && (
                  <span>
                    IC [{sm.ic95[0].toFixed(2)}, {sm.ic95[1].toFixed(2)}]
                  </span>
                )}
              </div>
            ))
          )}
        </div>
      )}

      {!v.alguna_con_evidencia && (v.total_resueltos ?? 0) > 0 && (
        <p className="mt-3 rounded border border-amber-500/20 bg-amber-500/5 p-2 text-xs text-amber-200/80">
          Ninguna variante tiene un intervalo de confianza que no cruce el cero.
          Elegir la de mayor media entre intervalos que se solapan es elegir
          ruido — hacen falta ~{v.umbral_aviso} señales resueltas por variante.
        </p>
      )}
    </>
  );
}

/** La whitelist, con por qué cada símbolo está o no operable. */
function PanelWhitelist({ w }) {
  if (!w || w.error) {
    return (
      <p className="text-sm text-slate-500">
        {w?.error ? `no se pudo calcular: ${w.error}` : 'sin datos'}
      </p>
    );
  }

  const tono = {
    operable: 'ok',
    calentando: 'alerta',
    sin_liquidez: 'malo',
    fuera_de_whitelist: 'neutro',
  };
  const etiqueta = {
    operable: 'OPERABLE',
    calentando: 'CALENTANDO',
    sin_liquidez: 'SIN LIQUIDEZ',
    fuera_de_whitelist: 'FUERA',
  };

  const millones = (v) =>
    v == null ? '—' : `${(v / 1e6).toFixed(1)}M`;
  const miles = (v) => (v == null ? '—' : `${(v / 1e3).toFixed(0)}k`);

  return (
    <>
      <div className="mb-3 flex flex-wrap gap-2 text-xs">
        {Object.entries(w.conteo || {}).map(([k, n]) => (
          <Etiqueta key={k} tono={tono[k] || 'neutro'}>
            {n} {etiqueta[k] || k}
          </Etiqueta>
        ))}
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-xs uppercase text-slate-500">
              <th className="pb-2">Símbolo</th>
              <th className="pb-2">Estado</th>
              <th className="pb-2 text-right">OI medido</th>
              <th className="pb-2 text-right">Vol 24h</th>
              <th className="pb-2 text-right">Spread</th>
              <th className="pb-2 text-right">Prof. ±0,5%</th>
              <th className="pb-2">Motivo</th>
            </tr>
          </thead>
          <tbody className="text-slate-300">
            {(w.simbolos || []).map((f) => (
              <tr key={f.symbol} className="border-t border-white/5">
                <td className="py-1.5 font-medium">{f.symbol}</td>
                <td className="py-1.5">
                  <Etiqueta tono={tono[f.estado] || 'neutro'}>
                    {etiqueta[f.estado] || f.estado}
                  </Etiqueta>
                </td>
                <td className="py-1.5 text-right font-mono text-xs">
                  {f.dias_oi != null ? `${f.dias_oi.toFixed(1)}d` : '—'}
                </td>
                <td className="py-1.5 text-right font-mono text-xs">
                  {millones(f.volumen_24h_usd)}
                </td>
                <td className="py-1.5 text-right font-mono text-xs">
                  {f.spread_pct != null ? `${f.spread_pct.toFixed(4)}%` : '—'}
                </td>
                <td className="py-1.5 text-right font-mono text-xs">
                  {miles(f.profundidad_usd)}
                  {f.profundidad_requerida_usd != null && (
                    <span className="text-slate-500">
                      {' '}/ {miles(f.profundidad_requerida_usd)}
                    </span>
                  )}
                </td>
                <td className="py-1.5 text-xs text-slate-500">{f.motivo || '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

const PESTANAS = [
  { id: 'operativa', label: 'Operativa', desc: 'capital, posiciones e historial' },
  { id: 'analisis', label: 'Análisis', desc: 'curvas, rechazos y variantes' },
];

/** La pestaña viaja en el hash (/bot/#otros) para poder linkearla. #otros-bots queda como alias del viejo ancla. */
function pestanaInicial() {
  const h = (window.location.hash || '').replace('#', '');
  // Los links viejos (/bot/#otros, /bot/#otros-bots) apuntaban a la pestaña que ahora es su propia página.
  if (h === 'otros' || h === 'otros-bots') window.location.replace('/investigacion/');
  return PESTANAS.some((x) => x.id === h) ? h : 'operativa';
}

export default function BotPage() {
  const [tab, setTab] = useState(pestanaInicial);
  const cambiarTab = (id) => {
    setTab(id);
    try {
      window.history.replaceState(null, '', `#${id}`);
    } catch {
      /* sin history, la pestaña funciona igual */
    }
  };
  const [d, setD] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    let vivo = true;
    const cargar = async () => {
      try {
        const r = await fetch('/api/bot-status.json', { cache: 'no-store' });
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        const j = await r.json();
        if (vivo) { setD(j); setError(null); }
      } catch (e) {
        if (vivo) setError(e.message);
      }
    };
    cargar();
    const t = setInterval(cargar, REFRESCO_MS);
    return () => { vivo = false; clearInterval(t); };
  }, []);

  if (error && !d) {
    return (
      <AppShell activeHref="/bot/">
        <div className="p-6 text-sm text-slate-400">
          No se pudo leer el estado del bot ({error}). Si nunca corrió, el
          archivo todavía no existe.
        </div>
      </AppShell>
    );
  }

  if (!d) {
    return (
      <AppShell activeHref="/bot/">
        <div className="p-6 text-sm text-slate-500">Cargando…</div>
      </AppShell>
    );
  }

  const enDemo = d.entorno !== 'mainnet';
  const sc = d.scorecard || {};
  const res = d.resumen || {};
  const est = res.estadisticas || {};
  const pnl = res.pnl || {};
  const publico = !!d.publico;
  const cv = d.config_version || {};

  return (
    <AppShell activeHref="/bot/">
      <div className="mx-auto max-w-[100rem] space-y-4 p-4 sm:p-6">
        <header className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-xl font-semibold text-slate-100">LIQ-Bot</h1>
            <p className="text-xs text-slate-500">
              actualizado {d.generado_at || '\u2014'} &middot; refresca cada 30 s
              {cv.hash && (
                <>
                  {' \u00b7 config '}
                  <span className="font-mono text-slate-400">{cv.hash}</span>
                  {cv.n_version ? ` (v${cv.n_version})` : ''}
                  {cv.sin_congelar && <span className="text-amber-400"> sin congelar</span>}
                </>
              )}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {d.frenado
              ? <Etiqueta tono="malo">FRENADO</Etiqueta>
              : <Etiqueta tono="ok">OPERANDO</Etiqueta>}
            {res.pausa?.pausado && <Etiqueta tono="alerta">ENTRADAS PAUSADAS</Etiqueta>}
            <Etiqueta tono={enDemo ? 'alerta' : 'malo'}>
              {enDemo ? `DEMO (${d.entorno})` : 'MAINNET'}
            </Etiqueta>
            {Object.entries(d.modos || {}).map(([s, m]) => (
              <Etiqueta key={s} tono={m === 'LIVE' ? 'alerta' : 'neutro'}>
                Setup {s}: {m}
              </Etiqueta>
            ))}
            {publico && (
              <Etiqueta tono="neutro" titulo="BOT_PAGE_PUBLIC=true">
                datos ocultos
              </Etiqueta>
            )}
            <a href="/investigacion/" className="text-xs text-sky-300 hover:text-sky-200">
              sombras y experimentos →
            </a>
          </div>
        </header>

        {d.frenado && (
          <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-4">
            <p className="text-sm font-medium text-rose-200">
              El bot está frenado desde {d.desde}
            </p>
            <p className="mt-1 text-sm text-rose-100/80">{d.motivo_freno}</p>
            <p className="mt-2 text-xs text-rose-200/60">
              No se reanuda solo: hay que revisar qué lo disparó. Se levanta desde acá, con el botón, o a
              mano desde la VM con{' '}
              <code className="rounded bg-black/30 px-1">
                correr_bot.sh reanudar
              </code>.
            </p>
            {!publico && <BotonReanudar />}
          </div>
        )}

        {res.pausa?.pausado && (
          <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-4 text-sm">
            <p className="font-medium text-amber-200">Entradas pausadas</p>
            <p className="mt-1 text-amber-100/80">
              {(res.pausa.motivos || []).join(' \u00b7 ')}
            </p>
            <p className="mt-1 text-xs text-amber-200/60">
              Se levanta sola cuando la condicion deja de cumplirse. Las
              posiciones abiertas siguen con su SL y TP.
            </p>
          </div>
        )}

        <nav className="flex flex-wrap items-center gap-1.5 border-b border-white/10 pb-2">
          {PESTANAS.map((x) => (
            <button
              key={x.id}
              type="button"
              onClick={() => cambiarTab(x.id)}
              className={`rounded-lg px-3 py-1.5 text-left transition-colors ${
                tab === x.id ? 'bg-white/10 text-slate-100' : 'text-slate-500 hover:text-slate-300'
              }`}
            >
              <span className="block text-xs font-medium">{x.label}</span>
              <span className="block text-[10px] text-slate-600">{x.desc}</span>
            </button>
          ))}
        </nav>

        {tab === 'operativa' && (<>
        {/* 2 \u2014 Resumen */}
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <Tarjeta titulo="Capital del bot">
            {res.capital?.ok === false ? (
              <p className="text-sm text-amber-300">
                no se pudo leer: {res.capital.motivo}
              </p>
            ) : (
              <>
                <p className="text-2xl font-semibold text-slate-100">
                  {fmtUsd(res.capital?.capital_bot)}{' '}
                  <span className="text-sm text-slate-500">USD</span>
                </p>
                <ul className="mt-1 space-y-0.5 text-xs text-slate-500">
                  <li>
                    {res.capital?.base === 'usdt' ? (
                      <>
                        saldo en USDT {fmtUsd(res.capital?.base_usd)} &middot;{' '}
                        {((res.capital?.capital_pct ?? 0) * 100).toFixed(0)}% al bot
                      </>
                    ) : (
                      <>
                        equity {fmtUsd(res.capital?.equity_total)} &middot;{' '}
                        {((res.capital?.capital_pct ?? 0) * 100).toFixed(0)}% al bot
                      </>
                    )}
                  </li>
                  <li>
                    margen {fmtUsd(res.capital?.margen_por_trade)} (
                    {((res.capital?.margen_pct ?? 0) * 100).toFixed(0)}%) &middot;
                    nocional {fmtUsd(res.capital?.nocional_por_trade)} a{' '}
                    {res.capital?.apalancamiento}x
                  </li>
                </ul>
                {res.capital?.composicion && (
                  <div className="mt-2 border-t border-slate-800 pt-2 text-xs">
                    <p className="mb-1 text-slate-400">Qué hay en la billetera</p>
                    <div className="space-y-0.5">
                      {res.capital.composicion.monedas.map((m) => (
                        <div
                          key={m.moneda}
                          className={`grid grid-cols-[2.75rem_1fr_2.75rem] gap-x-2 ${m.se_revalua ? 'text-amber-300' : 'text-slate-400'}`}
                        >
                          <span>{m.moneda}</span>
                          <span className="text-right font-mono">
                            {Number(m.cantidad) < 100
                              ? Number(m.cantidad).toLocaleString('es-AR', { maximumFractionDigits: 2 })
                              : Number(m.cantidad).toLocaleString('es-AR', { maximumFractionDigits: 0 })}
                            {' \u00b7 '}
                            {Number(m.usd).toLocaleString('es-AR', { maximumFractionDigits: 0 })} USD
                          </span>
                          <span className="text-right text-slate-600">{m.pct}%</span>
                        </div>
                      ))}
                    </div>
                    {res.capital.composicion.expuesto_a_precio_pct > 5 && (
                      res.capital.base === 'usdt' ? (
                        <p className="mt-1.5 leading-relaxed text-slate-500">
                          Las monedas en amarillo (el {res.capital.composicion.expuesto_a_precio_pct}%
                          de la billetera) <b>no cuentan</b> para el capital del bot ni para el
                          tamaño de las posiciones: sólo mueven el equity total de la cuenta
                          cuando cambia su precio. El capital del bot es el saldo en USDT.
                        </p>
                      ) : (
                        <p className="mt-1.5 leading-relaxed text-amber-200/80">
                          El {res.capital.composicion.expuesto_a_precio_pct}% de la billetera
                          (en amarillo) se revalúa con el mercado: el capital sube y baja con el
                          precio del BTC y el ETH <b>aunque el bot no opere</b>. Si se mueven 10%,
                          el capital del bot cambia{' '}
                          {fmtUsd(res.capital.composicion.capital_por_10pct)} USD.
                        </p>
                      )
                    )}
                  </div>
                )}
                {res.cambio_24h ? (
                  <div className="mt-2 border-t border-slate-800 pt-2 text-xs text-slate-400">
                    <p>Últimas {res.cambio_24h.horas} h (capital total):{' '}
                      <span className={res.cambio_24h.total >= 0 ? 'text-emerald-300' : 'text-rose-300'}>
                        {fmtUsd(res.cambio_24h.total)}
                      </span>
                    </p>
                    <p className="pl-2">por el bot (saldo en USDT):{' '}
                      <span className="text-slate-200">{fmtUsd(res.cambio_24h.bot_usdt)}</span></p>
                    <p className="pl-2">por precio de BTC/ETH y otros:{' '}
                      <span className="text-slate-200">{fmtUsd(res.cambio_24h.precio_y_otros)}</span></p>
                  </div>
                ) : (
                  <p className="mt-2 text-[11px] text-slate-600">
                    El detalle de qué parte del cambio fue del bot y cuál del precio aparece
                    cuando hay 24 h de historial.
                  </p>
                )}
              </>
            )}
          </Tarjeta>

          <Tarjeta titulo="P&L de operaciones reales">
            <table className="w-full text-xs">
              <tbody className="text-slate-300">
                {[
                  ['hoy', pnl.hoy],
                  ['7 dias', pnl.semana],
                  ['30 dias', pnl.mes],
                  ['total', pnl.total],
                ].map(([k, v]) => (
                  <tr key={k}>
                    <td className="text-slate-500">{k}</td>
                    <td className={`text-right font-mono ${(v?.r ?? 0) >= 0 ? 'text-emerald-300' : 'text-rose-300'}`}>
                      {fmtR(v?.r)}
                    </td>
                    <td className="text-right font-mono text-slate-400">{fmtUsd(v?.usd)}</td>
                    <td className="text-right text-slate-600">n{v?.n ?? 0}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="mt-1.5 text-[11px] leading-relaxed text-slate-600">
              Sólo lo que movió plata de la cuenta. No incluye el efecto del precio del BTC y
              el ETH de la billetera.
            </p>
          </Tarjeta>

          <Tarjeta titulo="Estadisticas (reales)">
            <ul className="space-y-0.5 text-xs text-slate-400">
              <li>
                trades: <span className="text-slate-200">{est.trades ?? 0}</span>{' '}
                ({est.ganadores ?? 0}G/{est.perdedores ?? 0}P)
              </li>
              <li>
                acierto:{' '}
                <span className="text-slate-200">
                  {est.acierto_pct != null ? `${est.acierto_pct}%` : '\u2014'}
                </span>
              </li>
              <li>
                expectativa:{' '}
                <span className="text-slate-200">{fmtR(est.expectativa_r, 3)}</span>
              </li>
              <li>
                profit factor:{' '}
                <span className="text-slate-200">{est.profit_factor ?? '\u2014'}</span>
              </li>
              <li>
                drawdown: max {est.drawdown?.maximo_r ?? '\u2014'}R &middot; actual{' '}
                {est.drawdown?.actual_r ?? '\u2014'}R
              </li>
              {res.virtuales?.n > 0 && (
                <li className="pt-1 text-slate-500" title={res.virtuales.nota}>
                  virtuales (no tomados, no movieron plata): {res.virtuales.n} &middot;{' '}
                  {fmtR(res.virtuales.r)}
                </li>
              )}
            </ul>
          </Tarjeta>

          <Tarjeta titulo="Costos">
            {res.costos?.ok === false ? (
              <p className="text-xs text-amber-300">{res.costos.motivo}</p>
            ) : (
              <ul className="space-y-0.5 text-xs text-slate-400">
                <li>
                  comisiones:{' '}
                  <span className="text-rose-300">
                    {fmtUsd(res.costos?.comisiones_usd, 4)} USD
                  </span>
                </li>
                <li>
                  funding:{' '}
                  <span className={(res.costos?.funding_usd ?? 0) >= 0 ? 'text-emerald-300' : 'text-rose-300'}>
                    {fmtUsd(res.costos?.funding_usd, 4)} USD
                  </span>
                </li>
                <li className="pt-1">
                  {res.costos?.pct_del_pnl != null
                    ? `${res.costos.pct_del_pnl}% del P&L bruto`
                    : 'sin P&L para comparar'}
                </li>
              </ul>
            )}
          </Tarjeta>
        </div>

        {/* 3 \u2014 Posiciones en vivo */}
        <Tarjeta
          titulo={`Posiciones abiertas (${Array.isArray(d.posiciones) ? d.posiciones.length : 0})`}
          nota="Leidas de Bybit, no del estado del bot. El tilde del SL significa que el EXCHANGE lo tiene: que el bot lo haya mandado en la orden no prueba que este, y una orden puede haberse llenado con el stop rechazado."
        >
          <Posiciones ps={d.posiciones} publico={publico} />
        </Tarjeta>

        {/* 4 \u2014 Ordenes pendientes */}
        <Tarjeta
          titulo={`Ordenes pendientes (${Array.isArray(d.pendientes) ? d.pendientes.length : 0})`}
          nota="Limites y stops colocados que todavia no se ejecutaron. Vencen a las 4 h sin llenarse: si el precio no volvio al nivel en ese tiempo, la condicion que genero la senal ya no es la misma."
        >
          <Pendientes os={d.pendientes} publico={publico} />
        </Tarjeta>

        {/* 7 \u2014 Calidad de ejecucion. Va antes del historial a proposito:
            una alerta de stop faltante no puede quedar debajo de una tabla de
            300 filas. */}
        <Tarjeta
          titulo="Calidad de ejecucion"
          nota="Separado del scorecard a proposito: una estrategia buena con ejecucion mala pierde plata igual, y el scorecard no sabe distinguir una cosa de la otra."
        >
          <Calidad c={d.calidad} />
        </Tarjeta>

        {/* 5 \u2014 Historial */}
        <Tarjeta
          titulo="Historial"
          nota="Clic en una fila para ver el contexto completo de la senal. Los marcados 'virt' son virtuales: la variante activa no los tomo, se miden igual para poder comparar las cuatro sobre la misma muestra."
        >
          <Historial hs={d.historial} publico={publico}
                     whitelist={d.whitelist?.whitelist} />
        </Tarjeta>

        </>)}

        {tab === 'analisis' && (<>
        {/* 6 \u2014 Graficos */}
        <Tarjeta
          titulo="Curvas y distribucion"
          nota="Las dos curvas NO son la misma escalada: con margen fijo cada trade tiene su propio valor de R en USD, asi que un trade de stop ancho mueve la de USD mucho mas que la de R."
        >
          <div className="grid gap-4 sm:grid-cols-2">
            <Curva datos={d.series?.curva} campo="r" color="#34d399" etiqueta="equity en R" />
            <Curva datos={d.series?.curva} campo="usd" color="#60a5fa" etiqueta="equity en USD" />
          </div>
          <div className="mt-4 grid gap-4 sm:grid-cols-2">
            <CurvaCuenta datos={d.series?.cuenta} campo="usdt" color="#fbbf24"
                         etiqueta="saldo USDT (lo que hace el bot)" />
            <CurvaCuenta datos={d.series?.cuenta} campo="equity_total" color="#a78bfa"
                         etiqueta="equity total (incluye BTC y ETH)" />
          </div>
          <p className="mt-1 text-[11px] text-slate-500">
            Si el equity total baja pero el saldo USDT no, el cambio es de precio (BTC/ETH de la billetera
            demo), no del bot.
          </p>
          <div className="mt-4">
            <p className="mb-1 text-xs uppercase tracking-wide text-slate-500">
              Distribucion de resultados (R)
            </p>
            <Histograma datos={d.series?.histograma} />
          </div>
          <div className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <Corte titulo="Por setup" datos={d.series?.por_setup} />
            <Corte titulo="Por simbolo" datos={d.series?.por_symbol} />
            <Corte titulo="Por lado" datos={d.series?.por_lado} />
            <Corte titulo="Por variante" datos={d.series?.por_variante} />
          </div>
        </Tarjeta>

        <Tarjeta
          titulo="Por qué no entró (24 h)"
          nota="Conteo ACUMULADO de las últimas 24 h, no el estado de ahora: un rechazo por 'tope de posiciones' puede venir de un momento en que había dos abiertas, aunque ahora no haya ninguna. Y una señal puede fallar varias reglas a la vez, así que la suma es mayor que la cantidad de señales evaluadas — se registran todas las que falló, no sólo la primera."
        >
          {(d.rechazos_24h || []).length === 0 ? (
            <p className="text-sm text-slate-500">Sin rechazos registrados.</p>
          ) : (
            <ul className="space-y-1 text-sm text-slate-300">
              {d.rechazos_24h.map((r, i) => (
                <li key={i} className="flex justify-between gap-4">
                  <span>{r.motivo}</span>
                  <span className="font-mono text-slate-500">{r.n}</span>
                </li>
              ))}
            </ul>
          )}
        </Tarjeta>

        <Tarjeta
          titulo="Variantes de sesgo"
          nota={`Las cuatro se evalúan en TODAS las señales; sólo la activa ejecuta. Las otras se registran como trades virtuales y se resuelven con las mismas velas, así que las cuatro curvas salen de la misma muestra en el mismo período — comparar filtros, no tramos de mercado distintos. "Pend." son las señales de esa variante todavía sin resolver.`}
        >
          <TablaVariantes v={d.variantes} />
        </Tarjeta>

        <Tarjeta
          titulo="Whitelist del bot"
          nota="El mapa del terminal sigue mostrando los 25 símbolos; el bot sólo opera los de esta lista. CALENTANDO = menos de 7 días de interés abierto medido, así que sus niveles vienen de la zona estimada por volumen. La profundidad se exige contra el nocional real del trade, por eso el requisito cambia cuando cambia el capital."
        >
          <PanelWhitelist w={d.whitelist} />
        </Tarjeta>

        {d.sesgo && !d.sesgo.error && (
          <Tarjeta
            titulo="Estado del sesgo"
            nota={`Umbral ${d.sesgo.umbrales?.entrada_atr}× ATR para entrar y ${d.sesgo.umbrales?.salida_atr}× para volver a lateral. La histéresis existe porque con un único umbral el sesgo cambiaba 24,5 veces por semana en BTC 1h: eso no es información, es ruido con nombre.`}
          >
            <div className="grid gap-x-6 gap-y-1 text-xs sm:grid-cols-2">
              {Object.entries(d.sesgo.sesgos || {}).map(([clave, v]) => (
                <div key={clave} className="flex items-center justify-between gap-2">
                  <span className="text-slate-400">{clave.replace('|', ' ')}</span>
                  <span className="flex items-center gap-2">
                    <span className="font-mono text-slate-500">
                      {v.dist_atr != null ? `${v.dist_atr > 0 ? '+' : ''}${v.dist_atr} ATR` : ''}
                    </span>
                    <Etiqueta
                      tono={v.sesgo === 'alcista' ? 'ok' : v.sesgo === 'bajista' ? 'malo' : 'neutro'}
                    >
                      {v.sesgo}
                      {v.fuerte ? ' · FUERTE' : ''}
                    </Etiqueta>
                  </span>
                </div>
              ))}
            </div>
          </Tarjeta>
        )}

        <Tarjeta
          titulo="Qué dice la evidencia"
          nota={
            d.gating_activo
              ? 'En mainnet un setup sólo puede estar en LIVE con EDGE PROBABLE y un intervalo de confianza que no cruce el cero. Si baja, vuelve solo a PAPER.'
              : 'En demo el portón no aplica: el objetivo acá es juntar muestra con ejecución real. El gating está implementado y testeado para cuando pase a mainnet.'
          }
        >
          {Object.keys(sc).length === 0 ? (
            <p className="text-sm text-slate-500">
              Todavía no hay operaciones cerradas suficientes para medir nada.
            </p>
          ) : (
            <div className="space-y-2">
              {Object.entries(sc).map(([setup, v]) => {
                const exp = v?.expectativa_r || {};
                const ic = exp.ic95;
                return (
                  <div
                    key={setup}
                    className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-white/5 pt-2 text-sm first:border-0 first:pt-0"
                  >
                    <span className="font-medium text-slate-200">Setup {setup}</span>
                    <Veredicto v={v?.veredicto} />
                    <span className="text-xs text-slate-400">
                      n efectivo {v?.n_efectivo ?? '—'}
                    </span>
                    {v?.p_valor != null && (
                      <span className="text-xs text-slate-400" title="p de que el R neto esperado sea mayor que cero (bootstrap por clusters)">p={v.p_valor}</span>
                    )}
                    {v?.acierto_equilibrio != null && (
                      <span className="text-xs text-slate-400" title="(1+c)/(1+k): el acierto mínimo para no perder con el objetivo y el costo de este setup">
                        acierto {v.acierto != null ? `${(v.acierto * 100).toFixed(0)}%` : '—'} · equilibrio {(v.acierto_equilibrio * 100).toFixed(1)}%
                      </span>
                    )}
                    {exp.media != null && (
                      <span className="text-xs text-slate-400">
                        {exp.media >= 0 ? '+' : ''}{exp.media.toFixed(3)}R
                        {ic && ` · IC95 [${ic[0].toFixed(2)}, ${ic[1].toFixed(2)}]`}
                      </span>
                    )}
                  </div>
                );
              })}
            </div>
          )}
          {d.scorecard_bot?.decide && (
            <div className="mt-4 space-y-2 border-t border-white/10 pt-3 text-xs text-slate-400">
              <p>
                <b className="text-slate-300">Scorecard v3</b> — mide lo que hace el bot (límite de 4 h, llena si el precio atraviesa el nivel, stop y objetivo del bot, sin cierre por
                tiempo), con el <b>evento</b> como unidad. <b>Sólo cuenta desde {d.scorecard_bot.corte_gating?.slice(0, 16).replace('T', ' ')} UTC</b> (el preregistro).
              </p>
              <p>
                Cuentan: {d.scorecard_bot.decide.eventos} eventos ({d.scorecard_bot.decide.llenados} llenados, {d.scorecard_bot.decide.no_llenados} no llenados,{' '}
                {d.scorecard_bot.decide.pendientes} pendientes que todavía no cuentan) · n efectivo {d.scorecard_bot.decide.n_efectivo ?? 0} de 100.
              </p>
              <p>
                <b className="text-slate-300">Referencia, no decide</b> (antes del preregistro, desde el 17/10): {d.scorecard_bot.referencia?.eventos} eventos,{' '}
                {d.scorecard_bot.referencia?.cerrados} cerrados
                {d.scorecard_bot.referencia?.expectativa_r?.media != null &&
                  ` · ${d.scorecard_bot.referencia.expectativa_r.media >= 0 ? '+' : ''}${d.scorecard_bot.referencia.expectativa_r.media.toFixed(3)}R`}
                {d.scorecard_bot.referencia?.veredicto && ` · ${d.scorecard_bot.referencia.veredicto}`}.
              </p>
              {d.scorecard_bot.viejo_paper?.A && (
                <p>
                  <b className="text-slate-300">Veredicto viejo (paper A/B)</b>: A {d.scorecard_bot.viejo_paper.A.veredicto} (n efectivo {d.scorecard_bot.viejo_paper.A.n_efectivo}) · B{' '}
                  {d.scorecard_bot.viejo_paper.B?.veredicto} (n efectivo {d.scorecard_bot.viejo_paper.B?.n_efectivo}). <i>{d.scorecard_bot.viejo_paper.rotulo}</i>
                </p>
              )}
            </div>
          )}
        </Tarjeta>

        {d.sesgo_direccional && (
          <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-4 text-sm">
            <p className="font-medium text-amber-200">Sesgo direccional</p>
            <p className="mt-1 text-amber-100/80">
              Las últimas {d.sesgo_direccional.n} señales de{' '}
              {d.sesgo_direccional.dias} días son todas{' '}
              {d.sesgo_direccional.lado === 'long' ? 'LONG' : 'SHORT'}. Puede
              ser tendencia real o un filtro que descarta un lado
              sistemáticamente.
            </p>
          </div>
        )}

        </>)}

        <footer className="pb-2 text-xs text-slate-600">
          Solo lectura. Frenar, reanudar y cambiar de modo se hacen desde la VM:
          levantar el kill switch tiene que ser un acto consciente, mirando por
          que se disparo.
          {cv.congelada_at && (
            <>
              {' \u00b7 config '}{cv.hash}{' congelada el '}{cv.congelada_at}
              {cv.nota ? ` \u2014 ${cv.nota}` : ''}
            </>
          )}
        </footer>

        {d.ultima_corrida && (
          <Tarjeta titulo="Última corrida">
            <ul className="space-y-0.5 text-sm text-slate-400">
              <li>cuándo: {d.ultima_corrida.at}</li>
              <li>
                evaluadas {d.ultima_corrida.evaluadas ?? '—'} · válidas{' '}
                {d.ultima_corrida.validas ?? '—'} · colocadas{' '}
                {d.ultima_corrida.colocadas ?? 0}
              </li>
              {d.ultima_corrida.pausado && (
                <li className="text-amber-300">
                  pausada: {d.ultima_corrida.motivo}
                </li>
              )}
              {d.ultima_corrida.feed && (
                <li>
                  feed: heartbeat de{' '}
                  {Math.round(d.ultima_corrida.feed.edad_seg ?? 0)} s · entregando{' '}
                  {(d.ultima_corrida.feed.entregando || []).join(', ') || 'nadie'}
                </li>
              )}
            </ul>
          </Tarjeta>
        )}
      </div>
    </AppShell>
  );
}
