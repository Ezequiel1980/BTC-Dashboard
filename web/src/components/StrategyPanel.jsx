import { useState } from 'react';
import { usePaperTrades } from '../hooks/usePaperTrades.js';
import Icon from './ui/Icon.jsx';
import Badge from './ui/Badge.jsx';

/**
 * StrategyPanel — visibilidad de las dos capas que miden si el mapa tiene
 * edge de verdad, no sólo se ve interesante:
 *
 *   Scorecard: "¿los barridos de niveles mayores revirtieron?" — rolling de
 *   las últimas 50 evaluaciones, publicado por collector.py.
 *
 *   Paper trading: los setups A/B corriendo con stops y targets reales
 *   (sin capital, en R), publicado por signal_tracker.py.
 *
 * Ambos arrancan en n=0 el día que se prendieron — necesitan tiempo real
 * corriendo para decir algo. Este panel está diseñado para verse honesto en
 * ese estado, no para simular actividad que todavía no existe.
 */

const fmtPct = (x) => (x === null || x === undefined ? '—' : `${(x * 100).toFixed(0)}%`);
const fmtR = (x) => (x === null || x === undefined ? '—' : `${x >= 0 ? '+' : ''}${x.toFixed(2)}R`);
const fmtUsd = (n) => n.toLocaleString('en-US', { maximumFractionDigits: 2 });

const SETUP_LABEL = { A: 'A · Deriva al imán', B: 'B · Reversión post-barrido' };

/**
 * Badge de evidencia de una señal. Las tres categorías salen de
 * signal_scorecard.py y la diferencia entre las dos primeras es la que más
 * cuesta aceptar: "sin evidencia" NO significa que la señal falle, significa
 * que la muestra no alcanza para decir nada. Mezclarlas sería tan erróneo
 * como celebrar un acierto sin tasa base.
 */
const VEREDICTOS = {
  edge_probable: { label: 'EDGE PROBABLE', tone: 'bull' },
  sin_edge: { label: 'SIN EDGE', tone: 'bear' },
  sin_evidencia: { label: 'SIN EVIDENCIA', tone: 'muted' },
};

function BadgeVeredicto({ veredicto }) {
  if (!veredicto) return null;
  const v = VEREDICTOS[veredicto.veredicto] ?? VEREDICTOS.sin_evidencia;
  return (
    <span
      className="inline-flex items-center gap-1.5"
      title={`${veredicto.motivo} · n=${veredicto.n} (efectivo ${veredicto.n_efectivo})`}
    >
      <Badge tone={v.tone}>{v.label}</Badge>
      {veredicto.p_valor != null && (
        <span className="text-[10px] text-faint">p={veredicto.p_valor}</span>
      )}
    </span>
  );
}

export default function StrategyPanel({ scorecard, veredicto, cascade, concentrationZones, currentPrice }) {
  const { data: paper, missing } = usePaperTrades();

  // El simulador de cascadas está DETRÁS de un toggle hasta que esté
  // calibrado. Su modelo de impacto (cuánto mueve el precio un volumen
  // liquidado) no se validó contra nada: hoy reporta "profundidad 1 nivel,
  // alcance 0,02%" de forma casi constante, lo que no es una lectura sino un
  // número. Mostrarlo al mismo nivel que el scorecard le daba una autoridad
  // que todavía no se ganó.
  const [verCascadas, setVerCascadas] = useState(false);

  return (
    <>
      <SqueezeAlertBanner zones={concentrationZones} currentPrice={currentPrice} />
      <div className={`mt-4 grid grid-cols-1 gap-4 ${verCascadas ? 'lg:grid-cols-3' : 'lg:grid-cols-2'}`}>
        <ScorecardCard scorecard={scorecard} veredicto={veredicto} />
        <PaperTradingCard paper={paper} missing={missing} />
        {verCascadas && <CascadeCard cascade={cascade} />}
      </div>

      <button
        onClick={() => setVerCascadas((v) => !v)}
        className="mt-2 rounded border border-line px-2.5 py-1 text-[11px] text-gray-500 transition-colors hover:text-gray-300"
      >
        {verCascadas ? 'Ocultar' : 'Mostrar'} simulador de cascadas
        <span className="ml-1.5 rounded bg-warn/15 px-1 py-0.5 text-[9px] uppercase tracking-wide text-warn">
          experimental
        </span>
      </button>

      <TradeDetailCard paper={paper} />
    </>
  );
}

