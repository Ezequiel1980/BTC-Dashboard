import { useEffect, useState } from 'react';
import AppShell from '../components/shell/AppShell.jsx';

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

function Etiqueta({ children, tono = 'neutro' }) {
  const tonos = {
    ok: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
    alerta: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
    malo: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
    neutro: 'bg-white/5 text-slate-300 border-white/10',
  };
  return (
    <span className={`inline-flex items-center rounded border px-2 py-0.5 text-xs font-medium ${tonos[tono]}`}>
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

  const filas = ['V1', 'V2', 'V3', 'V4'].map((k) => [k, v.variantes?.[k] || {}]);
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

export default function BotPage() {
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

  return (
    <AppShell activeHref="/bot/">
      <div className="mx-auto max-w-5xl space-y-4 p-4 sm:p-6">
        <header className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-xl font-semibold text-slate-100">LIQ-Bot</h1>
            <p className="text-xs text-slate-500">
              actualizado {d.generado_at || '—'}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {d.frenado
              ? <Etiqueta tono="malo">FRENADO</Etiqueta>
              : <Etiqueta tono="ok">OPERANDO</Etiqueta>}
            <Etiqueta tono={enDemo ? 'alerta' : 'malo'}>
              {enDemo ? `DEMO (${d.entorno})` : 'MAINNET'}
            </Etiqueta>
            {Object.entries(d.modos || {}).map(([s, m]) => (
              <Etiqueta key={s} tono={m === 'LIVE' ? 'alerta' : 'neutro'}>
                Setup {s}: {m}
              </Etiqueta>
            ))}
          </div>
        </header>

        {d.frenado && (
          <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-4">
            <p className="text-sm font-medium text-rose-200">
              El bot está frenado desde {d.desde}
            </p>
            <p className="mt-1 text-sm text-rose-100/80">{d.motivo_freno}</p>
            <p className="mt-2 text-xs text-rose-200/60">
              No se reanuda solo. Se levanta a mano, desde la VM, con{' '}
              <code className="rounded bg-black/30 px-1">
                correr_bot.sh reanudar
              </code>{' '}
              — después de revisar qué lo disparó.
            </p>
          </div>
        )}

        <div className="grid gap-4 sm:grid-cols-3">
          <Tarjeta titulo="Resultado en R">
            <div className="flex items-baseline gap-4">
              <div>
                <p className="text-2xl font-semibold text-slate-100">
                  {(d.r_hoy ?? 0) >= 0 ? '+' : ''}{(d.r_hoy ?? 0).toFixed(2)}R
                </p>
                <p className="text-xs text-slate-500">hoy</p>
              </div>
              <div>
                <p className="text-lg text-slate-300">
                  {(d.r_semana ?? 0) >= 0 ? '+' : ''}{(d.r_semana ?? 0).toFixed(2)}R
                </p>
                <p className="text-xs text-slate-500">7 días</p>
              </div>
            </div>
          </Tarjeta>

          <Tarjeta titulo="Capital del bot">
            {d.capital?.ok === false ? (
              <p className="text-sm text-amber-300">
                no se pudo leer: {d.capital.motivo}
              </p>
            ) : (
              <>
                <p className="text-2xl font-semibold text-slate-100">
                  {fmtUsd(d.capital?.capital_bot)}
                </p>
                <ul className="mt-1 space-y-0.5 text-xs text-slate-500">
                  <li>
                    equity total {fmtUsd(d.capital?.equity_total)} ·{' '}
                    {((d.capital?.capital_pct ?? 0) * 100).toFixed(0)}% al bot
                  </li>
                  <li>
                    margen por trade {fmtUsd(d.capital?.margen_por_trade)} (
                    {((d.capital?.margen_pct ?? 0) * 100).toFixed(0)}%) ·
                    nocional {fmtUsd(d.capital?.nocional_por_trade)} a{' '}
                    {d.capital?.apalancamiento}x
                  </li>
                </ul>
              </>
            )}
          </Tarjeta>

          <Tarjeta titulo="Frenos vigentes">
            <ul className="space-y-0.5 text-xs text-slate-400">
              <li className="text-slate-300">pausa (se levanta sola):</li>
              <li className="pl-2">
                diaria {d.topes?.pausa_pct?.diaria_pct}% · semanal{' '}
                {d.topes?.pausa_pct?.semanal_pct}% · drawdown{' '}
                {d.topes?.pausa_pct?.drawdown_pct}%
              </li>
              <li className="pt-1 text-slate-300">freno (manual):</li>
              <li className="pl-2">
                {d.topes?.freno_r?.diario_r}R día · {d.topes?.freno_r?.semanal_r}R
                semana · feed {(d.topes?.freno_r?.feed_seg ?? 0) / 60} min ·{' '}
                {d.topes?.freno_r?.errores} errores
              </li>
            </ul>
          </Tarjeta>
        </div>

        <Tarjeta
          titulo={`Posiciones abiertas (${(d.abiertos || []).length})`}
          nota="Los precios de entrada y los ids de orden no se publican acá: esta página es pública para cualquiera que llegue al dashboard."
        >
          {(d.abiertos || []).length === 0 ? (
            <p className="text-sm text-slate-500">Nada abierto.</p>
          ) : (
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-xs uppercase text-slate-500">
                  <th className="pb-2">Símbolo</th>
                  <th className="pb-2">Setup</th>
                  <th className="pb-2">Lado</th>
                  <th className="pb-2">Modo</th>
                  <th className="pb-2">R:R</th>
                  <th className="pb-2">Desde</th>
                </tr>
              </thead>
              <tbody className="text-slate-300">
                {d.abiertos.map((p, i) => (
                  <tr key={i} className="border-t border-white/5">
                    <td className="py-1.5 font-medium">{p.symbol}</td>
                    <td className="py-1.5">{p.setup}</td>
                    <td className="py-1.5">
                      <Etiqueta tono={p.side === 'long' ? 'ok' : 'malo'}>
                        {p.side === 'long' ? 'LONG' : 'SHORT'}
                      </Etiqueta>
                    </td>
                    <td className="py-1.5 text-slate-400">{p.modo}</td>
                    <td className="py-1.5">{p.rr_planeado?.toFixed(2) ?? '—'}</td>
                    <td className="py-1.5 text-xs text-slate-500">{p.abierto_at}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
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
          nota="El mapa del terminal sigue mostrando los 25 símbolos; el bot sólo opera estos doce. CALENTANDO = menos de 7 días de interés abierto medido, así que sus niveles vienen de la zona estimada por volumen. La profundidad se exige contra el nocional real del trade, por eso el requisito cambia cuando cambia el capital."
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
                      <span className="text-xs text-slate-400">p={v.p_valor}</span>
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
