import LtShell from './components/lt/LtShell.jsx';
import LiquidationMap from './components/LiquidationMap.jsx';
import { useMarketSync } from './hooks/useMarketSync.js';

export default function App() {
  // Un solo punto de entrada de datos de mercado para toda la app.
  useMarketSync();

  return (
    <LtShell title="Mapa de liquidaciones" activeHref="/" wide>
      <LiquidationMap />
    </LtShell>
  );
}
