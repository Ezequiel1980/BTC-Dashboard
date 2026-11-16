import { useMemo, useState } from 'react';
import { TIERS, armarMapa, fmtCorto, nivelesPlanos, techoRedondo } from '../lib/mapaSimple.js';

/**
 * Mapa de liquidaciones SIMPLE: barras apiladas por nivel de precio y por apalancamiento, con el acumulado hacia abajo (rojo) y hacia arriba (verde).
 *
 * Es otra forma de mirar lo que el modelo ya calculó (los mismos niveles que el mapa de arriba, sin tiempo ni velas): el precio va en el eje horizontal y la altura de cada
 * barra es la IMPORTANCIA RELATIVA de esa zona, no un número exacto de contratos. Si el modelo por eventos está activo, usa sus niveles (todos los símbolos); si no, los
 * pools del collector (sólo BTC).
 */

const COLORES = { x10: '#3f3da8', x25: '#1d4fb8', x50: '#ff9a5c', x100: '#ff5a0a' };
const RANGOS = [3, 5, 10, 15];

const W = 1000;
const H = 330;
const M = { l: 62, r: 66, t: 14, b: 34 };

const fmtPrecio = (p) => (p >= 1000 ? Math.round(p).toLocaleString('es-AR') : p >= 10 ? p.toFixed(2) : p.toFixed(4));