/**
 * Alerta de "dónde se amontonan niveles de distinto apalancamiento" — la
 * pregunta que el usuario pidió explícitamente que el dashboard conteste
 * sola, sin tener que pedirla cada vez. Distinta del simulador de cascada:
 * esa pregunta "¿el impacto de un nivel alcanza al siguiente?" (con un
 * coeficiente de la literatura, sin calibrar); esto sólo mide densidad
 * geométrica de niveles, sin ningún modelo de impacto de por medio.
 *
 * Sólo se muestra una zona por lado si mezcla 2+ apalancamientos — una sola
 * pila del mismo apalancamiento no es "concentración", es un pool más.
 */
function SqueezeAlertBanner({ zones, currentPrice }) {
  const up = zones?.up?.[0];
  const down = zones?.down?.[0];
  const showUp = up && up.leverages.length >= 2;
  const showDown = down && down.leverages.length >= 2;

  if (!showUp && !showDown) return null;

  return (
    <div className="mt-4 space-y-2">
      {showUp && (
        <ZoneAlert
          label="Posible short squeeze"
          color="#26a69a"
          zone={up}
          currentPrice={currentPrice}
        />
      )}
      {showDown && (
        <ZoneAlert
          label="Posible liquidación de longs"
          color="#ef5350"
          zone={down}
          currentPrice={currentPrice}
        />
      )}
      <p className="text-[10px] text-gray-600">
        Zona con 2+ apalancamientos apilados a menos de {(0.015 * 100).toFixed(1)}% entre sí.
        Son pools proyectados, no posiciones confirmadas — el scorecard de abajo mide si el
        precio de verdad gravita hacia estos niveles.
      </p>
    </div>
  );
}

function ZoneAlert({ label, color, zone, currentPrice }) {
  const rangeTxt = `$${fmtUsd(zone.price_low)}–$${fmtUsd(zone.price_high)}`;
  return (
    <div
      className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded border px-3 py-2 text-xs"
      style={{ borderColor: `${color}55`, backgroundColor: `${color}14` }}
    >
      <span className="inline-flex items-center gap-1 font-semibold" style={{ color }}>
        <Icon name="warning" className="h-3.5 w-3.5" /> {label}
      </span>
      <span className="font-mono text-gray-200">{rangeTxt}</span>
      <span className="text-gray-500">
        ({zone.distance_pct >= 0 ? '+' : ''}
        {zone.distance_pct.toFixed(1)}%)
      </span>
      <span className="text-gray-400">
        {fmtBtc(zone.total_volume)} BTC en {zone.leverages.length} apalancamientos
        <span className="text-gray-600"> ({zone.leverages.join(', ')})</span>
      </span>
    </div>
  );
}

function Metric({ label, value, hint, color }) {
  return (
    <div>
      <div className="text-[10px] uppercase tracking-wider text-gray-600">{label}</div>
      <div className="font-mono text-lg font-semibold tabular-nums" style={{ color: color ?? '#d1d5db' }}>
        {value}
      </div>
      {hint && <div className="text-[10px] text-gray-600">{hint}</div>}
    </div>
  );
}

/**
 * El hit rate solo no dice nada: hay que leerlo contra la tasa base del
 * mismo mercado. El criterio es una carrera (¿la reversión llegó antes que
 * el movimiento en contra?), y su tasa base no es 50% — la carrera tiene tres
 * resultados, porque puede no llegar ninguna de las dos dentro del horizonte.
 * El collector la mide sobre el histórico y la publica en base_rate.
 */
