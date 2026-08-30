import { useMarketStore } from '../../store/marketStore.js';
import Badge from '../ui/Badge.jsx';

const fmtUsd = (n, d = 0) =>
  n == null ? '—' : n.toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });

/**
 * Header global persistente.
 *
 * Cada componente de acá se suscribe a UN campo del store con su propio
 * selector. Es intencional y no una molestia: el precio cambia varias veces
 * por segundo, y si el header leyera el store entero, cada tick repintaría
 * también volumen, dominancia y el bloque de alertas — que casi nunca cambian.
 */
export default function GlobalHeader({ title }) {
  const toggleSidebar = useMarketStore((s) => s.toggleSidebar);

  return (
    <header className="sticky top-0 z-30 border-b border-line bg-surface/95 backdrop-blur">
      <div className="flex items-center gap-4 px-4 py-2.5">
        <button
          onClick={toggleSidebar}
          aria-label="Alternar barra lateral"
          className="rounded-md border border-line p-1.5 text-dim transition-colors hover:bg-surface-3 hover:text-txt"
        >
          <svg width="15" height="15" viewBox="0 0 16 16" fill="none">
            <path d="M2 4h12M2 8h12M2 12h12" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
          </svg>
        </button>

        <h1 className="font-display text-sm font-bold tracking-wide text-txt">{title}</h1>

        {/* Estado de mercado: siempre visible, en cualquier página. */}
        <div className="ml-auto flex items-center gap-4 overflow-x-auto">
          <LivePrice />
          <Chg24h />
          <Volume24h />
          <Dominance />
          <ConnectionDot />
        </div>
      </div>

      <AlertBar />
    </header>
  );
}

/** Precio en vivo. Se pinta del color del último tick y vuelve a neutro solo. */
function LivePrice() {
  const price = useMarketStore((s) => s.price);
  const tick = useMarketStore((s) => s.tick);
  const color = tick > 0 ? 'text-bull' : tick < 0 ? 'text-bear' : 'text-txt';
  return (
    <div className="flex items-baseline gap-1.5">
      <span className="text-[9.5px] uppercase tracking-wider text-faint">BTC</span>
      <span className={`tabular font-display text-[15px] font-bold transition-colors duration-300 ${color}`}>
        ${fmtUsd(price)}
      </span>
    </div>
  );
}

/**
 * Contenedor de estadística. Recibe el valor YA resuelto, nunca un selector.
 *
 * Antes esto tomaba un `render` y lo usaba como selector de zustand. Era un
 * bug fatal: el selector devolvía un elemento JSX nuevo en cada llamada, y
 * zustand compara con Object.is — nunca daba igual, así que re-renderizaba
 * en loop infinito y la app quedaba en pantalla en blanco.
 *
 * Regla: un selector devuelve SIEMPRE un primitivo (o algo estable). El JSX
 * se arma afuera, con el valor ya seleccionado.
 */
function Stat({ label, children }) {
  return (
    <div className="hidden items-baseline gap-1.5 sm:flex">
      <span className="text-[9.5px] uppercase tracking-wider text-faint">{label}</span>
      <span className="text-xs font-semibold">{children}</span>
    </div>
  );
}

function Chg24h() {
  const value = useMarketStore((s) => s.chg24h); // primitivo: comparación estable
  return (
    <Stat label="24h">
      {value == null ? (
        <span className="text-dim">—</span>
      ) : (
        <span className={`tabular ${value > 0 ? 'text-bull' : value < 0 ? 'text-bear' : 'text-dim'}`}>
          {value >= 0 ? '+' : ''}
          {value.toFixed(2)}%
        </span>
      )}
    </Stat>
  );
}

function Volume24h() {
  const volume = useMarketStore((s) => s.volume24h);
  return (
    <Stat label="Vol 24h">
      <span className="tabular text-dim">${fmtUsd(volume != null ? volume / 1e9 : null, 1)}B</span>
    </Stat>
  );
}

function Dominance() {
  const dominance = useMarketStore((s) => s.dominance);
  return (
    <Stat label="Dom">
      <span className="tabular text-dim">{dominance != null ? `${dominance.toFixed(1)}%` : '—'}</span>
    </Stat>
  );
}

function ConnectionDot() {
  const status = useMarketStore((s) => s.connection);
  // Las claves son las que emite createMarketSocket ('live'/'reconnecting'),
  // no un vocabulario inventado acá: si no coinciden, el punto queda gris
  // para siempre aunque el socket esté funcionando.
  const map = {
    live: ['bg-bull', 'en vivo'],
    connecting: ['bg-warn animate-pulse', 'conectando'],
    reconnecting: ['bg-warn animate-pulse', 'reconectando'],
    closed: ['bg-faint', 'desconectado'],
    error: ['bg-bear', 'error'],
  };
  const [dot, label] = map[status] ?? map.closed;
  return (
    <span className="flex items-center gap-1.5" title={label}>
      <span className={`h-1.5 w-1.5 rounded-full ${dot}`} />
      <span className="hidden text-[10px] text-faint lg:inline">{label}</span>
    </span>
  );
}

/**
 * Barra de alertas del algoritmo.
 *
 * Se monta en el header y no dentro de una página porque los setups que
 * detecta (squeeze, confluencia de liquidez, piso alcanzado) importan estés
 * donde estés — perderlos por estar mirando otra pestaña sería el peor caso.
 * Si no hay alertas activas no ocupa ni un píxel.
 */
function AlertBar() {
  const alerts = useMarketStore((s) => s.alerts);
  if (!alerts?.length) return null;

  return (
    <div className="flex items-center gap-2 overflow-x-auto border-t border-line-soft bg-surface-2 px-4 py-1.5">
      <span className="shrink-0 text-[9.5px] uppercase tracking-wider text-faint">Señales activas</span>
      {alerts.map((a) => (
        <span key={a.id} className="flex shrink-0 items-center gap-1.5">
          <Badge tone={a.severity}>{a.title}</Badge>
          {a.detail && <span className="text-[10.5px] text-dim">{a.detail}</span>}
        </span>
      ))}
    </div>
  );
}
