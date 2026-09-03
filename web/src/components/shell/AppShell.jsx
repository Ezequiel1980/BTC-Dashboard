import GlobalHeader from './GlobalHeader.jsx';
import Sidebar from './Sidebar.jsx';
import Icon from '../ui/Icon.jsx';
import { useDashboardFeed } from '../../hooks/useDashboardFeed.js';

/**
 * Layout de la aplicación: sidebar + header persistente + contenido fluido.
 *
 * Reemplaza el `max-w-[1700px]` centrado del App anterior. En un dashboard
 * de datos densos, el ancho fijo desperdicia pantalla justo donde más sirve
 * (heatmaps y books se leen mejor anchos); el límite de lectura cómoda se
 * aplica sólo a los bloques de texto, no al layout entero.
 */
export default function AppShell({ title, activeHref, children }) {
  // Acá y no en cada página: las alertas y las stats del header valen en las
  // cuatro secciones.
  useDashboardFeed();

  return (
    <div className="flex min-h-screen bg-base">
      <Sidebar activeHref={activeHref} />
      <div className="flex min-w-0 flex-1 flex-col">
        <GlobalHeader title={title} />
        <main className="min-w-0 flex-1 p-4">{children}</main>
      </div>
    </div>
  );
}

/** Card de sección: contenedor estándar de todo el producto. */
export function Card({ icon, title, actions, children, className = '', bodyClassName = '' }) {
  return (
    <section className={`rounded-xl border border-line bg-surface ${className}`}>
      {(title || actions) && (
        <div className="flex flex-wrap items-center gap-3 border-b border-line-soft px-5 py-3">
          {title && (
            <h2 className="flex items-center gap-1.5 font-display text-[12.5px] font-bold uppercase tracking-wider text-dim">
              {icon && <Icon name={icon} className="h-3.5 w-3.5 shrink-0 text-warn" />}
              {title}
            </h2>
          )}
          {actions && <div className="ml-auto flex items-center gap-2">{actions}</div>}
        </div>
      )}
      <div className={`p-5 ${bodyClassName}`}>{children}</div>
    </section>
  );
}