function ScorecardCard({ scorecard, veredicto }) {
  const n = scorecard?.n ?? 0;
  const hitRate = scorecard?.hit_rate ?? null;
  const pending = scorecard?.pending ?? 0;
  const base = scorecard?.base_rate ?? null;
  const nMajor = scorecard?.n_major ?? 0;
  const hitMajor = scorecard?.hit_rate_major ?? null;
  // Comparar hit rate contra tasa base ya no alcanza para afirmar nada: eso
  // ignora que los eventos del mismo día no son independientes. El veredicto
  // viene calculado del backend con el n efectivo y el p-valor.
  const hasEdge = veredicto
    ? veredicto.veredicto === 'edge_probable'
    : hitRate !== null && base !== null
      ? hitRate > base
      : null;

  return (
    <div className="rounded border border-[#272b38] bg-[#12141c] p-3">
      {veredicto && (
        <div className="mb-2 flex flex-wrap items-center gap-2">
          <BadgeVeredicto veredicto={veredicto} />
          <span className="text-[10px] text-faint">
            {veredicto.n} eventos en {veredicto.n_efectivo} observaciones independientes
          </span>
        </div>
      )}
      <div className="flex items-baseline justify-between">
        <h2 className="text-[11px] font-semibold uppercase tracking-wider text-gray-500">
          Scorecard: ¿los barridos revierten?
        </h2>
        <span className="text-[10px] text-gray-600">rolling últimos 400</span>
      </div>

      <div className="mt-3 grid grid-cols-4 gap-3">
        <Metric label="Resueltos" value={n} />
        <Metric
          label="Acierto"
          value={fmtPct(hitRate)}
          color={hasEdge === null ? undefined : hasEdge ? '#26a69a' : '#ef5350'}
        />
        <Metric label="Sin señal" value={fmtPct(base)} hint="tasa base" />
        <Metric label="Observando" value={pending} />
      </div>

      {n === 0 ? (
        <p className="mt-3 text-xs text-gray-600">
          Sin evaluaciones resueltas todavía — cada barrido tarda 24h en juzgarse.
          Se observan todos los cruces (con su percentil de volumen); Setup B sigue
          operando sólo los mayores.
        </p>
      ) : (
        <p className="mt-3 text-[10px] text-gray-600">
          Acierto = la reversión de {fmtPct(scorecard?.target)} llegó <em>antes</em> que el
          movimiento en contra. Sólo hay señal si supera a la tasa base, que es lo que
          da el mismo mercado sin mirar el mapa.
          {nMajor > 0 && (
            <>
              {' '}Niveles mayores (P80+, los que opera Setup B): {nMajor} resueltos,
              acierto {fmtPct(hitMajor)}.
            </>
          )}
        </p>
      )}
    </div>
  );
}

/**
 * Cascada: si se barre el pool más cercano en una dirección, ¿el impacto de
 * ese volumen alcanza al siguiente? Modelo de impacto de raíz cuadrada
 * (Kyle/Almgren-Chriss) — el estándar cuando no hay order book profundo
 * real, que Binance no expone más allá de ±0.4% del precio.
 */
const fmtBtc = (n) => n.toLocaleString('en-US', { maximumFractionDigits: 1 });

function CascadeSide({ label, color, data }) {
  if (!data) {
    return (
      <div>
        <div className="text-[10px] uppercase tracking-wider text-gray-600">{label}</div>
        <div className="text-xs text-gray-600">sin volatilidad/volumen suficiente</div>
      </div>
    );
  }

  const chain = data.depth > 1;

  return (
    <div>
      <div className="flex items-baseline justify-between">
        <span className="text-[10px] uppercase tracking-wider text-gray-600">{label}</span>
        <span className="font-mono text-xs tabular-nums" style={{ color }}>
          {data.depth === 0 ? 'sin niveles' : `${data.depth} nivel${data.depth > 1 ? 'es' : ''}`}
        </span>
      </div>
      {data.depth > 0 && (
        <div className="mt-0.5 text-[11px] text-gray-500">
          {fmtBtc(data.cumulative_volume)} BTC · alcance {(data.reach_pct * 100).toFixed(2)}%
          {chain && <span style={{ color }}> · en cadena</span>}
        </div>
      )}
    </div>
  );
}

function CascadeCard({ cascade }) {
  return (
    <div className="rounded border border-[#272b38] bg-[#12141c] p-3">
      <div className="flex items-baseline justify-between">
        <h2 className="text-[11px] font-semibold uppercase tracking-wider text-gray-500">
          Simulador de cascadas
        </h2>
        <span className="text-[10px] text-gray-600">sin calibrar</span>
      </div>

      <div className="mt-3 space-y-3">
        <CascadeSide label="Hacia arriba (shorts)" color="#26a69a" data={cascade?.up} />
        <CascadeSide label="Hacia abajo (longs)" color="#ef5350" data={cascade?.down} />
      </div>

      <p className="mt-3 text-[10px] text-gray-600">
        "En cadena" = barrer el primer nivel movería el precio lo suficiente
        para alcanzar al siguiente. El coeficiente de impacto es de la
        literatura, no está calibrado contra este mercado — es una primera
        aproximación.
      </p>
    </div>
  );
}

