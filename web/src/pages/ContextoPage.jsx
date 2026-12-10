import { useState } from 'react';
import LtShell from '../components/lt/LtShell.jsx';
import LtTabs from '../components/lt/LtTabs.jsx';
import { CycleContent } from './CyclePage.jsx';
import { InformeContent } from './InformePage.jsx';
import MacroLiquidez from '../components/MacroLiquidez.jsx';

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
  { id: 'macro', label: 'Macro y liquidez', desc: 'Fed, tasas y CME (contexto)' },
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
    <LtShell title="Contexto" activeHref="/contexto/">
      <LtTabs tabs={PESTANAS} active={activa} onChange={cambiar} />

      <div key={activa} className="lt-fade">
        {activa === 'informe' ? <InformeContent /> : activa === 'macro' ? <MacroLiquidez /> : <CycleContent />}
      </div>
    </LtShell>
  );
}
