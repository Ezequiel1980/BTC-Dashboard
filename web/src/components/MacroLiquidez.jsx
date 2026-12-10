import { useEffect, useRef, useState } from 'react';
import { AreaSeries, ColorType, CrosshairMode, createChart } from 'lightweight-charts';
import SerieSvg from './graficos/SerieSvg.jsx';
import { COLORES, TIPO } from '../lib/graficos/tema.js';
import { Card } from './shell/AppShell.jsx';
import Badge from './ui/Badge.jsx';
import Estado from './lt/Estado.jsx';
import TreasuryDrain from './TreasuryDrain.jsx';
import KpiCard, { KpiGrid } from './ui/KpiCard.jsx';
import { percentil, resumenCot, tramo } from '../lib/macroContexto.js';
import { ESTADOS, EXPLICACIONES, balance, escenariosLiquidez, senales } from '../lib/macroSenales.js';
import { edadDias, mesesDisponibles, nombreMes, nombreSemana } from '../lib/analisisMacro.js';

/**
 * Macro y liquidez: liquidez neta de la Fed, presión de efectivo en el mercado de fondeo, curva de tasas y posiciones de la CFTC en los
 * futuros CME de BTC y ETH, con historia. Lo escribe contexto_macro.py (/api/macro-contexto.json).
 *
 * ES CONTEXTO, NO UNA SEÑAL: no se validó contra el retorno de BTC ni alimenta el régimen del informe.
 */
// Colores de los tokens de lt.css (lib/graficos/tema.js). El fondo es transparente: el gráfico toma el de la tarjeta.
const THEME = { grid: COLORES.grilla, text: COLORES.eje, border: COLORES.bordeTip, linea: COLORES.serie[0] };
const TRAMOS = [{ id: '1y', t: '1 año' }, { id: '3y', t: '3 años' }, { id: 'todo', t: 'Desde 2021' }];

const t2 = (v) => (v == null ? '—' : `${v.toFixed(2)} T`);                     // T = billones en español (1e12, trillion): igual que el informe
const sgn = (v, d = 2) => (v == null ? '—' : `${v >= 0 ? '+' : '−'}${Math.abs(v).toFixed(d)}`);
const n0 = (v) => (v == null ? '—' : v.toLocaleString('es-ES'));
const sn0 = (v) => (v == null ? '—' : `${v >= 0 ? '+' : '−'}${Math.abs(v).toLocaleString('es-ES')}`);
const pc = (v, d = 1) => (v == null ? '—' : `${v >= 0 ? '+' : '−'}${Math.abs(v * 100).toFixed(d)}%`);

function GraficoLiquidez({ serie }) {
  const cont = useRef(null);
  const chartRef = useRef(null);
  const lineaRef = useRef(null);

  useEffect(() => {
    const chart = createChart(cont.current, {
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: 'rgba(0,0,0,0)' }, textColor: THEME.text, fontFamily: TIPO.mono, fontSize: TIPO.eje, attributionLogo: false },
      grid: { vertLines: { visible: false }, horzLines: { color: THEME.grid } },
      rightPriceScale: { borderColor: THEME.border },
      timeScale: { borderColor: THEME.border },
      // Cruz pegada a los puntos de la serie: se lee el valor real de cada día, no uno interpolado.
      crosshair: { mode: CrosshairMode.Magnet, vertLine: { color: COLORES.cruz, labelBackgroundColor: COLORES.fondoTip }, horzLine: { color: COLORES.cruz, labelBackgroundColor: COLORES.fondoTip } },
    });
    // Área con degradé del color de la serie (opaco arriba, transparente abajo). No se usa LineType.Curved: puede pasarse de los extremos.
    lineaRef.current = chart.addSeries(AreaSeries, {
      lineColor: THEME.linea, lineWidth: 2, topColor: 'rgba(110,168,254,0.28)', bottomColor: 'rgba(110,168,254,0)',
      crosshairMarkerRadius: 4, priceFormat: { type: 'custom', formatter: (p) => `${p.toFixed(2)} T` },
    });
    chartRef.current = chart;
    return () => { chart.remove(); chartRef.current = lineaRef.current = null; };
  }, []);

  useEffect(() => {
    lineaRef.current?.setData(serie.map((x) => ({ time: x.fecha, value: x.neta_t })));
    chartRef.current?.timeScale().fitContent();
  }, [serie]);

  return <div ref={cont} style={{ width: '100%', height: 320 }} data-testid="grafico-liquidez" />;
}

function SerieSpread({ serie }) {
  // Una línea con el cero marcado. SVG propio (SerieSvg): ~270 puntos, sin necesidad de una librería.
  if (!serie?.length) return null;
  return (
    <SerieSvg datos={serie.map((x) => x[1])} fechas={serie.map((x) => x[0])} altura={90} cero etiqueta="SOFR menos IORB, últimos 12 meses"
              formato={(v) => `${v >= 0 ? '+' : '−'}${Math.abs(v).toFixed(1)} pb`} />
  );
}

