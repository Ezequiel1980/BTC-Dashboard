import { useEffect, useMemo, useState } from 'react';
import { Card } from './shell/AppShell.jsx';
import Badge from './ui/Badge.jsx';
import Estado from './lt/Estado.jsx';
import Grafico from './Grafico.jsx';
import RescatesStables from './RescatesStables.jsx';
import { sondear } from '../lib/sondeo.js';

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

function Tarjeta({ titulo, grande, lineas, nota }) {
  return (
    <div className="rounded-md border border-line-soft bg-surface-2/40 p-3">
      <p className="text-[length:var(--fs-2xs)] uppercase tracking-wider text-faint">{titulo}</p>
      <p className="tabular mt-0.5 text-xl font-semibold">{grande}</p>
      <div className="mt-1 space-y-0.5 text-[length:var(--fs-2xs)] text-dim">{lineas.map((l, i) => <p key={i}>{l}</p>)}</div>
      {nota && <p className="mt-1.5 text-[length:var(--fs-2xs)] leading-snug text-faint">{nota}</p>}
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
        const r = await fetch('/api/capitalizaciones.json', { cache: 'no-cache' });
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        const j = await r.json();
        if (vivo) { setD(j); setError(null); }
      } catch (e) {
        if (vivo) setError(e.message);
      }
    };
    cargar();
    const parar = sondear(cargar, REFRESCO_MS);
    return () => { vivo = false; parar(); };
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
        {error
          ? <Estado tipo="error" compacto titulo="No se pudo leer la capitalización" texto="La lectura se vuelve a intentar sola." detalle={error} />
          : <Estado tipo="cargando" titulo="Cargando capitalización…" filas={4} />}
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
            <span className="text-[length:var(--fs-2xs)] text-faint">actualizado {d.generado.replace('T', ' ').slice(0, 16)} UTC</span>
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
          <span className="mr-1 text-[length:var(--fs-2xs)] uppercase tracking-wider text-faint">Ventana</span>
          {VENTANAS.map((v) => (
            <button key={v} type="button" onClick={() => setVentana(v)}
                    className={`rounded-md border px-2 py-0.5 text-[length:var(--fs-2xs)] ${ventana === v ? 'border-info/60 bg-info/10 text-ink' : 'border-line text-dim hover:text-ink'}`}>
              {v} d
            </button>
          ))}
        </div>

        <div className="mt-3 grid gap-4 lg:grid-cols-2">
          <div>
            <p className="mb-1 text-[length:var(--fs-2xs)] font-semibold">Rotación: puntos de participación ganados o perdidos en {ventana} d</p>
            <Grafico fechas={rec.fechas} referencia={0} formato={(v) => `${v >= 0 ? '+' : '−'}${nf(1).format(Math.abs(v))} pp`} series={[
              { nombre: 'Stablecoins', color: COLORES.stable, datos: rec.delta.stable, detalle: (i) => `${nf(1).format(rec.part.stable[i])}%` },
              { nombre: 'BTC', color: COLORES.btc, datos: rec.delta.btc, detalle: (i) => `${nf(1).format(rec.part.btc[i])}%` },
              { nombre: 'ETH', color: COLORES.eth, datos: rec.delta.eth, detalle: (i) => `${nf(1).format(rec.part.eth[i])}%` },
            ]} />
            <div className="mt-1 flex flex-wrap gap-3 text-[length:var(--fs-2xs)] text-dim">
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
            <p className="mt-1 text-[length:var(--fs-2xs)] leading-snug text-faint">
              pp = puntos porcentuales sobre el total de estas tres. Es el reparto entre ellas, no la dominancia global (que incluye el resto del mercado: hoy BTC {nf(1).format(dg.btc)}%,
              ETH {nf(1).format(dg.eth)}%, stablecoins {nf(1).format(dg.stable)}%, según CoinGecko y DefiLlama). Si BTC baja y las stablecoins
              suben, el dinero que ya estaba se está refugiando.
            </p>
          </div>

          <div>
            <p className="mb-1 flex items-baseline justify-between text-[length:var(--fs-2xs)] font-semibold">
              <span>Emisión neta diaria de stablecoins</span>
              <span className="tabular text-dim">suma {ventana} d: {rec.emisionTotal >= 0 ? '+' : '−'}{fmtUsd(Math.abs(rec.emisionTotal))}</span>
            </p>
            <Grafico fechas={rec.fechas} formato={fmtUsd} series={[{ nombre: 'Emisión neta', tipo: 'barras', datos: rec.emision }]} />
            <p className="mt-1 text-[length:var(--fs-2xs)] leading-snug text-faint">
              Azul: se emitió más de lo que se quemó (entró dinero). Naranja: se quemó más (salió dinero).
            </p>
          </div>

          <div>
            <p className="mb-1 text-[length:var(--fs-2xs)] font-semibold">Circulante total de stablecoins</p>
            <Grafico fechas={rec.fechas} formato={fmtUsd} series={[{ nombre: 'Circulante', color: COLORES.stable, datos: rec.stable }]} />
          </div>

          <div>
            <p className="mb-1 text-[length:var(--fs-2xs)] font-semibold">SSR (línea punteada: mediana del año)</p>
            <Grafico fechas={rec.fechas} formato={(v) => nf(2).format(v)} referencia={rec.mediana}
                     series={[{ nombre: 'SSR', color: COLORES.btc, datos: rec.ssr }]} />
          </div>
        </div>
      </Card>

      <Card icon="flows" title="Emisores de stablecoins">
        <div className="lt-table-wrap">
          <table className="lt-table lt-table--compact">
            <thead>
              <tr>
                <th>Emisor</th>
                <th className="is-num">Circulante</th>
                <th className="is-num">1 d</th>
                <th className="is-num">7 d</th>
                <th className="is-num">30 d</th>
                <th className="is-num">30 d en USD</th>
                <th>Respaldo</th>
                <th className="is-num">Cadenas</th>
              </tr>
            </thead>
            <tbody>
              {d.emisores.map((e) => (
                <tr key={e.symbol}>
                  <td><span className="font-semibold">{e.symbol}</span> <span className="text-faint">{e.nombre}</span></td>
                  <td className="tabular is-num">{fmtUsd(e.circulante)}</td>
                  <td className="tabular is-num lt-muted">{fmtPct(e.d1_pct, 2)}</td>
                  <td className="tabular is-num lt-muted">{fmtPct(e.d7_pct, 2)}</td>
                  <td className="tabular is-num font-semibold">{fmtPct(e.d30_pct, 2)}</td>
                  <td className="tabular is-num lt-muted">{e.d30_usd == null ? '—' : `${e.d30_usd >= 0 ? '+' : '−'}${fmtUsd(Math.abs(e.d30_usd))}`}</td>
                  <td className="lt-muted">{e.mecanismo ?? '—'}</td>
                  <td className="tabular is-num lt-muted">{e.cadenas}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="mt-3 text-[length:var(--fs-2xs)] leading-relaxed text-faint">
          Qué NO dice esta pestaña: no hay evidencia propia de que la emisión o el SSR anticipen el precio (es contexto), la capitalización de BTC y ETH
          casi no mide dinero y el dato de stablecoins es diario, así que sirve para ver días y semanas, no horas. Para ver cuánto dinero real se mueve
          hacia BTC y ETH, mirá "Flujos on-chain" (entradas y salidas de exchanges). Fuentes: DefiLlama y CoinGecko.
        </p>
      </Card>

      <RescatesStables />
    </div>
  );
}
