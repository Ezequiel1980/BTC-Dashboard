import { useMemo, useRef, useState } from 'react';
import { COLORES } from '../lib/graficos/tema.js';
import { debeAnimar } from '../lib/graficos/movimiento.js';
import { area, trazoMonotono, trazoRecto, usarSuave } from '../lib/graficos/curvas.js';
import { useAncho, useEntrada, useMatrizAnimada } from './graficos/hooks.js';

/**
 * Gráfico en SVG con cruz de lectura. `series`: [{ nombre, color, datos, tipo: 'linea' | 'barras', detalle }].
 *
 * Mismo contrato de siempre, ahora con: líneas suavizadas con curva monótona (pasan por cada dato, no inventan extremos; rectas si
 * hay menos de 6 px por punto), degradé bajo la línea cuando hay una sola serie, barras que crecen desde el cero, transición al
 * cambiar el dato y puntos que se pegan a la cruz. El tooltip lee `series[].datos`, nunca el valor intermedio de la animación.
 */
const PAD = { t: 6, b: 4, l: 2, r: 4 };
const BARRA_POS = COLORES.serie[0];     // azul: entró más de lo que salió
const BARRA_NEG = COLORES.serie[4];     // naranja

export default function Grafico({ fechas, series, formato, referencia, altura = 150 }) {
  const caja = useRef(null);
  const [hover, setHover] = useState(null);
  const n = fechas.length;
  const w = useAncho(caja, 600);
  const entrada = useEntrada(n * series.length);
  const [entraLinea] = useState(() => debeAnimar(n));
  const matriz = useMemo(() => series.map((s) => s.datos), [series]);
  const animados = useMatrizAnimada(matriz);
  // Si cambió la cantidad de series o de puntos, el estado animado todavía es el viejo durante un cuadro: se usa el dato directo.
  const vals = animados.length === matriz.length && animados.every((f, i) => f.length === matriz[i].length) ? animados : matriz;

  const g = useMemo(() => {
    if (n < 2) return null;
    const todos = vals.flat().filter((v) => v != null && Number.isFinite(v));
    if (referencia != null) todos.push(referencia);
    const hayBarras = series.some((s) => s.tipo === 'barras');
    let min = Math.min(...todos, hayBarras ? 0 : Infinity);
    let max = Math.max(...todos, hayBarras ? 0 : -Infinity);
    if (!Number.isFinite(min) || !Number.isFinite(max)) return null;
    if (min === max) { min -= 1; max += 1; }
    const margen = (max - min) * 0.06;
    min -= margen; max += margen;
    const h = altura - PAD.t - PAD.b;
    const x = (i) => PAD.l + (i * (w - PAD.l - PAD.r)) / (n - 1);
    const y = (v) => PAD.t + (1 - (v - min) / (max - min)) * h;
    return { min, max, margen, x, y, hayBarras, h, paso: (w - PAD.l - PAD.r) / n, suave: usarSuave(n, w) };
  }, [vals, series, referencia, altura, w, n]);

  if (n < 2) return <p className="py-8 text-center text-xs text-dim">sin datos</p>;
  if (!g) return <p className="py-8 text-center text-xs text-dim">sin datos</p>;

  const unaLinea = series.length === 1 && series[0].tipo !== 'barras';
  const alMover = (e) => {
    const r = caja.current.getBoundingClientRect();
    setHover(Math.max(0, Math.min(n - 1, Math.round(((e.clientX - r.left) / (r.width || 1)) * (n - 1)))));
  };

  return (
    <div>
      <div className="relative" ref={caja} onMouseMove={alMover} onMouseLeave={() => setHover(null)}>
        <svg width={w} height={altura} role="img" aria-label={series.map((s) => s.nombre).join(', ')} focusable="false" style={{ display: 'block', overflow: 'visible' }}>
          <defs>
            {series.map((s, k) => (
              <linearGradient key={k} id={`gr-${k}-${s.nombre}`.replace(/\W/g, '')} x1="0" x2="0" y1="0" y2="1">
                <stop offset="0" style={{ stopColor: s.color ?? COLORES.serie[0], stopOpacity: 0.26 }} />
                <stop offset="1" style={{ stopColor: s.color ?? COLORES.serie[0], stopOpacity: 0 }} />
              </linearGradient>
            ))}
          </defs>
          {g.hayBarras && <line x1={PAD.l} x2={w - PAD.r} y1={g.y(0)} y2={g.y(0)} style={{ stroke: COLORES.cruz }} strokeOpacity="0.25" />}
          {referencia != null && (
            <line x1={PAD.l} x2={w - PAD.r} y1={g.y(referencia)} y2={g.y(referencia)} style={{ stroke: COLORES.eje }} strokeOpacity="0.5" strokeDasharray="4 4" />
          )}
          {series.map((s, k) => {
            const v = vals[k];
            if (s.tipo === 'barras') {
              return v.map((val, i) => {
                if (val == null) return null;
                const y0 = g.y(0);
                const yv = y0 + (g.y(val) - y0) * entrada;            // crece desde el cero; con entrada = 1 es el dato exacto
                return (
                  <rect key={`${k}-${i}`} x={g.x(i) - g.paso * 0.35} width={g.paso * 0.7} y={Math.min(y0, yv)} height={Math.max(1, Math.abs(yv - y0))}
                        rx={Math.min(2, g.paso * 0.2)} fill={s.color ?? (datosOriginal(s, i) >= 0 ? BARRA_POS : BARRA_NEG)} opacity={hover === i ? 1 : 0.78} />
                );
              });
            }
            const pts = v.map((val, i) => ({ x: g.x(i), y: val == null ? null : g.y(val) }));
            const linea = g.suave ? trazoMonotono(pts) : trazoRecto(pts);
            const color = s.color ?? COLORES.serie[0];
            const base = PAD.t + g.h;
            return (
              <g key={s.nombre}>
                {unaLinea && <path d={area(pts, base, g.suave)} fill={`url(#${`gr-${k}-${s.nombre}`.replace(/\W/g, '')})`} className={entraLinea ? 'lt-chart-area-entra' : undefined} />}
                <path d={linea} fill="none" pathLength="1" style={{ stroke: color }} strokeWidth="1.8" strokeLinejoin="round" strokeLinecap="round"
                      className={entraLinea ? 'lt-chart-linea-entra' : undefined} />
                {hover != null && v[hover] != null && <circle cx={g.x(hover)} cy={g.y(v[hover])} r="3" style={{ fill: color, stroke: COLORES.fondoTip }} strokeWidth="1.5" />}
              </g>
            );
          })}
          {hover != null && <line x1={g.x(hover)} x2={g.x(hover)} y1={PAD.t} y2={altura - PAD.b} style={{ stroke: COLORES.cruz }} strokeOpacity="0.4" />}
        </svg>
        <span className="pointer-events-none absolute left-1 top-0 font-mono text-[length:var(--fs-2xs)] text-faint">{formato(g.max - g.margen)}</span>
        <span className="pointer-events-none absolute bottom-0 left-1 font-mono text-[length:var(--fs-2xs)] text-faint">{formato(g.min + g.margen)}</span>
        {hover != null && (
          <div className="lt-chart-tip" style={{ top: 4, left: hover > n * 0.6 ? undefined : g.x(hover) + 10, right: hover > n * 0.6 ? w - g.x(hover) + 10 : undefined }}>
            <div className="lt-chart-tip__fecha">{fechas[hover]}</div>
            {series.map((s) => {
              const d = s.datos[hover];                                // el dato crudo, no el valor animado
              return (
                <div key={s.nombre} className="flex items-center gap-1.5">
                  <span className="inline-block h-1.5 w-1.5 rounded-full" style={{ background: s.color ?? (s.tipo === 'barras' ? (d >= 0 ? BARRA_POS : BARRA_NEG) : COLORES.serie[0]) }} />
                  <span className="text-dim">{s.nombre}</span>
                  <span className="ml-auto pl-2 font-semibold">{d == null ? '—' : formato(d)}</span>
                  {s.detalle && <span className="text-faint">({s.detalle(hover)})</span>}
                </div>
              );
            })}
          </div>
        )}
      </div>
      <div className="mt-0.5 flex justify-between font-mono text-[length:var(--fs-2xs)] text-faint"><span>{fechas[0]}</span><span>{fechas[n - 1]}</span></div>
    </div>
  );
}

/** El signo de la barra sale del dato, no del valor animado. */
const datosOriginal = (s, i) => s.datos[i] ?? 0;