export default function MapaSimple({ resumenEventos, pools, currentPrice, symbol }) {
  const [rango, setRango] = useState(10);
  const [visibles, setVisibles] = useState(TIERS);
  const [hover, setHover] = useState(null);

  const precio = currentPrice || resumenEventos?.precio || null;
  const fuente = useMemo(
    () => nivelesPlanos({ porTier: resumenEventos?.porTier || null, pools: resumenEventos ? null : pools, precio }),
    [resumenEventos, pools, precio],
  );
  const mapa = useMemo(() => (precio ? armarMapa(fuente.niveles, precio, rango, 120, visibles) : null), [fuente, precio, rango, visibles]);

  if (!precio) return null;
  const sinDatos = !mapa || mapa.maxBarra === 0;

  const yMax = techoRedondo(mapa?.maxBarra || 1);
  const cumMax = techoRedondo(Math.max(mapa?.totalAbajo || 0, mapa?.totalArriba || 0, 1));
  const iw = W - M.l - M.r;
  const ih = H - M.t - M.b;
  const x = (p) => M.l + ((p - mapa.lo) / (mapa.hi - mapa.lo)) * iw;
  const y = (v) => M.t + ih - (v / yMax) * ih;
  const yc = (v) => M.t + ih - (v / cumMax) * ih;
  const bw = iw / (mapa?.barras.length || 1);

  const linea = (pts) => pts.map((p) => `${x(p.precio).toFixed(1)},${yc(p.valor).toFixed(1)}`).join(' ');

  const alternar = (tier) => setVisibles((v) => (v.includes(tier) ? (v.length > 1 ? v.filter((t) => t !== tier) : v) : [...v, tier].sort((a, b) => TIERS.indexOf(a) - TIERS.indexOf(b))));
  const barraHover = hover != null && mapa ? mapa.barras[hover] : null;

  return (
    <section className="rounded border border-line bg-surface p-3" aria-label="Mapa de liquidaciones simple">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-[11px] font-semibold uppercase tracking-wider text-gray-500">Mapa de liquidaciones simple · {symbol}</h2>
          <p className="text-[11px] text-gray-500">
            Los mismos niveles del mapa de arriba, sin el tiempo: cuánta liquidación se acumula en cada zona de precio.
            {fuente.fuente === 'cohortes' ? ' (Modelo de cohortes.)' : ''}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
          <span className="text-gray-500">Rango</span>
          {RANGOS.map((r) => (
            <button
              key={r}
              type="button"
              onClick={() => setRango(r)}
              className={`rounded border px-2 py-0.5 ${rango === r ? 'border-accent bg-accent/15 text-gray-200' : 'border-line text-gray-400 hover:text-gray-200'}`}
            >
              ±{r}%
            </button>
          ))}
        </div>
      </div>

      <div className="mt-2 flex flex-wrap items-center justify-center gap-3 text-[11px]">
        {TIERS.map((t) => (
          <button
            key={t}
            type="button"
            onClick={() => alternar(t)}
            title="Mostrar u ocultar este apalancamiento"
            className={`flex items-center gap-1.5 ${visibles.includes(t) ? 'text-gray-300' : 'text-gray-600 line-through'}`}
          >
            <span className="inline-block h-2.5 w-2.5 rounded-sm" style={{ background: COLORES[t] }} />
            {t.slice(1)}x
          </button>
        ))}
      </div>

      {sinDatos ? (
        <p className="py-10 text-center text-sm text-gray-500">No hay liquidaciones modeladas en este rango de precio.</p>
      ) : (
        <div className="relative">
          <svg viewBox={`0 0 ${W} ${H}`} className="mt-1 w-full" role="img" aria-label="Barras de liquidación por precio y apalancamiento"
               onMouseLeave={() => setHover(null)}>
            {/* grilla y eje izquierdo (volumen por barra) */}
            {[0, 0.25, 0.5, 0.75, 1].map((f) => (
              <g key={f}>
                <line x1={M.l} x2={W - M.r} y1={y(yMax * f)} y2={y(yMax * f)} stroke="#ffffff" strokeOpacity="0.06" />
                <text x={M.l - 6} y={y(yMax * f) + 3} textAnchor="end" fontSize="10" fill="#8b949e">{fmtCorto(yMax * f)}</text>
                <text x={W - M.r + 6} y={yc(cumMax * f) + 3} fontSize="10" fill="#8b949e">{fmtCorto(cumMax * f)}</text>
              </g>
            ))}

            {/* acumulados */}
            <polygon points={`${x(mapa.cumAbajo[0]?.precio ?? precio).toFixed(1)},${yc(0)} ${linea(mapa.cumAbajo)} ${x(precio).toFixed(1)},${yc(0)}`} fill="#f85149" fillOpacity="0.13" />
            <polygon points={`${x(precio).toFixed(1)},${yc(0)} ${linea(mapa.cumArriba)} ${x(mapa.cumArriba[mapa.cumArriba.length - 1]?.precio ?? precio).toFixed(1)},${yc(0)}`} fill="#3fb950" fillOpacity="0.13" />
            <polyline points={linea(mapa.cumAbajo)} fill="none" stroke="#f85149" strokeWidth="2" />
            <polyline points={linea(mapa.cumArriba)} fill="none" stroke="#3fb950" strokeWidth="2" />

            {/* barras apiladas */}
            {mapa.barras.map((b, i) => {
              let base = 0;
              return (
                <g key={i} onMouseEnter={() => setHover(i)}>
                  <rect x={M.l + i * bw} y={M.t} width={bw} height={ih} fill="transparent" />
                  {visibles.map((t) => {
                    const v = b.porTier[t];
                    if (!v) return null;
                    const y1 = y(base + v);
                    const alto = y(base) - y1;
                    base += v;
                    return <rect key={t} x={M.l + i * bw + 0.3} y={y1} width={Math.max(0.5, bw - 0.6)} height={Math.max(0.5, alto)} fill={COLORES[t]} />;
                  })}
                </g>
              );
            })}

            {/* precio actual */}
            <line x1={x(precio)} x2={x(precio)} y1={M.t} y2={M.t + ih} stroke="#ff7b72" strokeDasharray="5 4" strokeWidth="1.3" />
            <g transform={`translate(${x(precio)},${M.t + 8})`}>
              <rect x="-46" y="-9" width="92" height="16" rx="3" fill="#161b22" stroke="#ff7b72" />
              <text textAnchor="middle" y="3" fontSize="10" fill="#ff7b72">Precio {fmtPrecio(precio)}</text>
            </g>

            {/* eje de precio */}
            {[0, 0.125, 0.25, 0.375, 0.5, 0.625, 0.75, 0.875, 1].map((f) => {
              const p = mapa.lo + (mapa.hi - mapa.lo) * f;
              return <text key={f} x={x(p)} y={H - 14} textAnchor="middle" fontSize="10" fill="#8b949e">{fmtPrecio(p)}</text>;
            })}
            <text x={12} y={M.t + ih / 2} fontSize="10" fill="#8b949e" transform={`rotate(-90 12 ${M.t + ih / 2})`} textAnchor="middle">Liquidaciones por zona ({fuente.unidad})</text>
            <text x={W - 10} y={M.t + ih / 2} fontSize="10" fill="#8b949e" transform={`rotate(90 ${W - 10} ${M.t + ih / 2})`} textAnchor="middle">Acumulado</text>
          </svg>

          {barraHover && (
            <div className="pointer-events-none absolute left-1/2 top-2 -translate-x-1/2 rounded border border-line bg-surface-2 px-2.5 py-1.5 text-[11px] text-gray-300 shadow">
              <div className="font-medium">{fmtPrecio(barraHover.x0)} – {fmtPrecio(barraHover.x1)} <span className="text-gray-500">({barraHover.centro > precio ? 'arriba' : 'abajo'} del precio)</span></div>
              {TIERS.filter((t) => visibles.includes(t) && barraHover.porTier[t] > 0).map((t) => (
                <div key={t} className="flex items-center gap-1.5">
                  <span className="inline-block h-2 w-2 rounded-sm" style={{ background: COLORES[t] }} />
                  {t.slice(1)}x: {fmtCorto(barraHover.porTier[t])}
                </div>
              ))}
              <div className="text-gray-400">total {fmtCorto(barraHover.total)}</div>
            </div>
          )}
        </div>
      )}

      {!sinDatos && (
        <p className="mt-1 text-center text-[11px] text-gray-500">
          <span className="text-bear">Si cae: {fmtCorto(mapa.totalAbajo)} de longs por liquidarse</span> ·{' '}
          <span className="text-bull">Si sube: {fmtCorto(mapa.totalArriba)} de shorts por liquidarse</span> (hasta ±{rango}%)
        </p>
      )}

      <details className="mt-2 text-[11px] leading-relaxed text-gray-400">
        <summary className="cursor-pointer text-gray-500">¿Cómo se lee?</summary>
        <ul className="mt-1 list-disc space-y-0.5 pl-5">
          <li><b>Eje horizontal:</b> nivel de precio. La línea punteada es el precio actual.</li>
          <li><b>Barras:</b> cuánta liquidación modelada hay en esa zona, separada por apalancamiento. Una barra alta es una zona donde, si el precio llega, se cierran muchas posiciones de golpe.</li>
          <li><b>Curva roja:</b> a la izquierda del precio, el acumulado de longs que se liquidarían si el precio cae hasta cada nivel. <b>Curva verde:</b> a la derecha, el de shorts si sube.</li>
          <li>Es <b>importancia relativa</b>, no el número exacto de contratos. Los niveles del mapa son una estimación a partir del interés abierto y no de las posiciones reales de nadie.</li>
        </ul>
      </details>
    </section>
  );
}
