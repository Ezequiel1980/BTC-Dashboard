import { Fragment, useEffect, useMemo, useState } from 'react';
import LtShell from '../components/lt/LtShell.jsx';
import LtTabs from '../components/lt/LtTabs.jsx';
import Frescura from '../components/lt/Frescura.jsx';
import Estado from '../components/lt/Estado.jsx';
import BotonReanudar from '../components/BotonReanudar.jsx';
import SerieSvg from '../components/graficos/SerieSvg.jsx';
import { BarraV } from '../components/graficos/Barra.jsx';
import { sondear } from '../lib/sondeo.js';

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
// Devuelve el número con su unidad ("1.234,50 USD"): quien lo llama NO debe agregar otro " USD".
// `dec` son los decimales (2 por defecto; las comisiones y el funding se muestran con 4).
function fmtUsd(v, dec = 2) {
  if (v === null || v === undefined || Number.isNaN(v)) return '—';
  return `${Number(v).toLocaleString('es-AR', {
    minimumFractionDigits: dec, maximumFractionDigits: dec,
  })} USD`;
}

function Etiqueta({ children, tono = 'neutro', titulo }) {
  const tonos = { ok: 'lt-chip--pos', alerta: 'lt-chip--warn', malo: 'lt-chip--neg', neutro: '' };
  return (
    <span title={titulo} className={`lt-chip ${tonos[tono]}`}>
      {children}
    </span>
  );
}

