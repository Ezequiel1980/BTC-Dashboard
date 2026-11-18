import { useEffect, useState } from 'react';

/**
 * Hora de la última lectura de una fuente, con aviso de dato desactualizado (diseño: Estados.dc.html).
 * `iso`: instante de la lectura. `cadaMin`: cada cuánto la actualiza su fuente. Umbral de "desactualizado" = 2 × cadaMin.
 */
export default function Frescura({ iso, cadaMin, etiqueta = 'actualizado' }) {
  const [ahora, setAhora] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(() => setAhora(Date.now()), 30_000);
    return () => clearInterval(t);
  }, []);

  const ms = iso ? Date.parse(iso) : NaN;
  if (Number.isNaN(ms)) return <span className="lt-meta-time">{etiqueta} —</span>;

  const min = Math.max(0, Math.floor((ahora - ms) / 60_000));
  const viejo = min > 2 * cadaMin;
  const hora = new Date(ms).toLocaleTimeString('es-AR', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
  const hace = min < 1 ? 'hace menos de 1 min' : `hace ${min} min`;

  return (
    <span className={viejo ? 'lt-stale' : 'lt-meta-time'} title={`la fuente se actualiza cada ${cadaMin} min`}>
      {viejo && <span aria-hidden="true">◷</span>}
      {viejo ? 'Desactualizado · ' : ''}
      {etiqueta} {hora} · {hace}
    </span>
  );
}
