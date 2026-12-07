import { useEffect, useRef, useState } from 'react';
import { CATALOGO, COLORES_IND, tituloIndicador } from '../../lib/indicadores.js';

// Qué parámetros se editan de cada indicador: [clave, etiqueta, mínimo, máximo, paso].
const CAMPOS = {
  sma: [['periodo', 'Período', 1, 500, 1]],
  ema: [['periodo', 'Período', 1, 500, 1]],
  bollinger: [['periodo', 'Período', 2, 500, 1], ['mult', 'Desvíos', 0.1, 10, 0.1]],
  rsi: [['periodo', 'Período', 2, 100, 1], ['media', 'Media', 1, 100, 1]],
  macd: [['rapida', 'Rápida', 1, 200, 1], ['lenta', 'Lenta', 2, 400, 1], ['senal', 'Señal', 1, 100, 1]],
};
const TIENEN_COLOR = new Set(['sma', 'ema', 'bollinger']);

const campo = 'w-16 rounded border border-[#2a3040] bg-[#0f121a] px-1.5 py-0.5 text-[11px] text-slate-200';

/**
 * El menú "Indicadores": se agrega y se quita lo que se quiera (nada viene fijo en el gráfico). Cada indicador activo se puede ocultar, editar y borrar.
 * @param {{id:string,tipo:string,visible:boolean,color:string,params:object}[]} lista
 */
export default function MenuIndicadores({ lista, agregar, quitar, cambiar }) {
  const [abierto, setAbierto] = useState(false);
  const raiz = useRef(null);
  useEffect(() => {
    if (!abierto) return undefined;
    const fuera = (e) => { if (!raiz.current?.contains(e.target)) setAbierto(false); };
    document.addEventListener('mousedown', fuera);
    return () => document.removeEventListener('mousedown', fuera);
  }, [abierto]);

  return (
    <div ref={raiz} className="relative">
      <button type="button" onClick={() => setAbierto((v) => !v)} aria-expanded={abierto} data-testid="mapa-pro-indicadores"
        className={`rounded border border-[#2a3040] px-2 py-1 text-[11px] font-medium ${abierto ? 'bg-[#2f3a52] text-slate-100' : 'bg-[#171b26] text-slate-300 hover:text-slate-100'}`}>
        <span aria-hidden="true">ƒx</span> Indicadores{lista.length ? <span className="ml-1 text-slate-500">{lista.length}</span> : null}
      </button>
      {abierto && (
        <div className="absolute left-0 top-full z-40 mt-1 w-[340px] rounded-md border border-[#2a3040] bg-[#141720] py-2 shadow-xl" role="dialog" aria-label="Indicadores">
          <div className="px-3 pb-1 text-[10px] uppercase tracking-wider text-[#6f7a93]">Agregar</div>
          <div className="flex flex-wrap gap-1 px-3 pb-2">
            {Object.entries(CATALOGO).map(([tipo, c]) => (
              <button key={tipo} type="button" onClick={() => agregar(tipo)} title={c.lugar === 'panel' ? 'se dibuja en un panel debajo del gráfico' : 'se dibuja sobre el gráfico'}
                className="rounded border border-[#2a3040] bg-[#171b26] px-2 py-1 text-[11px] text-slate-300 hover:bg-[#1f2533] hover:text-white">+ {c.nombre}</button>
            ))}
          </div>
          <div className="border-t border-[#272b38] px-3 pb-1 pt-2 text-[10px] uppercase tracking-wider text-[#6f7a93]">En el gráfico</div>
          {lista.length === 0 && <p className="px-3 pb-1 text-[11px] text-slate-500">Ninguno. El gráfico queda limpio hasta que agregues uno.</p>}
          <ul className="max-h-[320px] overflow-y-auto">
            {lista.map((ind) => (
              <li key={ind.id} className="flex flex-wrap items-center gap-x-2 gap-y-1 px-3 py-1.5 hover:bg-[#191d28]">
                <button type="button" onClick={() => cambiar(ind.id, { visible: !ind.visible })} title={ind.visible ? 'ocultar' : 'mostrar'} aria-label={ind.visible ? 'ocultar' : 'mostrar'}
                  className={`h-4 w-4 rounded-sm border ${ind.visible ? 'border-transparent' : 'border-[#3a4054]'}`} style={{ background: ind.visible ? ind.color : 'transparent' }} />
                <span className={`text-[12px] ${ind.visible ? 'text-slate-200' : 'text-slate-500'}`}>{tituloIndicador(ind)}</span>
                {(CAMPOS[ind.tipo] ?? []).map(([k, et, mn, mx, st]) => (
                  <label key={k} className="flex items-center gap-1 text-[10px] text-slate-500">{et}
                    <input type="number" min={mn} max={mx} step={st} className={campo} value={ind.params[k]}
                      onChange={(e) => cambiar(ind.id, { params: { ...ind.params, [k]: e.target.value === '' ? '' : Number(e.target.value) } })} />
                  </label>
                ))}
                {ind.tipo === 'vwap' && (
                  <label className="flex items-center gap-1 text-[10px] text-slate-500">
                    <input type="checkbox" checked={Number(ind.params.bandas) !== 0} onChange={(e) => cambiar(ind.id, { params: { ...ind.params, bandas: e.target.checked ? 1 : 0 } })} /> Bandas ±1σ
                  </label>
                )}
                {TIENEN_COLOR.has(ind.tipo) && (
                  <span className="flex items-center gap-0.5">
                    {COLORES_IND.map((c) => (
                      <button key={c} type="button" aria-label={`color ${c}`} onClick={() => cambiar(ind.id, { color: c })}
                        className={`h-3 w-3 rounded-full ${ind.color === c ? 'ring-1 ring-white' : ''}`} style={{ background: c }} />
                    ))}
                  </span>
                )}
                <button type="button" onClick={() => quitar(ind.id)} className="ml-auto text-[12px] text-slate-500 hover:text-red-400" title="quitar" aria-label="quitar indicador">✕</button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
