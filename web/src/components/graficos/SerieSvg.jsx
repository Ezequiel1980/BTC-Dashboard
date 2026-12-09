import { useId, useMemo, useRef, useState } from 'react';
import { COLORES } from '../../lib/graficos/tema.js';
import { debeAnimar } from '../../lib/graficos/movimiento.js';
import { area, trazoMonotono, trazoRecto, usarSuave } from '../../lib/graficos/curvas.js';
import { useAncho, useMatrizAnimada } from './hooks.js';

/**
 * Serie en SVG: línea (o área con degradé) suavizada con curva monótona, entrada animada y, al cambiar el dato, transición
 * suave hacia el valor nuevo. Reemplaza las polilíneas SVG que estaban copiadas en cada componente.
 *
 * Reglas que NO se negocian (ver lib/graficos):
 *  - el estado final es exactamente el dato; el tooltip lee `datos`, nunca el valor intermedio de la animación;
 *  - la curva pasa por cada punto y no inventa extremos (monótona); con series densas queda recta;
 *  - sin movimiento si el usuario lo pidió, si la pestaña está oculta o si hay demasiados puntos.
 *
 * `cortes`: índices i donde el tramo i-1 → i NO se une con línea sólida (hueco de registros); se dibuja punteado y más tenue para que no
 * parezca un dato.
 * `datos`: números (null = hueco). `fechas`: etiqueta de cada punto, para el tooltip. `cero`: dibuja y rellena hasta el cero.
 */
const PAD = { t: 4, b: 4, l: 2, r: 5 };
const SIN_CORTES = [];

/** Un solo arreglo: se anima como matriz de una fila. */
function useValoresAnimados(datos) {
  const matriz = useMemo(() => [datos], [datos]);
  return useMatrizAnimada(matriz)[0];
}

