import { useEffect, useState } from 'react';
import { HERRAMIENTAS } from '../../lib/drawingTools/herramientas.js';
import { COLORES, ESTILOS, GROSORES } from '../../lib/drawingTools/edicion.js';
import { conPrecios, invertirPosicion, resumenPosicion } from '../../lib/mapaProPosicion.js';
import { fmtM } from '../../lib/mapaPro.js';
import { Boton, Grupo } from './ui.jsx';
import { ajustesDe } from '../../lib/drawingTools/nuevas.js';

const campo = 'w-20 rounded border border-[#2a3040] bg-[#0f121a] px-1.5 py-1 text-[11px] text-slate-200';
const etiqueta = 'flex flex-col gap-0.5 text-[10px] uppercase tracking-wide text-gray-500';

/**
 * La fila "Dibujo" del mapa principal (herramientas, deshacer/rehacer, imán, ocultar, borrar todo) más el engranaje de la POSICIÓN: cómo se coloca un Long/Short
 * (con 1 clic, con el stop y el objetivo calculados, o con 3 clics como siempre) y con qué stop, R:R y riesgo.
 * @param {object} d    estado de los dibujos (useDibujos)
 * @param {{cfg:object, setCfg:Function}} pos  configuración de la posición (usePosicionCfg)
 */
export function FilaDibujo({ d, pos }) {
  const [abierto, setAbierto] = useState(false);
  const resumen = pos.cfg.modo === 'un-clic' ? `1 clic · stop ${pos.cfg.stopPct}% · R:R ${pos.cfg.rr}` : '3 clics';
  return (
    <div className="min-w-0 space-y-1.5" data-testid="mapa-pro-dibujo">
      <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1.5">
        <Grupo titulo="Dibujo">
          <Boton activo={!d.herramienta} onClick={() => d.setHerramienta(null)} titulo="click para seleccionar un dibujo existente (Supr para borrarlo)">Cursor</Boton>
          {HERRAMIENTAS.map((h) => (
            <Boton key={h.id} activo={d.herramienta === h.id}
              onClick={() => d.setHerramienta((v) => (v === h.id ? null : h.id))}
              titulo={pos.cfg.modo === 'un-clic' && h.tipo === 'posicion' ? 'un clic: entrada en ese punto, stop y objetivo según el engranaje' : h.titulo}>
              {h.label}
            </Boton>
          ))}
        </Grupo>
        <Grupo titulo="Posición">
          <Boton activo={abierto} onClick={() => setAbierto((v) => !v)} titulo="cómo se colocan Pos. Long y Pos. Short: stop, R:R y riesgo">
            <span aria-hidden="true">⚙</span> {resumen}
          </Boton>
        </Grupo>
        <Grupo>
          <Boton onClick={d.deshacer} titulo="deshacer (Ctrl+Z)"><span style={{ opacity: d.hayPasado ? 1 : 0.35 }}>↶</span></Boton>
          <Boton onClick={d.rehacer} titulo="rehacer (Ctrl+Y)"><span style={{ opacity: d.hayFuturo ? 1 : 0.35 }}>↷</span></Boton>
          <Boton activo={d.iman} onClick={() => d.setIman((v) => !v)} titulo="imán: los puntos se pegan al open/high/low/close de la vela más cercana">Imán</Boton>
          <Boton activo={d.ocultar} onClick={() => d.setOcultar((v) => !v)} titulo="oculta todos los dibujos sin borrarlos">{d.ocultar ? 'Mostrar' : 'Ocultar'}</Boton>
        </Grupo>
        {d.dibujos.length > 0 && <Boton onClick={d.borrarTodo} titulo="borra todos los dibujos de este símbolo (se puede deshacer)">Borrar todo</Boton>}
      </div>
      {abierto && <AjustesPosicion pos={pos} />}
    </div>
  );
}

