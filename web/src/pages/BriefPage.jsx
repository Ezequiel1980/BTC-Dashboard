import LtShell from '../components/lt/LtShell.jsx';
import BriefDiario from '../components/BriefDiario.jsx';

/**
 * Brief matinal — el reporte diario: noticias, calendario, tablero de mercado y oportunidades condicionales.
 * Es una página propia (no es el análisis macro mensual de /contexto/#macro ni el informe de derivados): se lee una vez por la mañana, antes de operar.
 */
export default function BriefPage() {
  return (
    <LtShell title="Reporte matutino" activeHref="/brief/">
      <div style={{ display: 'flex', flexDirection: 'column', gap: 'var(--sp-6)' }}>
        <p className="lt-page__sub" style={{ maxWidth: '82ch', lineHeight: 1.6 }}>
          El reporte del día antes de operar: qué pasó, qué viene en el calendario y qué planes condicionales hay. Se carga desde el artefacto de Claude web.
        </p>
        <BriefDiario />
      </div>
    </LtShell>
  );
}
