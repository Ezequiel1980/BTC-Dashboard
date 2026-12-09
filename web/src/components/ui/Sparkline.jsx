import { useMemo } from 'react';
import SerieSvg from '../graficos/SerieSvg.jsx';
import { COLORES } from '../../lib/graficos/tema.js';

/**
 * Sparkline para las tarjetas de métrica: una línea suave con degradé, sin ejes ni interacción.
 *
 * Usa SerieSvg (curva monótona, entrada animada, transición al cambiar el dato) en vez de un <path> propio, para que todos los
 * gráficos chicos de la plataforma se muevan igual. Sin librería de gráficos: cada instancia de lightweight-charts crearía su
 * propio canvas y observer, absurdo para un KPI.
 *
 * `tone="auto"` colorea según la pendiente total (último vs primero), que es lo que se quiere leer de un vistazo.
 */
export default function Sparkline({ data, width = 96, height = 28, tone = 'auto', showArea = true, className = '' }) {
  const values = useMemo(
    () => (data ?? []).map((d) => (typeof d === 'number' ? d : d?.value)).filter((v) => Number.isFinite(v)),
    [data]
  );
  if (values.length < 2) return <div style={{ width, height }} className={className} aria-hidden />;

  const rising = values[values.length - 1] >= values[0];
  const color = tone === 'auto' ? (rising ? COLORES.pos : COLORES.neg) : `var(--color-${tone})`;
  return (
    <span className={className} style={{ display: 'inline-block', width, height }} aria-hidden>
      <SerieSvg datos={values} ancho={width} altura={height} color={color} tipo={showArea ? 'area' : 'linea'} tooltip={false} />
    </span>
  );
}
