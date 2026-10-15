import { useState } from 'react';
import AppShell from '../components/shell/AppShell.jsx';
import { CycleContent } from './CyclePage.jsx';
import { InformeContent } from './InformePage.jsx';

/**
 * Contexto — el ciclo de BTC y el informe diario, juntos.
 *
 * Las dos contestan "en qué mercado estoy", sólo que a escalas distintas: el
 * ciclo en meses y el informe en el día. Separadas obligaban a abrir dos
 * pestañas para armar una sola lectura antes de operar.
 *
 * El informe queda primero porque es el que se mira todas las mañanas; el
 * ciclo se consulta cuando cambia algo de fondo.
 */

const PESTANAS = [
  { id: 'informe', label: 'Informe diario', desc: 'régimen, derivados, flujos' },
  { id: 'ciclo', label: 'Ciclo de BTC', desc: 'on-chain y valuación' },
];

export default function ContextoPage() {
  const [activa, setActiva] = useState(() => {
    const h = (window.location.hash || '').replace('#', '');
    return PESTANAS.some((p) => p.id === h) ? h : 'informe';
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
    <AppShell title="Contexto" activeHref="/contexto/">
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

      {activa === 'informe' ? <InformeContent /> : <CycleContent />}
    </AppShell>
  );
}
