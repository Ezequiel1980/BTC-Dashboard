import AppShell from './components/shell/AppShell.jsx';
import LiquidationMap from './components/LiquidationMap.jsx';
import { useMarketSync } from './hooks/useMarketSync.js';

export default function App() {
  // Un solo punto de entrada de datos de mercado para toda la app.
  useMarketSync();

  return (
    <AppShell title="Mapa de liquidaciones" activeHref="/">
      <LiquidationMap />
    </AppShell>
  );
}
