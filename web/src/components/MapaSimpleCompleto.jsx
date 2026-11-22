import { useMemo, useState } from 'react';
import { Card } from './shell/AppShell.jsx';
import { TIERS, fmtCorto, techoRedondo } from '../lib/mapaSimple.js';
import { perfilDesde } from '../lib/perfilEventos.js';
import { csvDeVentana, jsonDeVentana, nivelesDesdePerfil, ventanaDeMapa } from '../lib/mapaAvanzado.js';

/**
 * Mapa Simple COMPLETO: barras por precio apiladas por apalancamiento + acumulado desde el precio (rojo hacia abajo, verde hacia arriba), con una VENTANA de rango
 * arbitraria (navegador) y exportación de lo que se está viendo. Es vista sobre lo que el modelo por eventos ya calculó: no recalcula nada. Las barras son la
 * importancia relativa de cada zona en USD ESTIMADOS por el modelo, no contratos.
 */
const COLORES = { x10: '#3f3da8', x25: '#1d4fb8', x50: '#ff9a5c', x100: '#ff5a0a' };
const TFS = ['5m', '15m', '1h', '4h', '1d'];
const PRESETS = [[-3, 3], [-5, 5], [-10, 10], [-15, 15], [-30, 30]];
const TOPE = 30;                                         // el rango total que se calcula y se navega, en % a cada lado
const W = 1000;
const H = 330;
const M = { l: 62, r: 66, t: 14, b: 34 };
const fmtPrecio = (p) => (p >= 1000 ? Math.round(p).toLocaleString('es-AR') : p >= 10 ? p.toFixed(2) : p.toFixed(4));
const pct = (v) => `${v >= 0 ? '+' : '−'}${Math.abs(v).toFixed(1)}%`;

