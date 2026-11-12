import { useEffect, useState } from 'react';

/**
 * OtrosBots — los bots que NO operan en el exchange, debajo del LIQ-Bot.
 *
 * Lee /api/otros-bots.json (lo publica otros_bots.py). Todos miden en R NETO, igual que los
 * trades reales del LIQ-Bot, para que se lean con la misma vara.
 *
 * LA SOMBRA DE MONEDAS VOLÁTILES NO TIENE RESULTADOS EN PANTALLA, a propósito: su preregistro pide
 * evaluarla una sola vez. El componente muestra conteos y señales, nunca un R acumulado.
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

function Tarjeta({ bot, children }) {
  const esperando = bot.estado === 'esperando_primer_dato';
  return (
    <section className="rounded-lg border border-white/10 bg-slate-900/40 p-4">
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <h3 className="text-sm font-semibold text-slate-200">{bot.nombre}</h3>
        <Insignia tipo={esperando ? 'espera' : 'ok'}>
          {esperando ? 'esperando el primer dato' : bot.estado === 'recolectando' ? 'recolectando' : 'activo'}
        </Insignia>
        <Insignia titulo="Ningún bot de esta sección manda órdenes al exchange">
          {bot.dinero === 'simulado' ? 'simulado' : 'sin dinero'}
        </Insignia>
      </div>
      <p className="mb-3 text-xs leading-relaxed text-slate-500">{bot.descripcion}</p>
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
              Setup {a.setup} · {a.lado} · entrada {fmtNum(a.entrada)} · stop {fmtNum(a.stop)} · objetivo{' '}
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
                    <th className="pr-2 font-normal">cerrado</th><th className="pr-2 font-normal">setup</th>
                    <th className="pr-2 font-normal">lado</th><th className="pr-2 text-right font-normal">entrada</th>
                    <th className="pr-2 text-right font-normal">salida</th><th className="pr-2 font-normal">motivo</th>
                    <th className="text-right font-normal">R neto</th>
                  </tr>
                </thead>
                <tbody className="font-mono text-slate-300">
                  {bot.operaciones.map((o, i) => (
                    <tr key={i} className="border-t border-white/5">
                      <td className="pr-2 py-1">{fmtFecha(o.cerrado_at)}</td>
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

function Tendencia({ bot }) {
  const esperando = bot.estado === 'esperando_primer_dato';
  const [ver, setVer] = useState(false);
  return (
    <Tarjeta bot={bot}>
      <div className="space-y-2">
        {bot.configs.map((c) => (
          <div key={c.id} className="rounded border border-white/5 bg-white/[0.02] p-2">
            <div className="flex flex-wrap items-baseline justify-between gap-2 text-xs">
              <span className="font-mono text-slate-200">{c.id}</span>
              <span className="text-slate-400">
                hoy: BTC {c.posicion_hoy ? (c.posicion_hoy.btc ? `${(c.posicion_hoy.btc * 100).toFixed(0)}% del capital` : 'fuera') : '—'}
                {' · '}ETH {c.posicion_hoy ? (c.posicion_hoy.eth ? `${(c.posicion_hoy.eth * 100).toFixed(0)}% del capital` : 'fuera') : '—'}
              </span>
            </div>
            {c.dias > 0 && (
              <div className="mt-1 grid gap-x-4 gap-y-0.5 text-[11px] sm:grid-cols-4">
                <span className="text-slate-500">{c.dias} días</span>
                <span>retorno <b className={tono(c.retorno_pct)}>{fmtPct(c.retorno_pct)}</b></span>
                <span>caída máx. <b className="text-slate-200">{fmtNum(c.drawdown_pct)}%</b></span>
                <span title="Comprar y mantener 50/50 BTC y ETH en los mismos días">
                  comprar y mantener <b className={tono(c.referencia_bh_pct)}>{fmtPct(c.referencia_bh_pct)}</b>
                </span>
              </div>
            )}
            {c.curva?.length > 1 && <Curva puntos={c.curva} campo="pct" color="#34d399" />}
          </div>
        ))}
      </div>
      {esperando && (
        <p className="mt-2 text-xs text-amber-200/80">
          El primer registro es el {bot.primer_registro}. Mientras tanto se muestra qué posición tendría
          cada una hoy (las tres siguen fuera del mercado: BTC viene bajando).
        </p>
      )}
      {bot.operaciones?.length > 0 && (
        <div className="mt-3">
          <button type="button" onClick={() => setVer((v) => !v)} className="text-xs text-sky-300 hover:text-sky-200">
            {ver ? 'ocultar operaciones' : `ver las últimas ${bot.operaciones.length} operaciones`}
          </button>
          {ver && (
            <table className="mt-2 w-full text-[11px]">
              <tbody className="font-mono text-slate-300">
                {bot.operaciones.map((o, i) => (
                  <tr key={i} className="border-t border-white/5">
                    <td className="py-1 pr-2">{o.fecha}</td><td className="pr-2">{o.config}</td>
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
      <p className="mt-3 text-[11px] leading-relaxed text-slate-600">{bot.veredicto}</p>
    </Tarjeta>
  );
}

function SombraVolatiles({ bot }) {
  const req = bot.requisitos || {};
  const avance = req.senales ? Math.min(100, (100 * bot.senales_validas_para_evaluar) / req.senales) : 0;
  return (
    <Tarjeta bot={bot}>
      <div className="grid gap-4 md:grid-cols-2">
        <div className="space-y-1">
          <Dato k="señales que cuentan (desde el 13/11)">{bot.senales_validas_para_evaluar} de {req.senales}</Dato>
          <div className="h-1.5 w-full overflow-hidden rounded bg-white/10">
            <div className="h-full bg-sky-400/70" style={{ width: `${avance}%` }} />
          </div>
          <Dato k="vistas antes del 13/11 (no cuentan)">{bot.filas_antes_de_empezar}</Dato>
          <Dato k="excluidas por liquidez">{bot.excluidas_por_liquidez}</Dato>
          <Dato k="última corrida">{fmtFecha(bot.ultima_corrida)}</Dato>
          {Object.keys(bot.por_simbolo || {}).length > 0 && (
            <p className="pt-1 text-[11px] text-slate-400">
              {Object.entries(bot.por_simbolo).map(([s, n]) => `${s.replace('USDT', '')} ${n}`).join(' · ')}
            </p>
          )}
        </div>
        <div className="rounded border border-sky-500/20 bg-sky-500/5 p-2 text-[11px] leading-relaxed text-sky-200/80">
          <b>Sin resultados, a propósito.</b> {bot.veredicto}
        </div>
      </div>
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

export default function OtrosBots() {
  const [d, setD] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    let vivo = true;
    const cargar = async () => {
      try {
        const r = await fetch('/api/otros-bots.json', { cache: 'no-store' });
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

  return (
    <section className="mt-6">
      <div className="mb-2 flex flex-wrap items-baseline gap-3">
        <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-400">Otros bots</h2>
        <span className="text-xs text-slate-600">
          {d ? `actualizado ${fmtFecha(d.generado_at)}` : error ? `sin datos (${error})` : 'cargando…'}
        </span>
      </div>
      {d?.aclaracion && <p className="mb-3 text-xs leading-relaxed text-slate-500">{d.aclaracion}</p>}
      <div className="space-y-4">
        {(d?.bots || []).map((b) => {
          if (b.id === 'paper_ab') return <PaperAB key={b.id} bot={b} />;
          if (b.id === 'tendencia') return <Tendencia key={b.id} bot={b} />;
          if (b.id === 'sombra_volatiles') return <SombraVolatiles key={b.id} bot={b} />;
          return null;
        })}
      </div>
    </section>
  );
}
