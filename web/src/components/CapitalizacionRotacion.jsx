import { useEffect, useMemo, useRef, useState } from 'react';
import { Card } from './shell/AppShell.jsx';
import Badge from './ui/Badge.jsx';

/**
 * CapitalizacionRotacion — capitalización de stablecoins, BTC y ETH, y la rotación entre ellas.
 *
 * Qué mide cada cosa (la página lo repite porque es fácil leerlo mal):
 *  - STABLECOINS: su circulante sí es dinero que entra o sale (se emiten contra dólares, se queman al retirarlos).
 *  - BTC y ETH: la oferta casi no se mueve, así que su capitalización es precio. Se muestra descompuesta.
 *  - Participación: el reparto ENTRE stablecoins + BTC + ETH (no la dominancia global, que va aparte).
 *  - SSR: capitalización de BTC / circulante de stablecoins, con su percentil contra el último año.
 * Sin colores de alcista o bajista: es contexto, no una señal verificada.
 *
 * Los datos los arma capitalizaciones_colector.py (DefiLlama + CoinGecko); acá sólo se dibuja.
 */

const REFRESCO_MS = 10 * 60_000;
const VENTANAS = [30, 90, 365];
const COLORES = { stable: '#fbbf24', btc: '#f97316', eth: '#818cf8' };

const nf = (d) => new Intl.NumberFormat('es-AR', { minimumFractionDigits: d, maximumFractionDigits: d });
const fmtUsd = (v) => {
  if (v == null) return '—';
  const a = Math.abs(v);
  const s = v < 0 ? '−' : '';
  return a >= 1e12 ? `${s}$${nf(2).format(a / 1e12)} T` : a >= 1e9 ? `${s}$${nf(1).format(a / 1e9)} B` : `${s}$${nf(0).format(a / 1e6)} M`;
};
const fmtPct = (v, d = 1) => (v == null ? '—' : `${v >= 0 ? '+' : '−'}${nf(d).format(Math.abs(v))}%`);
const fmtFecha = (f) => (f ? f.slice(5).split('-').reverse().join('/') : '—');

