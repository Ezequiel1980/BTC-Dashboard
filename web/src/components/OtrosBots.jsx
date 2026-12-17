import { useEffect, useState } from 'react';
import SerieSvg from './graficos/SerieSvg.jsx';
import { COLORES } from '../lib/graficos/tema.js';
import { sondear } from '../lib/sondeo.js';

/**
 * OtrosBots — los bots que NO operan en el exchange, debajo del LIQ-Bot.
 *
 * Lee /api/otros-bots.json (lo publica otros_bots.py). Todos miden en R NETO, igual que los
 * trades reales del LIQ-Bot, para que se lean con la misma vara.
 *
 * LA SOMBRA DE MONEDAS VOLÁTILES MUESTRA CADA OPERACIÓN VIRTUAL, NUNCA UN PROMEDIO: su preregistro pide
 * evaluar las reglas una sola vez. Se ve la evolución de cada una (estado, R, recorrido), sin R medio,
 * tasa de acierto ni curva acumulada.
 */

const REFRESCO_MS = 60_000;

const fmtR = (v, d = 2) => (v == null ? '—' : `${v >= 0 ? '+' : '−'}${Math.abs(v).toFixed(d)}R`);
const fmtNum = (v, d = 2) => (v == null ? '—' : Number(v).toLocaleString('es-AR', { maximumFractionDigits: d }));
const fmtPct = (v) => (v == null ? '—' : `${v >= 0 ? '+' : '−'}${Math.abs(v).toFixed(2)}%`);
const tono = (v) => (v == null ? 'text-slate-300' : v >= 0 ? 'text-emerald-300' : 'text-rose-300');

function fmtFecha(ts) {
  if (!ts) return '—';
  const d = new Date(ts.length === 10 ? `${ts}T00:00:00Z` : ts);
  if (Number.isNaN(d.getTime())) return ts;
  return d.toLocaleString('es-AR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
}

function Insignia({ children, tipo = 'neutro', titulo }) {
  const t = {
    ok: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
    espera: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
    neutro: 'bg-white/5 text-slate-300 border-white/10',
  }[tipo];
  return (
    <span title={titulo} className={`inline-flex rounded border px-2 py-0.5 text-[11px] font-medium ${t}`}>
      {children}
    </span>
  );
}

const ESTADOS_OP = {
  esperando_entrada: { texto: 'esperando entrada', tipo: 'espera', titulo: 'La orden límite está puesta; el precio todavía no llegó' },
  en_curso: { texto: 'en curso', tipo: 'ok', titulo: 'Entró y sigue abierta: el R es el que tendría si se cerrara ahora' },
  cerrada: { texto: 'cerrada', tipo: 'neutro', titulo: 'Ya terminó (objetivo, stop o 72 h)' },
  no_lleno: { texto: 'no se llenó', tipo: 'neutro', titulo: 'El precio no llegó a la entrada en 4 h: no se habría operado' },
  descartada: { texto: 'descartada', tipo: 'neutro', titulo: 'No cumple las reglas tras aplicar el piso de stop' },
};
const RESULTADO_OP = { objetivo: 'objetivo', stop: 'stop', tiempo: '72 h' };

/** Recorrido de una operación en R (0 = entrada, −1 = stop, objetivo arriba). */
function Recorrido({ op }) {
  const pts = op.trayectoria;
  if (!pts || pts.length < 2) return <span className="text-slate-600">—</span>;
  const W = 120;
  const H = 34;
  const P = 2;
  const techo = Math.max(op.objetivo_r ?? 3, ...pts.map((p) => p[1]));
  const piso = Math.min(-1, ...pts.map((p) => p[1]));
  const tmax = pts[pts.length - 1][0] || 1;
  const x = (t) => P + (t / tmax) * (W - 2 * P);
  const y = (r) => H - P - ((r - piso) / (techo - piso || 1)) * (H - 2 * P);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="h-8 w-28" preserveAspectRatio="none">
      <line x1={P} y1={y(op.objetivo_r ?? 3)} x2={W - P} y2={y(op.objetivo_r ?? 3)} stroke="#34d399" strokeOpacity="0.35" strokeDasharray="2 2" />
      <line x1={P} y1={y(0)} x2={W - P} y2={y(0)} stroke="#94a3b8" strokeOpacity="0.3" strokeDasharray="2 2" />
      <line x1={P} y1={y(-1)} x2={W - P} y2={y(-1)} stroke="#fb7185" strokeOpacity="0.35" strokeDasharray="2 2" />
      <polyline points={pts.map(([t, r]) => `${x(t)},${y(r)}`).join(' ')} fill="none"
                stroke={op.r != null && op.r >= 0 ? '#34d399' : '#fb7185'} strokeWidth="1.5" />
    </svg>
  );
}