function CotTabla({ mercado, simbolo }) {
  const r = resumenCot(mercado);
  if (!r) return <Estado tipo="vacio" compacto titulo="Sin datos del COT" texto="No hay posiciones para resumir en este mercado." />;
  return (
    <div className="lt-table-wrap">
      <table className="lt-table lt-table--compact">
        <thead>
          <tr>
            <th>Categoría</th>
            <th className="is-num">Largos</th>
            <th className="is-num">Cortos</th>
            <th className="is-num">Neto</th>
            <th className="is-num">Cambio sem.</th>
            <th className="is-num">Neto / interés abierto</th>
            <th className="is-num" title="Dónde está el neto/OI de hoy dentro de toda la historia mostrada">Percentil histórico</th>
          </tr>
        </thead>
        <tbody>
          {r.filas.map((f) => (
            <tr key={f.clave}>
              <td title={f.nota}>{f.nombre}</td>
              <td className="tabular is-num lt-muted">{n0(f.largos)}</td>
              <td className="tabular is-num lt-muted">{n0(f.cortos)}</td>
              <td className={`tabular is-num font-semibold ${f.neto >= 0 ? 'lt-pos' : 'lt-neg'}`}>{sn0(f.neto)}</td>
              <td className="tabular is-num lt-muted">{sn0(f.cambioSemanal)}</td>
              <td className="tabular is-num lt-muted">{pc(f.netoPctOi)}</td>
              <td className="tabular is-num lt-muted">{f.percentil == null ? '—' : `${f.percentil.toFixed(0)}%`}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-2 text-[length:var(--fs-2xs)] text-faint">
        {simbolo} · reporte del {r.fecha} (martes; se publica el viernes) · interés abierto {n0(r.oi)} contratos · {r.semanas} semanas de historia.
        Contratos CME de futuros solos, {mercado.contrato}. Cada categoría se compara sólo con su propia historia: el neto de una no se resta del de otra.
      </p>
    </div>
  );
}


const PUNTO = { favorable: 'bg-bull', neutral: 'bg-warn', adverso: 'bg-bear', 'sin-dato': 'bg-faint' };
const TEXTO = { favorable: 'text-bull', neutral: 'text-warn', adverso: 'text-bear', 'sin-dato': 'text-faint' };

/** Desplegable "¿Cómo funciona?" con qué es, cómo se lee y qué cuidado tener. */
function Explica({ tema, titulo = '¿Cómo funciona y cómo se lee?' }) {
  const e = EXPLICACIONES[tema];
  if (!e) return null;
  return (
    <details className="mt-3 rounded-lg border border-line-soft px-3 py-2 text-xs text-dim" data-testid={`explica-${tema}`}>
      <summary className="cursor-pointer font-semibold text-gray-300">{titulo}</summary>
      <p className="mt-2"><b className="text-gray-200">Qué es. </b>{e.que}</p>
      <p className="mt-1.5"><b className="text-gray-200">Cómo leerlo. </b>{e.como}</p>
      <p className="mt-1.5"><b className="text-gray-200">Ojo. </b>{e.ojo}</p>
    </details>
  );
}

/** Línea mínima de una serie [[fecha, valor], ...]. `col` elige la columna de valor (para series con varias). */
function Spark({ serie, col = 1, alto = 64, cero = false, etiqueta }) {
  const filas = (serie ?? []).filter((x) => Number.isFinite(x[col]));
  if (filas.length < 2) return null;
  return (
    <SerieSvg datos={filas.map((x) => x[col])} fechas={filas.map((x) => x[0])} altura={alto} cero={cero} etiqueta={etiqueta}
              formato={(v) => v.toLocaleString('es-ES', { maximumFractionDigits: 2 })} />
  );
}

function LecturaConjunto({ d }) {
  const ls = senales(d);
  const b = balance(ls);
  const grupos = [...new Set(ls.map((l) => l.grupo))];
  return (
    <Card title="Lectura de conjunto" icon="regime">
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <span className="font-semibold text-gray-100" data-testid="macro-balance-texto">{b.texto}</span>
        <span className="flex items-center gap-3 text-xs text-dim">
          <span><span className="mr-1 inline-block h-2 w-2 rounded-full bg-bull" />{b.favorable} favorables</span>
          <span><span className="mr-1 inline-block h-2 w-2 rounded-full bg-warn" />{b.neutral} neutrales</span>
          <span><span className="mr-1 inline-block h-2 w-2 rounded-full bg-bear" />{b.adverso} adversas</span>
        </span>
      </div>
      <p className="mt-2 text-[length:var(--fs-2xs)] text-faint">
        Cada fila convierte un dato en un estado con una regla fija y visible (umbrales de uso común, no calibrados contra BTC). Describen cómo está hoy el clima
        de liquidez y de riesgo; no predicen el precio. Tocá una fila para ver la regla y cómo se lee el dato.
      </p>
      <div className="mt-3 flex flex-col gap-4">
        {grupos.map((g) => (
          <div key={g}>
            <h3 className="mb-1 text-[length:var(--fs-2xs)] font-semibold uppercase tracking-wider text-faint">{g}</h3>
            <div className="flex flex-col divide-y divide-line-soft rounded-lg border border-line-soft">
              {ls.filter((l) => l.grupo === g).map((l) => {
                const e = EXPLICACIONES[l.tema];
                return (
                  <details key={l.id} className="group px-3 py-2" data-testid={`lectura-${l.id}`}>
                    <summary className="flex cursor-pointer flex-wrap items-center gap-x-3 gap-y-1 text-xs">
                      <span className={`inline-block h-2.5 w-2.5 shrink-0 rounded-full ${PUNTO[l.estado]}`} />
                      <span className="min-w-[200px] font-semibold text-gray-200">{l.titulo}</span>
                      <span className="tabular text-dim">{l.valor}</span>
                      <span className={`ml-auto font-semibold ${TEXTO[l.estado]}`}>{ESTADOS[l.estado]}</span>
                    </summary>
                    <div className="mt-2 text-xs text-dim">
                      <p className="text-gray-300">{l.lectura}</p>
                      {l.regla && <p className="mt-1"><b className="text-gray-200">Regla. </b>{l.regla}</p>}
                      {l.percentil != null && <p className="mt-1"><b className="text-gray-200">Contra su historia. </b>percentil {l.percentil.toFixed(0)} (el {l.percentil.toFixed(0)} % de las observaciones fue igual o menor).</p>}
                      {e && (
                        <>
                          <p className="mt-1.5"><b className="text-gray-200">Qué es. </b>{e.que}</p>
                          <p className="mt-1.5"><b className="text-gray-200">Cómo leerlo. </b>{e.como}</p>
                          <p className="mt-1.5"><b className="text-gray-200">Ojo. </b>{e.ojo}</p>
                        </>
                      )}
                    </div>
                  </details>
                );
              })}
            </div>
          </div>
        ))}
      </div>
    </Card>
  );
}


const TONO_TEMA = { favorable: 'text-bull', neutral: 'text-warn', adverso: 'text-bear', mixto: 'text-warn', 'sin-dato': 'text-faint' };
const ETIQUETA_TEMA = { favorable: 'Favorable', neutral: 'Neutral', adverso: 'Adverso', mixto: 'Mixto', 'sin-dato': 'Sin dato' };

/**
 * Razonamiento mensual sobre el contexto (analisis_macro_mensual.py, una vez por mes entre el 17 y el 23, con Ollama local; el código decide, el modelo redacta).
 * Es una opinión razonada con cifras citadas; no predice nada ni aconseja comprar o vender. Si falta el archivo, lo dice.
 */
const CFG_MENSUAL = {
  id: 'mensual', url: '/api/analisis-macro.json', clave: 'mes', titulo: 'Razonamiento del analista (mensual)', nombre: nombreMes, maxDias: 35,
  intro: 'Razonamiento sobre el contexto, no una predicción, sin costo. El código decide los estados, las cifras, las tensiones y los escenarios con reglas escritas (cada tema '
    + 'muestra su «Criterio del estado»); un modelo local (qwen2.5:7b) sólo redacta frases cortas que se validan contra los datos, y si no pasan se usa una frase fija. '
    + 'No es asesoramiento financiero. Se genera una vez por mes, entre el 17 y el 23, el primer día en que la PC con el modelo está encendida (el 23 sale igual, con frases fijas).',
  vencido: 'Este análisis tiene más de un mes: las lecturas de arriba se actualizan dos veces por día, éste no.',
  vacioClave: '',
  vacioError: 'Se reintenta el próximo mes o a mano.', vacioNuevo: 'Todavía no hay un análisis generado. El primero se crea entre el 17 y el 23 del mes.',
};
// Aparte del mensual: otro archivo y otro script (mismo motor local, distinta cadencia). No se mezclan ni comparten estado.
const CFG_SEMANAL = {
  id: 'semanal', url: '/api/analisis-macro-semanal.json', clave: 'semana', titulo: 'Lectura semanal del contexto (complemento)', nombre: nombreSemana, maxDias: 9,
  intro: 'Lectura rápida de cada semana, sin costo. El código decide los estados, las cifras, las tensiones y los escenarios con reglas escritas (cada tema muestra su '
    + '«Criterio del estado»); un modelo local (qwen2.5:7b) sólo redacta frases cortas que se validan contra los datos, y si no pasan se usa una frase fija. No predice ni aconseja. '
    + 'Se genera cada fin de semana si la PC con el modelo está encendida.',
  vencido: 'Esta lectura tiene más de una semana: la PC con el modelo no estaba disponible o el colector falló.',
  vacioClave: '', vacioError: 'Se reintenta el próximo fin de semana o a mano.', vacioNuevo: 'Todavía no hay una lectura semanal. La primera se crea el próximo fin de semana.',
};

function AnalisisMensual() { return <AnalisisCard cfg={CFG_MENSUAL} />; }
function AnalisisSemanal() { return <AnalisisCard cfg={CFG_SEMANAL} />; }

function AnalisisCard({ cfg }) {
  const [j, setJ] = useState(undefined);
  const [mesSel, setMesSel] = useState(null);

  useEffect(() => {
    let vivo = true;
    fetch(cfg.url, { cache: 'no-store' })
      .then((r) => (r.ok ? r.json() : null))
      .catch(() => null)
      .then((x) => { if (vivo) setJ(x); });
    return () => { vivo = false; };
  }, [cfg.url]);

  if (j === undefined) return null;
  const r = mesesDisponibles(j, cfg.clave);
  if (cfg.id === 'semanal' && r.estado === 'sin-archivo') return null;      // sin archivo (aún no desplegado): no se muestra una tarjeta vacía
  const m = r.meses.find((x) => x.mes === mesSel) ?? r.meses[0];
  const dias = m ? edadDias(m.generadoAt) : null;
  const a = m?.analisis;

  return (
    <Card
      title={cfg.titulo}
      icon="regime"
      actions={r.meses.length > 1 ? (
        <div className="flex flex-wrap items-center gap-1" role="group" aria-label="Mes del análisis">
          {r.meses.map((x) => (
            <button key={x.mes} type="button" className={`lt-btn${m.mes === x.mes ? ' is-active' : ''}`} aria-pressed={m.mes === x.mes} onClick={() => setMesSel(x.mes)}>{x.mes}</button>
          ))}
        </div>
      ) : null}
    >
      <p className="text-[length:var(--fs-2xs)] text-faint">{cfg.intro}</p>

      {!a && (
        <p className="mt-3 text-sm text-dim" data-testid="analisis-vacio">
          {r.estado === 'pendiente-clave' && cfg.vacioClave ? cfg.vacioClave
            : r.estado === 'error' || r.estado === 'pendiente-clave' ? `El último intento falló${r.error?.mensaje ? ` (${r.error.mensaje})` : ''}. ${cfg.vacioError}`
              : cfg.vacioNuevo}
        </p>
      )}

      {a && (
        <div className="mt-3 flex flex-col gap-4" data-testid="analisis-contenido">
          <div>
            <div className="flex flex-wrap items-center gap-2 text-[length:var(--fs-2xs)] text-faint">
              <span className="font-semibold text-gray-200">{cfg.nombre(m.mes)}</span>
              <span>· generado el {m.generadoAt ?? '—'}{dias != null ? ` (hace ${dias} ${dias === 1 ? 'día' : 'días'})` : ''}</span>
              {m.datosHasta && <span>· datos del {m.datosHasta}</span>}
              {m.modelo && <span>· {m.modelo}</span>}
              {m.uso?.costo_estimado_usd != null && <span>· ~US$ {m.uso.costo_estimado_usd}</span>}
            </div>
            {dias != null && dias > cfg.maxDias && <p className="mt-1 text-[length:var(--fs-2xs)] text-warn">{cfg.vencido}</p>}
            {r.error && r.estado === 'ok' && r.error.cuando && r.error.cuando > (m.generadoAt ?? '') && (
              <p className="mt-1 text-[length:var(--fs-2xs)] text-warn">El último intento de actualizar falló ({r.error.mensaje}); se muestra el anterior.</p>
            )}
            {m.advertencias.length > 0 && (
              <p className="mt-1 text-[length:var(--fs-2xs)] text-warn">Aviso: el texto incluye frases que suenan a pronóstico o consejo ({m.advertencias.join(', ')}). Leelo como opinión, no como predicción.</p>
            )}
            <h3 className="mt-2 text-base font-semibold text-gray-100">{a.titulo}</h3>
            <p className="mt-1 text-sm text-gray-300">{a.resumen}</p>
          </div>

          <div className="grid gap-3 md:grid-cols-2">
            {a.temas.map((t) => (
              <div key={t.nombre} className="rounded-lg border border-line-soft p-3" data-testid="analisis-tema">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-semibold text-gray-200">{t.nombre}</span>
                  <span className={`text-[length:var(--fs-2xs)] font-semibold ${TONO_TEMA[t.estado]}`}>{ETIQUETA_TEMA[t.estado]}</span>
                </div>
                <p className="mt-1 text-xs text-gray-300">{t.lectura}</p>
                {t.evidencia.length > 0 && <ul className="mt-1.5 list-disc pl-4 text-[length:var(--fs-2xs)] text-dim">{t.evidencia.map((e) => <li key={e}>{e}</li>)}</ul>}
                {t.matiz && <p className="mt-1.5 text-[length:var(--fs-2xs)] text-faint">Matiz: {t.matiz}</p>}
              </div>
            ))}
          </div>

          {a.tensiones.length > 0 && (
            <div>
              <h4 className="mb-1 text-[length:var(--fs-2xs)] font-semibold uppercase tracking-wider text-faint">Tensiones entre indicadores</h4>
              <ul className="list-disc pl-4 text-xs text-gray-300">{a.tensiones.map((x) => <li key={x}>{x}</li>)}</ul>
            </div>
          )}
          {a.escenarios.length > 0 && (
            <div>
              <h4 className="mb-1 text-[length:var(--fs-2xs)] font-semibold uppercase tracking-wider text-faint">Escenarios condicionales (si… entonces…, sin decir si van a ocurrir)</h4>
              <div className="flex flex-col gap-2">
                {a.escenarios.map((e) => (
                  <div key={e.condicion} className="rounded-lg border border-line-soft px-3 py-2 text-xs">
                    <p><b className="text-gray-200">Si </b><span className="text-gray-300">{e.condicion}</span></p>
                    <p className="mt-0.5"><b className="text-gray-200">entonces </b><span className="text-gray-300">{e.efecto}</span> <span className="text-[length:var(--fs-2xs)] text-faint">({e.tipo})</span></p>
                    {e.limite && <p className="mt-0.5 text-[length:var(--fs-2xs)] text-faint">Límite: {e.limite}</p>}
                  </div>
                ))}
              </div>
            </div>
          )}
          {a.vigilar.length > 0 && (
            <div>
              <h4 className="mb-1 text-[length:var(--fs-2xs)] font-semibold uppercase tracking-wider text-faint">Qué vigilar</h4>
              <ul className="flex flex-col gap-1 text-xs text-gray-300">
                {a.vigilar.map((v) => <li key={v.dato}><b className="text-gray-200">{v.dato}.</b> {v.porQue}{v.umbral ? <span className="text-dim"> Umbral: {v.umbral}.</span> : null}</li>)}
              </ul>
            </div>
          )}
          {a.limites.length > 0 && (
            <details className="rounded-lg border border-line-soft px-3 py-2 text-xs text-dim">
              <summary className="cursor-pointer font-semibold text-gray-300">Límites de los datos</summary>
              <ul className="mt-2 list-disc pl-4">{a.limites.map((x) => <li key={x}>{x}</li>)}</ul>
            </details>
          )}
        </div>
      )}
    </Card>
  );
}

function Escenarios({ d }) {
  const e = escenariosLiquidez(d);
  if (!e) return null;
  return (
    <Card title="Escenarios de liquidez (aritmética, no pronóstico)" icon="liquidity">
      <p className="text-xs text-dim">
        La liquidez neta es una resta: balance de la Fed − cuenta del Tesoro − reverse repo. Esa cuenta permite responder &quot;¿cuánto valdría si…?&quot; sin adivinar
        nada: sólo muestra el efecto mecánico de que la cuenta del Tesoro se mueva, dejando lo demás igual.
      </p>
      <div className="mt-3 overflow-x-auto">
        <table className="lt-table lt-table--compact">
          <thead>
            <tr>
              <th>Si…</th>
              <th className="is-num">Cuenta del Tesoro</th>
              <th className="is-num">Liquidez neta</th>
              <th className="is-num">Cambio</th>
            </tr>
          </thead>
          <tbody>
            {e.map((f) => (
              <tr key={f.id}>
                <td>{f.texto}</td>
                <td className="tabular is-num lt-muted">{t2(f.tga_t)}</td>
                <td className="tabular is-num font-semibold">{t2(f.neta_t)}</td>
                <td className={`tabular is-num ${f.delta_t > 0.0005 ? 'lt-pos' : f.delta_t < -0.0005 ? 'lt-neg' : 'lt-muted'}`}>{f.id === 'hoy' ? '—' : `${sgn(f.delta_t, 2)} T`}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-2 text-[length:var(--fs-2xs)] text-faint">
        No sabemos cuál de estos escenarios va a ocurrir, ni cuánto de un cambio de liquidez llega a los precios de los activos: esa relación no está medida acá. Una
        proyección de precio basada en estos datos sería una opinión, no un cálculo.
      </p>
    </Card>
  );
}

function CardFondeo({ f }) {
  const col = (i) => (f.serie ?? []).map((x) => [x[0], x[i]]);
  return (
    <Card title="Fricción en el repo (NY Fed)" icon="derivatives">
      <KpiGrid min={170}>
        <KpiCard label="SOFR" value={`${f.sofr}%`} status={`IORB ${f.iorb}% · dato del ${f.fecha}`} />
        <KpiCard label="TGCR (repo con Tesoros)" value={`${f.tgcr}%`} />
        <KpiCard label="BGCR" value={f.bgcr == null ? '—' : `${f.bgcr}%`} empty={f.bgcr == null} />
        <KpiCard label="SOFR − IORB" value={`${sgn(f.sofr_iorb_pb, 1)} pb`} info="Cuánto paga el repo por encima de lo que la Fed paga por las reservas." />
        <KpiCard label="Cola p99 − IORB" value={`${sgn(f.p99_iorb_pb, 1)} pb`} info="El 1 % que más paga en el día. Es lo primero que se mueve cuando falta efectivo." />
        <KpiCard label="SOFR − TGCR" value={`${sgn(f.sofr_tgcr_pb, 1)} pb`} info="Fricción de colateral: cuánto más caro es el repo general que el garantizado sólo con Tesoros." />
        <KpiCard label="Abanico p99 − p1" value={`${f.dispersion_pb.toFixed(1)} pb`} info="Ancho del rango de tasas del día: se abre cuando el mercado se fragmenta." />
        <KpiCard label="Volumen SOFR" value={`${Math.round(f.volumen_sofr_mm).toLocaleString('es-ES')} mM`} status={f.volumen_vs_media60 == null ? undefined : `${pc(f.volumen_vs_media60 - 1, 0)} vs media 60 d`} info="Miles de millones de USD operados en el día." />
      </KpiGrid>
      <div className="mt-4 grid gap-4 md:grid-cols-2">
        <div>
          <h3 className="mb-1 text-[length:var(--fs-2xs)] uppercase tracking-wider text-faint">Cola p99 − IORB, 6 meses (pb)</h3>
          <Spark serie={col(2)} cero etiqueta="Percentil 99 de SOFR menos IORB, seis meses" />
        </div>
        <div>
          <h3 className="mb-1 text-[length:var(--fs-2xs)] uppercase tracking-wider text-faint">SOFR − TGCR, 6 meses (pb)</h3>
          <Spark serie={col(3)} cero etiqueta="SOFR menos TGCR, seis meses" />
        </div>
      </div>
      <Explica tema="fondeo" />
      <Explica tema="curva" titulo="¿Y la curva de tasas 10 − 2?" />
    </Card>
  );
}

function CardCredito({ c }) {
  const [tema, setTema] = useState(null);
  const fmtU = (it, v) => (it.unidad === 'millones USD' ? Math.round(v).toLocaleString('es-ES') : Math.abs(v) >= 100 ? v.toFixed(1) : v.toFixed(2));
  return (
    <Card title="Crédito, volatilidad y dólar" icon="warning">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {c.items.map((it) => {
          const p = percentil(it.ultimo, it.serie.map((x) => x[1]));
          return (
            <div key={it.id} className="rounded-lg border border-line-soft p-3" data-testid={`credito-${it.id}`}>
              <div className="text-[length:var(--fs-2xs)] text-faint">{it.nombre}</div>
              <div className="tabular mt-1 text-lg font-semibold text-gray-100">{fmtU(it, it.ultimo)} <span className="text-[length:var(--fs-2xs)] font-normal text-faint">{it.unidad}</span></div>
              <div className="tabular text-[length:var(--fs-2xs)] text-dim">
                4 obs. {it.cambio_4 == null ? '—' : sgn(it.cambio_4, Math.abs(it.cambio_4) >= 100 ? 0 : 2)} · {p == null ? 'sin percentil' : `percentil ${p.toFixed(0)}`}
              </div>
              <div className="mt-2"><Spark serie={it.serie} alto={44} etiqueta={`${it.nombre}, historia semanal`} /></div>
              <div className="text-[length:var(--fs-2xs)] text-faint">dato del {it.fecha}{it.nota ? ` · ${it.nota}` : ''}</div>
            </div>
          );
        })}
      </div>
      {c.fallas && Object.keys(c.fallas).length > 0 && <p className="mt-2 text-[length:var(--fs-2xs)] text-warn">No se pudieron actualizar: {Object.keys(c.fallas).join(', ')}.</p>}
      <p className="mt-2 text-[length:var(--fs-2xs)] text-faint">Historia semanal de 5 años (los índices de crédito de FRED sólo traen unos 3). El percentil compara con esa ventana.</p>
      <div className="mt-1 flex flex-wrap gap-1" role="group" aria-label="Explicaciones">
        {[['credito', 'Spreads de crédito'], ['volatilidad', 'VIX y MOVE'], ['condiciones', 'NFCI y estrés'], ['dolar', 'Dólar y swaps']].map(([k, t]) => (
          <button key={k} type="button" className={`lt-btn${tema === k ? ' is-active' : ''}`} aria-pressed={tema === k} onClick={() => setTema(tema === k ? null : k)}>{t}</button>
        ))}
      </div>
      {tema && <Explica tema={tema} titulo="Cómo funciona y cómo se lee" />}
    </Card>
  );
}

function CardMmf({ m }) {
  const ids = Object.keys(m.series);
  return (
    <Card title="Fondos del mercado monetario (OFR)" icon="flows">
      <KpiGrid min={190}>
        {ids.map((id) => {
          const s = m.series[id];
          return <KpiCard key={id} label={s.nombre} value={t2(s.ultimo_t)} status={s.cambio_3m_t == null ? `mes de ${s.fecha}` : `3 meses ${sgn(s.cambio_3m_t, 2)} T · ${s.fecha}`} statusTone={undefined} />;
        })}
      </KpiGrid>
      {m.series.total && (
        <>
          <h3 className="mb-1 mt-4 text-[length:var(--fs-2xs)] uppercase tracking-wider text-faint">Activos totales, 5 años (billones de USD, mensual)</h3>
          <Spark serie={m.series.total.serie} alto={70} etiqueta="Activos totales de fondos monetarios" />
        </>
      )}
      <Explica tema="mmf" />
    </Card>
  );
}

export default function MacroLiquidez() {
  const [d, setD] = useState(null);
  const [error, setError] = useState(null);
  const [cual, setCual] = useState('3y');
  const [mercado, setMercado] = useState('BTC');
  const [tenor, setTenor] = useState('10Y');
  const [intento, setIntento] = useState(0);
  const [desde, setDesde] = useState(null);

  useEffect(() => {
    let vivo = true;
    fetch('/api/macro-contexto.json', { cache: 'no-store' })
      .then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
      .then((j) => { if (vivo) setD(j); })
      .catch((e) => { if (vivo) { setError(e.message); setDesde(new Date().toISOString()); } });
    return () => { vivo = false; };
  }, [intento]);

  if (error) {
    return (
      <Card>
        <Estado tipo="error" compacto titulo="No se pudo cargar el contexto macro" detalle={error} desde={desde}
          onReintentar={() => { setError(null); setIntento((n) => n + 1); }} />
      </Card>
    );
  }
  if (!d) return <Card><Estado tipo="cargando" titulo="Cargando el contexto macro…" filas={6} /></Card>;

  const liq = d.liquidez_neta;
  const res = liq?.resumen;
  const ta = d.tasas;
  const mercados = d.cot?.mercados ?? {};
  const tenores = d.cot_ust?.mercados ?? {};
  const serie = tramo(liq?.serie ?? [], cual);
  const desact = (s) => s?.desactualizado && <Badge tone="warn" size="sm">desactualizado</Badge>;

  return (
    <div className="flex flex-col gap-4">
      <Card>
        <p className="text-sm text-gray-300">{d.aviso}</p>
        <p className="mt-1 text-[length:var(--fs-2xs)] text-faint">Generado el {d.generado_at} UTC. Fuentes: FRED (Reserva Federal de St. Louis), NY Fed, OFR, CFTC y Yahoo Finance (sólo el MOVE), series públicas.</p>
        {d.errores && <p className="mt-1 text-[length:var(--fs-2xs)] text-warn">Algunas fuentes fallaron en la última corrida: {Object.keys(d.errores).join(', ')}.</p>}
      </Card>

      <LecturaConjunto d={d} />
      <AnalisisSemanal />
      <AnalisisMensual />
      <Escenarios d={d} />

      <Card title="Liquidez neta de la Fed" icon="liquidity" actions={desact(liq)}>
        {!res ? <Estado tipo="vacio" compacto titulo="Sin datos de liquidez neta" texto="La última lectura no trae esta serie." /> : (
          <>
            <KpiGrid min={170}>
              <KpiCard label="Liquidez neta" value={t2(res.neta_t)} status={`dato del ${res.as_of}`} info="Activos de la Fed (WALCL) − cuenta del Tesoro (WTREGEN) − reverse repo (RRPONTSYD), en billones de dólares (T = 10^12). Se publica por semana (miércoles)." />
              <KpiCard label="Cambio 4 semanas" value={`${sgn(res.cambio_4s_t, 3)} T`} status={res.direccion_4s ?? undefined} statusTone={res.cambio_4s_t > 0 ? 'bull' : res.cambio_4s_t < 0 ? 'bear' : undefined} />
              <KpiCard label="Cambio 13 semanas" value={res.cambio_13s_t == null ? '—' : `${sgn(res.cambio_13s_t, 3)} T`} empty={res.cambio_13s_t == null} />
              <KpiCard label="Balance de la Fed" value={t2(res.componentes.walcl_t)} />
              <KpiCard label="Cuenta del Tesoro" value={t2(res.componentes.tga_t)} />
              <KpiCard label="Reverse repo" value={t2(res.componentes.rrp_t)} />
            </KpiGrid>
            <div className="mb-2 mt-4 flex gap-1" role="group" aria-label="Tramo del gráfico">
              {TRAMOS.map((o) => (
                <button key={o.id} type="button" className={`lt-btn${cual === o.id ? ' is-active' : ''}`} aria-pressed={cual === o.id} onClick={() => setCual(o.id)}>{o.t}</button>
              ))}
            </div>
            <GraficoLiquidez serie={serie} />
            {!res.en_rango_sano && <p className="mt-2 text-[length:var(--fs-2xs)] text-warn">El valor cae fuera del rango esperado (3–9 T): revisar las unidades antes de usarlo.</p>}
            <Explica tema="liquidez" />
          </>
        )}
      </Card>

      <TreasuryDrain />

      <Card title="Mercado de fondeo y tasas" icon="derivatives" actions={desact(ta)}>
        {!ta ? <Estado tipo="vacio" compacto titulo="Sin datos de fondeo y tasas" texto="La última lectura no trae estas series." /> : (
          <>
            <KpiGrid min={170}>
              <KpiCard label="SOFR − IORB" value={`${sgn(ta.spread_sofr_iorb_pb, 1)} pb`} status={`SOFR ${ta.sofr}% · IORB ${ta.iorb}%`} info="Cuánto paga el mercado de repos por encima de lo que la Fed paga a los bancos por sus reservas. Valores altos y persistentes indican escasez de efectivo." />
              <KpiCard label="Bono a 2 años" value={ta.us2y == null ? '—' : `${ta.us2y}%`} empty={ta.us2y == null} />
              <KpiCard label="Bono a 10 años" value={ta.us10y == null ? '—' : `${ta.us10y}%`} empty={ta.us10y == null} />
              <KpiCard label="Curva 10 − 2" value={ta.curva_10_2_pb == null ? '—' : `${sgn(ta.curva_10_2_pb, 0)} pb`} status={`dato del ${ta.fecha}`} empty={ta.curva_10_2_pb == null} />
            </KpiGrid>
            <h3 className="mb-1 mt-4 text-[length:var(--fs-2xs)] uppercase tracking-wider text-faint">SOFR − IORB, últimos 12 meses (puntos básicos)</h3>
            <SerieSpread serie={ta.serie_spread_pb} />
          </>
        )}
      </Card>

      {d.fondeo && <CardFondeo f={d.fondeo} />}
      {d.credito && <CardCredito c={d.credito} />}
      {d.fondos_monetarios && <CardMmf m={d.fondos_monetarios} />}

      {Object.keys(tenores).length > 0 && (
        <Card
          title="Bonos del Tesoro: fondos apalancados (CFTC)"
          icon="warning"
          actions={<div className="flex items-center gap-2">{desact(d.cot_ust)}{Object.keys(tenores).map((k) => (
            <button key={k} type="button" className={`lt-btn${tenor === k ? ' is-active' : ''}`} aria-pressed={tenor === k} onClick={() => setTenor(k)}>{k}</button>
          ))}</div>}
        >
          {tenores[tenor] ? <CotTabla mercado={tenores[tenor]} simbolo={`Bono del Tesoro a ${tenor}`} /> : <Estado tipo="vacio" compacto titulo={`Sin datos del COT para el bono a ${tenor}`} texto="El informe de posicionamiento no trae este plazo en la última lectura." />}
          <Explica tema="cotUst" />
        </Card>
      )}

      <Card
        title="Posicionamiento CME (CFTC)"
        icon="flows"
        actions={<div className="flex items-center gap-2">{desact(d.cot)}{Object.keys(mercados).map((k) => (
          <button key={k} type="button" className={`lt-btn${mercado === k ? ' is-active' : ''}`} aria-pressed={mercado === k} onClick={() => setMercado(k)}>{k}</button>
        ))}</div>}
      >
        {mercados[mercado] ? <CotTabla mercado={mercados[mercado]} simbolo={mercado} /> : <Estado tipo="vacio" compacto titulo={`Sin datos del COT para ${mercado}`} texto="El informe de posicionamiento no trae este mercado en la última lectura." />}
        <Explica tema="cotCripto" />
      </Card>
    </div>
  );
}
