import LtShell from '../components/lt/LtShell.jsx';
import OtrosBots from '../components/OtrosBots.jsx';

/**
 * Investigación — todo lo que se mide SIN dinero: el paper A/B, las sombras de tendencia, de otras 10 monedas del mapa
 * y de carry cruzado, con el calendario de sus veredictos.
 *
 * Vivía como una pestaña dentro de /bot/, pero no es el bot: son experimentos preregistrados con su propia
 * fecha de evaluación. Separarlo deja /bot/ para lo que opera y esta página para lo que se está estudiando.
 * Ninguno manda órdenes al exchange.
 *
 * Primera página con el diseño nuevo (marco `LtShell`, estilos de `src/lt/lt.css`).
 */
export default function InvestigacionPage() {
  return (
    <LtShell title="Investigación" activeHref="/investigacion/">
      <div style={{ display: 'flex', flexDirection: 'column', gap: 'var(--sp-6)' }}>
        <header className="lt-page__head">
          <div style={{ maxWidth: '82ch' }}>
            <h2 className="lt-page__title">Investigación</h2>
            <p className="lt-page__sub" style={{ lineHeight: 1.6 }}>
              Estrategias que se miden sin dinero y hacia adelante. Cada una tiene sus criterios fijados de antemano y su fecha de
              evaluación: hasta entonces se ve qué hace, no si "anda".
            </p>
          </div>
        </header>
        <OtrosBots />
      </div>
    </LtShell>
  );
}
