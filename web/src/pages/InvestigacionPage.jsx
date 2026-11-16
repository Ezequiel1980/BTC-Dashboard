import AppShell from '../components/shell/AppShell.jsx';
import OtrosBots from '../components/OtrosBots.jsx';

/**
 * Investigación — todo lo que se mide SIN dinero: el paper A/B, las sombras de tendencia, de otras 10 monedas del mapa
 * y de carry cruzado, con el calendario de sus veredictos.
 *
 * Vivía como una pestaña dentro de /bot/, pero no es el bot: son experimentos preregistrados con su propia
 * fecha de evaluación. Separarlo deja /bot/ para lo que opera y esta página para lo que se está estudiando.
 * Ninguno manda órdenes al exchange.
 */
export default function InvestigacionPage() {
  return (
    <AppShell title="Investigación" activeHref="/investigacion/">
      <div className="mx-auto max-w-5xl space-y-4 p-4 sm:p-6">
        <header>
          <h1 className="text-xl font-semibold text-slate-100">Investigación</h1>
          <p className="text-xs text-slate-500">
            Estrategias que se miden sin dinero y hacia adelante. Cada una tiene sus criterios fijados de antemano y su fecha de
            evaluación: hasta entonces se ve qué hace, no si "anda".
          </p>
        </header>
        <OtrosBots />
      </div>
    </AppShell>
  );
}