function descargar(nombre, texto, mime) {
  const url = URL.createObjectURL(new Blob([texto], { type: `${mime};charset=utf-8` }));
  const a = document.createElement('a');
  a.href = url;
  a.download = nombre;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export default function MapaSimpleCompleto({ datos, simbolo }) {
  const [tfId, setTfId] = useState('4h');
  const [desde, setDesde] = useState(-10);
  const [hasta, setHasta] = useState(10);
  const [visibles, setVisibles] = useState(TIERS);
  const [hover, setHover] = useState(null);

  const tf = datos?.timeframes?.[tfId] ?? null;
  const perfil = useMemo(() => (tf ? perfilDesde(tf) : null), [tf]);
  const precio = perfil?.precio ?? tf?.price ?? null;
  const niveles = useMemo(() => nivelesDesdePerfil(perfil), [perfil]);

  const general = useMemo(() => (precio ? ventanaDeMapa(niveles, precio, -TOPE, TOPE, { nBarras: 120, tiers: visibles, maxPct: TOPE }) : null), [niveles, precio, visibles]);
  const ventana = useMemo(() => (precio ? ventanaDeMapa(niveles, precio, desde, hasta, { nBarras: 120, tiers: visibles, maxPct: TOPE }) : null), [niveles, precio, desde, hasta, visibles]);

  if (!tf) return <Card><p className="text-sm text-faint">{datos ? `El mapa de ${simbolo} no trae el timeframe ${tfId}.` : 'Cargando…'}</p></Card>;
  if (!ventana) return <Card><p className="text-sm text-faint">Sin precio de referencia.</p></Card>;

  const sinDatos = ventana.maxBarra === 0;
  const yMax = techoRedondo(ventana.maxBarra || 1);
  const cumMax = techoRedondo(Math.max(...ventana.cumAbajo.map((p) => p.valor), ...ventana.cumArriba.map((p) => p.valor), 1));
  const iw = W - M.l - M.r;
  const ih = H - M.t - M.b;
  const x = (p) => M.l + ((p - ventana.lo) / (ventana.hi - ventana.lo)) * iw;
  const y = (v) => M.t + ih - (v / yMax) * ih;
  const yc = (v) => M.t + ih - (v / cumMax) * ih;
  const bw = iw / (ventana.barras.length || 1);
  const linea = (pts) => pts.map((p) => `${x(p.precio).toFixed(1)},${yc(p.valor).toFixed(1)}`).join(' ');
  const barraHover = hover != null ? ventana.barras[hover] : null;
  const alternar = (t) => setVisibles((v) => (v.includes(t) ? (v.length > 1 ? v.filter((z) => z !== t) : v) : [...v, t].sort((a, b) => TIERS.indexOf(a) - TIERS.indexOf(b))));

  // vista general (todo el rango navegable) con la ventana sombreada
  const gx = (p) => ((p - general.lo) / (general.hi - general.lo)) * 1000;
  const gMax = general.maxBarra || 1;
  const gw = 1000 / (general.barras.length || 1);
  const nombre = `${simbolo}_${tfId}_${desde}a${hasta}pct`;

  return (
    <div className="flex flex-col gap-4">
      <Card>
        <div className="flex flex-wrap items-end gap-4">
          <label className="flex flex-col gap-1">
            <span className="text-[10px] uppercase tracking-wider text-faint">Timeframe del modelo</span>
            <select value={tfId} onChange={(e) => setTfId(e.target.value)} className="rounded border border-line bg-surface-2 px-2 py-1.5 text-xs text-gray-200">
              {TFS.filter((t) => datos?.timeframes?.[t]).map((t) => <option key={t} value={t}>{t}</option>)}
            </select>
          </label>
          <fieldset className="flex flex-col gap-1">
            <legend className="text-[10px] uppercase tracking-wider text-faint">Apalancamientos</legend>
            <div className="flex gap-2">
              {TIERS.map((t) => (
                <label key={t} className="flex items-center gap-1 text-xs text-gray-300">
                  <input type="checkbox" checked={visibles.includes(t)} onChange={() => alternar(t)} />
                  <span style={{ color: COLORES[t] }}>■</span> {t}
                </label>
              ))}
            </div>
          </fieldset>
          <div className="flex flex-col gap-1">
            <span className="text-[10px] uppercase tracking-wider text-faint">Rango rápido</span>
            <div className="flex gap-1">
              {PRESETS.map(([a, b]) => (
                <button key={b} type="button" className={`lt-btn${desde === a && hasta === b ? ' is-active' : ''}`} onClick={() => { setDesde(a); setHasta(b); }}>±{b}%</button>
              ))}
            </div>
          </div>
          <div className="ml-auto flex gap-1" role="group" aria-label="Exportar lo que se ve">
            <button type="button" className="lt-btn" disabled={sinDatos} onClick={() => descargar(`${nombre}.csv`, csvDeVentana(ventana, { simbolo }), 'text/csv')}>Exportar CSV</button>
            <button type="button" className="lt-btn" disabled={sinDatos} onClick={() => descargar(`${nombre}.json`, jsonDeVentana(ventana, { simbolo, generado: datos?.generado_at ?? null }), 'application/json')}>Exportar JSON</button>
          </div>
        </div>

        <div className="mt-4" aria-label="Navegador de rango">
          <div className="mb-1 flex items-center justify-between text-[11px] text-faint">
            <span>Navegador: ventana de <span className="text-gray-300">{pct(desde)}</span> a <span className="text-gray-300">{pct(hasta)}</span> del precio ({fmtPrecio(precio * (1 + desde / 100))} a {fmtPrecio(precio * (1 + hasta / 100))})</span>
            <span>vista general ±{TOPE}%</span>
          </div>
          <svg viewBox="0 0 1000 46" preserveAspectRatio="none" style={{ width: '100%', height: 46 }} role="img" aria-label="Vista general de todo el rango, con la ventana elegida sombreada">
            {general.barras.map((b, i) => (
              <rect key={i} x={i * gw} y={46 - (b.total / gMax) * 42} width={Math.max(0.8, gw - 0.4)} height={(b.total / gMax) * 42} fill="#8b90a3" opacity="0.55" />
            ))}
            <rect x={gx(precio * (1 + desde / 100))} y="0" width={Math.max(2, gx(precio * (1 + hasta / 100)) - gx(precio * (1 + desde / 100)))} height="46" fill="#5b8def" opacity="0.22" stroke="#5b8def" strokeWidth="1" vectorEffect="non-scaling-stroke" />
            <line x1={gx(precio)} x2={gx(precio)} y1="0" y2="46" stroke="#e7eaf0" strokeDasharray="3 3" vectorEffect="non-scaling-stroke" />
          </svg>
          <div className="mt-2 grid gap-3" style={{ gridTemplateColumns: '1fr 1fr' }}>
            <label className="flex flex-col gap-1 text-[11px] text-faint">Desde {pct(desde)}
              <input type="range" min={-TOPE} max={-1} step={1} value={desde} onChange={(e) => setDesde(Math.min(Number(e.target.value), hasta - 1))} aria-label="Límite inferior de la ventana" />
            </label>
            <label className="flex flex-col gap-1 text-[11px] text-faint">Hasta {pct(hasta)}
              <input type="range" min={1} max={TOPE} step={1} value={hasta} onChange={(e) => setHasta(Math.max(Number(e.target.value), desde + 1))} aria-label="Límite superior de la ventana" />
            </label>
          </div>
        </div>
      </Card>

      <Card title={`Mapa de liquidaciones simple · ${simbolo}`} icon="liquidity">
        {sinDatos ? (
          <p className="text-sm text-faint">No hay liquidez estimada en esa ventana con esos apalancamientos.</p>
        ) : (
          <>
            <svg viewBox={`0 0 ${W} ${H}`} style={{ width: '100%', height: 'auto' }} role="img" aria-label={`Barras de liquidación por precio de ${simbolo}`}
              onMouseLeave={() => setHover(null)}>
              {[0, 0.25, 0.5, 0.75, 1].map((f) => (
                <g key={f}>
                  <line x1={M.l} x2={W - M.r} y1={y(yMax * f)} y2={y(yMax * f)} stroke="#1e222d" />
                  <text x={M.l - 6} y={y(yMax * f) + 3} textAnchor="end" fontSize="10" fill="#8b90a3">{fmtCorto(yMax * f)}</text>
                  <text x={W - M.r + 6} y={yc(cumMax * f) + 3} fontSize="10" fill="#8b90a3">{fmtCorto(cumMax * f)}</text>
                </g>
              ))}
              {ventana.barras.map((b, i) => {
                let base = 0;
                return (
                  <g key={i} onMouseEnter={() => setHover(i)}>
                    <rect x={M.l + i * bw} y={M.t} width={bw} height={ih} fill="transparent" />
                    {TIERS.map((t) => {
                      const v = b.porTier[t];
                      if (!v || !visibles.includes(t)) return null;
                      const y0 = y(base);
                      base += v;
                      return <rect key={t} x={M.l + i * bw + 0.3} y={y(base)} width={Math.max(0.5, bw - 0.6)} height={Math.max(0, y0 - y(base))} fill={COLORES[t]} />;
                    })}
                  </g>
                );
              })}
              <polyline points={linea(ventana.cumAbajo)} fill="none" stroke="#ef5350" strokeWidth="2" />
              <polyline points={linea(ventana.cumArriba)} fill="none" stroke="#26a69a" strokeWidth="2" />
              {precio >= ventana.lo && precio <= ventana.hi && (
                <g>
                  <line x1={x(precio)} x2={x(precio)} y1={M.t} y2={M.t + ih} stroke="#e7eaf0" strokeDasharray="4 3" />
                  <text x={x(precio)} y={H - 8} textAnchor="middle" fontSize="11" fill="#e7eaf0">{fmtPrecio(precio)}</text>
                </g>
              )}
              {[ventana.lo, (ventana.lo + ventana.hi) / 2, ventana.hi].map((p, i) => (
                <text key={i} x={x(p)} y={H - 20} textAnchor={i === 0 ? 'start' : i === 2 ? 'end' : 'middle'} fontSize="10" fill="#8b90a3">{fmtPrecio(p)}</text>
              ))}
            </svg>
            <div className="mt-2 min-h-[18px] text-[11px] text-gray-300" aria-live="polite">
              {barraHover
                ? <>{fmtPrecio(barraHover.x0)}–{fmtPrecio(barraHover.x1)} ({pct((barraHover.centro / precio - 1) * 100)}): <span className="text-white">${fmtCorto(barraHover.total)}</span>
                  {TIERS.filter((t) => barraHover.porTier[t] > 0).map((t) => <span key={t} className="ml-2" style={{ color: COLORES[t] }}>{t} ${fmtCorto(barraHover.porTier[t])}</span>)}</>
                : <span className="text-faint">Pasá el mouse por una barra para ver el detalle.</span>}
            </div>
            <p className="mt-2 text-[11px] text-faint">
              <span className="text-bear">━</span> acumulado hacia abajo (longs que se liquidan si cae): ${fmtCorto(ventana.totalAbajo)} en ±{TOPE}% ·
              <span className="ml-2 text-bull">━</span> hacia arriba (shorts si sube): ${fmtCorto(ventana.totalArriba)}. Los acumulados cuentan desde el precio aunque la ventana no incluya la zona cercana.
              USD estimados por el modelo, no contratos; la altura de las barras es la importancia relativa de cada zona. Generado {datos?.generado_at ?? '—'}.
            </p>
          </>
        )}
      </Card>
    </div>
  );
}
