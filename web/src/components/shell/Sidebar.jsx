import { useMarketStore } from '../../store/marketStore.js';

/**
 * Navegación lateral colapsable.
 *
 * Los 4 módulos son la consolidación pedida: hoy las mismas métricas están
 * repartidas entre cuatro páginas por accidente histórico (cada una nació
 * como un script aparte), no porque agrupen bien. Este es el agrupamiento
 * por dominio, que es como se leen.
 *
 * `href` en vez de router: mientras btc_cycle/informe/whales sigan siendo
 * páginas servidas por nginx, la navegación tiene que cruzar documentos.
 * Cuando migren a rutas del SPA, cambia sólo este arreglo.
 */
const MODULES = [
  {
    id: 'liquidity',
    label: 'Liquidity & Orderbook',
    icon: '🌊',
    items: [
      { label: 'Mapa de liquidaciones', href: '/' },
      { label: 'Ballenas · Book', href: '/whales/' },
    ],
  },
  {
    id: 'cycle',
    label: 'On-Chain & Cycle',
    icon: '⛓️',
    items: [{ label: 'BTC Cycle Terminal', href: '/cycle/' }],
  },
  {
    id: 'derivatives',
    label: 'Derivatives & Sentiment',
    icon: '📈',
    items: [{ label: 'Derivados y sentimiento', href: '/informe/#derivados' }],
  },
  {
    id: 'macro',
    label: 'Macro & ETF Flows',
    icon: '🏦',
    items: [{ label: 'Informe diario', href: '/informe/' }],
  },
];

export default function Sidebar({ activeHref = '/' }) {
  const collapsed = useMarketStore((s) => s.sidebarCollapsed);

  return (
    <aside
      className={`sticky top-0 hidden h-screen shrink-0 border-r border-line bg-surface transition-[width] duration-200 md:flex md:flex-col ${
        collapsed ? 'w-[58px]' : 'w-[212px]'
      }`}
    >
      <div className="flex h-[49px] items-center gap-2 border-b border-line px-4">
        <span className="text-base">📡</span>
        {!collapsed && (
          <span className="font-display text-[13px] font-bold tracking-wide">
            LIQ<span className="text-warn">·</span>TERMINAL
          </span>
        )}
      </div>

      <nav className="flex-1 overflow-y-auto py-3">
        {MODULES.map((mod) => (
          <div key={mod.id} className="mb-4">
            {!collapsed && (
              <div className="mb-1 px-4 text-[9px] uppercase tracking-wider text-faint">{mod.label}</div>
            )}
            {mod.items.map((item) => {
              const active = item.href === activeHref;
              return (
                <a
                  key={item.href}
                  href={item.href}
                  title={collapsed ? item.label : undefined}
                  aria-current={active ? 'page' : undefined}
                  className={`flex items-center gap-2.5 px-4 py-2 text-[11.5px] transition-colors ${
                    active
                      ? 'border-l-2 border-warn bg-surface-3 text-txt'
                      : 'border-l-2 border-transparent text-dim hover:bg-surface-2 hover:text-txt'
                  }`}
                >
                  <span className="shrink-0 text-sm">{mod.icon}</span>
                  {!collapsed && <span className="truncate">{item.label}</span>}
                </a>
              );
            })}
          </div>
        ))}
      </nav>
    </aside>
  );
}