function PaperTradingCard({ paper, missing }) {
  if (missing) {
    return (
      <div className="rounded border border-[#272b38] bg-[#12141c] p-3">
        <h2 className="text-[11px] font-semibold uppercase tracking-wider text-gray-500">
          Paper trading (setups A/B)
        </h2>
        <p className="mt-3 text-xs text-gray-600">
          Todavía no corrió signal_tracker.py en el servidor.
        </p>
      </div>
    );
  }

  if (!paper) {
    return (
      <div className="rounded border border-[#272b38] bg-[#12141c] p-3">
        <h2 className="text-[11px] font-semibold uppercase tracking-wider text-gray-500">
          Paper trading (setups A/B)
        </h2>
        <p className="mt-3 text-xs text-gray-600">Cargando…</p>
      </div>
    );
  }

  const s = paper.stats;
  const open = Object.entries(paper.open || {});
  const recent = (paper.recent_closed || []).slice(-6).reverse();

  return (
    <div className="rounded border border-[#272b38] bg-[#12141c] p-3">
      <h2 className="text-[11px] font-semibold uppercase tracking-wider text-gray-500">
        Paper trading (setups A/B)
      </h2>

      <div className="mt-3 grid grid-cols-4 gap-3">
        <Metric label="Trades" value={s.n} />
        <Metric
          label="Acierto"
          value={fmtPct(s.win_rate)}
          color={s.win_rate === null ? undefined : s.win_rate >= 0.5 ? '#26a69a' : '#ef5350'}
        />
        <Metric
          label="Expectativa"
          value={fmtR(s.expectancy_r)}
          color={s.expectancy_r === null ? undefined : s.expectancy_r >= 0 ? '#26a69a' : '#ef5350'}
        />
        <Metric label="Drawdown máx" value={s.max_drawdown_r != null ? `${s.max_drawdown_r.toFixed(2)}R` : '—'} />
      </div>

      {open.length > 0 && (
        <div className="mt-3 flex gap-1.5">
          {open.map(([key, t]) => (
            <span
              key={key}
              className="rounded border px-2 py-0.5 text-[10px]"
              style={{
                color: t.direction === 'long' ? '#26a69a' : '#ef5350',
                borderColor: t.direction === 'long' ? '#26a69a55' : '#ef535055',
              }}
            >
              {SETUP_LABEL[t.setup]} · {t.direction} @ ${fmtUsd(t.entry_price)}
            </span>
          ))}
        </div>
      )}

      {s.n === 0 ? (
        <p className="mt-3 text-xs text-gray-600">
          Sin trades cerrados todavía. Setup A necesita desbalance fuerte + pool mayor cerca;
          Setup B necesita un barrido confirmado. Puede tardar en aparecer la primera señal.
        </p>
      ) : (
        <div className="mt-3 space-y-1">
          {recent.map((t, i) => (
            <div key={i} className="flex justify-between font-mono text-xs tabular-nums">
              <span className="text-gray-500">
                {SETUP_LABEL[t.setup]?.slice(0, 1)} · {t.direction} · {t.exit_reason}
              </span>
              <span style={{ color: t.r_multiple >= 0 ? '#26a69a' : '#ef5350' }}>
                {fmtR(t.r_multiple)}
              </span>
            </div>
          ))}
        </div>
      )}

      <p className="mt-3 text-[10px] text-gray-600">
        Detalle de precios y motivo de cada trade, más abajo.
      </p>
    </div>
  );
}

const fmtPctSigned = (x) => (x == null ? '—' : `${x >= 0 ? '+' : ''}${(x * 100).toFixed(0)}%`);

/**
 * Ratio riesgo/beneficio a partir de precios crudos — no viene calculado en
 * el JSON, sólo entry/stop/target(s). Setup A tiene un target único; Setup B
 * sale en dos partes (T1 cierra la mitad, T2 el resto), así que se muestran
 * los dos ratios en vez de promediarlos, que ocultaría cuál de las dos
 * salidas sostiene la mayor parte de la expectativa.
 */
function riskRewardText(t) {
  const risk = Math.abs(t.entry_price - t.stop);
  if (!risk) return null;
  if (t.target != null) {
    return `1:${(Math.abs(t.target - t.entry_price) / risk).toFixed(1)}`;
  }
  const parts = [];
  if (t.t1 != null) parts.push(`T1 1:${(Math.abs(t.t1 - t.entry_price) / risk).toFixed(1)}`);
  if (t.t2 != null) parts.push(`T2 1:${(Math.abs(t.t2 - t.entry_price) / risk).toFixed(1)}`);
  return parts.length ? parts.join(' · ') : null;
}