/** Gráfico simple en SVG con cruz de lectura. `series`: [{ nombre, color, datos, tipo: 'linea' | 'barras' }]. */
function Grafico({ fechas, series, formato, referencia, altura = 150 }) {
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
                    fill={v >= 0 ? '#38bdf8' : '#fb923c'} opacity={hover === i ? 1 : 0.75} />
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

function Tarjeta({ titulo, grande, lineas, nota }) {
  return (
    <div className="rounded-md border border-line-soft bg-surface-2/40 p-3">
      <p className="text-[10px] uppercase tracking-wider text-faint">{titulo}</p>
      <p className="tabular mt-0.5 text-xl font-semibold">{grande}</p>
      <div className="mt-1 space-y-0.5 text-[11px] text-dim">{lineas.map((l, i) => <p key={i}>{l}</p>)}</div>
      {nota && <p className="mt-1.5 text-[10px] leading-snug text-faint">{nota}</p>}
    </div>
  );
}

function descomposicion(d) {
  if (!d) return '—';
  return `${fmtPct(d.cap_pct)}: precio ${fmtPct(d.precio_pct)}, oferta ${fmtPct(d.oferta_pct, 2)}`;
}

export default function CapitalizacionRotacion() {
  const [d, setD] = useState(null);
  const [error, setError] = useState(null);
  const [ventana, setVentana] = useState(90);

  useEffect(() => {
    let vivo = true;
    const cargar = async () => {
      try {
        const r = await fetch('/api/capitalizaciones.json', { cache: 'no-store' });
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        const j = await r.json();
        if (vivo) { setD(j); setError(null); }
      } catch (e) {
        if (vivo) setError(e.message);
      }
    };
    cargar();
    const t = setInterval(cargar, REFRESCO_MS);
    return () => { vivo = false; clearInterval(t); };
  }, []);

  const rec = useMemo(() => {
    if (!d) return null;
    const cola = (a) => a.slice(-ventana);
    const mediana = d.resumen.ssr.mediana;
    return {
      fechas: cola(d.fechas), stable: cola(d.stable), ssr: cola(d.ssr), emision: cola(d.emision_neta),
      part: { stable: cola(d.participacion.stable), btc: cola(d.participacion.btc), eth: cola(d.participacion.eth) },
      // La rotación es el CAMBIO de participación: en nivel, BTC (72%) aplasta a las otras dos y no se ve nada.
      delta: ['stable', 'btc', 'eth'].reduce((o, k) => {
        const a = cola(d.participacion[k]);
        o[k] = a.map((v) => Math.round((v - a[0]) * 100) / 100);
        return o;
      }, {}),
      emisionTotal: cola(d.emision_neta).reduce((a, v) => a + (v ?? 0), 0), mediana,
    };
  }, [d, ventana]);

  if (!d) {
    return (
      <Card icon="flows" title="Capitalización y rotación">
        <p className="text-xs text-dim">{error ? `Todavía no hay datos de capitalización (${error}).` : 'Cargando…'}</p>
      </Card>
    );
  }

  const r = d.resumen;
  const s = r.stable;
  const dg = r.dominancia_global;
  return (
    <div className="space-y-4">
      <Card
        icon="flows"
        title="Capitalización y rotación"
        actions={(
          <div className="flex items-center gap-2">
            {d.desactualizado && <Badge tone="warn">datos desactualizados</Badge>}
            <span className="text-[10.5px] text-faint">actualizado {d.generado.replace('T', ' ').slice(0, 16)} UTC</span>
          </div>
        )}
      >
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <Tarjeta
            titulo="Stablecoins · circulante"
            grande={fmtUsd(s.circulante)}
            lineas={[
              `30 d: ${s.d30_usd >= 0 ? '+' : '−'}${fmtUsd(Math.abs(s.d30_usd))} (${fmtPct(s.d30_pct)})`,
              `7 d: ${fmtPct(s.d7_pct)} · 1 año: ${fmtPct(s.d365_pct)}`,
              `vs. máximo del año: ${fmtPct(s.desde_max_pct)}`,
            ]}
            nota="Es lo único de acá que mide dinero entrando (emisión) o saliendo (quema) del mundo cripto."
          />
          <Tarjeta
            titulo="BTC · capitalización"
            grande={fmtUsd(r.btc.cap)}
            lineas={[`30 d ${descomposicion(r.btc.d30)}`, `1 año ${descomposicion(r.btc.d365)}`]}
            nota="La oferta casi no se mueve: el cambio de capitalización es precio, no dinero entrando o saliendo."
          />
          <Tarjeta
            titulo="ETH · capitalización"
            grande={fmtUsd(r.eth.cap)}
            lineas={[`30 d ${descomposicion(r.eth.d30)}`, `1 año ${descomposicion(r.eth.d365)}`]}
          />
          <Tarjeta
            titulo="SSR · BTC / stablecoins"
            grande={r.ssr.hoy != null ? nf(2).format(r.ssr.hoy) : '—'}
            lineas={[
              `percentil ${nf(0).format(r.ssr.percentil)} del último año`,
              `mín ${nf(2).format(r.ssr.min)} · mediana ${nf(2).format(r.ssr.mediana)} · máx ${nf(2).format(r.ssr.max)}`,
            ]}
            nota="Bajo = las stablecoins pesan mucho frente a BTC (más poder de compra potencial). No está probado que anticipe el precio."
          />
        </div>

        <div className="mt-4 flex items-center gap-1.5">
          <span className="mr-1 text-[10px] uppercase tracking-wider text-faint">Ventana</span>
          {VENTANAS.map((v) => (
            <button key={v} type="button" onClick={() => setVentana(v)}
                    className={`rounded-md border px-2 py-0.5 text-[11px] ${ventana === v ? 'border-info/60 bg-info/10 text-ink' : 'border-line text-dim hover:text-ink'}`}>
              {v} d
            </button>
          ))}
        </div>

        <div className="mt-3 grid gap-4 lg:grid-cols-2">
          <div>
            <p className="mb-1 text-[11px] font-semibold">Rotación: puntos de participación ganados o perdidos en {ventana} d</p>
            <Grafico fechas={rec.fechas} referencia={0} formato={(v) => `${v >= 0 ? '+' : '−'}${nf(1).format(Math.abs(v))} pp`} series={[
              { nombre: 'Stablecoins', color: COLORES.stable, datos: rec.delta.stable, detalle: (i) => `${nf(1).format(rec.part.stable[i])}%` },
              { nombre: 'BTC', color: COLORES.btc, datos: rec.delta.btc, detalle: (i) => `${nf(1).format(rec.part.btc[i])}%` },
              { nombre: 'ETH', color: COLORES.eth, datos: rec.delta.eth, detalle: (i) => `${nf(1).format(rec.part.eth[i])}%` },
            ]} />
            <div className="mt-1 flex flex-wrap gap-3 text-[10.5px] text-dim">
              {[['Stablecoins', 'stable'], ['BTC', 'btc'], ['ETH', 'eth']].map(([t, k]) => {
                const dl = rec.delta[k][rec.delta[k].length - 1];
                return (
                  <span key={k} className="flex items-center gap-1">
                    <span className="inline-block h-2 w-2 rounded-full" style={{ background: COLORES[k] }} />
                    {t} {nf(1).format(r.participacion_hoy[k])}% ({dl >= 0 ? '+' : '−'}{nf(1).format(Math.abs(dl))} pp)
                  </span>
                );
              })}
            </div>
            <p className="mt-1 text-[10px] leading-snug text-faint">
              pp = puntos porcentuales sobre el total de estas tres. Es el reparto entre ellas, no la dominancia global (que incluye el resto del mercado: hoy BTC {nf(1).format(dg.btc)}%,
              ETH {nf(1).format(dg.eth)}%, stablecoins {nf(1).format(dg.stable)}%, según CoinGecko y DefiLlama). Si BTC baja y las stablecoins
              suben, el dinero que ya estaba se está refugiando.
            </p>
          </div>

          <div>
            <p className="mb-1 flex items-baseline justify-between text-[11px] font-semibold">
              <span>Emisión neta diaria de stablecoins</span>
              <span className="tabular text-dim">suma {ventana} d: {rec.emisionTotal >= 0 ? '+' : '−'}{fmtUsd(Math.abs(rec.emisionTotal))}</span>
            </p>
            <Grafico fechas={rec.fechas} formato={fmtUsd} series={[{ nombre: 'Emisión neta', tipo: 'barras', datos: rec.emision }]} />
            <p className="mt-1 text-[10px] leading-snug text-faint">
              Azul: se emitió más de lo que se quemó (entró dinero). Naranja: se quemó más (salió dinero).
            </p>
          </div>

          <div>
            <p className="mb-1 text-[11px] font-semibold">Circulante total de stablecoins</p>
            <Grafico fechas={rec.fechas} formato={fmtUsd} series={[{ nombre: 'Circulante', color: COLORES.stable, datos: rec.stable }]} />
          </div>

          <div>
            <p className="mb-1 text-[11px] font-semibold">SSR (línea punteada: mediana del año)</p>
            <Grafico fechas={rec.fechas} formato={(v) => nf(2).format(v)} referencia={rec.mediana}
                     series={[{ nombre: 'SSR', color: COLORES.btc, datos: rec.ssr }]} />
          </div>
        </div>
      </Card>

      <Card icon="flows" title="Emisores de stablecoins">
        <div className="overflow-x-auto">
          <table className="w-full text-[11.5px]">
            <thead>
              <tr className="text-[9.5px] uppercase tracking-wider text-faint">
                <th className="px-2 pb-2 text-left font-semibold">Emisor</th>
                <th className="px-2 pb-2 text-right font-semibold">Circulante</th>
                <th className="px-2 pb-2 text-right font-semibold">1 d</th>
                <th className="px-2 pb-2 text-right font-semibold">7 d</th>
                <th className="px-2 pb-2 text-right font-semibold">30 d</th>
                <th className="px-2 pb-2 text-right font-semibold">30 d en USD</th>
                <th className="px-2 pb-2 text-left font-semibold">Respaldo</th>
                <th className="px-2 pb-2 text-right font-semibold">Cadenas</th>
              </tr>
            </thead>
            <tbody>
              {d.emisores.map((e) => (
                <tr key={e.symbol} className="border-t border-line-soft hover:bg-surface-3">
                  <td className="px-2 py-1.5"><span className="font-semibold">{e.symbol}</span> <span className="text-faint">{e.nombre}</span></td>
                  <td className="tabular px-2 py-1.5 text-right">{fmtUsd(e.circulante)}</td>
                  <td className="tabular px-2 py-1.5 text-right text-dim">{fmtPct(e.d1_pct, 2)}</td>
                  <td className="tabular px-2 py-1.5 text-right text-dim">{fmtPct(e.d7_pct, 2)}</td>
                  <td className="tabular px-2 py-1.5 text-right font-semibold">{fmtPct(e.d30_pct, 2)}</td>
                  <td className="tabular px-2 py-1.5 text-right text-dim">{e.d30_usd == null ? '—' : `${e.d30_usd >= 0 ? '+' : '−'}${fmtUsd(Math.abs(e.d30_usd))}`}</td>
                  <td className="px-2 py-1.5 text-dim">{e.mecanismo ?? '—'}</td>
                  <td className="tabular px-2 py-1.5 text-right text-dim">{e.cadenas}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="mt-3 text-[10px] leading-relaxed text-faint">
          Qué NO dice esta pestaña: no hay evidencia propia de que la emisión o el SSR anticipen el precio (es contexto), la capitalización de BTC y ETH
          casi no mide dinero y el dato de stablecoins es diario, así que sirve para ver días y semanas, no horas. Para ver cuánto dinero real se mueve
          hacia BTC y ETH, mirá "Flujos on-chain" (entradas y salidas de exchanges). Fuentes: DefiLlama y CoinGecko.
        </p>
      </Card>
    </div>
  );
}
