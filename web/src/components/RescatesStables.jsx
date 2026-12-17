import { useEffect, useMemo, useState } from 'react';
import { Card } from './shell/AppShell.jsx';
import Badge from './ui/Badge.jsx';
import Estado from './lt/Estado.jsx';
import Grafico from './Grafico.jsx';
import { agrupar } from '../lib/rescatesAgrupar.js';
import { sondear } from '../lib/sondeo.js';

/**
 * RescatesStables — rescates (redeems) y emisiones de stablecoins con HISTORIA de años, para buscar patrones.
 *
 * Lo que hay y lo que NO (se repite en pantalla):
 *  - USDC: quemas hechas por las direcciones de Circle en Ethereum = rescates. Los puentes (CCTP) no cuentan: pasar USDC a
 *    otra cadena no saca dólares del sistema. Es sólo Ethereum (USDC vive en más de 160 cadenas).
 *  - USDT: eventos Issue/Redeem de la TESORERÍA de Tether (Ethereum y TRON): lotes de miles de millones, no rescates de
 *    clientes uno por uno.
 *  - El precio de BTC va debajo, en la misma escala de tiempo, para comparar a ojo. Es contexto: no se afirma que un rescate
 *    anticipe nada.
 * Los datos los arma rescates_colector.py (Tenderly + TronGrid + Binance); acá sólo se agrupa y se dibuja.
 */

const REFRESCO_MS = 15 * 60_000;
const RANGOS = [{ id: 90, t: '90 d' }, { id: 365, t: '1 año' }, { id: 1095, t: '3 años' }, { id: 0, t: 'Todo' }];
const AGRUPAR = [{ id: 'dia', t: 'Diario' }, { id: 'semana', t: 'Semanal' }, { id: 'mes', t: 'Mensual' }];
const nf = (d) => new Intl.NumberFormat('es-AR', { minimumFractionDigits: d, maximumFractionDigits: d });
const fmtUsd = (v) => {
  if (v == null) return '—';
  const a = Math.abs(v);
  const s = v < 0 ? '−' : '';
  return a >= 1e12 ? `${s}$${nf(2).format(a / 1e12)} T` : a >= 1e9 ? `${s}$${nf(1).format(a / 1e9)} B` : a >= 1e6 ? `${s}$${nf(0).format(a / 1e6)} M` : `${s}$${nf(0).format(a)}`;
};
const fmtPct = (v) => (v == null ? '—' : `${v >= 0 ? '+' : '−'}${nf(0).format(Math.abs(v))}%`);
const MESES = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'];

function Tarjeta({ titulo, grande, lineas }) {
  return (
    <div className="rounded-md border border-line-soft bg-surface-2/40 p-3">
      <p className="text-[length:var(--fs-2xs)] uppercase tracking-wider text-faint">{titulo}</p>
      <p className="tabular mt-0.5 text-xl font-semibold">{grande}</p>
      <div className="mt-1 space-y-0.5 text-[length:var(--fs-2xs)] text-dim">{lineas.map((l, i) => <p key={i}>{l}</p>)}</div>
    </div>
  );
}

function Selector({ valor, onChange, opciones, titulo }) {
  return (
    <div className="flex items-center gap-1.5">
      <span className="mr-1 text-[length:var(--fs-2xs)] uppercase tracking-wider text-faint">{titulo}</span>
      {opciones.map((o) => (
        <button key={o.id} type="button" onClick={() => onChange(o.id)}
                className={`rounded-md border px-2 py-0.5 text-[length:var(--fs-2xs)] ${valor === o.id ? 'border-info/60 bg-info/10 text-ink' : 'border-line text-dim hover:text-ink'}`}>
          {o.t}
        </button>
      ))}
    </div>
  );
}

