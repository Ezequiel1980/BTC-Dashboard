import { useState } from 'react';
import AppShell from '../components/shell/AppShell.jsx';
import WhalesPage, { WhalesContent } from './WhalesPage.jsx';
import WhaleTrackerPage, { WhaleTrackerContent } from './WhaleTrackerPage.jsx';
import CapitalizacionRotacion from '../components/CapitalizacionRotacion.jsx';

/**
 * Smart Money — el libro de órdenes y los traders grandes, en una sola página.
 *
 * Antes eran dos rutas separadas (/whales/ y /whale-tracker/) que contestaban
 * la misma pregunta desde dos ángulos: dónde hay dinero grande parado (las
 * paredes del book) y qué está haciendo el dinero grande que ya se movió (los
 * fills de las ballenas de Hyperliquid). Tenerlas separadas obligaba a cruzar
 * dos pantallas para una sola lectura.
 *
 * Son pestañas y no una sola vista apilada porque las dos traen mucho dato y
 * se consultan en momentos distintos: el book antes de poner una orden, el
 * tracker al revisar el sesgo del mercado.
 */

const PESTANAS = [
  { id: 'book', label: 'Libro de órdenes', desc: 'paredes spot y futuros' },
  { id: 'ballenas', label: 'Ballenas', desc: 'consenso, ranking y posiciones' },
  { id: 'flujos', label: 'Flujos on-chain', desc: 'cómo se mueve el dinero' },
  { id: 'capitalizacion', label: 'Capitalización', desc: 'stablecoins, BTC y ETH' },
  { id: 'actividad', label: 'Actividad', desc: 'alertas, fills y estado' },
];

// El link viejo /smart-money/#tracker era la página entera del tracker: ahora cae en "Ballenas".
const ALIAS = { tracker: 'ballenas' };

export default function SmartMoneyPage() {
  const [activa, setActiva] = useState(() => {
    // La pestaña viaja en el hash para que un link pueda apuntar directo a
    // una de las dos: /smart-money/#tracker.
    const h0 = (window.location.hash || '').replace('#', '');
    const h = ALIAS[h0] || h0;
    return PESTANAS.some((p) => p.id === h) ? h : 'book';
  });

  const cambiar = (id) => {
    setActiva(id);
    try {
      window.history.replaceState(null, '', `#${id}`);
    } catch {
      /* sin history, la pestaña funciona igual */
    }
  };

  return (
    <AppShell title="Smart Money" activeHref="/smart-money/">
      <nav className="mb-4 flex flex-wrap items-center gap-1.5">
        {PESTANAS.map((p) => (
          <button
            key={p.id}
            onClick={() => cambiar(p.id)}
            className={`rounded-lg px-3 py-1.5 text-left transition-colors ${
              activa === p.id ? 'bg-surface-3 text-gray-100' : 'text-gray-500 hover:text-gray-300'
            }`}
          >
            <span className="block text-xs font-medium">{p.label}</span>
            <span className="block text-[10px] text-faint">{p.desc}</span>
          </button>
        ))}
      </nav>

      {/* Cada pestaña monta su contenido sin el AppShell propio: el shell lo
          pone esta página, para que no haya dos sidebars anidados. */}
      {activa === 'book' ? <WhalesContent />
        : activa === 'capitalizacion' ? <CapitalizacionRotacion />
          : <WhaleTrackerContent vista={activa} />}
    </AppShell>
  );
}