/** El engranaje de la posición: valores por defecto con los que se arma cada Long/Short nuevo. */
export function AjustesPosicion({ pos }) {
  const { cfg, setCfg } = pos;
  return (
    <div className="flex flex-wrap items-end gap-x-4 gap-y-2 rounded border border-[#2a3040] bg-[#12151c] px-3 py-2" data-testid="mapa-pro-ajustes-posicion">
      <div className={etiqueta}>Colocación
        <div className="flex overflow-hidden rounded border border-[#2a3040]">
          <Boton activo={cfg.modo === 'un-clic'} onClick={() => setCfg({ modo: 'un-clic' })} titulo="un clic fija la entrada; el stop y el objetivo salen de los valores de al lado">1 clic</Boton>
          <Boton activo={cfg.modo === 'tres-clics'} onClick={() => setCfg({ modo: 'tres-clics' })} titulo="entrada, objetivo y stop, en ese orden">3 clics</Boton>
        </div>
      </div>
      <label className={etiqueta}>Stop (% del precio)
        <input type="number" min="0.05" max="50" step="0.1" className={campo} value={cfg.stopPct} disabled={cfg.modo !== 'un-clic'} onChange={(e) => setCfg({ stopPct: e.target.value })} />
      </label>
      <label className={etiqueta}>R:R (objetivo = R:R × stop)
        <input type="number" min="0.2" max="20" step="0.1" className={campo} value={cfg.rr} disabled={cfg.modo !== 'un-clic'} onChange={(e) => setCfg({ rr: e.target.value })} />
      </label>
      <label className={etiqueta}>Riesgo por operación (USD)
        <input type="number" min="0" step="10" className={campo} value={cfg.riesgoUsd} onChange={(e) => setCfg({ riesgoUsd: e.target.value })} />
      </label>
      <p className="max-w-[46ch] text-[11px] leading-snug text-gray-500">
        Con «1 clic», al elegir Pos. Long o Pos. Short ves la posición siguiendo al mouse; un clic la coloca. Después la podés ajustar arrastrando las manijas o con el
        engranaje del dibujo. El tamaño es aritmética (riesgo ÷ distancia al stop), sin comisiones.
      </p>
    </div>
  );
}

/** La barra flotante del dibujo seleccionado (color, grosor, estilo, clonar, bloquear, borrar), como la del mapa principal; para una posición suma su engranaje. */
export function BarraSeleccion({ d, pos }) {
  const s = d.seleccionadoObj;
  const [editor, setEditor] = useState(false);
  useEffect(() => { setEditor(false); }, [d.seleccionado]);
  if (!s || d.ocultar) return null;
  const esPosicion = s.type === 'posicion' && s.points?.length >= 3;
  const hayAjustes = ajustesDe(s.type).length > 0;
  return (
    <div className="absolute left-1/2 top-2 z-10 flex -translate-x-1/2 flex-col items-center gap-1" data-testid="mapa-pro-barra-seleccion">
      <div className="flex items-center gap-2 rounded border border-[#2a3040] bg-[#171b26]/95 px-2 py-1 shadow-lg">
        <div className="flex items-center gap-1" title="color">
          {COLORES.map((c) => (
            <button key={c} type="button" aria-label={`color ${c}`} onClick={() => d.editarSeleccionado({ color: c })} className="h-4 w-4 rounded-full border"
              style={{ background: c, borderColor: (s.color || '#f0b90b') === c ? '#fff' : '#2a3040' }} />
          ))}
        </div>
        <div className="flex overflow-hidden rounded border border-[#2a3040]" title="grosor">
          {GROSORES.map((g) => <Boton key={g} activo={(s.width || 1.5) === g} onClick={() => d.editarSeleccionado({ width: g })}>{g}</Boton>)}
        </div>
        <div className="flex overflow-hidden rounded border border-[#2a3040]" title="estilo de línea">
          {ESTILOS.map((e) => <Boton key={e.id} activo={(s.dash || 'solid') === e.id} onClick={() => d.editarSeleccionado({ dash: e.id })}>{e.label}</Boton>)}
        </div>
        <div className="flex overflow-hidden rounded border border-[#2a3040]">
          {hayAjustes && <Boton activo={editor} onClick={() => setEditor((v) => !v)} titulo="ajustes de este dibujo: niveles, extender, etiquetas, relleno">⚙ Ajustes</Boton>}
          {esPosicion && <Boton activo={editor} onClick={() => setEditor((v) => !v)} titulo="ajustar entrada, stop y objetivo con números">⚙ Posición</Boton>}
          <Boton onClick={d.clonarSeleccionado} titulo="duplica el dibujo">Clonar</Boton>
          <Boton activo={!!s.locked} onClick={() => d.editarSeleccionado({ locked: !s.locked })} titulo="bloqueado: no se puede mover ni borrar con el teclado">{s.locked ? 'Bloqueado' : 'Bloquear'}</Boton>
          <Boton onClick={d.borrarSeleccionado} titulo="borra el dibujo (Supr)">Borrar</Boton>
        </div>
      </div>
      {hayAjustes && editor && <EditorOpciones d={d} s={s} />}
      {esPosicion && editor && <EditorPosicion d={d} s={s} riesgoUsd={pos?.cfg?.riesgoUsd ?? 0} alCambiarRiesgo={(v) => pos?.setCfg({ riesgoUsd: v })} />}
    </div>
  );
}

