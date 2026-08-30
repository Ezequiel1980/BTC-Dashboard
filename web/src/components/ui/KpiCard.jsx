import Badge from './Badge.jsx';
import Sparkline from './Sparkline.jsx';
import Tooltip from './Tooltip.jsx';

/**
 * Tarjeta de métrica unificada.
 *
 * Reemplaza tres implementaciones distintas del mismo concepto: los `.kv`
 * del informe, los KPI del btc_cycle y las filas del panel de estrategia.
 *
 * Jerarquía visual deliberada, de más a menos peso:
 *   1. valor        (grande, display font)
 *   2. delta        (color semántico — es lo segundo que busca el ojo)
 *   3. badge/estado (categórico, no numérico)
 *   4. label        (chico, arriba, sólo para identificar)
 * La explicación técnica NO vive acá: va en `info`, detrás del ícono (?).
 */
export default function KpiCard({
  label,
  value,
  unit,
  /** Número: se formatea y colorea solo. String: se muestra tal cual, neutro. */
  delta,
  deltaSuffix = '',
  status,
  statusTone,
  spark,
  sparkTone = 'auto',
  info,
  /** Marca la card como "sin dato" en vez de mostrar un cero engañoso. */
  empty = false,
  onClick,
}) {
  const isNum = typeof delta === 'number' && Number.isFinite(delta);
  const deltaTone = isNum ? (delta > 0 ? 'text-bull' : delta < 0 ? 'text-bear' : 'text-faint') : 'text-faint';
  const deltaText = isNum ? `${delta >= 0 ? '+' : ''}${delta.toFixed(2)}%${deltaSuffix}` : delta;

  const Wrapper = onClick ? 'button' : 'div';

  return (
    <Wrapper
      onClick={onClick}
      className={`group relative flex flex-col rounded-xl border border-line-soft bg-surface-2 p-3.5 text-left transition-colors ${
        onClick ? 'hover:border-line hover:bg-surface-3 cursor-pointer' : ''
      }`}
    >
      <div className="mb-1.5 flex items-center gap-1.5">
        <span className="text-[9.5px] uppercase tracking-wider text-faint">{label}</span>
        {info && <Tooltip content={info} />}
      </div>

      {empty ? (
        <span className="font-display text-lg font-bold text-faint">—</span>
      ) : (
        <div className="flex items-end justify-between gap-2">
          <span className="tabular font-display text-[19px] font-bold leading-tight text-txt whitespace-nowrap">
            {value}
            {unit && <span className="ml-1 text-[10.5px] font-medium text-dim">{unit}</span>}
          </span>
          {spark && spark.length > 1 && <Sparkline data={spark} tone={sparkTone} className="shrink-0 opacity-80" />}
        </div>
      )}

      {(deltaText != null || status) && (
        <div className="mt-1.5 flex flex-wrap items-center gap-2">
          {deltaText != null && (
            <span className={`tabular text-[10.5px] font-semibold ${deltaTone}`}>{deltaText}</span>
          )}
          {status && (
            <Badge tone={statusTone} size="sm">
              {status}
            </Badge>
          )}
        </div>
      )}
    </Wrapper>
  );
}

/** Grid responsivo estándar para KPIs. auto-fit: 2 col en mobile, hasta 4-5 en desktop. */
export function KpiGrid({ children, min = 150 }) {
  return (
    <div className="grid gap-2.5" style={{ gridTemplateColumns: `repeat(auto-fit, minmax(${min}px, 1fr))` }}>
      {children}
    </div>
  );
}
