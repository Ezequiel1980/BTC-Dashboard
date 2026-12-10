import Barra from '../graficos/Barra.jsx';
/**
 * Checklist de señales con barra de progreso de confirmación.
 *
 * Cada ítem se auto-evalúa contra el dato del día y muestra el valor que lo
 * decidió al lado — sin eso, un ítem apagado no distingue entre "la señal no
 * se cumple" y "no hay dato para evaluarla", que significan cosas muy
 * distintas.
 */
export default function SignalChecklist({ title, signals, tone = 'bull' }) {
  const active = signals.filter(([, on]) => on).length;
  const pct = (active / signals.length) * 100;
  const color = tone === 'bull' ? 'var(--color-bull)' : 'var(--color-bear)';

  return (
    <div>
      <div className="mb-1.5 flex items-baseline justify-between">
        <h3 className="font-display text-[length:var(--fs-2xs)] font-bold uppercase tracking-wider" style={{ color }}>
          {title}
        </h3>
        <span className="tabular text-[length:var(--fs-2xs)] font-semibold text-dim">
          {active} / {signals.length}
        </span>
      </div>

      <div className="mb-3 h-1.5 overflow-hidden rounded-full bg-surface-3">
        <Barra pct={pct} color={color} className="rounded-full" />
      </div>

      <div className="space-y-1">
        {signals.map(([label, on, value]) => {
          const noData = value == null || value === undefined;
          return (
            <div
              key={label}
              className={`flex items-center gap-2 rounded-md px-2 py-1.5 text-[length:var(--fs-2xs)] transition-colors ${
                on ? 'bg-surface-3' : ''
              }`}
            >
              <span
                className="h-1.5 w-1.5 shrink-0 rounded-full"
                style={{ background: on ? color : 'var(--color-faint)', opacity: on ? 1 : 0.4 }}
              />
              <span className={on ? 'text-txt' : 'text-dim'}>{label}</span>
              <span className={`tabular ml-auto text-[length:var(--fs-2xs)] ${noData ? 'italic text-faint' : 'text-faint'}`}>
                {noData ? 'sin dato' : value}
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
}
