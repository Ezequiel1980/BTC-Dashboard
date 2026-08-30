import { useMemo } from 'react';

/**
 * Sparkline en SVG puro, sin librería.
 *
 * lightweight-charts ya está en el bundle para los gráficos grandes, pero
 * instanciarlo por cada KPI card sería absurdo: cada instancia crea su propio
 * canvas y su propio observer. Para 40 puntos y sin ejes ni interacción,
 * un <path> alcanza y cuesta prácticamente nada.
 *
 * `tone="auto"` colorea según la pendiente total (último vs primero), que es
 * lo que se quiere leer de un vistazo en una tarjeta de métrica.
 */
export default function Sparkline({
  data,
  width = 96,
  height = 28,
  tone = 'auto',
  showArea = true,
  className = '',
}) {
  const values = useMemo(
    () => (data ?? []).map((d) => (typeof d === 'number' ? d : d?.value)).filter((v) => Number.isFinite(v)),
    [data]
  );

  const geom = useMemo(() => {
    if (values.length < 2) return null;
    const min = Math.min(...values);
    const max = Math.max(...values);
    // Serie plana: sin este guard, span=0 haría una división por cero y el
    // path saldría NaN (una card en blanco, sin error visible en consola).
    const span = max - min || 1;
    const pad = 2;
    const stepX = width / (values.length - 1);
    const y = (v) => pad + (1 - (v - min) / span) * (height - pad * 2);

    const line = values.map((v, i) => `${i === 0 ? 'M' : 'L'}${(i * stepX).toFixed(2)},${y(v).toFixed(2)}`).join(' ');
    const area = `${line} L${width},${height} L0,${height} Z`;
    return { line, area, lastY: y(values[values.length - 1]) };
  }, [values, width, height]);

  if (!geom) return <div style={{ width, height }} className={className} aria-hidden />;

  const rising = values[values.length - 1] >= values[0];
  const color =
    tone === 'auto'
      ? rising
        ? 'var(--color-bull)'
        : 'var(--color-bear)'
      : `var(--color-${tone})`;

  return (
    <svg width={width} height={height} className={className} aria-hidden focusable="false">
      {showArea && <path d={geom.area} fill={color} opacity="0.12" />}
      <path d={geom.line} fill="none" stroke={color} strokeWidth="1.5" strokeLinejoin="round" strokeLinecap="round" />
      <circle cx={width} cy={geom.lastY} r="2" fill={color} />
    </svg>
  );
}
