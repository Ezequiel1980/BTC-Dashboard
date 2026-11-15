import { useRef, useState } from 'react';

/** Gráfico simple en SVG con cruz de lectura. `series`: [{ nombre, color, datos, tipo: 'linea' | 'barras' }]. */
export default function Grafico({ fechas, series, formato, referencia, altura = 150 }) {
  const caja = useRef(null);
  const [hover, setHover] = useState(null);
  const n = fechas.length;
  if (n < 2) return <p className="py-8 text-center text-xs text-dim">sin datos</p>;

  const todos = series.flatMap((s) => s.datos).filter((v) => v != null);
  if (referencia != null) todos.push(referencia);
  const hayBarras = series.some((s) => s.tipo === 'barras');
  let min = Math.min(...todos, hayBarras ? 0 : Infinity);
  let max = Math.max(...todos, hayBarras ? 0 : -Infinity);
  if (min === max) { min -= 1; max += 1; }
  const margen = (max - min) * 0.06;
  min -= margen; max += margen;

  const W = 600;
  const H = altura;
  const x = (i) => (i * W) / (n - 1);
  const y = (v) => H - ((v - min) / (max - min)) * H;
  const paso = W / n;

  const alMover = (e) => {
    const r = caja.current.getBoundingClientRect();
    setHover(Math.max(0, Math.min(n - 1, Math.round(((e.clientX - r.left) / r.width) * (n - 1)))));
  };

  return (
    <div>
      <div className="relative" ref={caja} onMouseMove={alMover} onMouseLeave={() => setHover(null)}>
        <svg viewBox={`0 0 ${W} ${H}`} className="w-full" style={{ height: altura }} preserveAspectRatio="none">
          {hayBarras && <line x1="0" x2={W} y1={y(0)} y2={y(0)} stroke="currentColor" className="text-white/20" />}
          {referencia != null && (
            <line x1="0" x2={W} y1={y(referencia)} y2={y(referencia)} stroke="currentColor" className="text-white/25" strokeDasharray="4 4" />
          )}
          {series.map((s) => s.tipo === 'barras'
            ? s.datos.map((v, i) => v == null ? null : (
              <rect key={i} x={x(i) - paso * 0.35} width={paso * 0.7} y={Math.min(y(0), y(v))} height={Math.max(1, Math.abs(y(v) - y(0)))}
                    fill={s.color ?? (v >= 0 ? '#38bdf8' : '#fb923c')} opacity={hover === i ? 1 : 0.75} />
            ))
            : <polyline key={s.nombre} points={s.datos.map((v, i) => `${x(i)},${y(v)}`).join(' ')} fill="none" stroke={s.color}
                        strokeWidth="1.8" vectorEffect="non-scaling-stroke" />)}
          {hover != null && <line x1={x(hover)} x2={x(hover)} y1="0" y2={H} stroke="currentColor" className="text-white/40" vectorEffect="non-scaling-stroke" />}
        </svg>
        <span className="pointer-events-none absolute left-1 top-0 text-[10px] text-faint">{formato(max - margen)}</span>
        <span className="pointer-events-none absolute bottom-0 left-1 text-[10px] text-faint">{formato(min + margen)}</span>
        {hover != null && (
          <div className="pointer-events-none absolute top-1 z-10 rounded-md border border-line bg-surface-2 px-2 py-1 text-[10.5px] shadow-lg"
               style={{ left: `${(hover / (n - 1)) * 100}%`, transform: hover > n * 0.6 ? 'translateX(-105%)' : 'translateX(8px)' }}>
            <div className="text-faint">{fechas[hover]}</div>
            {series.map((s) => (
              <div key={s.nombre} className="flex items-center gap-1.5">
                <span className="inline-block h-1.5 w-1.5 rounded-full" style={{ background: s.color ?? '#38bdf8' }} />
                <span className="text-dim">{s.nombre}</span>
                <span className="tabular ml-auto pl-2 font-semibold">{s.datos[hover] == null ? '—' : formato(s.datos[hover])}</span>
                {s.detalle && <span className="tabular text-faint">({s.detalle(hover)})</span>}
              </div>
            ))}
          </div>
        )}
      </div>
      <div className="mt-0.5 flex justify-between text-[10px] text-faint"><span>{fechas[0]}</span><span>{fechas[n - 1]}</span></div>
    </div>
  );
}