function Tarjeta({ titulo, children, nota }) {
  return (
    <section className="lt-card p-4">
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
    <span className="text-slate-500" title="oculto por BOT_PAGE_PUBLIC">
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
      {v === 'long' ? '▲ LONG' : '▼ SHORT'}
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
    return <span className="text-slate-500">&mdash;</span>;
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
  const vals = datos.map((d) => d[campo]);
  const ultimo = vals[vals.length - 1];

  return (
    <div>
      <div className="mb-1 flex justify-between text-xs text-slate-500">
        <span>{etiqueta}</span>
        <span className={ultimo >= 0 ? 'text-emerald-300' : 'text-rose-300'}>
          {campo === 'r' ? fmtR(ultimo) : fmtUsd(ultimo)}
        </span>
      </div>
      <SerieSvg datos={vals} fechas={datos.map((d) => d.t)} altura={110} cero color={color} etiqueta={etiqueta}
                formato={(v) => (campo === 'r' ? fmtR(v) : fmtUsd(v))} />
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
  const vals = datos.map((d) => d[campo]);
  const ultimo = vals[vals.length - 1];
  const cambio = ultimo - vals[0];
  // Un hueco de más de 3 h sin registros (el bot frenado no anotaba el saldo hasta 2026-11-15) no se une con una línea
  // sólida: se dibuja punteado, para que no parezca un dato. SerieSvg corta la línea en `cortes` y dibuja el puente punteado.
  const ms = (t) => Date.parse(String(t).replace(' ', 'T') + ':00');
  const cortes = [];
  const huecos = [];
  datos.forEach((d, i) => {
    const prev = datos[i - 1];
    if (prev && ms(d.t) - ms(prev.t) > 3 * 3600_000) { huecos.push([i - 1, i]); cortes.push(i); }
  });
  return (
    <div>
      <div className="mb-1 flex justify-between text-xs text-slate-500">
        <span>{etiqueta}</span>
        <span className={cambio >= 0 ? 'text-emerald-300' : 'text-rose-300'}>
          {fmtUsd(ultimo)} ({cambio >= 0 ? '+' : ''}{fmtUsd(cambio)})
        </span>
      </div>
      <SerieSvg datos={vals} fechas={datos.map((d) => d.t)} altura={110} color={color} cortes={cortes} suave={false} etiqueta={etiqueta}
                formato={(v) => fmtUsd(v)} />
      {huecos.length > 0 && (
        <p className="mt-0.5 text-[length:var(--fs-2xs)] text-amber-300/70">
          Línea punteada: sin registros ({datos[huecos[0][0]].t} a {datos[huecos[0][1]].t}). La VM estuvo suspendida ~13 h
          (13-14/11) y el bot frenado no anotaba el saldo; desde el 15/11 sí.
        </p>
      )}
      <div className="mt-1 flex justify-between text-[length:var(--fs-2xs)] text-slate-500">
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
            <span className="text-[length:var(--fs-2xs)] text-slate-400">{n}</span>
            <BarraV alto={(n / max) * 80} className={`rounded-t ${negativo ? 'bg-rose-500/40' : 'bg-emerald-500/40'}`} />
            <span className="text-[length:var(--fs-2xs)] text-slate-500">{cubeta}</span>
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
      <table className="lt-table lt-table--compact">
        <tbody className="text-slate-300">
          {filas.map(([k, m]) => (
            <tr key={k} className="border-white/5">
              <td className="font-medium">{k}</td>
              <td className="is-num lt-muted">n {m.n}</td>
              <td className="is-num">{m.acierto_pct}%</td>
              <td className={`is-num font-mono ${m.r_total >= 0 ? 'text-emerald-300' : 'text-rose-300'}`}>
                {fmtR(m.r_total)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Palanca efectiva de una posición: nocional / margen (null si falta alguno). */
function palanca(p) {
  const n = Number(p?.nocional_usd); const m = Number(p?.margen_usd);
  if (!(n > 0) || !(m > 0)) return null;
  const x = n / m;
  return Number.isInteger(Math.round(x * 10) / 10) ? Math.round(x) : (Math.round(x * 10) / 10).toLocaleString('es-AR');
}

/** Posiciones abiertas, leídas del exchange. */
function Posiciones({ ps, publico }) {
  if (!Array.isArray(ps)) return <p className="text-sm text-slate-500">no se pudieron leer</p>;
  if (!ps.length) return <p className="text-sm text-slate-500">Nada abierto.</p>;

  const V = (v) => <Valor v={v} fmt={(x) => String(x)} publico={publico} />;
  return (
    <div className="lt-posiciones">
      {ps.map((p, i) => {
        const gana = (p.pnl_usd ?? 0) >= 0;
        return (
          <article key={i} className="lt-posicion lt-entra" style={{ '--i': i }}>
            <header className="lt-posicion__cab">
              <span className="lt-posicion__simbolo">{p.symbol}</span>
              <Lado v={p.side} />
              <Etiqueta tono="neutro">Setup {p.setup || '?'}</Etiqueta>
              <Variantes v={p.variantes} />
              {palanca(p) != null && <Etiqueta tono="alerta" titulo="Nocional dividido por el margen de esta posición">Palanca {palanca(p)}x</Etiqueta>}
              {!p.conocida_por_el_bot && (
                <Etiqueta tono="malo" titulo="El bot no la abrio: deberia haber disparado el kill switch">DESCONOCIDA</Etiqueta>
              )}
            </header>
            <div className="lt-posicion__pnl">
              <span className={`lt-posicion__pnl-valor ${gana ? 'lt-pos' : 'lt-neg'}`}>
                {gana ? '▲' : '▼'} {fmtUsd(p.pnl_usd)}
              </span>
              <span className="lt-posicion__pnl-r lt-num">{fmtR(p.pnl_r)}</span>
              <span className="lt-posicion__protec">
                <Etiqueta tono={p.sl_nativo ? 'ok' : 'malo'}>{p.sl_nativo ? 'SL nativo' : '⚠ SIN SL'}</Etiqueta>
                <Etiqueta tono={p.tp_nativo ? 'ok' : 'neutro'}>{p.tp_nativo ? 'TP nativo' : 'sin TP'}</Etiqueta>
              </span>
            </div>
            <dl className="lt-dl">
              <div><dt>Entrada real</dt><dd>{V(p.entrada_real)}<small>plan {V(p.entrada_planeada)}</small></dd></div>
              <div><dt>Precio actual</dt><dd>{V(p.precio_actual)}</dd></div>
              <div><dt>Cantidad</dt><dd>{V(p.cantidad)}</dd></div>
              <div><dt>Stop</dt><dd>{V(p.sl)}<small>{fmtPct(p.dist_sl_pct)}</small></dd></div>
              <div><dt>Objetivo</dt><dd>{V(p.tp)}<small>{fmtPct(p.dist_tp_pct)}</small></dd></div>
              <div><dt>Liquidación</dt><dd>{V(p.liquidacion)}<small>{fmtPct(p.dist_liq_pct)}</small></dd></div>
              {p.pool_objetivo != null && <div><dt>Pool objetivo</dt><dd>{V(p.pool_objetivo)}<small>{fmtPct(p.pool_dist_pct)}{p.pool_medido === false ? ' · estimado' : ''}</small></dd></div>}
              <div><dt>Nocional</dt><dd><Valor v={p.nocional_usd} publico={publico} /></dd></div>
              <div><dt>Margen</dt><dd><Valor v={p.margen_usd} publico={publico} /></dd></div>
              <div><dt>Slippage</dt><dd className={(p.slippage_entrada_pct ?? 0) > 0 ? 'lt-neg' : 'lt-pos'}>{fmtPct(p.slippage_entrada_pct, 4)}</dd></div>
            </dl>
            <p className="lt-posicion__pie">Abierta hace {p.horas_abierta ?? '—'} h · sin cierre por tiempo: sale por el stop o el objetivo.</p>
          </article>
        );
      })}
    </div>
  );
}

function Pendientes({ os, publico }) {
  if (!Array.isArray(os) || !os.length) {
    return <p className="text-sm text-slate-500">Sin ordenes pendientes.</p>;
  }
  return (
    <div className="lt-table-wrap">
      <table className="lt-table lt-table--compact">
        <thead>
          <tr>
            <th>Simbolo</th>
            <th>Lado</th>
            <th>Tipo</th>
            <th className="is-num">Precio</th>
            <th className="is-num">Cantidad</th>
            <th className="is-num">Pool objetivo</th>
            <th>Colocada</th>
            <th className="is-num">Antiguedad</th>
            <th>Se cancela</th>
          </tr>
        </thead>
        <tbody className="text-slate-300">
          {os.map((o, i) => (
            <tr key={i} className="border-white/5">
              <td className="font-medium">{o.symbol}</td>
              <td><Lado v={o.side} /></td>
              <td>{o.tipo}</td>
              <td className="is-num font-mono">
                <Valor v={o.precio} fmt={(x) => String(x)} publico={publico} />
              </td>
              <td className="is-num font-mono">
                <Valor v={o.cantidad} fmt={(x) => String(x)} publico={publico} />
              </td>
              <td className="is-num font-mono">{o.pool_objetivo != null ? <><Valor v={o.pool_objetivo} fmt={(x) => String(x)} publico={publico} /><small className="lt-muted"> {fmtPct(o.pool_dist_pct)}</small></> : '—'}</td>
              <td className="lt-muted">{o.creada_at}</td>
              <td className="is-num">{o.horas != null ? `${o.horas} h` : '—'}</td>
              <td className="lt-muted">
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

/**
 * Cuánto se alejó la salida REAL del nivel planeado. Positivo = peor que el nivel (en un stop, salió más allá del stop;
 * en un objetivo, se llenó por debajo del objetivo). En operaciones en vivo `salida` es el precio promedio de ejecución que
 * informa Bybit (closed-pnl), no un cierre de vela. En R: desvío dividido por la distancia al stop.
 */
function desvioSalida(t) {
  if (t?.salida == null || t.stop == null) return null;
  const e = t.entrada_real ?? t.entrada_planeada;
  const motivo = (t.motivo_cierre || '').toLowerCase();
  const long = t.side === 'long';
  let nivel; let tipo;
  if (motivo.includes('stop')) { nivel = t.stop; tipo = 'stop'; }
  else if (motivo.includes('objetivo') && Array.isArray(t.objetivos) && t.objetivos.length === 1) { nivel = t.objetivos[0]; tipo = 'objetivo'; }
  else return null;
  if (!(nivel > 0) || !(e > 0)) return null;
  const pct = tipo === 'stop'
    ? ((long ? nivel - t.salida : t.salida - nivel) / nivel) * 100
    : ((long ? nivel - t.salida : t.salida - nivel) / nivel) * 100;
  const dist = (Math.abs(e - t.stop) / e) * 100;
  return { tipo, pct, r: dist > 0 ? pct / dist : null };
}

/** Resumen de cómo salieron los stops reales: desvío contra el stop planeado y R medio de esas pérdidas. */
function resumenSalidas(historial) {
  const filas = (historial || []).filter((t) => t.modo === 'LIVE' && !t.virtual).map((t) => ({ t, d: desvioSalida(t) })).filter((x) => x.d?.tipo === 'stop');
  if (!filas.length) return null;
  const pcts = filas.map((x) => x.d.pct).sort((a, b) => a - b);
  const media = pcts.reduce((a, b) => a + b, 0) / pcts.length;
  const rs = filas.map((x) => x.t.r_multiple).filter((r) => r != null);
  return {
    n: filas.length, media, mediana: pcts[Math.floor(pcts.length / 2)], max: pcts[pcts.length - 1],
    mediaR: filas.filter((x) => x.d.r != null).reduce((a, x) => a + x.d.r, 0) / Math.max(1, filas.filter((x) => x.d.r != null).length),
    rMedio: rs.length ? rs.reduce((a, b) => a + b, 0) / rs.length : null,
  };
}

/** Importe corto en USD: 25,2 M / 1,59 B / 850 mil. */
function usdCorto(v) {
  if (v == null || Number.isNaN(Number(v))) return null;
  const n = Number(v); const a = Math.abs(n);
  const f = (x, d) => x.toLocaleString('es-AR', { minimumFractionDigits: d, maximumFractionDigits: d });
  if (a >= 1e9) return `$${f(n / 1e9, 2)} B`;
  if (a >= 1e6) return `$${f(n / 1e6, 1)} M`;
  if (a >= 1e3) return `$${f(n / 1e3, 0)} mil`;
  return `$${f(n, 2)}`;
}

/** Dato que el bot no guardó en esa operación: se dice, no se deja un guion mudo. */
function ND({ porque = 'El bot no guardó este dato en esta operación.' }) {
  return <span className="lt-det__nd" title={porque}>no registrado</span>;
}

function Dato({ k, v, tono, ayuda }) {
  const vacio = v === null || v === undefined || v === '';
  return (
    <div className="lt-det__fila" title={ayuda}>
      <dt>{k}</dt>
      <dd className={tono ? `lt-${tono}` : undefined}>{vacio ? <ND /> : v}</dd>
    </div>
  );
}

const nf = (v, d = 2) => (v == null ? null : Number(v).toLocaleString('es-AR', { minimumFractionDigits: d, maximumFractionDigits: d }));

function textoSesgo(x) {
  if (x == null) return null;
  if (typeof x === 'string') return x;
  if (typeof x === 'object' && x.sesgo != null) return `${x.sesgo}${x.dist_atr != null ? ` (${nf(x.dist_atr, 2)} ATR)` : ''}${x.fuerte ? ' · FUERTE' : ''}`;
  return null;
}

/** El detalle que se abre al hacer clic en una fila del historial: todo lo que el bot guardó de la operación. */
function DetalleTrade({ t, publico }) {
  const d = t.detalle || {};
  const sym = d.sesgo && typeof d.sesgo === 'object' ? (d.sesgo.symbol || d.sesgo) : {};
  const btc = d.sesgo && typeof d.sesgo === 'object' && d.sesgo.btc ? d.sesgo.btc : {};
  const atr = d.atr || {};
  const liq = d.liquidez || null;
  const libro = d.libro_en_entrada || null;
  const sc = d.scorecard || null;
  const entrada = t.entrada_real ?? t.entrada_planeada;
  const distNivel = entrada != null && d.nivel != null && entrada !== 0 ? ((d.nivel - entrada) / entrada) * 100 : null;
  const px = (v) => (v == null ? null : <Valor v={v} fmt={(x) => String(x)} publico={publico} />);
  const sesgoBtc = textoSesgo(d.sesgo_btc) ?? textoSesgo(btc['4h']);
  const sinSesgo = !textoSesgo(sym['1h']) && !textoSesgo(sym['4h']);
  const requerida = liq?.profundidad_requerida_usd;
  const noEjecutada = t.r_multiple == null && t.pnl_usd == null && /cancel|no se llen|prueba de circuito|descart/i.test(t.motivo_cierre || '');
  const NA = 'no aplica: la orden no se ejecutó';
  const desv = desvioSalida(t);
  // Valor de la posición: riesgo / distancia al stop. Sólo si el stop no se ajustó (si no, el stop original no es el final).
  const distStop = entrada != null && atr.stop_original != null && entrada !== 0 ? Math.abs(entrada - atr.stop_original) / entrada : null;
  const valorEstimado = !publico && t.riesgo_usd > 0 && distStop > 0 && atr.ajustado === false ? t.riesgo_usd / distStop : null;
  const valorExacto = t.nocional_usd != null ? t.nocional_usd : null;
  const palancaReal = t.nocional_usd > 0 && t.margen_usd > 0 ? t.nocional_usd / t.margen_usd : null;
  const objetivos = Array.isArray(t.objetivos) ? t.objetivos : t.objetivos != null ? [t.objetivos] : [];
  const varsEst = t.variantes && Object.keys(t.variantes).length ? Object.entries(t.variantes) : [];
  const vars = t.variantes ? Object.entries(t.variantes).filter(([, on]) => on).map(([k]) => k).join(', ') : '';

  return (
    <div className="lt-det">
      <section className="lt-det__grupo">
        <h4 className="lt-eyebrow">Operación</h4>
        <dl>
          <Dato k="Modo" v={t.modo} />
          <Dato k="Setup" v={t.setup ? `${t.setup}${vars ? ` · ${vars}` : ''}` : null} />
          <Dato k="Abierta" v={t.abierto} />
          <Dato k="Cerrada" v={t.cerrado ?? (noEjecutada ? 'nunca se abrió' : null)} />
          <Dato k="Duración" v={t.duracion_horas != null ? `${nf(t.duracion_horas, 2)} h` : noEjecutada ? NA : null} />
          <Dato k="Entrada planeada" v={px(t.entrada_planeada)} />
          <Dato k="Entrada real" v={noEjecutada ? NA : px(t.entrada_real)} />
          <Dato k="Deslizamiento" v={t.slippage_pct != null ? fmtPct(t.slippage_pct, 4) : noEjecutada ? NA : '0 (entró al precio planeado)'} />
          <Dato k="Stop" v={t.stop != null ? px(t.stop) : px(atr.stop_original)} ayuda={t.stop != null ? 'Stop colocado.' : 'Stop original, antes de cualquier ajuste por ATR.'} />
          <Dato k="Objetivo" v={objetivos.length ? objetivos.map((o) => String(o)).join(' · ') : null} />
          <Dato k="Tipo de entrada" v={t.tipo_entrada} />
          <Dato k="Salida real" v={t.salida != null ? px(t.salida) : noEjecutada ? NA : null}
            ayuda="Precio promedio al que Bybit ejecutó el cierre (no un cierre de vela)." />
          {desv && <Dato k={`Desvío vs ${desv.tipo === 'stop' ? 'el stop' : 'el objetivo'}`}
            v={`${desv.pct > 0 ? '+' : desv.pct < 0 ? '−' : ''}${nf(Math.abs(desv.pct), 3)}%${desv.r != null ? ` (${desv.pct >= 0 ? '+' : '−'}${nf(Math.abs(desv.r), 2)}R)` : ''} ${desv.pct > 0.0005 ? 'peor' : desv.pct < -0.0005 ? 'mejor' : 'exacto'}`}
            tono={desv.pct > 0.0005 ? 'neg' : desv.pct < -0.0005 ? 'pos' : undefined}
            ayuda="Distancia entre el precio real de salida y el nivel planeado. En R se divide por la distancia al stop." />}
          <Dato k="R:R planeado" v={t.rr_planeado != null ? nf(t.rr_planeado, 2) : null} />
          <Dato k="Riesgo" v={t.riesgo_usd != null ? fmtUsd(t.riesgo_usd) : null} />
          <Dato k="Valor de la posición" v={valorExacto != null ? fmtUsd(valorExacto) : valorEstimado != null ? `≈ ${fmtUsd(valorEstimado)}` : null}
            ayuda={valorExacto != null ? 'Nocional registrado por el bot.' : 'Estimado: riesgo ÷ distancia al stop (esta operación es anterior al registro del valor exacto).'} />
          <Dato k="Margen" v={t.margen_usd != null ? fmtUsd(t.margen_usd) : null} />
          <Dato k="Palanca" v={palancaReal != null ? `${nf(palancaReal, palancaReal % 1 ? 1 : 0)}x` : null} />
          <Dato k="Cantidad" v={t.cantidad != null ? String(t.cantidad) : null} />
          <Dato k="Resultado" v={t.r_multiple != null ? fmtR(t.r_multiple) : noEjecutada ? NA : null} tono={t.r_multiple == null ? undefined : t.r_multiple >= 0 ? 'pos' : 'neg'} />
          <Dato k="P&L" v={t.pnl_usd != null ? `${t.pnl_usd > 0 ? '+' : ''}${fmtUsd(t.pnl_usd)}` : noEjecutada ? NA : null} tono={t.pnl_usd == null ? undefined : t.pnl_usd >= 0 ? 'pos' : 'neg'} />
        </dl>
        {t.motivo_cierre && <p className="lt-det__nota"><b>Motivo del cierre.</b> {t.motivo_cierre}</p>}
      </section>

      <section className="lt-det__grupo">
        <h4 className="lt-eyebrow">Sesgo y régimen</h4>
        <dl>
          <Dato k="Símbolo 1h" v={textoSesgo(sym['1h'])} />
          <Dato k="Símbolo 4h" v={textoSesgo(sym['4h'])} />
          {btc['1h'] && <Dato k="BTC 1h" v={textoSesgo(btc['1h'])} />}
          {btc['4h'] && <Dato k="BTC 4h" v={textoSesgo(btc['4h'])} />}
          {!btc['1h'] && !btc['4h'] && <Dato k="BTC" v={sesgoBtc ?? (t.symbol && t.symbol.startsWith('BTC') ? 'es BTC' : null)} />}
          {varsEst.length > 0 && <Dato k="Filtros de sesgo que pasó" v={varsEst.map(([k, on]) => `${k} ${on ? 'sí' : 'no'}`).join(' · ')} ayuda="V1–V4 son los cuatro filtros de dirección que se miden en paralelo; cuáles lo habrían dejado entrar." />}
          <Dato k="Régimen del informe" v={d.regimen_informe} />
          <Dato k="Correlación con BTC" v={d.correlacion_btc != null ? nf(d.correlacion_btc, 2) : null} />
        </dl>
        {sinSesgo && <p className="lt-det__nota">Esta operación es anterior al registro del sesgo: el bot lo usó para decidir, pero entonces sólo anotaba qué filtros pasó. Las nuevas lo traen completo.</p>}
      </section>

      <section className="lt-det__grupo">
        <h4 className="lt-eyebrow">Nivel y volatilidad</h4>
        <dl>
          <Dato k="Nivel de liquidez" v={px(d.nivel)} />
          <Dato k="Distancia a la entrada" v={distNivel != null ? fmtPct(distNivel, 2) : null} />
          <Dato k="Nivel medido" v={d.nivel_medido == null ? null : d.nivel_medido ? 'sí' : 'no (estimado por volumen)'} />
          <Dato k="ATR 15m" v={atr.atr_pct != null ? `${nf(atr.atr_pct, 3)}%${atr.atr != null ? ` · ${nf(atr.atr, 2)}` : ''}` : null} />
          <Dato k="Stop en ATR" v={atr.stop_en_atr != null ? `${nf(atr.stop_en_atr, 2)}×` : null} />
          <Dato k="Stop ajustado" v={atr.ajustado == null ? null : atr.ajustado ? 'sí' : 'no'} />
          <Dato k="R:R final" v={atr.rr_final != null ? nf(atr.rr_final, 2) : null} />
          <Dato k="Basis (futuro vs spot)" v={d.basis != null ? `${nf(d.basis * 100, 4)}%` : null} />
        </dl>
      </section>

      <section className="lt-det__grupo">
        <h4 className="lt-eyebrow">Liquidez al decidir</h4>
        {liq ? (
          <dl>
            <Dato k="Volumen 24 h" v={usdCorto(liq.volumen_24h_usd)} />
            <Dato k="Spread mediano" v={liq.spread_pct != null ? `${nf(liq.spread_pct, 4)}%` : null} />
            <Dato k="Profundidad compradores" v={usdCorto(liq.profundidad_bids_usd)} />
            <Dato k="Profundidad vendedores" v={usdCorto(liq.profundidad_asks_usd)} />
            <Dato k="Peor lado" v={usdCorto(liq.profundidad_peor_lado_usd)} />
            <Dato k="Exigido" v={requerida == null ? null : requerida > 0 ? usdCorto(requerida) : 'ninguno (tamaño chico frente al libro)'} />
            <Dato k="Inclinación del libro" v={liq.sesgo_libro != null ? nf(liq.sesgo_libro, 3) : null} ayuda="Fracción de la profundidad que está del lado comprador: 0,5 es equilibrado." />
            <Dato k="Muestras" v={liq.muestras != null ? `${liq.muestras} en ${liq.ventana_min ?? '?'} min` : null} />
          </dl>
        ) : <p className="lt-det__nota">No se guardó la medición de liquidez de esta operación.</p>}
        {libro && (
          <>
            <h4 className="lt-eyebrow">Libro en el instante de entrada</h4>
            <dl>
              <Dato k="Precio medio" v={px(libro.mid)} />
              <Dato k="Compra / venta" v={libro.bid != null ? <>{px(libro.bid)} / {px(libro.ask)}</> : null} />
              <Dato k="Spread" v={libro.spread_pct != null ? `${nf(libro.spread_pct, 4)}%` : null} />
              <Dato k="Compradores / vendedores" v={libro.bids_usd != null ? `${usdCorto(libro.bids_usd)} / ${usdCorto(libro.asks_usd)}` : null} />
            </dl>
          </>
        )}
      </section>

      <section className="lt-det__grupo">
        <h4 className="lt-eyebrow">Evidencia</h4>
        <dl>
          <Dato k="Veredicto del scorecard" v={sc?.veredicto} />
          <Dato k="N efectivo" v={sc?.n_efectivo} />
        </dl>
        {!sc && <p className="lt-det__nota">Esta operación es anterior al registro del scorecard.</p>}
        {d.tamano && (
          <dl>
            <Dato k="Capital del bot al entrar" v={d.tamano.capital_bot_usd != null ? fmtUsd(d.tamano.capital_bot_usd) : null} />
            <Dato k="Riesgo / capital" v={d.tamano.riesgo_pct_capital != null ? `${nf(d.tamano.riesgo_pct_capital, 3)}%` : null} />
            <Dato k="Tope de riesgo aplicado" v={d.tamano.tope_riesgo_aplicado == null ? null : d.tamano.tope_riesgo_aplicado ? 'sí' : 'no'} />
          </dl>
        )}
        {(d.confluencias || []).length > 0 ? (
          <ul className="lt-lista">
            {d.confluencias.map((c, i) => (
              <li key={i}>{typeof c === 'object' ? `${c.nombre}: ${c.detalle}${c.suma ? '' : ' [no suma]'}` : String(c)}</li>
            ))}
          </ul>
        ) : <p className="lt-det__nota">Sin confluencias adicionales registradas.</p>}
      </section>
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

  // Las virtuales (la variante activa no las tomó, se miden igual para comparar variantes) NO son operaciones de la cuenta demo:
  // no mueven plata. Siguen contando en el scorecard y en "Variantes de sesgo"; acá se ocultan para que la lista sea sólo lo que
  // el bot hizo de verdad. Mismo criterio que execution/modos.py: modo VIRTUAL o marca `virtual`.
  const esVirtual = (t) => t.virtual || t.modo === 'VIRTUAL';
  const crudo = Array.isArray(hs) ? hs : [];
  const todos = useMemo(() => crudo.filter((t) => !esVirtual(t)), [hs]); // eslint-disable-line react-hooks/exhaustive-deps
  const ocultas = crudo.length - todos.length;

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
    return (
      <p className="text-sm text-slate-500">
        Todavía no hay trades cerrados de la cuenta del bot.{ocultas > 0 ? ` (${ocultas} virtuales no se listan: no movieron plata.)` : ''}
      </p>
    );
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
        {ocultas > 0 && (
          <span className="self-center text-xs text-slate-500" title="Las virtuales no se ejecutaron en la cuenta del bot; se miden igual en el scorecard y en las variantes de sesgo.">
            · {ocultas} virtuales no se listan
          </span>
        )}
      </div>

      <div className="lt-table-wrap">
        <table className="lt-table lt-table--stack">
          <thead>
            <tr>
              <th className="is-txt">Cerrado</th>
              <th className="is-txt">Símbolo</th>
              <th className="is-cat">Setup</th>
              <th className="is-cat">Lado</th>
              <th className="is-cat">V</th>
              <th className="is-num">Entrada</th>
              <th className="is-num">Slip.</th>
              <th className="is-num">Salida</th>
              <th className="is-txt">Motivo</th>
              <th className="is-num">R:R</th>
              <th className="is-num">R</th>
              <th className="is-num">USD</th>
              <th className="is-num">Dur.</th>
            </tr>
          </thead>
          <tbody>
            {filtrados.map((t) => (
              <Fragment key={t.id}>
                <tr
                  onClick={() => setAbierta(abierta === t.id ? null : t.id)}
                  onKeyDown={(e) => { if (e.target === e.currentTarget && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); setAbierta(abierta === t.id ? null : t.id); } }}
                  tabIndex={0}
                  aria-expanded={abierta === t.id}
                  className={`cursor-pointer${abierta === t.id ? ' is-expanded' : ''}`}
                >
                  <td data-label="Cerrado" className="lt-muted" style={{ whiteSpace: 'nowrap', fontSize: 12 }}>{t.cerrado || '—'}</td>
                  <td data-label="Símbolo" className="is-id is-head">
                    <span className={fueraDeWhitelist(t.symbol) ? 'lt-muted' : ''}>{t.symbol}</span>
                    {fueraDeWhitelist(t.symbol) && (
                      <span
                        className="lt-chip lt-chip--warn"
                        style={{ marginLeft: 6, height: 18, padding: '0 6px' }}
                        title="fuera de la whitelist: el bot ya no opera este simbolo, la operacion es anterior al cambio"
                      >
                        fuera
                      </span>
                    )}
                  </td>
                  <td data-label="Setup" className="is-cat">{t.setup}</td>
                  <td data-label="Lado" className="is-cat"><Lado v={t.side} /></td>
                  <td data-label="Variantes" className="is-cat"><Variantes v={t.variantes} /></td>
                  <td data-label="Entrada" className="is-num">
                    <Valor v={t.entrada_real ?? t.entrada_planeada} fmt={(x) => String(x)} publico={publico} />
                  </td>
                  <td data-label="Slippage" className="is-num">{t.slippage_pct != null ? fmtPct(t.slippage_pct, 3) : '—'}</td>
                  <td data-label="Salida" className="is-num">
                    <Valor v={t.salida} fmt={(x) => String(x)} publico={publico} />
                  </td>
                  <td data-label="Motivo" className="is-long" style={{ fontSize: 12 }}>{t.motivo_cierre || '—'}</td>
                  <td data-label="R:R" className="is-num">{t.rr_planeado ?? '—'}</td>
                  <td data-label="R" className={`is-num ${t.r_multiple == null ? 'lt-muted' : t.r_multiple >= 0 ? 'lt-pos' : 'lt-neg'}`} style={{ fontWeight: 600 }}>
                    {t.r_multiple != null ? fmtR(t.r_multiple) : '—'}
                  </td>
                  <td data-label="USD" className={`is-num ${t.pnl_usd == null ? 'lt-muted' : t.pnl_usd >= 0 ? 'lt-pos' : 'lt-neg'}`} style={{ fontWeight: 600 }}>
                    {t.pnl_usd != null ? `${t.pnl_usd > 0 ? '+' : ''}${fmtUsd(t.pnl_usd)}` : '—'}
                  </td>
                  <td data-label="Duración" className="is-num lt-muted">{t.duracion_horas != null ? `${t.duracion_horas}h` : '—'}</td>
                </tr>
                {abierta === t.id && (
                  <tr className="lt-row-detail">
                    <td colSpan={13} style={{ whiteSpace: 'normal' }}>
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
function Calidad({ c, historial }) {
  const sal = resumenSalidas(historial);
  if (!c || c.error) return <Estado tipo="vacio" compacto titulo="Sin datos de calidad de ejecución" texto={c?.error ? `No se pudo calcular: ${c.error}` : 'El bot todavía no publicó esta medición.'} />;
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
        {sal && <Fila k={`salida de stops vs stop planeado (n ${sal.n})`}
          v={`media +${nf(sal.media, 3)}% (+${nf(sal.mediaR, 2)}R) · mediana +${nf(sal.mediana, 3)}% · máx +${nf(sal.max, 3)}%`} />}
        {sal?.rMedio != null && <Fila k="R medio de las pérdidas por stop" v={`${fmtR(sal.rMedio)} (−1R ideal; el resto son comisiones y desvío)`} />}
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
      <div className="lt-table-wrap">
        <table className="lt-table lt-table--compact">
          <thead>
            <tr>
              <th>Variante</th>
              <th className="is-num">n</th>
              <th className="is-num">Acierto</th>
              <th className="is-num">Expectativa</th>
              <th>IC 95%</th>
              <th className="is-num">DD máx</th>
              <th className="is-num">Trades/sem</th>
              <th className="is-num">Pend.</th>
            </tr>
          </thead>
          <tbody className="text-slate-300">
            {filas.map(([k, m]) => (
              <tr key={k} className={`border-white/5 ${m.activa ? 'bg-amber-500/5' : ''}`}>
                <td>
                  <span className="font-medium text-slate-200">{k}</span>
                  {m.activa && (
                    <span className="ml-2 rounded border border-amber-500/30 bg-amber-500/15 px-1.5 py-0.5 text-[length:var(--fs-2xs)] font-medium text-amber-300">
                      ACTIVA
                    </span>
                  )}
                  <div className="text-xs text-slate-500">{descripciones[k]}</div>
                </td>
                <td className="is-num font-mono">{m.n ?? 0}</td>
                <td className="is-num">
                  {m.acierto_pct != null ? `${m.acierto_pct}%` : '—'}
                </td>
                <td className="is-num font-mono">
                  {fmtR(m.expectativa_r, 3)}
                </td>
                <td>
                  {m.ic95 ? (
                    <span className={m.evidencia ? 'text-emerald-300' : 'text-slate-400'}>
                      [{m.ic95[0].toFixed(2)}, {m.ic95[1].toFixed(2)}]
                      {!m.evidencia && ' cruza 0'}
                    </span>
                  ) : (
                    <span className="text-slate-500">n&lt;10</span>
                  )}
                </td>
                <td className="is-num font-mono text-rose-300/80">
                  {m.drawdown?.maximo_r != null ? `${m.drawdown.maximo_r}R` : '—'}
                </td>
                <td className="is-num">{m.trades_por_semana ?? '—'}</td>
                <td className="is-num lt-muted">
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

      <div className="lt-table-wrap">
        <table className="lt-table lt-table--compact">
          <thead>
            <tr>
              <th>Símbolo</th>
              <th>Estado</th>
              <th className="is-num">OI medido</th>
              <th className="is-num">Vol 24h</th>
              <th className="is-num">Spread</th>
              <th className="is-num">Prof. ±0,5%</th>
              <th>Motivo</th>
            </tr>
          </thead>
          <tbody className="text-slate-300">
            {(w.simbolos || []).map((f) => (
              <tr key={f.symbol} className="border-white/5">
                <td className="font-medium">{f.symbol}</td>
                <td>
                  <Etiqueta tono={tono[f.estado] || 'neutro'}>
                    {etiqueta[f.estado] || f.estado}
                  </Etiqueta>
                </td>
                <td className="is-num font-mono">
                  {f.dias_oi != null ? `${f.dias_oi.toFixed(1)}d` : '—'}
                </td>
                <td className="is-num font-mono">
                  {millones(f.volumen_24h_usd)}
                </td>
                <td className="is-num font-mono">
                  {f.spread_pct != null ? `${f.spread_pct.toFixed(4)}%` : '—'}
                </td>
                <td className="is-num font-mono">
                  {miles(f.profundidad_usd)}
                  {f.profundidad_requerida_usd != null && (
                    <span className="text-slate-500">
                      {' '}/ {miles(f.profundidad_requerida_usd)}
                    </span>
                  )}
                </td>
                <td className="lt-muted">{f.motivo || '—'}</td>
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

/** `real`: la instancia paralela con la cuenta real (/bot-real/). Mismo panel, su propio estado y sin el botón de
 *  reanudar (ese apunta al bot demo; el real se reanuda por la VM). */
export default function BotPage({ real = false }) {
  const FUENTE = real ? '/api/bot-real-status.json' : '/api/bot-status.json';
  const FUENTE_VIVO = real ? '/api/bot-real-vivo.json' : '/api/bot-vivo.json';
  const TITULO = real ? 'LIQ-Bot real' : 'LIQ-Bot';
  const HREF = real ? '/bot-real/' : '/bot/';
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
  // 404 = el archivo todavía no existe (la instancia nunca corrió): es un estado VACÍO esperado, no un error.
  const [sinArchivo, setSinArchivo] = useState(false);
  const [okEn, setOkEn] = useState(null);       // ISO de la última lectura correcta
  const [intento, setIntento] = useState(0);    // subirlo fuerza una lectura inmediata (botón Reintentar)

  useEffect(() => {
    let vivo = true;
    const cargar = async () => {
      try {
        const r = await fetch(FUENTE, { cache: 'no-cache' });
        if (r.status === 404) {
          if (vivo) { setSinArchivo(true); setError('HTTP 404'); }
          return;
        }
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        let j;
        try {
          j = await r.json();
        } catch {
          // nginx devuelve el index.html con 200 cuando falta una ruta: no es JSON.
          throw new Error('la respuesta no es JSON (el servidor devolvió otra cosa, p. ej. una página)');
        }
        // Posiciones y ordenes pendientes se refrescan cada 1 min en un archivo aparte (execution/vivo.py), en el real y en el demo.
        // Es una capa de lectura: si falta, es viejo (> 5 min) o no se puede leer, se queda lo del ciclo sin avisar de error.
        {
          try {
            const rv = await fetch(FUENTE_VIVO, { cache: 'no-cache' });
            const v = rv.ok ? await rv.json() : null;
            const edadMs = v && v.generado_at ? Date.now() - new Date(v.generado_at).getTime() : Infinity;
            if (v && Array.isArray(v.posiciones) && Array.isArray(v.pendientes) && edadMs < 300_000) {
              j = { ...j, posiciones: v.posiciones, pendientes: v.pendientes, vivo_at: v.generado_at };
            }
          } catch {
            /* sin capa en vivo: se muestra lo del ciclo */
          }
        }
        if (vivo) { setD(j); setError(null); setSinArchivo(false); setOkEn(new Date().toISOString()); }
      } catch (e) {
        if (vivo) { setError(e.message); setSinArchivo(false); }
      }
    };
    cargar();
    const parar = sondear(cargar, REFRESCO_MS);
    return () => { vivo = false; parar(); };
  }, [FUENTE, intento]);
  const reintentar = () => setIntento((n) => n + 1);

  if (sinArchivo && !d) {
    return (
      <LtShell title={TITULO} activeHref={HREF}>
        <Estado
          tipo="vacio"
          titulo={real ? 'La instancia real todavía no corrió' : 'El bot todavía no publicó su estado'}
          texto={real
            ? 'Esta página se llena sola cuando la instancia real corra por primera vez en la VM. Hace falta ~/liq-real/.env con las claves de la subcuenta y los crons de deploy/bot_real. Se vuelve a leer cada 30 s.'
            : 'El archivo de estado todavía no existe: aparece cuando el bot corra su primer ciclo. Se vuelve a leer cada 30 s.'}
          onReintentar={reintentar}
        />
      </LtShell>
    );
  }

  if (error && !d) {
    return (
      <LtShell title={TITULO} activeHref={HREF}>
        <Estado tipo="error" titulo="No se pudo leer el estado del bot" texto="La lectura se vuelve a intentar sola cada 30 s." detalle={error} onReintentar={reintentar} />
      </LtShell>
    );
  }

  if (!d) {
    return (
      <LtShell title={TITULO} activeHref={HREF}>
        <Estado tipo="cargando" titulo="Cargando el estado del bot…" filas={6} />
      </LtShell>
    );
  }

  const entornoConocido = d.entorno != null && d.entorno !== '';
  const enDemo = entornoConocido && d.entorno !== 'mainnet';
  const sc = d.scorecard || {};
  const res = d.resumen || {};
  const est = res.estadisticas || {};
  const pnl = res.pnl || {};
  const publico = !!d.publico;
  const cv = d.config_version || {};

  return (
    <LtShell title={TITULO} activeHref={HREF}>
      <div className="space-y-4">
        {error && (
          <Estado
            tipo="error"
            compacto
            titulo="No se pudo actualizar el estado"
            texto={`Se muestran los últimos datos recibidos${okEn ? ` (lectura de las ${new Date(okEn).toLocaleTimeString('es-AR', { hour: '2-digit', minute: '2-digit' })})` : ''}. Se reintenta solo cada 30 s.`}
            detalle={error}
            onReintentar={reintentar}
          />
        )}
        <header className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-xl font-semibold text-slate-100">{TITULO}</h2>
            <p className="text-xs text-slate-500">
              <Frescura iso={d.generado_at} cadaMin={15} /> &middot; el bot lo renueva cada 15 min, esta página lo revisa cada 30 s
              {d.vivo_at && (
                <>
                  {' · posiciones y ordenes: '}
                  <Frescura iso={d.vivo_at} cadaMin={1} />
                  {' (cada 1 min; el resultado oficial de un cierre se registra en el ciclo)'}
                </>
              )}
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
            <Etiqueta tono={enDemo || !entornoConocido ? 'alerta' : 'malo'}>
              {!entornoConocido ? 'ENTORNO DESCONOCIDO' : enDemo ? `DEMO (${d.entorno})` : 'MAINNET'}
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
              No se reanuda solo: hay que revisar qué lo disparó.{' '}
              {real ? (
                <>
                  Se levanta a mano desde la VM, con los chequeos, con{' '}
                  <code className="rounded bg-black/30 px-1">
                    correr_bot_real.sh reanudar-seguro
                  </code>
                  {' '}(el botón del panel es del bot demo y acá no está).
                </>
              ) : (
                <>
                  Se levanta desde acá, con el botón, o a mano desde la VM con{' '}
                  <code className="rounded bg-black/30 px-1">
                    correr_bot.sh reanudar
                  </code>.
                </>
              )}
            </p>
            {!publico && !real && <BotonReanudar />}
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

        <LtTabs tabs={PESTANAS} active={tab} onChange={cambiarTab} />

        {tab === 'operativa' && (<div key="operativa" className="lt-fade space-y-4">
        {/* Franja de estado: lo que decide, a la vista sin bajar */}
        <div className="lt-statusbar">
          <div className="lt-stat">
            <span className="lt-stat__label">Capital del bot</span>
            <span className="lt-stat__value lt-stat__value--xl">
              {fmtUsd(res.capital?.capital_bot)}
            </span>
            <span className="lt-stat__meta">saldo en USDT</span>
          </div>
          <div className="lt-stat">
            <span className="lt-stat__label">P&amp;L de hoy</span>
            <span className={`lt-stat__value ${(pnl.hoy?.r ?? 0) > 0 ? 'lt-pos' : (pnl.hoy?.r ?? 0) < 0 ? 'lt-neg' : ''}`}>
              {(pnl.hoy?.r ?? 0) > 0 ? '▲ ' : (pnl.hoy?.r ?? 0) < 0 ? '▼ ' : ''}{fmtR(pnl.hoy?.r)}
            </span>
            <span className="lt-stat__meta">{fmtUsd(pnl.hoy?.usd)} &middot; {pnl.hoy?.n ?? 0} operaciones</span>
          </div>
          <div className="lt-stat">
            <span className="lt-stat__label">Acierto (reales)</span>
            <span className="lt-stat__value">{est.acierto_pct != null ? `${est.acierto_pct}%` : '—'}</span>
            <span className="lt-stat__meta">{est.trades ?? 0} trades &middot; {est.ganadores ?? 0}G / {est.perdedores ?? 0}P</span>
          </div>
          <div className="lt-stat">
            <span className="lt-stat__label">Apalancamiento</span>
            <span className="lt-stat__value">{res.capital?.apalancamiento != null ? `${res.capital.apalancamiento}x` : '—'}</span>
            <span className="lt-stat__meta">margen {((res.capital?.margen_pct ?? 0) * 100).toFixed(0)}% del capital · nocional {fmtUsd(res.capital?.nocional_por_trade)}</span>
          </div>
          <div className="lt-stat">
            <span className="lt-stat__label">Posiciones abiertas</span>
            <span className="lt-stat__value">{Array.isArray(d.posiciones) ? d.posiciones.length : 0}</span>
            <span className="lt-stat__meta">leídas de Bybit</span>
          </div>
        </div>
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
                  {fmtUsd(res.capital?.capital_bot)}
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
                          <span className="text-right text-slate-500">{m.pct}%</span>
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
                          {fmtUsd(res.capital.composicion.capital_por_10pct)}.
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
                  <p className="mt-2 text-[length:var(--fs-2xs)] text-slate-500">
                    El detalle de qué parte del cambio fue del bot y cuál del precio aparece
                    cuando hay 24 h de historial.
                  </p>
                )}
              </>
            )}
          </Tarjeta>

          <Tarjeta titulo="P&L de operaciones reales">
            <table className="lt-table lt-table--compact">
              <tbody className="text-slate-300">
                {[
                  ['hoy', pnl.hoy],
                  ['7 dias', pnl.semana],
                  ['30 dias', pnl.mes],
                  ['total', pnl.total],
                ].map(([k, v]) => (
                  <tr key={k}>
                    <td className="lt-muted">{k}</td>
                    <td className={`is-num font-mono ${(v?.r ?? 0) >= 0 ? 'text-emerald-300' : 'text-rose-300'}`}>
                      {fmtR(v?.r)}
                    </td>
                    <td className="is-num font-mono lt-secondary">{fmtUsd(v?.usd)}</td>
                    <td className="is-num text-slate-500">n{v?.n ?? 0}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {res.rendimiento && (
              <div className="mt-2 border-t border-slate-800 pt-2 text-xs">
                <p className="text-slate-400">Ritmo anual con lo medido</p>
                {res.rendimiento.disponible ? (
                  <>
                    <p className={`text-lg font-semibold font-mono ${res.rendimiento.anual_pct >= 0 ? 'text-emerald-300' : 'text-rose-300'}`}>
                      {res.rendimiento.anual_pct >= 0 ? '+' : ''}
                      {Number(res.rendimiento.anual_pct).toLocaleString('es-AR', { maximumFractionDigits: 1 })} %
                      <span className="ml-1 text-xs font-normal text-slate-500">por año</span>
                    </p>
                    <p className="text-slate-500">
                      {Math.round(res.rendimiento.dias)} días · {res.rendimiento.n} operaciones ·{' '}
                      {res.rendimiento.pct_periodo >= 0 ? '+' : ''}
                      {Number(res.rendimiento.pct_periodo).toLocaleString('es-AR', { maximumFractionDigits: 2 })} % sobre{' '}
                      {fmtUsd(res.rendimiento.base_usd)}
                    </p>
                    {res.rendimiento.muestra_corta && (
                      <p className="mt-0.5 text-amber-300">
                        Muestra corta: con tan pocos días y operaciones, la cifra cambia mucho de una semana a otra.
                      </p>
                    )}
                  </>
                ) : (
                  <p className="text-slate-500">
                    Se muestra desde los {res.rendimiento.dias_min} días de datos
                    (van {Math.floor(res.rendimiento.dias)}).
                  </p>
                )}
                <p className="mt-0.5 text-[length:var(--fs-2xs)] leading-relaxed text-slate-500">
                  Cuenta aritmética, sin reinversión: supone que el año rinde igual que el período
                  medido. No es una predicción.
                </p>
              </div>
            )}
            <p className="mt-1.5 text-[length:var(--fs-2xs)] leading-relaxed text-slate-500">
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
                    {fmtUsd(res.costos?.comisiones_usd, 4)}
                  </span>
                </li>
                <li>
                  funding:{' '}
                  <span className={(res.costos?.funding_usd ?? 0) >= 0 ? 'text-emerald-300' : 'text-rose-300'}>
                    {fmtUsd(res.costos?.funding_usd, 4)}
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
          <Calidad c={d.calidad} historial={d.historial} />
        </Tarjeta>

        {/* 5 \u2014 Historial */}
        <Tarjeta
          titulo="Historial"
          nota="Operaciones de la cuenta del bot. Clic en una fila para ver el contexto completo de la senal. Las virtuales (la variante activa no las tomo, se miden igual para comparar las cuatro sobre la misma muestra) no se listan aca: no movieron plata; siguen en el scorecard y en Variantes de sesgo."
        >
          <Historial hs={d.historial} publico={publico}
                     whitelist={d.whitelist?.whitelist} />
        </Tarjeta>

        </div>)}

        {tab === 'analisis' && (<div key="analisis" className="lt-fade space-y-4">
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
          <p className="mt-1 text-[length:var(--fs-2xs)] text-slate-500">
            Si el equity total baja pero el saldo USDT no, el cambio es de precio (BTC/ETH de la billetera),
            no del bot.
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
              : d.gating_anulado
                ? 'El portón del scorecard está anulado en esta instancia (decisión del dueño): opera LIVE aunque el edge no esté probado. La evidencia de abajo sirve para juzgar los resultados a mano.'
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

        </div>)}

        <footer className="pb-2 text-xs text-slate-500">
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
    </LtShell>
  );
}
