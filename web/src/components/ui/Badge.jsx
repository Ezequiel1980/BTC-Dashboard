/**
 * Badge / pill semántico.
 *
 * Un único componente para TODOS los estados del producto (SUELO, TECHO,
 * RISK-OFF, HAWKISH, VIGENTE…). El color no se elige a mano en cada llamada:
 * se pasa la intención (`tone`) y el mapa de abajo decide, así el mismo
 * significado se ve igual en las cuatro secciones.
 */
const TONES = {
  bull: 'bg-bull-soft text-bull border-bull/35',
  bear: 'bg-bear-soft text-bear border-bear/35',
  warn: 'bg-warn-soft text-warn border-warn/35',
  info: 'bg-info-soft text-info border-info/35',
  muted: 'bg-dim/10 text-dim border-dim/25',
};

/** Estados de negocio -> tono. Centralizado para que "RISK-OFF" sea rojo en
 *  el informe, en el scorecard y en el header sin repetir el criterio. */
const STATUS_TONE = {
  'RISK-ON': 'bull',
  'RISK-OFF': 'bear',
  NEUTRAL: 'warn',
  INDETERMINADO: 'info',
  SUELO: 'bull',
  TECHO: 'bear',
  NEUTRO: 'muted',
  DOVISH: 'bull',
  HAWKISH: 'bear',
  VIGENTE: 'bull',
  'EN DUDA': 'warn',
  'SIN DATO': 'muted',
};

export function toneForStatus(status) {
  if (!status) return 'muted';
  const key = String(status).toUpperCase();
  if (STATUS_TONE[key]) return STATUS_TONE[key];
  if (key.includes('INVALID')) return 'bear';
  return 'muted';
}

export default function Badge({ children, tone = 'muted', size = 'sm', className = '' }) {
  const sizing = size === 'lg' ? 'text-sm px-4 py-1.5 font-display' : 'text-[10.5px] px-2.5 py-1';
  return (
    <span
      className={`inline-flex items-center rounded-full border font-bold tracking-wide leading-snug ${TONES[tone] ?? TONES.muted} ${sizing} ${className}`}
    >
      {children}
    </span>
  );
}

/** Badge que deriva su color del texto de estado, sin que el caller decida. */
export function StatusBadge({ status, size = 'sm', className = '' }) {
  return (
    <Badge tone={toneForStatus(status)} size={size} className={className}>
      {status ?? '—'}
    </Badge>
  );
}
