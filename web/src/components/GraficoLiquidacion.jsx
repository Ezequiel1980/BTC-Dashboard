import { useId, useMemo, useRef, useState } from 'react';
import { COLORES, TIPO } from '../lib/graficos/tema.js';
import { area, trazoMonotono } from '../lib/graficos/curvas.js';
import { useAncho } from './graficos/hooks.js';
import { curvaLiquidacion, concentracionTramo } from '../lib/perfilCurva.js';

const ALTO = 250;
const PAD = { t: 10, b: 26, l: 8, r: 52 };
const NIVELES_Y = 3;

/**
 * Mapa de liquidación real de Hyperliquid como gráfico: barras por tramo de precio (cuánto dinero se liquida en cada uno) y, encima, las
 * curvas ACUMULADAS desde el precio de marca: largos hacia abajo (si el precio baja hasta ahí) y cortos hacia arriba (si sube).
 * Es una lectura condicional sobre la muestra de ballenas del tracker, no una predicción.
 *
 * Una sola escala vertical para barras y curvas, así que las barras son fieles aunque chiquitas.
 * Teclado: el gráfico es una sola parada de tabulación; flechas izquierda/derecha recorren los tramos y Enter abre el detalle.
 *
 * @param perfil  salida de perfilReal (filas de precio alto a bajo, marca, ...)
 * @param sel     `desde` del tramo elegido (abre el detalle abajo), o null
 * @param onSel   (desde|null) => void
 * @param usd     formateador de dólares
 * @param px      formateador de precios
 */
