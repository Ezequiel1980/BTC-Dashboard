import { useEffect, useState } from 'react';
import { Card } from './shell/AppShell.jsx';
import LtIcon from './lt/LtIcon.jsx';
import { diasDisponibles, edadDias, esVariacion, eventosHoyAlto, rotuloArchivo, partirActivos, sinDato } from '../lib/briefDiario.js';

/**
 * Reporte matutino: lo genera la tarea de Claude web (artefacto "Brief Matinal Ezequiel") y se importa con brief_importar.py a /api/brief-diario.json.
 * No usa la API de Anthropic. Es contexto para decidir, no asesoramiento: las oportunidades son condicionales y se validan en el gráfico.
 *
 * Diseño (2026-12-01, plan de un agente de diseño): lo accionable primero (veredicto, eventos de HOY de impacto alto, oportunidades, tablero), el contexto
 * después (noticias, earnings, fuentes). Nada de datos por debajo de 12 px; los metadatos van en text-dim (el text-faint no llega al contraste AA) y todo color
 * semántico lleva además un símbolo o una palabra (▲ ▼ ●), para no depender sólo del color.
 */

const SESGO = {
  alcista: { icono: '▲', clase: 'bg-bull/15 text-bull' },
  bajista: { icono: '▼', clase: 'bg-bear/15 text-bear' },
  neutral: { icono: '◆', clase: 'bg-warn/15 text-warn' },
};
const IMPACTO = { alto: { clase: 'text-bear', texto: 'ALTO' }, medio: { clase: 'text-warn', texto: 'MEDIO' }, bajo: { clase: 'text-dim', texto: 'BAJO' } };
const VAR = { up: { flecha: '▲', clase: 'text-bull' }, down: { flecha: '▼', clase: 'text-bear' }, flat: { flecha: '', clase: 'text-dim' } };
const esLargo = (d) => /long|largo/i.test(d);
const esCorto = (d) => /short|corto/i.test(d);

function Seccion({ titulo, nota, children, testid }) {
  return (
    <section data-testid={testid}>
      <h3 className="mb-3 flex flex-wrap items-baseline gap-x-3 border-b border-line-soft pb-2 text-base font-semibold text-gray-100">
        {titulo}{nota && <span className="text-xs font-normal text-dim">{nota}</span>}
      </h3>
      {children}
    </section>
  );
}

const Chip = ({ children, className = '' }) => <span className={`inline-flex items-center rounded px-1.5 py-0.5 text-xs font-semibold ${className}`}>{children}</span>;
const Enlace = ({ url, children }) => (url
  ? <a className="text-info underline-offset-2 hover:underline" href={url} target="_blank" rel="noopener noreferrer">{children} ↗</a>
  : <span>{children}</span>);

function ChipSesgo({ sesgo }) {
  const s = SESGO[sesgo] ?? SESGO.neutral;
  return <Chip className={s.clase}>{s.icono} {sesgo.toUpperCase()}</Chip>;
}

function Regimen({ regimen, conviccion }) {
  const clase = /off/i.test(regimen) ? 'bg-bear/15 text-bear' : /on/i.test(regimen) ? 'bg-bull/15 text-bull' : 'bg-warn/15 text-warn';
  return (
    <div className="flex flex-wrap items-center gap-3">
      <span className={`rounded px-3 py-1 text-lg font-bold ${clase}`}>{regimen}</span>
      <span className="font-mono text-sm text-dim">convicción {conviccion}</span>
    </div>
  );
}

function Veredicto({ v }) {
  return (
    <div className="rounded-lg border border-line bg-surface-2 p-4">
      <Regimen regimen={v.regimen} conviccion={v.conviccion} />
      {v.texto && <p className="mt-3 max-w-[75ch] text-[length:var(--fs-md)] leading-relaxed text-gray-200">{v.texto}</p>}
      <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {v.clases.map((c) => (
          <div key={c.clase} className="rounded-lg border border-line-soft bg-surface p-3">
            <div className="flex items-center justify-between gap-2">
              <span className="font-semibold text-gray-100">{c.clase}</span>
              <ChipSesgo sesgo={c.sesgo} />
            </div>
            <p className="mt-1.5 text-sm leading-relaxed text-gray-300">{c.texto}</p>
          </div>
        ))}
      </div>
    </div>
  );
}

