import LtIcon from './LtIcon.jsx';

/**
 * Estado de una zona de datos: cargando, vacío o error (diseño: Estados.dc.html). Un solo lugar para esos tres casos,
 * en vez de un "Cargando…" distinto por pantalla.
 *
 *  - cargando: esqueleto con la forma del contenido (`filas` renglones). Se anuncia como "ocupado" a los lectores de pantalla.
 *  - vacio:    dice POR QUÉ no hay nada y qué falta, no un "sin datos" a secas.
 *  - error:    qué falló (`detalle`, p. ej. "HTTP 500"), desde cuándo si se sabe (`desde`, ISO) y, si se pasa
 *              `onReintentar`, un botón para reintentar. Es un `alert`: nunca se muestra un error como si fuera un vacío.
 *
 * `compacto` lo ajusta para ir dentro de una tarjeta o una celda (sin alto mínimo, alineado a la izquierda).
 * El dato desactualizado no es un estado de esta pieza: lo cubre <Frescura> con su propio aviso.
 */
export default function Estado({ tipo = 'vacio', titulo, texto, detalle, desde, onReintentar, compacto = false, filas = 3 }) {
  if (tipo === 'cargando') {
    return (
      <div className="lt-skel-grupo" role="status" aria-busy="true" aria-live="polite">
        <span className="lt-sr">{titulo || 'Cargando…'}</span>
        {Array.from({ length: Math.max(1, filas) }, (_, i) => <span key={i} className="lt-skel" aria-hidden="true" />)}
      </div>
    );
  }

  const esError = tipo === 'error';
  const ms = desde ? Date.parse(desde) : NaN;
  const hora = Number.isNaN(ms) ? null : new Date(ms).toLocaleTimeString('es-AR', { hour: '2-digit', minute: '2-digit' });

  return (
    <div
      className={`lt-state lt-entra${esError ? ' lt-state--error' : ''}${compacto ? ' lt-state--compacto' : ''}`}
      role={esError ? 'alert' : 'status'}
    >
      {!compacto && <span className="lt-state__icon"><LtIcon name={esError ? 'warn' : 'flask'} /></span>}
      {titulo && <p className="lt-state__title">{titulo}</p>}
      {texto && <p className="lt-state__text">{texto}</p>}
      {(detalle || hora) && (
        <p className="lt-state__code">{[detalle, hora && `desde las ${hora}`].filter(Boolean).join(' · ')}</p>
      )}
      {onReintentar && (
        <div className="lt-state__acciones">
          <button type="button" className="lt-btn lt-btn--sm" onClick={onReintentar}>Reintentar</button>
        </div>
      )}
    </div>
  );
}