/**
 * Por qué se abrió el trade — traduce el `context` crudo que guarda
 * signal_tracker.py (pensado para depurar la estrategia, no para leerse) a
 * una frase. Sin esto, un trade abierto es un número sin motivo visible.
 */
function explainTrade(t) {
  const c = t.context || {};
  if (t.setup === 'A') {
    const dirWord = t.direction === 'long' ? 'alcista' : 'bajista';
    return (
      `Desbalance ${dirWord} (I ${fmtPctSigned(c.I)}) confirmado por el imán de liquidez ` +
      `(${fmtPctSigned(c.magnet_score)}) → apunta al pool en $${fmtUsd(c.pool_price)}.`
    );
  }
  if (t.setup === 'B') {
    const lev = c.leverage != null ? `x${c.leverage} ` : '';
    return (
      `Barrido del nivel ${lev}en $${fmtUsd(c.liq_price)} (mecha a $${fmtUsd(c.sweep_extreme)}) ` +
      `con cierre de vuelta del lado original → apuesta a reversión post-liquidación.`
    );
  }
  return null;
}

/**
 * Ancho completo a propósito: la lista compacta de PaperTradingCard ya dice
 * si ganó o perdió en R, pero no cabe explicar el motivo al lado sin quedar
 * amontonado (ver captura del usuario, quedó "desprolijo" apretado en la
 * columna de un tercio). Acá cada trade tiene todo el ancho de la página
 * para sus precios y su frase de motivo.
 */
function TradeDetailCard({ paper }) {
  if (!paper) return null;

  const open = Object.values(paper.open || {}).map((t) => ({ ...t, _open: true }));
  const closed = [...(paper.recent_closed || [])].reverse();
  const trades = [...open, ...closed];
  if (trades.length === 0) return null;

  return (
    <div className="mt-4 rounded border border-[#272b38] bg-[#12141c] p-3">
      <div className="flex items-baseline justify-between">
        <h2 className="text-[11px] font-semibold uppercase tracking-wider text-gray-500">
          Trades explicados
        </h2>
        <span className="text-[10px] text-gray-600">precios, R:R y motivo de cada señal</span>
      </div>
      <div className="mt-2 divide-y divide-[#1c1f29]">
        {trades.map((t, i) => (
          <TradeDetailRow key={i} t={t} />
        ))}
      </div>
    </div>
  );
}

/**
 * Precios crudos de la operación — lo que el resumen en R oculta. Setup A usa
 * un target único; Setup B usa t1/t2 (salida parcial) y no siempre llegó a
 * fijar t1_hit, así que se muestra igual sin asumir que se tocó.
 */
function TradeDetailRow({ t }) {
  const color = t.direction === 'long' ? '#26a69a' : '#ef5350';
  const rr = riskRewardText(t);
  const why = explainTrade(t);

  return (
    <div className="py-2 first:pt-0 last:pb-0">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3">
        <span className="font-mono text-xs" style={{ color }}>
          {SETUP_LABEL[t.setup]} · {t.direction} · {t._open ? 'abierto' : t.exit_reason}
        </span>
        {!t._open && (
          <span
            className="font-mono text-xs tabular-nums"
            style={{ color: t.r_multiple >= 0 ? '#26a69a' : '#ef5350' }}
          >
            {fmtR(t.r_multiple)}
          </span>
        )}
      </div>

      <div className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-0.5 font-mono text-[11px] text-gray-500">
        <span>
          entrada <span className="text-gray-300">${fmtUsd(t.entry_price)}</span>
        </span>
        <span>
          stop <span className="text-gray-300">${fmtUsd(t.stop)}</span>
        </span>
        {t.target != null && (
          <span>
            target <span className="text-gray-300">${fmtUsd(t.target)}</span>
          </span>
        )}
        {t.t1 != null && (
          <span>
            t1 <span className="text-gray-300">${fmtUsd(t.t1)}</span>
            {t.t1_hit ? ' ✓' : ''}
          </span>
        )}
        {t.t2 != null && (
          <span>
            t2 <span className="text-gray-300">${fmtUsd(t.t2)}</span>
          </span>
        )}
        {t.exit_price != null && (
          <span>
            exit <span className="text-gray-300">${fmtUsd(t.exit_price)}</span>
          </span>
        )}
        {rr && (
          <span>
            R:R <span className="text-gray-300">{rr}</span>
          </span>
        )}
      </div>

      {why && <div className="mt-1 text-[11px] italic leading-snug text-gray-500">{why}</div>}
    </div>
  );
}