function FranjaHoy({ eventos }) {
  if (!eventos.length) return null;
  return (
    <div className="lt-alert lt-alert--neg" data-testid="brief-hoy-alto">
      <LtIcon name="warn" />
      <div className="min-w-0">
      <p className="text-xs font-semibold uppercase tracking-wider text-bear">Hoy · impacto alto</p>
      <ul className="mt-1 flex flex-col gap-1">
        {eventos.map((e) => (
          <li key={e.evento + e.hora} className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5 text-sm text-gray-100">
            <span className="font-mono font-semibold">{e.hora}</span>
            <span className="font-semibold">{e.pais} · {e.evento}</span>
            {(e.previo !== 's/d' || e.consenso !== 's/d') && <span className="font-mono text-gray-300">previo {e.previo} → consenso {e.consenso}</span>}
            {e.sensibles && <span className="text-xs text-dim">sensibles: {e.sensibles}</span>}
          </li>
        ))}
      </ul>
      </div>
    </div>
  );
}

function Ticket({ o }) {
  const etiqueta = esLargo(o.direccion) ? 'bg-bull/15 text-bull' : esCorto(o.direccion) ? 'bg-bear/15 text-bear' : 'bg-warn/15 text-warn';
  const flecha = esLargo(o.direccion) ? '▲ ' : esCorto(o.direccion) ? '▼ ' : '';
  const niveles = [['Invalidación', o.invalidacion, 'text-bear'], ['Objetivo', o.objetivo, 'text-bull'], ['R/R', o.rr, 'text-gray-100']].filter(([, v]) => v && v !== '—');
  return (
    <article className="rounded-lg border border-line bg-surface-2 p-4" data-testid="brief-oportunidad">
      <div className="flex flex-wrap items-center gap-2">
        <h4 className="text-xl font-bold text-gray-100">{o.activo}</h4>
        <Chip className={etiqueta}>{flecha}{o.direccion.toUpperCase()}</Chip>
        {o.horizonte && <Chip className="bg-white/5 text-gray-300">{o.horizonte}</Chip>}
        {o.condicional && <Chip className="bg-warn/15 text-warn">CONDICIONAL</Chip>}
      </div>
      {o.catalizador && <p className="mt-2 text-sm leading-relaxed text-gray-300"><b className="font-semibold text-gray-100">Condición: </b>{o.catalizador}</p>}
      {o.entrada && o.entrada !== '—' && (
        <p className="mt-3 text-sm text-gray-100"><b className="mr-1 text-xs font-semibold uppercase tracking-wider text-dim">Entrada</b>{o.entrada}</p>
      )}
      {niveles.length > 0 && (
        <dl className="mt-3 grid grid-cols-2 gap-2 md:grid-cols-3">
          {niveles.map(([k, v, c]) => (
            <div key={k} className="rounded border border-line-soft bg-surface px-3 py-2">
              <dt className="text-xs font-semibold uppercase tracking-wider text-dim">{k}</dt>
              <dd className={`mt-0.5 font-mono text-base font-semibold ${c}`}>{v}</dd>
            </div>
          ))}
        </dl>
      )}
      {o.como && o.como !== '—' && <p className="mt-3 text-xs text-dim">Cómo: {o.como}</p>}
      {o.nota && <p className="lt-alert lt-alert--warn mt-3 text-warn"><LtIcon name="warn" /><span><b>Ojo:</b> {o.nota}</span></p>}
    </article>
  );
}

function Tile({ i }) {
  const v = VAR[i.d];
  const numero = esVariacion(i.c);
  return (
    <div className="rounded-lg border border-line-soft bg-surface-2 px-3 py-2">
      <div className="text-xs text-dim">{i.n}</div>
      <div className={`font-mono text-lg font-semibold tabular-nums ${i.v === 's/d' ? 'text-dim' : 'text-gray-100'}`}>{i.v}</div>
      {i.c && (numero
        ? <div className={`font-mono text-sm font-medium tabular-nums ${v.clase}`}>{v.flecha} {i.c}</div>
        : <div className="text-xs text-dim">{i.c}</div>)}
      {i.x && <div className="text-xs text-dim">{i.x}</div>}
    </div>
  );
}