function Operaciones({ ops, error }) {
  if (error) return <p className="mt-3 text-[11px] text-amber-300/80">{error}</p>;
  if (!ops) return null;
  if (ops.length === 0) {
    return <p className="mt-3 text-[11px] text-slate-500">Todavía no hay operaciones virtuales que cumplan la regla (R:R ≥ 3 y liquidez).</p>;
  }
  return (
    <div className="mt-4 overflow-x-auto">
      <p className="mb-1 text-[11px] text-slate-500">
        Operaciones virtuales — regla actual del bot, costos incluidos. Línea verde = objetivo, roja = stop, gris = entrada.
      </p>
      <table className="w-full text-[11px]">
        <thead className="text-slate-500">
          <tr className="text-left">
            <th className="pr-2 font-normal">señal</th><th className="pr-2 font-normal">moneda</th>
            <th className="pr-2 font-normal">lado</th><th className="pr-2 font-normal">estado</th>
            <th className="pr-2 text-right font-normal">entrada</th>
            <th className="pr-2 text-right font-normal" title="Neto de costos. En curso: el R si se cerrara ahora">R</th>
            <th className="pr-2 text-right font-normal" title="Mejor y peor momento desde la entrada, en R, antes de costos">mejor / peor</th>
            <th className="pr-2 font-normal">recorrido</th><th className="font-normal">cierre</th>
          </tr>
        </thead>
        <tbody className="font-mono text-slate-300">
          {ops.map((o, i) => {
            const est = ESTADOS_OP[o.estado] || ESTADOS_OP.neutro || { texto: o.estado, tipo: 'neutro' };
            return (
              <tr key={i} className="border-t border-white/5">
                <td className="py-1 pr-2">{fmtFecha(new Date(o.ts * 1000).toISOString())}</td>
                <td className="pr-2">{(o.symbol || '').replace('USDT', '')}</td>
                <td className="pr-2">{o.lado}</td>
                <td className="pr-2"><Insignia tipo={est.tipo} titulo={o.detalle || est.titulo}>{est.texto}</Insignia></td>
                <td className="pr-2 text-right">{fmtNum(o.entrada, 4)}</td>
                <td className={`pr-2 text-right font-semibold ${o.r == null ? '' : tono(o.r)}`}>{o.r == null ? '—' : fmtR(o.r)}</td>
                <td className="pr-2 text-right text-slate-400">
                  {o.mfe_r != null ? `${fmtR(o.mfe_r, 1)} / ${fmtR(o.mae_r, 1)}` : '—'}
                </td>
                <td className="pr-2"><Recorrido op={o} /></td>
                <td className="font-sans text-slate-500">
                  {o.estado === 'cerrada' ? `${RESULTADO_OP[o.resultado] || ''} · ${fmtFecha(new Date(o.t_cierre * 1000).toISOString())}`
                    : o.estado === 'en_curso' ? 'abierta' : ''}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="mt-1 text-[10px] text-slate-600">
        Sin promedios, a propósito: con pocas operaciones no significan nada. "Sin capital" en las señales es sólo la razón por
        la que el bot real no las tomaría; acá no importa, porque el R depende del precio y no del tamaño.
      </p>
    </div>
  );
}

/** Curva en SVG: una polilínea y el eje en cero. */
function Curva({ puntos, campo, color }) {
  if (!puntos || puntos.length < 2) {
    return <p className="py-3 text-center text-[11px] text-slate-600">todavía hay pocos datos para una curva</p>;
  }
  const W = 320;
  const H = 70;
  const P = 3;
  const vals = puntos.map((p) => p[campo]);
  const min = Math.min(0, ...vals);
  const max = Math.max(0, ...vals);
  const rango = max - min || 1;
  const x = (i) => P + (i * (W - 2 * P)) / Math.max(puntos.length - 1, 1);
  const y = (v) => H - P - ((v - min) / rango) * (H - 2 * P);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full" preserveAspectRatio="none">
      <line x1={P} y1={y(0)} x2={W - P} y2={y(0)} stroke="currentColor" className="text-white/15" strokeDasharray="3 3" />
      <polyline points={vals.map((v, i) => `${x(i)},${y(v)}`).join(' ')} fill="none" stroke={color} strokeWidth="1.5" />
    </svg>
  );
}

function Tarjeta({ bot, children, nombre, descripcion }) {
  const esperando = bot.estado === 'esperando_primer_dato';
  const texto = descripcion === undefined ? bot.descripcion : descripcion;
  return (
    <section className="lt-card p-4">
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <h3 className="text-sm font-semibold text-slate-200">{nombre ?? bot.nombre}</h3>
        <Insignia tipo={esperando ? 'espera' : 'ok'}>
          {esperando ? 'esperando el primer dato' : bot.estado === 'recolectando' ? 'recolectando' : 'activo'}
        </Insignia>
        <Insignia titulo="Ningún bot de esta sección manda órdenes al exchange">
          {bot.dinero === 'simulado' ? 'simulado' : 'sin dinero'}
        </Insignia>
      </div>
      {texto != null && <p className="mb-3 text-xs leading-relaxed text-slate-500">{texto}</p>}
      {children}
    </section>
  );
}

function Dato({ k, children }) {
  return (
    <div className="flex justify-between gap-3 text-xs">
      <span className="text-slate-500">{k}</span>
      <span className="font-mono text-slate-200">{children}</span>
    </div>
  );
}

function PaperAB({ bot }) {
  const r = bot.resumen || {};
  const s7 = bot.ultimos_7_dias || {};
  const [ver, setVer] = useState(false);
  return (
    <Tarjeta bot={bot}>
      {r.n ? (
        <div className="grid gap-4 md:grid-cols-2">
          <div className="space-y-1">
            <Dato k="trades cerrados">{r.n} ({r.ganadores}G / {r.perdedores}P)</Dato>
            <Dato k="acierto">{r.acierto_pct}%</Dato>
            <Dato k="R total (neto)"><span className={tono(r.r_total)}>{fmtR(r.r_total)}</span></Dato>
            <Dato k="R medio por trade"><span className={tono(r.r_medio)}>{fmtR(r.r_medio, 3)}</span></Dato>
            <Dato k="profit factor">{r.profit_factor ?? '—'}</Dato>
            <Dato k="drawdown máx.">{r.drawdown_r}R</Dato>
            <Dato k="últimos 7 días">
              {s7.n ? <>{s7.n} trades · <span className={tono(s7.r_total)}>{fmtR(s7.r_total)}</span></> : 'sin trades'}
            </Dato>
            {Object.entries(bot.por_setup || {}).map(([k, v]) => (
              <Dato key={k} k={`Setup ${k}`}>
                {v.n} trades · {v.acierto_pct}% · <span className={tono(v.r_total)}>{fmtR(v.r_total)}</span>
              </Dato>
            ))}
            {bot.candidatas_b_esperando > 0 && (
              <Dato k="candidatas de B esperando">{bot.candidatas_b_esperando}</Dato>
            )}
          </div>
          <div>
            <p className="mb-1 text-[11px] text-slate-500">R acumulado (ponderado por tamaño)</p>
            <Curva puntos={bot.curva_r} campo="r" color="#60a5fa" />
          </div>
        </div>
      ) : (
        <p className="text-xs text-slate-500">todavía no cerró ningún trade</p>
      )}

      {bot.abiertas?.length > 0 && (
        <div className="mt-3 rounded border border-amber-500/20 bg-amber-500/5 p-2 text-xs text-amber-200/90">
          <p className="mb-1 font-semibold">Abiertos ahora</p>
          {bot.abiertas.map((a, i) => (
            <p key={i} className="font-mono text-[11px]">
              {(a.symbol || '').replace('USDT', '')} · Setup {a.setup} · {a.lado} · entrada {fmtNum(a.entrada)} · stop {fmtNum(a.stop)} · objetivo{' '}
              {fmtNum(a.objetivo)}{a.t1_tomado ? ' · T1 tomado' : ''} · desde {fmtFecha(a.abierto_at)}
            </p>
          ))}
        </div>
      )}

      {bot.operaciones?.length > 0 && (
        <div className="mt-3">
          <button type="button" onClick={() => setVer((v) => !v)}
            className="text-xs text-sky-300 hover:text-sky-200">
            {ver ? 'ocultar operaciones' : `ver las últimas ${bot.operaciones.length} operaciones`}
          </button>
          {ver && (
            <div className="mt-2 overflow-x-auto">
              <table className="w-full text-[11px]">
                <thead className="text-slate-500">
                  <tr className="text-left">
                    <th className="pr-2 font-normal">cerrado</th><th className="pr-2 font-normal">activo</th><th className="pr-2 font-normal">setup</th>
                    <th className="pr-2 font-normal">lado</th><th className="pr-2 text-right font-normal">entrada</th>
                    <th className="pr-2 text-right font-normal">salida</th><th className="pr-2 font-normal">motivo</th>
                    <th className="text-right font-normal">R neto</th>
                  </tr>
                </thead>
                <tbody className="font-mono text-slate-300">
                  {bot.operaciones.map((o, i) => (
                    <tr key={i} className="border-t border-white/5">
                      <td className="pr-2 py-1">{fmtFecha(o.cerrado_at)}</td>
                      <td className="pr-2">{(o.symbol || '').replace('USDT', '')}</td>
                      <td className="pr-2">{o.setup}</td>
                      <td className="pr-2">{o.lado}</td>
                      <td className="pr-2 text-right">{fmtNum(o.entrada)}</td>
                      <td className="pr-2 text-right">{fmtNum(o.salida)}</td>
                      <td className="pr-2">{o.motivo}</td>
                      <td className={`text-right ${tono(o.r)}`}>{fmtR(o.r)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
      <p className="mt-3 text-[11px] leading-relaxed text-slate-600">{bot.nota}</p>
    </Tarjeta>
  );
}

/** Nombre legible de cada regla de tendencia (el id técnico queda como dato secundario). */
const REGLAS = {
  T2_N20_LF_vt: { nombre: 'Ruptura de 20 días', que: 'Entra cuando el cierre supera el máximo de los últimos 20 días; sale cuando cae bajo el mínimo de los últimos 10.' },
  T2_N55_LF_vt: { nombre: 'Ruptura de 55 días', que: 'Igual, pero con 55 días (sale bajo el mínimo de los últimos 27): reacciona más lento.' },
  T1_k50_LF_vt: { nombre: 'Retorno de 50 días', que: 'Está dentro mientras el cierre de hoy sea mayor que el de hace 50 días; si no, afuera.' },
};
const pos = (v) => (v == null ? '—' : v ? `${(v * 100).toFixed(0)}%` : 'fuera');

/** Una regla: posición de hoy, tres cifras y su curva chica. */
function ReglaTendencia({ c }) {
  const r = REGLAS[c.id] || { nombre: c.id, que: '' };
  const curva = c.curva?.length > 1 ? c.curva : null;
  const ventaja = c.retorno_pct != null && c.referencia_bh_pct != null ? c.retorno_pct - c.referencia_bh_pct : null;
  return (
    <div className="rounded border border-white/5 bg-white/[0.02] p-3" data-testid={`tendencia-${c.id}`}>
      <div className="flex items-baseline justify-between gap-2">
        <span className="text-xs font-semibold text-slate-200" title={r.que}>{r.nombre}</span>
        <span className="font-mono text-[10px] text-slate-600" title="identificador técnico">{c.id}</span>
      </div>
      <p className="mt-1 text-[11px] text-slate-400">
        Hoy: BTC <b className="text-slate-200">{pos(c.posicion_hoy?.btc)}</b> · ETH <b className="text-slate-200">{pos(c.posicion_hoy?.eth)}</b>
        <span className="text-slate-600"> del capital</span>
      </p>
      {c.dias > 0 && (
        <dl className="mt-2 grid grid-cols-3 gap-2 text-[11px]">
          <div><dt className="text-slate-500">retorno</dt><dd className={`font-mono text-sm font-semibold ${tono(c.retorno_pct)}`}>{fmtPct(c.retorno_pct)}</dd></div>
          <div title="Comprar BTC y ETH 50/50 y no tocar, en los mismos días">
            <dt className="text-slate-500">comprar y mantener</dt>
            <dd className={`font-mono text-sm ${tono(c.referencia_bh_pct)}`}>{fmtPct(c.referencia_bh_pct)}</dd>
          </div>
          <div title="La peor caída desde un máximo, en el período">
            <dt className="text-slate-500">peor caída</dt>
            <dd className="font-mono text-sm text-slate-200">{fmtNum(c.drawdown_pct)}%
              {c.referencia_bh_dd_pct != null && <span className="text-slate-600"> ({fmtNum(c.referencia_bh_dd_pct)}%)</span>}</dd>
          </div>
        </dl>
      )}
      {curva ? (
        <div className="mt-2">
          <SerieSvg datos={curva.map((p) => p.pct)} fechas={curva.map((p) => p.t)} altura={52} cero color={ventaja != null && ventaja < 0 ? COLORES.warn : COLORES.serie[0]}
                    formato={(v) => `${v >= 0 ? '+' : '−'}${Math.abs(v).toFixed(2)}%`} etiqueta={`Retorno acumulado de ${r.nombre}`} />
          <p className="mt-0.5 text-[10px] text-slate-600">{c.dias} días · retorno acumulado desde el 13/11/2026</p>
        </div>
      ) : (
        <p className="mt-2 text-[11px] text-slate-600">{c.dias > 0 ? 'todavía hay pocos días para una curva' : 'sin días registrados todavía'}</p>
      )}
    </div>
  );
}

function Tendencia({ bot }) {
  const esperando = bot.estado === 'esperando_primer_dato';
  const [ver, setVer] = useState(false);
  return (
    <Tarjeta bot={bot} nombre="Seguir la tendencia de BTC y ETH (sombra)" descripcion={null}>
      <div className="space-y-2 text-xs leading-relaxed text-slate-400" data-testid="tendencia-explica">
        <p>
          <b className="text-slate-200">Qué es. </b>Un experimento en papel, sin dinero ni órdenes. Prueba una idea simple: estar dentro de BTC y ETH mientras
          el precio viene subiendo y quedarse afuera (en efectivo) cuando deja de subir. Son tres versiones de esa regla; abajo, cada una con la posición que
          tendría hoy.
        </p>
        <p>
          <b className="text-slate-200">Para qué sirve. </b>Para saber con datos, y no con intuición, si seguir la tendencia le gana a comprar y mantener, o al menos
          aguanta caídas más chicas. Con la volatilidad objetivo, cuando el mercado está más agitado la regla entra con menos capital.
        </p>
        <p>
          <b className="text-slate-200">Cómo leerlo. </b>Cada día se anota la posición y se calcula cuánto habría ganado o perdido. Si el <i>retorno</i> iguala o supera a
          <i> comprar y mantener</i> con una <i>peor caída</i> menor (entre paréntesis, la de comprar y mantener), la regla ayuda. Todavía no se puede concluir:
          {' '}<span className="text-slate-300">{bot.veredicto}</span>
        </p>
      </div>
      <div className="mt-3 grid gap-3 md:grid-cols-3">
        {bot.configs.map((c) => <ReglaTendencia key={c.id} c={c} />)}
      </div>
      {esperando && (
        <p className="mt-2 text-xs text-amber-200/80">
          El primer registro es el {bot.primer_registro}. Mientras tanto se muestra qué posición tendría cada una hoy.
        </p>
      )}
      {bot.operaciones?.length > 0 && (
        <div className="mt-3">
          <button type="button" onClick={() => setVer((v) => !v)} className="text-xs text-sky-300 hover:text-sky-200">
            {ver ? 'ocultar cambios de posición' : `ver los últimos ${bot.operaciones.length} cambios de posición`}
          </button>
          {ver && (
            <table className="mt-2 w-full text-[11px]">
              <thead className="text-slate-500">
                <tr className="text-left">
                  <th className="pr-2 font-normal">fecha</th><th className="pr-2 font-normal">regla</th><th className="pr-2 font-normal">activo</th>
                  <th className="pr-2 font-normal">posición</th><th className="text-right font-normal">precio</th>
                </tr>
              </thead>
              <tbody className="font-mono text-slate-300">
                {bot.operaciones.map((o, i) => (
                  <tr key={i} className="border-t border-white/5">
                    <td className="py-1 pr-2">{o.fecha}</td><td className="pr-2">{REGLAS[o.config]?.nombre ?? o.config}</td>
                    <td className="pr-2">{o.activo}</td>
                    <td className="pr-2">{(o.de * 100).toFixed(0)}% → {(o.a * 100).toFixed(0)}%</td>
                    <td className="text-right">{fmtNum(o.precio, 1)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}
    </Tarjeta>
  );
}

function SombraVolatiles({ bot }) {
  const req = bot.requisitos || {};
  const ev = bot.eventos || {};
  const avance = req.eventos ? Math.min(100, (100 * (bot.eventos_que_deciden || 0)) / req.eventos) : 0;
  return (
    <Tarjeta bot={bot}>
      <div className="grid gap-4 md:grid-cols-2">
        <div className="space-y-1">
          <Dato k="eventos llenados que deciden (máx. por moneda)">{bot.eventos_que_deciden ?? 0} de {req.eventos} ({req.tope_por_moneda})</Dato>
          <div className="h-1.5 w-full overflow-hidden rounded bg-white/10">
            <div className="h-full bg-sky-400/70" style={{ width: `${avance}%` }} />
          </div>
          <Dato k="eventos (la misma oportunidad re-emitida cuenta una vez)">
            {ev.eventos ?? 0}: {ev.llenados ?? 0} llenados · {ev.no_llenados ?? 0} no llenados · {ev.en_curso ?? 0} en curso
            {ev.tasa_llenado != null && ` · tasa de llenado ${(100 * ev.tasa_llenado).toFixed(0)}%`}
          </Dato>
          <Dato k="días con eventos llenados">{bot.dias_con_eventos_llenados ?? 0} de {req.dias}</Dato>
          <Dato k="señales que cuentan (desde el 13/11)">{bot.senales_validas_para_evaluar}, de las que {ev.reemisiones ?? 0} son re-emisiones</Dato>
          <Dato k="vistas antes del 13/11 (no cuentan)">{bot.filas_antes_de_empezar}</Dato>
          <Dato k="excluidas por liquidez">{bot.excluidas_por_liquidez}</Dato>
          <Dato k="última corrida">{fmtFecha(bot.ultima_corrida)}</Dato>
          {Object.keys(bot.eventos_por_simbolo || {}).length > 0 && (
            <p className="pt-1 text-[11px] text-slate-400">
              eventos por moneda: {Object.entries(bot.eventos_por_simbolo).map(([s, x]) => `${s.replace('USDT', '')} ${x.eventos}`).join(' · ')}
              {' '}(señales: {Object.entries(bot.por_simbolo || {}).map(([s, n]) => `${s.replace('USDT', '')} ${n}`).join(' · ')})
            </p>
          )}
        </div>
        <div className="rounded border border-sky-500/20 bg-sky-500/5 p-2 text-[11px] leading-relaxed text-sky-200/80">
          <b>Seguimiento, no evaluación.</b> {bot.veredicto}
        </div>
      </div>
      <Operaciones ops={bot.operaciones} error={bot.operaciones_error} />
      {bot.ultimas_senales?.length > 0 && (
        <div className="mt-3 overflow-x-auto">
          <p className="mb-1 text-[11px] text-slate-500">Últimas señales detectadas</p>
          <table className="w-full text-[11px]">
            <thead className="text-slate-500">
              <tr className="text-left">
                <th className="pr-2 font-normal">hora</th><th className="pr-2 font-normal">moneda</th>
                <th className="pr-2 font-normal">lado</th><th className="pr-2 text-right font-normal">entrada</th>
                <th className="pr-2 text-right font-normal">stop</th><th className="pr-2 text-right font-normal">objetivo</th>
                <th className="pr-2 text-right font-normal">R:R</th><th className="font-normal">por qué no pasó</th>
              </tr>
            </thead>
            <tbody className="font-mono text-slate-300">
              {bot.ultimas_senales.map((s, i) => (
                <tr key={i} className={`border-t border-white/5 ${s.cuenta ? '' : 'opacity-50'}`}>
                  <td className="py-1 pr-2">{fmtFecha(s.ts)}</td>
                  <td className="pr-2">{(s.symbol || '').replace('USDT', '')}</td>
                  <td className="pr-2">{s.lado}</td>
                  <td className="pr-2 text-right">{fmtNum(s.entrada, 4)}</td>
                  <td className="pr-2 text-right">{fmtNum(s.stop, 4)}</td>
                  <td className="pr-2 text-right">{fmtNum(s.objetivo, 4)}</td>
                  <td className="pr-2 text-right">{s.rr}</td>
                  <td className="max-w-[260px] truncate font-sans text-slate-500" title={(s.rechazos || []).join(' · ')}>
                    {(s.rechazos || []).join(' · ') || '—'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="mt-1 text-[10px] text-slate-600">Las atenuadas son de antes del 13/11 y no entran a la evaluación.</p>
        </div>
      )}
    </Tarjeta>
  );
}

function CarryCruzado({ bot }) {
  const u = bot.ultima_semana;
  const avance = bot.semanas_para_veredicto ? Math.min(100, (100 * bot.semanas_cerradas) / bot.semanas_para_veredicto) : 0;
  return (
    <Tarjeta bot={bot}>
      <div className="grid gap-4 md:grid-cols-2">
        <div className="space-y-1">
          <Dato k="semanas cerradas">{bot.semanas_cerradas} de {bot.semanas_para_veredicto}</Dato>
          <div className="h-1.5 w-full overflow-hidden rounded bg-white/10">
            <div className="h-full bg-sky-400/70" style={{ width: `${avance}%` }} />
          </div>
          <Dato k="semanas registradas">{bot.semanas_registradas}</Dato>
          <Dato k="primer registro">{bot.primera_fecha}</Dato>
          <Dato k="primer veredicto desde">{bot.veredicto_desde}</Dato>
          <p className="pt-1 text-[11px] text-slate-500">Se sostiene si: {(bot.criterios || []).join(' · ')}.</p>
        </div>
        <div className="rounded border border-sky-500/20 bg-sky-500/5 p-2 text-[11px] leading-relaxed text-sky-200/80">
          {bot.veredicto}
        </div>
      </div>
      {u && (
        <div className="mt-3 text-[11px]">
          <p className="mb-1 text-slate-500">Posiciones del domingo {u.fecha} (universo de {u.universo} perpetuos)</p>
          <table className="w-full">
            <thead className="text-slate-500">
              <tr className="text-left"><th className="pr-2 font-normal">config</th><th className="pr-2 font-normal">largo</th><th className="font-normal">corto</th></tr>
            </thead>
            <tbody className="font-mono text-slate-300">
              {Object.entries(u.configs).map(([c, v]) => (
                <tr key={c} className="border-t border-white/5">
                  <td className="py-1 pr-2">{c}</td>
                  <td className="pr-2 text-emerald-300/80">{v.largo.map((x) => x.replace('USDT', '')).join(' · ') || '—'}</td>
                  <td className="text-rose-300/80">{v.corto.map((x) => x.replace('USDT', '')).join(' · ') || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Tarjeta>
  );
}

/** Cuándo se mira cada cosa. Las fechas salen de las constantes de cada preregistro, no de un texto aparte. */
function Calendario({ items }) {
  if (!items?.length) return null;
  const hoy = new Date().toISOString().slice(0, 10);
  return (
    <section className="mb-4 lt-card p-4">
      <h3 className="mb-2 text-sm font-semibold text-slate-200">Calendario de veredictos</h3>
      <ul className="space-y-1.5 text-xs">
        {items.map((c) => {
          const dias = Math.ceil((new Date(`${c.fecha}T00:00:00Z`) - new Date(`${hoy}T00:00:00Z`)) / 86400000);
          return (
            <li key={c.bot} className="flex flex-wrap items-baseline justify-between gap-2">
              <span className="min-w-[14rem] flex-1 text-slate-300">{c.que}</span>
              <span className="whitespace-nowrap font-mono text-slate-400">
                {c.fecha} <span className="text-slate-600">· {dias > 0 ? `en ${dias} días` : 'ya se puede evaluar'}</span>
              </span>
            </li>
          );
        })}
      </ul>
      <p className="mt-2 text-[10px] text-slate-600">
        Antes de esas fechas sólo se miran conteos y la evolución de cada operación: elegir reglas con pocos datos es como se
        termina "descubriendo" una estrategia que era suerte.
      </p>
    </section>
  );
}

export default function OtrosBots() {
  const [d, setD] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    let vivo = true;
    const cargar = async () => {
      try {
        const r = await fetch('/api/otros-bots.json', { cache: 'no-cache' });
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        const j = await r.json();
        if (vivo) { setD(j); setError(null); }
      } catch (e) {
        if (vivo) setError(e.message);
      }
    };
    cargar();
    const parar = sondear(cargar, REFRESCO_MS);
    return () => { vivo = false; parar(); };
  }, []);

  return (
    <section className="mt-6">
      <div className="mb-2 flex flex-wrap items-baseline gap-3">
        <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-400">Sombras y experimentos</h2>
        <span className="text-xs text-slate-600">
          {d ? `actualizado ${fmtFecha(d.generado_at)}` : error ? `sin datos (${error})` : 'cargando…'}
        </span>
      </div>
      {d?.aclaracion && <p className="mb-3 text-xs leading-relaxed text-slate-500">{d.aclaracion}</p>}
      <Calendario items={d?.calendario} />
      <div className="space-y-4">
        {(d?.bots || []).map((b) => {
          if (b.id === 'paper_ab') return <PaperAB key={b.id} bot={b} />;
          if (b.id === 'tendencia') return <Tendencia key={b.id} bot={b} />;
          if (b.id === 'sombra_volatiles') return <SombraVolatiles key={b.id} bot={b} />;
          if (b.id === 'carry_cruzado') return <CarryCruzado key={b.id} bot={b} />;
          return null;
        })}
      </div>
    </section>
  );
}