export default function GraficoLiquidacion({ perfil, sel, onSel, usd, px }) {
  const caja = useRef(null);
  const id = useId().replace(/:/g, '');
  const w = useAncho(caja, 640);
  const [foco, setFoco] = useState(null);                       // índice (ascendente) bajo el mouse o el teclado
  const c = useMemo(() => curvaLiquidacion(perfil.filas, perfil.marca), [perfil]);
  if (!c) return null;

  const { buckets, idxMarca } = c;
  const lo = buckets[0].desde;
  const hi = buckets[buckets.length - 1].hasta;
  const anchoGraf = Math.max(1, w - PAD.l - PAD.r);
  const altoGraf = ALTO - PAD.t - PAD.b;
  const yMax = Math.max(c.maxAcum, c.maxBarra, 1) * 1.08;
  const X = (p) => PAD.l + ((p - lo) / (hi - lo)) * anchoGraf;
  const Y = (v) => PAD.t + altoGraf - (v / yMax) * altoGraf;
  const base = PAD.t + altoGraf;
  const xCentro = (b) => X((b.desde + b.hasta) / 2);
  const bw = Math.max(1, anchoGraf / buckets.length - 1);

  // Curvas: del precio de marca hacia cada lado. Se parte de la marca para que la curva nazca en la línea punteada.
  const xMarca = X(perfil.marca);
  // Se arman en orden de x creciente (lo que pide la curva monótona) y se descartan los puntos que quedarían del lado equivocado de la marca.
  const ptsLargo = [
    ...buckets.slice(0, idxMarca + 1).map((b) => ({ x: xCentro(b), y: Y(b.accLargo) })).filter((p) => p.x < xMarca),
    { x: xMarca, y: Y(0) },
  ];
  const ptsCorto = [
    { x: xMarca, y: Y(0) },
    ...buckets.slice(idxMarca).map((b) => ({ x: xCentro(b), y: Y(b.accCorto) })).filter((p) => p.x > xMarca),
  ];
  const hayLargo = c.totalLargo > 0;
  const hayCorto = c.totalCorto > 0;

  const ticksY = Array.from({ length: NIVELES_Y }, (_, i) => (yMax * (i + 1)) / (NIVELES_Y + 1));
  const ticksX = Array.from({ length: 5 }, (_, i) => lo + ((hi - lo) / 4) * i);

  const indiceDe = (clientX, el) => {
    const r = el.getBoundingClientRect();
    const f = (clientX - r.left - PAD.l) / anchoGraf;
    return Math.min(buckets.length - 1, Math.max(0, Math.floor(f * buckets.length)));
  };
  const alTeclado = (e) => {
    if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
      e.preventDefault();
      setFoco((f) => {
        const cur = f ?? idxMarca;
        return Math.min(buckets.length - 1, Math.max(0, cur + (e.key === 'ArrowRight' ? 1 : -1)));
      });
    } else if ((e.key === 'Enter' || e.key === ' ') && foco != null) {
      e.preventDefault();
      const b = buckets[foco];
      if (b.n) onSel(sel === b.desde ? null : b.desde);
    } else if (e.key === 'Escape') {
      setFoco(null);
    }
  };

  const f = foco != null ? buckets[foco] : null;
  const conc = f ? concentracionTramo(f.posiciones) : null;
  const dentroDe = f && f.desde <= perfil.marca && perfil.marca < f.hasta;
  const lectura = f
    ? `Liquidación entre ${px(f.desde)} y ${px(f.hasta)} (${f.desde >= perfil.marca ? '+' : '−'}${Math.abs(((f.desde + f.hasta) / 2 / perfil.marca - 1) * 100).toFixed(1).replace('.', ',')} % del precio): `
      + (f.n
        ? `${f.n} ${f.n === 1 ? 'posición' : 'posiciones'} · largos ${usd(f.largo)} · cortos ${usd(f.corto)}`
          + (foco <= idxMarca && f.accLargo ? ` · acumulado de largos hasta acá ${usd(f.accLargo)}` : '')
          + (foco >= idxMarca && f.accCorto ? ` · acumulado de cortos hasta acá ${usd(f.accCorto)}` : '')
          + (conc ? ` · la mayor ballena pone el ${Math.round(conc.pct)} %` : '')
        : 'sin posiciones')
      + (dentroDe ? ' · contiene el precio de marca' : '')
    : null;

  return (
    <div>
      <p className="tabular text-[length:var(--fs-xs)] text-dim" style={{ minHeight: 34 }} aria-live="polite">
        {lectura ?? 'Pasá el mouse por el gráfico, o usá las flechas del teclado, para ver cada tramo de precio. Clic (o Enter) abre sus posiciones.'}
      </p>
      <div ref={caja} className="relative">
        <svg
          width={w}
          height={ALTO}
          viewBox={`0 0 ${w} ${ALTO}`}
          role="application"
          tabIndex={0}
          aria-label={`Liquidaciones de ${perfil.coin} por precio, con curvas acumuladas. Flechas izquierda y derecha recorren los tramos.`}
          onKeyDown={alTeclado}
          onMouseMove={(e) => setFoco(indiceDe(e.clientX, e.currentTarget))}
          onMouseLeave={() => setFoco(null)}
          onBlur={() => setFoco(null)}
          onClick={(e) => {
            const i = indiceDe(e.clientX, e.currentTarget);
            setFoco(i);
            const b = buckets[i];
            if (b.n) onSel(sel === b.desde ? null : b.desde);
          }}
          style={{ display: 'block', cursor: 'crosshair', outlineOffset: 2 }}
        >
          {/* grilla horizontal con el valor acumulado */}
          {ticksY.map((v) => (
            <g key={v}>
              <line x1={PAD.l} x2={PAD.l + anchoGraf} y1={Y(v)} y2={Y(v)} stroke={COLORES.grilla} strokeWidth="1" />
              <text x={PAD.l + anchoGraf + 6} y={Y(v) + 3} fontSize={TIPO.eje} fill={COLORES.eje} fontFamily={TIPO.mono}>{usd(v)}</text>
            </g>
          ))}
          <line x1={PAD.l} x2={PAD.l + anchoGraf} y1={base} y2={base} stroke={COLORES.grilla} strokeWidth="1" />

          {/* curvas acumuladas (relleno = el dato acumulado, no decoración) */}
          {hayLargo && (
            <g>
              <path d={area(ptsLargo, base, true)} fill={COLORES.pos} fillOpacity="0.12" />
              <path d={trazoMonotono(ptsLargo)} fill="none" stroke={COLORES.pos} strokeWidth="2" />
            </g>
          )}
          {hayCorto && (
            <g>
              <path d={area(ptsCorto, base, true)} fill={COLORES.neg} fillOpacity="0.12" />
              <path d={trazoMonotono(ptsCorto)} fill="none" stroke={COLORES.neg} strokeWidth="2" />
            </g>
          )}

          {/* barras por tramo: largos y cortos apilados */}
          {buckets.map((b, i) => {
            const x = PAD.l + (i * anchoGraf) / buckets.length;
            const hL = base - Y(b.largo);
            const hC = base - Y(b.corto);
            const activo = foco === i || sel === b.desde;
            return (
              <g key={b.desde} opacity={activo ? 1 : 0.62}>
                {b.largo > 0 && <rect x={x} y={base - hL} width={bw} height={hL} fill={COLORES.pos} />}
                {b.corto > 0 && <rect x={x} y={base - hL - hC} width={bw} height={hC} fill={COLORES.neg} />}
                {activo && <rect x={x - 0.5} y={PAD.t} width={bw + 1} height={altoGraf} fill="none" stroke={COLORES.cruz} strokeWidth="1" strokeDasharray="2 2" />}
              </g>
            );
          })}

          {/* precio de marca */}
          <line x1={xMarca} x2={xMarca} y1={PAD.t} y2={base} stroke={COLORES.texto} strokeWidth="1" strokeDasharray="4 3" />
          <text x={Math.min(xMarca + 4, w - PAD.r - 70)} y={PAD.t + 10} fontSize={TIPO.eje} fill={COLORES.texto} fontFamily={TIPO.mono}>marca {px(perfil.marca)}</text>

          {/* eje de precios */}
          {ticksX.map((p, i) => (
            <text key={i} x={X(p)} y={ALTO - 8} fontSize={TIPO.eje} fill={COLORES.eje} fontFamily={TIPO.mono} textAnchor={i === 0 ? 'start' : i === ticksX.length - 1 ? 'end' : 'middle'}>
              {px(p)}
            </text>
          ))}
          <title id={`t${id}`}>{`Liquidaciones de ${perfil.coin}`}</title>
        </svg>
      </div>
      <div className="lt-legend mt-2">
        <span className="lt-legend__item" style={{ color: COLORES.pos }}><span className="lt-legend__swatch lt-legend__swatch--box" /><span className="text-dim">largos que se liquidan abajo (barras) y su acumulado si el precio baja</span></span>
        <span className="lt-legend__item" style={{ color: COLORES.neg }}><span className="lt-legend__swatch lt-legend__swatch--box" /><span className="text-dim">cortos que se liquidan arriba y su acumulado si el precio sube</span></span>
      </div>
      {(c.fueraDeLado.largo > 0 || c.fueraDeLado.corto > 0) && (
        <p className="mt-1 text-[length:var(--fs-2xs)] text-faint">
          {usd(c.fueraDeLado.largo + c.fueraDeLado.corto)} aparecen del lado contrario de la marca estimada (se ven en las barras, no en las curvas): la marca es una estimación.
        </p>
      )}
      <span className="lt-sr">
        Acumulado: {usd(c.totalLargo)} de largos si el precio baja hasta el borde del rango, {usd(c.totalCorto)} de cortos si sube.
      </span>
    </div>
  );
}