function Tablero({ bloques }) {
  return (
    <div className="flex flex-col gap-5">
      {bloques.map((s) => {
        const sin = s.items.filter(sinDato);
        return (
          <div key={s.bloque}>
            <p className="mb-2 text-sm font-semibold text-gray-100">{s.bloque}{s.nota && <span className="ml-2 text-xs font-normal text-dim">{s.nota}</span>}</p>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-4">
              {s.items.filter((i) => !sinDato(i)).map((i) => <Tile key={i.n} i={i} />)}
            </div>
            {sin.length > 0 && <p className="mt-2 text-xs text-dim">Sin dato: {sin.map((i) => i.n).join(', ')}</p>}
          </div>
        );
      })}
    </div>
  );
}

function Calendario({ eventos, nota }) {
  let ultimoDia = null;
  return (
    <div>
      <ul className="flex flex-col">
        {eventos.map((c) => {
          const nuevoDia = c.dia !== ultimoDia;
          ultimoDia = c.dia;
          const imp = IMPACTO[c.impacto];
          const par = c.previo !== 's/d' || c.consenso !== 's/d';
          return (
            <li key={c.dia + c.hora + c.evento}>
              {nuevoDia && <p className="mt-3 border-b border-line-soft pb-1 text-xs font-semibold uppercase tracking-wider text-dim first:mt-0">{c.dia}{c.hoy ? ' · HOY' : ''}</p>}
              <div className={`grid grid-cols-[84px_1fr] gap-x-3 gap-y-0.5 py-2 md:grid-cols-[110px_1fr_190px_80px] ${c.hoy ? 'rounded bg-warn/10 pl-2' : ''}`}>
                <span className="font-mono text-base font-semibold text-gray-100">{c.hora}</span>
                <div className="min-w-0">
                  <p className={`text-sm ${c.impacto === 'alto' ? 'font-semibold text-gray-100' : 'text-gray-300'}`}>{c.pais} · {c.evento}</p>
                  {c.sensibles && <p className="text-xs text-dim">Más sensibles: {c.sensibles}</p>}
                </div>
                <span className="col-start-2 font-mono text-sm text-gray-300 md:col-start-auto">{par ? `${c.previo} → ${c.consenso}` : ''}</span>
                <span className={`col-start-2 text-xs font-semibold md:col-start-auto ${imp.clase}`}>● {imp.texto}</span>
              </div>
            </li>
          );
        })}
      </ul>
      {nota && <p className="mt-3 max-w-[85ch] text-sm leading-relaxed text-dim">{nota}</p>}
    </div>
  );
}

function Noticias({ items }) {
  return (
    <ul className="flex flex-col gap-3">
      {items.map((n) => (
        <li key={n.titulo} className="border-t border-line-soft pt-2" data-testid="brief-noticia">
          <p className="text-[length:var(--fs-md)] font-semibold leading-snug text-gray-100">{n.titulo}</p>
          {n.porque && <p className="mt-1 text-sm leading-relaxed text-gray-300"><b className="font-semibold text-dim">Por qué importa: </b>{n.porque}</p>}
          <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
            {partirActivos(n.activos).map((a) => <span key={a} className="rounded bg-white/5 px-1.5 py-0.5 font-mono text-xs text-gray-300">{a}</span>)}
            {n.fuente && <span className="ml-auto text-xs"><Enlace url={n.url}>{n.fuente}</Enlace></span>}
          </div>
        </li>
      ))}
    </ul>
  );
}