/**
 * Ajuste numérico de una posición ya colocada: entrada, stop y objetivo (se confirman con Enter o al salir del campo, para que escribir un número no deje un paso
 * de deshacer por cada dígito), stop y objetivo en %, R:R y el tamaño que sale del riesgo en USD.
 */
function EditorPosicion({ d, s, riesgoUsd, alCambiarRiesgo }) {
  const r = resumenPosicion(s, { riesgoUsd });
  const [txt, setTxt] = useState({});
  const [error, setError] = useState(null);
  useEffect(() => { setTxt({}); setError(null); }, [s.points?.[0]?.price, s.points?.[1]?.price, s.points?.[2]?.price, s.side]);
  const valor = (k, v) => (txt[k] ?? String(Number(v.toFixed(v >= 100 ? 2 : 6))));

  const confirmar = (clave) => {
    if (txt[clave] === undefined) return;
    const num = (k, base) => (k === clave ? Number(String(txt[k]).replace(',', '.')) : base);
    const res = conPrecios(s, { entrada: num('entrada', r.entrada), stop: num('stop', r.stop), objetivo: num('objetivo', r.objetivo) });
    if (res.error) { setError(res.error); return; }
    setError(null);
    d.editarSeleccionado({ points: res.d.points });
  };
  const campoPrecio = (clave, texto, v) => (
    <label className={etiqueta}>{texto}
      <input className={campo} inputMode="decimal" value={valor(clave, v)}
        onChange={(e) => setTxt((t) => ({ ...t, [clave]: e.target.value }))}
        onBlur={() => confirmar(clave)} onKeyDown={(e) => { if (e.key === 'Enter') e.currentTarget.blur(); }} />
    </label>
  );
  const invertir = () => { const res = invertirPosicion(s); d.editarSeleccionado({ side: res.side, points: res.points }); };

  return (
    <div className="w-[min(92vw,430px)] rounded border border-[#2a3040] bg-[#171b26]/95 p-2 shadow-lg" data-testid="mapa-pro-editor-posicion">
      <div className="mb-1.5 flex items-center justify-between">
        <span className={`text-[11px] font-semibold ${s.side === 'long' ? 'text-[#26a69a]' : 'text-[#ef5350]'}`}>{s.side === 'long' ? 'LONG' : 'SHORT'} · R:R {r.rr == null ? '—' : r.rr.toFixed(2)}</span>
        <Boton onClick={invertir} titulo="pasa de long a short (o al revés) conservando las distancias">Invertir lado</Boton>
      </div>
      <div className="flex flex-wrap gap-2">
        {campoPrecio('entrada', 'Entrada', r.entrada)}
        {campoPrecio('stop', 'Stop', r.stop)}
        {campoPrecio('objetivo', 'Objetivo', r.objetivo)}
        <label className={etiqueta}>Riesgo (USD)
          <input type="number" min="0" step="10" className={campo} value={riesgoUsd} onChange={(e) => alCambiarRiesgo(e.target.value)} />
        </label>
      </div>
      <p className="mt-1.5 text-[11px] text-slate-400">
        Stop {r.stopPct.toFixed(2)}% · Objetivo {r.objetivoPct.toFixed(2)}%
        {r.tamano && <> · Con {riesgoUsd} USD de riesgo: <b className="text-slate-200">{r.tamano.monedas.toLocaleString('en-US', { maximumFractionDigits: 4 })}</b> unidades,
          nocional <b className="text-slate-200">{fmtM(r.tamano.nocional)} USD</b>, ganancia en el objetivo <b className="text-[#26a69a]">{fmtM(r.tamano.gananciaUsd)} USD</b></>}
      </p>
      {error && <p className="mt-1 text-[11px] text-[#ef5350]" role="alert">{error}</p>}
    </div>
  );
}

