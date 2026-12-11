import Barra from '../graficos/Barra.jsx';
/**
 * Checklist de señales con barra de progreso de confirmación.
 *
 * Cada ítem se auto-evalúa contra el dato del día y muestra el valor que lo
 * decidió al lado — sin eso, un ítem apagado no distingue entre "la señal no
 * se cumple" y "no hay dato para evaluarla", que significan cosas muy
 * distintas. Filas finas (sin caja): el punto relleno marca "se cumple" y el
 * anillo hueco "no se cumple", así que no depende sólo del color.
 */
export default function SignalChecklist({ title, signals, tone = 'bull' }) {
  const active = signals.filter(([, on]) => on).length;
  const pct = (active / signals.length) * 100;
  const color = tone === 'bull' ? 'var(--pos)' : 'var(--neg)';

  return (
    <div>
      <div className="lt-senales__cab">
        <h4 className="lt-eyebrow" style={{ color }}>{title}</h4>
        <span className="lt-senales__n">{active} / {signals.length}</span>
      </div>

      <div className="lt-senales__barra">
        <Barra pct={pct} color={color} className="rounded-full" />
      </div>

      <div>
        {signals.map(([label, on, value]) => {
          const noData = value == null || value === undefined;
          return (
            <div key={label} className={`lt-senal${on ? ' lt-senal--on' : ''}`} style={{ '--senal': color }}>
              <span className="lt-senal__marca" aria-hidden="true" />
              <span>{label}{on && <span className="lt-sr"> (se cumple)</span>}</span>
              <span className={`lt-senal__valor${noData ? ' lt-senal__valor--sin' : ''}`}>
                {noData ? 'sin dato' : value}
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
}