export default function BriefDiario() {
  const [j, setJ] = useState(undefined);
  const [sel, setSel] = useState(null);
  const [todas, setTodas] = useState(false);

  useEffect(() => {
    let vivo = true;
    fetch('/api/brief-diario.json', { cache: 'no-store' })
      .then((r) => (r.ok ? r.json() : null))
      .catch(() => null)
      .then((x) => { if (vivo) setJ(x); });
    return () => { vivo = false; };
  }, []);

  if (j === undefined) return null;
  const r = diasDisponibles(j);
  const d = r.dias.find((x) => x.fecha === sel) ?? r.dias[0];
  const dias = d ? edadDias(d.fecha) : null;
  const esUltimo = !d || d.fecha === r.dias[0].fecha;
  const b = d?.brief;

  return (
    <Card title="Reporte matutino" icon="broadcast">
      {!b && (
        <div className="rounded-lg border border-dashed border-line p-4" data-testid="brief-vacio">
          <p className="text-base text-gray-200">Todavía no hay un reporte cargado.</p>
          <p className="mt-1 text-sm text-dim">Se importa desde el artefacto de Claude web con brief_importar.py.</p>
        </div>
      )}

      {b && (
        <div className="mx-auto flex max-w-[1100px] flex-col gap-8" data-testid="brief-contenido">
          <header className="flex flex-col gap-3">
            <div className="flex flex-wrap items-end justify-between gap-3">
              <div>
                <p className="mb-2 flex flex-wrap items-center gap-2" data-testid="brief-rotulo">
                  {esUltimo
                    ? <span className={`lt-chip ${dias === 0 ? 'lt-chip--pos' : ''}`}>{dias === 0 ? 'HOY' : `ÚLTIMO REPORTE · HACE ${dias} ${dias === 1 ? 'DÍA' : 'DÍAS'}`}</span>
                    : <><span className="lt-chip">ARCHIVO</span><button type="button" className="lt-btn" onClick={() => setSel(null)}>Volver al último</button></>}
                </p>
                <h2 className="text-3xl font-bold text-gray-100 md:text-4xl">{b.dia} {b.fecha}</h2>
                <p className="mt-1 text-sm text-dim">{b.generado && <>Generado {b.generado}</>}{d.importadoAt && <> · cargado el {d.importadoAt}</>}</p>
              </div>
              {r.dias.length > 1 && (
                <label className="lt-select" data-testid="brief-archivo">
                  <span className="sr-only">Reportes anteriores</span>
                  <select value={esUltimo ? '' : d.fecha} onChange={(e) => setSel(e.target.value || null)} aria-label="Reportes anteriores">
                    <option value="">Reportes anteriores ({r.dias.length - 1})</option>
                    {r.dias.slice(1).map((x) => <option key={x.fecha} value={x.fecha}>{rotuloArchivo(x.fecha, x.brief.dia, x.brief.veredicto.regimen)}</option>)}
                  </select>
                  <LtIcon name="chevronDown" />
                </label>
              )}
            </div>
            {dias != null && dias >= 1 && (
              <div className={`lt-alert ${dias >= 2 ? 'lt-alert--neg text-bear' : 'lt-alert--warn text-warn'}`} role="status" data-testid="brief-viejo">
                <LtIcon name="warn" />
                <span>Este reporte es de hace {dias} {dias === 1 ? 'día' : 'días'}: los precios y el calendario pueden estar vencidos.</span>
              </div>
            )}
            {b.aviso && <p className="lt-alert text-gray-300">{b.aviso}</p>}
          </header>

          <div className="flex flex-col gap-4">
            <Veredicto v={b.veredicto} />
            <FranjaHoy eventos={eventosHoyAlto(b.calendario)} />
          </div>

          {b.proximoPaso && (
            <div className="lt-alert" data-testid="brief-proximo-paso" style={{ display: 'block' }}>
              <p className="text-xs font-semibold uppercase tracking-wider text-info">Próximo paso</p>
              <p className="mt-1 text-[length:var(--fs-md)] leading-relaxed text-gray-100">{b.proximoPaso}</p>
            </div>
          )}

          <Seccion titulo="Oportunidades del día" nota="condicionales: validar en el gráfico y en el mapa antes de operar">
            {b.oportunidades.length
              ? <div className="grid gap-4 lg:grid-cols-2">{b.oportunidades.map((o) => <Ticket key={o.activo + o.direccion + o.horizonte} o={o} />)}</div>
              : <p className="rounded-lg border border-dashed border-line p-4 text-sm text-gray-300">Hoy no hay un plan con sentido: mejor no operar por operar.</p>}
          </Seccion>

          {b.tablero.length > 0 && <Seccion titulo="Tablero de mercado"><Tablero bloques={b.tablero} /></Seccion>}

          {b.calendario.length > 0 && <Seccion titulo="Calendario" nota="hora de Argentina"><Calendario eventos={b.calendario} nota={b.calendarioNota} /></Seccion>}

          {b.implicancias.length > 0 && (
            <Seccion titulo="Implicancias para mis posiciones">
              <ul className="flex flex-col">
                {b.implicancias.map((i) => (
                  <li key={i.titulo} className="border-t border-line-soft py-2 first:border-t-0 first:pt-0">
                    <p className="font-semibold text-gray-100">{i.titulo}</p>
                    <p className="mt-0.5 text-sm leading-relaxed text-gray-300">{i.texto}</p>
                  </li>
                ))}
              </ul>
            </Seccion>
          )}

          {b.riesgos.length > 0 && (
            <Seccion titulo="Riesgos de cola">
              <div className="grid gap-3 md:grid-cols-3">
                {b.riesgos.map((x) => (
                  <div key={x.titulo} className="rounded-lg border border-line-soft bg-surface-2 p-3">
                    <p className="font-semibold text-gray-100">{x.titulo}</p>
                    <p className="mt-1 text-sm leading-relaxed text-gray-300">{x.texto}</p>
                  </div>
                ))}
              </div>
            </Seccion>
          )}

          {(b.globales.length > 0 || b.argentina.length > 0) && (
            <Seccion titulo="Noticias que importan">
              <div className="grid gap-6 md:grid-cols-2">
                {[['Global', b.globales], ['Argentina', b.argentina]].filter(([, l]) => l.length).map(([nombre, lista]) => (
                  <div key={nombre}>
                    <p className="mb-2 text-xs font-semibold uppercase tracking-wider text-dim">{nombre}</p>
                    <Noticias items={todas ? lista : lista.slice(0, 2)} />
                  </div>
                ))}
              </div>
              {(b.globales.length > 2 || b.argentina.length > 2) && (
                <button type="button" className="lt-btn mt-4" aria-expanded={todas} onClick={() => setTodas((x) => !x)}>
                  {todas ? 'Ver menos' : `Ver las ${Math.max(0, b.globales.length - 2) + Math.max(0, b.argentina.length - 2)} noticias restantes`}
                </button>
              )}
            </Seccion>
          )}

          {b.earnings.length > 0 && (
            <details className="rounded-lg border border-line-soft px-4 py-3">
              <summary className="cursor-pointer text-sm font-semibold text-gray-100">Earnings de la semana ({b.earnings.length})</summary>
              <ul className="mt-3 flex flex-col gap-1.5 text-sm text-gray-300">
                {b.earnings.map((e) => <li key={e.fecha + e.empresas}><span className="inline-block w-16 font-mono font-semibold text-gray-100">{e.fecha}</span>{e.empresas} <span className="text-dim">· {e.momento}</span></li>)}
              </ul>
            </details>
          )}

          {b.fuentes.length > 0 && (
            <details className="rounded-lg border border-line-soft px-4 py-3">
              <summary className="cursor-pointer text-sm font-semibold text-gray-100">Fuentes ({b.fuentes.length})</summary>
              <ul className="mt-3 grid gap-1.5 text-sm sm:grid-cols-2">{b.fuentes.map((f) => <li key={f.nombre + f.url} className="text-gray-300"><Enlace url={f.url}>{f.nombre}</Enlace></li>)}</ul>
            </details>
          )}

          <p className="border-t border-line-soft pt-3 text-xs text-dim">
            Contexto para decisión propia, no asesoramiento financiero. Lo genera Claude web con noticias de la web y puede equivocarse; “s/d” = dato no disponible al momento de armarlo.
          </p>
        </div>
      )}
    </Card>
  );
}
