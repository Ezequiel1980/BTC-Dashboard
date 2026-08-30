import { useEffect, useId, useRef, useState } from 'react';

/**
 * Tooltip para las explicaciones técnicas largas.
 *
 * Motivo (pedido de diseño 2026-08-30): el texto de "qué es MVRV-Z" ocupaba
 * más pantalla que el propio dato. La explicación no desaparece — se corre
 * acá, a un paso de distancia, para que la vista rápida quede en números.
 *
 * Se renderiza con position:fixed y coordenadas calculadas al abrir, en vez
 * de un absolute dentro de la card: las cards tienen overflow-hidden por las
 * barras de profundidad, y un tooltip absolute quedaría recortado.
 *
 * Accesible: se abre con hover Y con foco de teclado, y se cierra con Escape.
 */
export default function Tooltip({ children, content, maxWidth = 300 }) {
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState({ top: 0, left: 0 });
  const anchorRef = useRef(null);
  const id = useId();

  const place = () => {
    const el = anchorRef.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    // Se centra sobre el ancla y se clampea al viewport para que un tooltip
    // cerca del borde derecho no se salga de pantalla.
    const left = Math.min(
      Math.max(8, r.left + r.width / 2 - maxWidth / 2),
      window.innerWidth - maxWidth - 8
    );
    setPos({ top: r.bottom + 8, left });
  };

  useEffect(() => {
    if (!open) return;
    const onKey = (e) => e.key === 'Escape' && setOpen(false);
    // Si la página scrollea con el tooltip abierto, seguiría flotando en el
    // lugar viejo: se cierra en vez de recalcular en cada frame.
    const onScroll = () => setOpen(false);
    window.addEventListener('keydown', onKey);
    window.addEventListener('scroll', onScroll, true);
    return () => {
      window.removeEventListener('keydown', onKey);
      window.removeEventListener('scroll', onScroll, true);
    };
  }, [open]);

  if (!content) return children ?? null;

  const show = () => {
    place();
    setOpen(true);
  };

  return (
    <>
      <span
        ref={anchorRef}
        tabIndex={0}
        aria-describedby={open ? id : undefined}
        onMouseEnter={show}
        onMouseLeave={() => setOpen(false)}
        onFocus={show}
        onBlur={() => setOpen(false)}
        className="inline-flex cursor-help outline-none focus-visible:ring-1 focus-visible:ring-info rounded"
      >
        {children ?? <InfoIcon />}
      </span>
      {open && (
        <span
          id={id}
          role="tooltip"
          style={{ top: pos.top, left: pos.left, maxWidth }}
          className="fixed z-50 rounded-lg border border-line bg-surface-3 px-3 py-2 text-[11px] leading-relaxed text-dim shadow-xl pointer-events-none"
        >
          {content}
        </span>
      )}
    </>
  );
}

function InfoIcon() {
  return (
    <svg width="12" height="12" viewBox="0 0 16 16" fill="none" className="text-faint hover:text-dim transition-colors">
      <circle cx="8" cy="8" r="6.5" stroke="currentColor" strokeWidth="1.2" />
      <path d="M8 7v4" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
      <circle cx="8" cy="4.9" r=".85" fill="currentColor" />
    </svg>
  );
}