export default function SerieSvg({
  datos, fechas, color = COLORES.serie[0], tipo = 'area', altura = 64, ancho, cero = false, referencia = null,
  formato = (v) => String(v), suave, ultimo = true, tooltip = true, etiqueta = 'serie', cortes = SIN_CORTES,
}) {
  const caja = useRef(null);
  const id = useId().replace(/:/g, '');
  const medido = useAncho(caja, ancho ?? 320);
  const w = ancho ?? medido;
  const [hover, setHover] = useState(null);
  const [entra] = useState(() => debeAnimar(datos.length));
  const vals = useValoresAnimados(datos);

  const g = useMemo(() => {
    const finitos = vals.filter((v) => Number.isFinite(v));
    if (finitos.length < 2) return null;
    let lo = Math.min(...finitos, ...(cero ? [0] : []), ...(referencia != null ? [referencia] : []));
    let hi = Math.max(...finitos, ...(cero ? [0] : []), ...(referencia != null ? [referencia] : []));
    if (lo === hi) { lo -= 1; hi += 1; }                                  // serie plana: sin esto el eje se divide por cero
    const h = altura - PAD.t - PAD.b;
    const n = vals.length;
    const x = (i) => PAD.l + (i * (w - PAD.l - PAD.r)) / Math.max(n - 1, 1);
    const y = (v) => PAD.t + (1 - (v - lo) / (hi - lo)) * h;
    const pts = vals.map((v, i) => ({ x: x(i), y: Number.isFinite(v) ? y(v) : null }));
    const curva = suave ?? usarSuave(n, w);
    const ceroDentro = cero && lo < 0 && hi > 0;
    const base = ceroDentro ? y(0) : PAD.t + h;
    let ult = null;
    for (let i = n - 1; i >= 0; i--) if (pts[i].y != null) { ult = pts[i]; break; }
    // La línea sólida se corta en `cortes` (sin tocar los índices de hover); el puente punteado va aparte.
    const marcados = new Set(cortes);
    const ptsLinea = marcados.size ? pts.flatMap((p, i) => (marcados.has(i) ? [{ x: null, y: null }, p] : [p])) : pts;
    const puentes = [...marcados].filter((i) => i > 0 && pts[i - 1].y != null && pts[i].y != null).map((i) => [pts[i - 1], pts[i]]);
    return { pts, ptsLinea, puentes, curva, base, ceroDentro, y, x, ult, n };
  }, [vals, w, altura, cero, referencia, suave, cortes]);

  if (!g) return <div ref={caja} style={{ height: altura }} role="img" aria-label={`${etiqueta}: sin datos suficientes`} />;

  const linea = g.curva ? trazoMonotono(g.ptsLinea) : trazoRecto(g.ptsLinea);
  const relleno = tipo === 'area' ? area(g.ptsLinea, g.base, g.curva) : null;
  const alMover = (e) => {
    const r = caja.current.getBoundingClientRect();
    const f = (e.clientX - r.left) / (r.width || 1);
    setHover(Math.max(0, Math.min(g.n - 1, Math.round(f * (g.n - 1)))));
  };
  const hx = hover != null ? g.pts[hover] : null;

  return (
    <div ref={caja} className="relative" style={{ width: ancho ?? '100%', height: altura }}
         onMouseMove={tooltip ? alMover : undefined} onMouseLeave={tooltip ? () => setHover(null) : undefined}>
      <svg width={w} height={altura} role="img" aria-label={etiqueta} focusable="false" style={{ display: 'block', overflow: 'visible' }}>
        <defs>
          <linearGradient id={`g${id}`} x1="0" x2="0" y1="0" y2="1">
            <stop offset="0" style={{ stopColor: color, stopOpacity: 0.28 }} />
            <stop offset="1" style={{ stopColor: color, stopOpacity: 0 }} />
          </linearGradient>
        </defs>
        {g.ceroDentro && (
          <line x1={PAD.l} x2={w - PAD.r} y1={g.y(0)} y2={g.y(0)} style={{ stroke: COLORES.eje }} strokeOpacity="0.4" strokeDasharray="3 3" />
        )}
        {referencia != null && (
          <line x1={PAD.l} x2={w - PAD.r} y1={g.y(referencia)} y2={g.y(referencia)} style={{ stroke: COLORES.eje }} strokeOpacity="0.5" strokeDasharray="2 3" />
        )}
        {relleno && <path d={relleno} fill={`url(#g${id})`} className={entra ? 'lt-chart-area-entra' : undefined} />}
        <path d={linea} fill="none" pathLength="1" style={{ stroke: color }} strokeWidth="1.6" strokeLinejoin="round" strokeLinecap="round"
              className={entra ? 'lt-chart-linea-entra' : undefined} />
        {g.puentes.map(([a, b], k) => (
          <line key={`p${k}`} x1={a.x} y1={a.y} x2={b.x} y2={b.y} style={{ stroke: color }} strokeWidth="1.2" strokeDasharray="3 3" strokeOpacity="0.55" />
        ))}
        {ultimo && g.ult && !hx && <circle cx={g.ult.x} cy={g.ult.y} r="2.4" style={{ fill: color }} />}
        {hx && hx.y != null && (
          <>
            <line x1={hx.x} x2={hx.x} y1={PAD.t} y2={altura - PAD.b} style={{ stroke: COLORES.cruz }} strokeOpacity="0.45" />
            <circle cx={hx.x} cy={hx.y} r="3" style={{ fill: color, stroke: COLORES.fondoTip }} strokeWidth="1.5" />
          </>
        )}
      </svg>
      {tooltip && hx && datos[hover] != null && (
        <div className="lt-chart-tip" style={{ top: 0, left: hx.x > w * 0.6 ? undefined : hx.x + 10, right: hx.x > w * 0.6 ? w - hx.x + 10 : undefined }}>
          {fechas?.[hover] != null && <div className="lt-chart-tip__fecha">{fechas[hover]}</div>}
          <div>{formato(datos[hover])}</div>
        </div>
      )}
    </div>
  );
}