/**
 * El panel de ajustes de las herramientas nuevas (líneas y Fibonacci): se arma con el esquema de cada herramienta (nuevas.js) —casillas para extender, mostrar
 * precios, relleno…— y, si tiene niveles, la lista de niveles con su casilla, su valor y su color. Cada cambio es un paso de deshacer; los valores numéricos se
 * confirman con Enter o al salir del campo.
 */
function EditorOpciones({ d, s }) {
  const esquema = ajustesDe(s.type);
  const o = s.opciones ?? {};
  const poner = (k, v) => d.editarSeleccionado({ opciones: { ...o, [k]: v } });
  const niveles = o.niveles;
  const cambiarNivel = (i, parche) => poner('niveles', niveles.map((n, j) => (j === i ? { ...n, ...parche } : n)));
  return (
    <div className="max-h-[50vh] w-[min(92vw,360px)] overflow-y-auto rounded border border-[#2a3040] bg-[#171b26]/95 p-2 shadow-lg" data-testid="mapa-pro-editor-opciones">
      <div className="flex flex-col gap-1">
        {esquema.filter((e) => e.t === 'bool').map((e) => (
          <label key={e.k} className="flex items-center gap-2 text-[12px] text-slate-300">
            <input type="checkbox" checked={e.k === 'extIzq' || e.k === 'extDer' ? !!o[e.k] : o[e.k] !== false} onChange={(ev) => poner(e.k, ev.target.checked)} />{e.l}
          </label>
        ))}
      </div>
      {esquema.filter((e) => e.t === 'num').map((e) => (
        <label key={e.k} className="mt-1.5 flex items-center gap-2 text-[12px] text-slate-300">{e.l}
          <input type="range" min={e.min} max={e.max} step={e.step} value={o[e.k] ?? e.min} onChange={(ev) => poner(e.k, Number(ev.target.value))} className="w-24 accent-[#5b6478]" />
          <span className="w-8 text-slate-400">{o[e.k] ?? e.min}</span>
        </label>
      ))}
      {niveles && esquema.some((e) => e.t === 'niveles') && (
        <div className="mt-2 border-t border-[#272b38] pt-2">
          <div className="mb-1 text-[10px] uppercase tracking-wider text-gray-500">Niveles</div>
          <ul className="flex flex-col gap-1">
            {niveles.map((n, i) => (
              <li key={i} className="flex items-center gap-2">
                <input type="checkbox" checked={!!n.on} onChange={(ev) => cambiarNivel(i, { on: ev.target.checked })} aria-label={`mostrar el nivel ${n.v}`} />
                <ValorNivel valor={n.v} alConfirmar={(v) => cambiarNivel(i, { v })} />
                <input type="color" value={n.color} onChange={(ev) => cambiarNivel(i, { color: ev.target.value })} className="h-5 w-7 cursor-pointer rounded border border-[#2a3040] bg-transparent" aria-label={`color del nivel ${n.v}`} />
                <button type="button" className="ml-auto text-[11px] text-slate-500 hover:text-red-400" title="quitar el nivel" onClick={() => poner('niveles', niveles.filter((_, j) => j !== i))}>✕</button>
              </li>
            ))}
          </ul>
          <div className="mt-1.5 flex gap-1">
            <Boton onClick={() => poner('niveles', [...niveles, { v: 1.272, on: true, color: '#9aa0b4' }])} titulo="agrega un nivel">+ Nivel</Boton>
          </div>
        </div>
      )}
    </div>
  );
}

/** Campo numérico de un nivel: confirma con Enter o al salir (no deja un paso de deshacer por cada dígito). */
function ValorNivel({ valor, alConfirmar }) {
  const [txt, setTxt] = useState(String(valor));
  useEffect(() => { setTxt(String(valor)); }, [valor]);
  const fin = () => {
    const v = Number(String(txt).replace(',', '.'));
    if (Number.isFinite(v) && v !== valor) alConfirmar(v); else setTxt(String(valor));
  };
  return <input className={campo} inputMode="decimal" value={txt} onChange={(e) => setTxt(e.target.value)} onBlur={fin} onKeyDown={(e) => { if (e.key === 'Enter') e.currentTarget.blur(); }} />;
}