/** Tabla año × mes de rescates de USDC: sirve para ver estacionalidad y ciclos de un vistazo. */
function MapaMensual({ fechas, valores }) {
  const { anios, celdas, max } = useMemo(() => {
    const m = new Map();
    fechas.forEach((f, i) => m.set(f.slice(0, 7), (m.get(f.slice(0, 7)) ?? 0) + valores[i]));
    const anios = [...new Set(fechas.map((f) => f.slice(0, 4)))];
    return { anios, celdas: m, max: Math.max(...m.values(), 1) };
  }, [fechas, valores]);
  const hoy = fechas[fechas.length - 1].slice(0, 7);
  return (
    <div className="lt-table-wrap">
      <table className="lt-table lt-table--compact">
        <thead>
          <tr>
            <th>Año</th>
            {MESES.map((m) => <th key={m} className="is-num">{m}</th>)}
            <th className="is-num">Total</th>
          </tr>
        </thead>
        <tbody>
          {anios.map((a) => {
            let total = 0;
            return (
              <tr key={a}>
                <td className="font-semibold lt-muted">{a}</td>
                {MESES.map((_, k) => {
                  const clave = `${a}-${String(k + 1).padStart(2, '0')}`;
                  const v = celdas.get(clave);
                  if (v != null) total += v;
                  const futuro = clave > hoy;
                  return (
                    <td key={k} className="tabular is-num" title={v != null ? fmtUsd(v) : ''} style={v ? { background: `rgba(56,189,248,${Math.min(0.75, 0.06 + 0.7 * (v / max))})` } : undefined}>
                      {futuro || v == null ? '' : v === 0 ? '·' : nf(v >= 1e10 ? 0 : 1).format(v / 1e9)}
                    </td>
                  );
                })}
                <td className="tabular is-num font-semibold">{nf(0).format(total / 1e9)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="mt-1 text-[length:var(--fs-2xs)] text-faint">Miles de millones de USD rescatados por mes (más oscuro = más). "·" = mes sin rescates.</p>
    </div>
  );
}

export default function RescatesStables() {
  const [d, setD] = useState(null);
  const [error, setError] = useState(null);
  const [rango, setRango] = useState(365);
  const [modo, setModo] = useState(null);               // null = automático según el rango

  useEffect(() => {
    let vivo = true;
    const cargar = async () => {
      try {
        const r = await fetch('/api/rescates.json', { cache: 'no-cache' });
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

  const agrup = modo ?? (rango === 90 ? 'dia' : rango === 365 ? 'semana' : 'mes');
  const rec = useMemo(() => {
    if (!d) return null;
    const n = rango === 0 ? d.fechas.length : Math.min(rango, d.fechas.length);
    const f = d.fechas.slice(-n);
    const redeem = agrupar(f, d.usdc_redeem.slice(-n), agrup, 'suma');
    const btc = agrupar(f, d.btc_cierre.slice(-n), agrup, 'ultimo');
    // Tesorería de Tether: emisión neta acumulada (Issue − Redeem) por día, desde el primer evento
    const neto = new Map();
    for (const e of d.usdt_eventos) neto.set(e.t.slice(0, 10), (neto.get(e.t.slice(0, 10)) ?? 0) + (e.tipo === 'issue' ? e.usd : -e.usd));
    const previo = d.usdt_eventos.filter((e) => e.t.slice(0, 10) < f[0]).reduce((a, e) => a + (e.tipo === 'issue' ? e.usd : -e.usd), 0);
    let acum = previo;
    const acumulado = f.map((dia) => { acum += neto.get(dia) ?? 0; return acum; });
    return { redeem, btc, tether: agrupar(f, acumulado, agrup, 'ultimo') };
  }, [d, rango, agrup]);

  if (!d) {
    return (
      <Card icon="flows" title="Rescates de stablecoins (historial)">
        {error
          ? <Estado tipo="error" compacto titulo="No se pudo leer el historial de rescates" texto="La lectura se vuelve a intentar sola." detalle={error} />
          : <Estado tipo="cargando" titulo="Cargando rescates…" filas={4} />}
      </Card>
    );
  }

  const u = d.resumen.usdc;
  const v = (k) => u[k];
  const linea = (k) => (v(k) ? `${fmtPct(v(k).cambio_pct)} vs. los ${k.slice(1)} d anteriores (${fmtUsd(v(k).anterior_usd)})` : '—');
  const tt = d.resumen.usdt;
  return (
    <Card
      icon="flows"
      title="Rescates de stablecoins (historial)"
      actions={(
        <div className="flex items-center gap-2">
          {d.avisos && <Badge tone="warn">fuente con problemas</Badge>}
          <span className="text-[length:var(--fs-2xs)] text-faint">actualizado {d.generado.replace('T', ' ').slice(0, 16)} UTC</span>
        </div>
      )}
    >
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Tarjeta titulo="USDC rescatado · 30 d" grande={fmtUsd(v('d30')?.usd)} lineas={[linea('d30')]} />
        <Tarjeta titulo="USDC rescatado · 90 d" grande={fmtUsd(v('d90')?.usd)} lineas={[linea('d90')]} />
        <Tarjeta titulo="USDC rescatado · 1 año" grande={fmtUsd(v('d365')?.usd)} lineas={[linea('d365'), `días con rescates: ${u.dias_con_rescate_365} de 365`]} />
        <Tarjeta titulo="Mayor día de la historia" grande={fmtUsd(u.mayor_dia?.usd)} lineas={[u.mayor_dia?.fecha ?? '—', `acumulado desde 2018: ${fmtUsd(u.total)}`]} />
      </div>

      <div className="mt-4 flex flex-wrap items-center gap-4">
        <Selector titulo="Rango" valor={rango} onChange={setRango} opciones={RANGOS} />
        <Selector titulo="Agrupar" valor={agrup} onChange={setModo} opciones={AGRUPAR} />
      </div>

      <div className="mt-3 grid gap-4 lg:grid-cols-2">
        <div>
          <p className="mb-1 text-[length:var(--fs-2xs)] font-semibold">Rescates de USDC (Circle, Ethereum)</p>
          <Grafico fechas={rec.redeem.fechas} formato={fmtUsd} series={[{ nombre: 'Rescatado', tipo: 'barras', color: '#38bdf8', datos: rec.redeem.datos }]} />
        </div>
        <div>
          <p className="mb-1 text-[length:var(--fs-2xs)] font-semibold">Precio de BTC (cierre) en la misma escala de tiempo</p>
          <Grafico fechas={rec.btc.fechas} formato={(x) => `$${nf(0).format(x)}`} series={[{ nombre: 'BTC', color: '#f97316', datos: rec.btc.datos.map((x) => x ?? null) }]} />
        </div>
      </div>
      <p className="mt-1 text-[length:var(--fs-2xs)] leading-snug text-faint">
        Sólo Ethereum y sólo quemas de las direcciones de Circle: los puentes (CCTP) no cuentan porque pasar USDC a otra cadena no saca dólares del sistema.
        La fecha de cada evento se interpola entre bloques de referencia (error de minutos). Se muestra el precio al lado como contexto: no se afirma que un rescate anticipe nada.
      </p>

      <div className="mt-4">
        <p className="mb-1 text-[length:var(--fs-2xs)] font-semibold">Mapa mensual de rescates de USDC</p>
        <MapaMensual fechas={d.fechas} valores={d.usdc_redeem} />
      </div>

      <div className="mt-5 grid gap-4 lg:grid-cols-2">
        <div>
          <p className="mb-1 text-[length:var(--fs-2xs)] font-semibold">Tesorería de Tether: emisión neta acumulada (Issue − Redeem)</p>
          <Grafico fechas={rec.tether.fechas} formato={fmtUsd} series={[{ nombre: 'Issue − Redeem', color: '#fbbf24', datos: rec.tether.datos }]} />
          <div className="mt-1 space-y-0.5 text-[length:var(--fs-2xs)] text-dim">
            {['ethereum', 'tron'].map((c) => (
              <p key={c}>
                <span className="font-semibold capitalize">{c === 'tron' ? 'TRON' : 'Ethereum'}</span> · últimos 365 d: Issue {fmtUsd(tt[c].issue_365d)}, Redeem {fmtUsd(tt[c].redeem_365d)}
                · desde el inicio: Issue {fmtUsd(tt[c].issue_total)}, Redeem {fmtUsd(tt[c].redeem_total)} ({tt[c].eventos} eventos)
              </p>
            ))}
          </div>
        </div>
        <div>
          <p className="mb-1 text-[length:var(--fs-2xs)] font-semibold">Últimos eventos de la tesorería de Tether</p>
          <table className="lt-table lt-table--compact">
            <thead>
              <tr>
                <th>Fecha</th>
                <th>Cadena</th>
                <th>Evento</th>
                <th className="is-num">Monto</th>
              </tr>
            </thead>
            <tbody>
              {d.usdt_eventos.slice(0, 12).map((e) => (
                <tr key={e.tx + e.tipo}>
                  <td className="tabular lt-muted">{e.t.slice(0, 10)}</td>
                  <td className="lt-muted">{e.cadena === 'tron' ? 'TRON' : 'Ethereum'}</td>
                  <td><Badge tone="muted" size="sm">{e.tipo === 'issue' ? 'emisión' : 'rescate'}</Badge></td>
                  <td className="tabular is-num font-semibold">{fmtUsd(e.usd)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="mt-1 text-[length:var(--fs-2xs)] leading-snug text-faint">
            Son operaciones de la tesorería (lotes de miles de millones), no rescates de clientes uno por uno: unas decenas por año.
          </p>
        </div>
      </div>
    </Card>
  );
}
