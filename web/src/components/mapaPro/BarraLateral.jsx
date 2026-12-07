import { useEffect, useRef, useState } from 'react';

// La barra de herramientas vertical, a la izquierda del gráfico, como la de TradingView: un icono por familia que abre un menú con sus herramientas.
// Sólo lista las herramientas que existen de verdad (las mismas del mapa principal, `lib/drawingTools/herramientas.js`).

const ic = { width: 20, height: 20, viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', strokeWidth: 1.6, strokeLinecap: 'round', strokeLinejoin: 'round', 'aria-hidden': true };
const Cruz = () => <svg {...ic}><path d="M12 5v14M5 12h14" /></svg>;
const Linea = () => <svg {...ic}><circle cx="6" cy="18" r="1.6" /><circle cx="18" cy="6" r="1.6" /><path d="M7.2 16.8 16.8 7.2" /></svg>;
const Canal = () => <svg {...ic}><path d="M4 16 20 8M4 21 20 13" /></svg>;
const Fib = () => <svg {...ic}><path d="M4 5h16M4 10h16M4 15h16M4 20h16" /><path d="m6 19 12-14" strokeDasharray="2 2" /></svg>;
const Flecha = () => <svg {...ic}><path d="M5 19 19 5M19 5h-7M19 5v7" /></svg>;
const Rect = () => <svg {...ic}><rect x="5" y="7" width="14" height="10" rx="1" /></svg>;
const Posicion = () => <svg {...ic}><rect x="5" y="4" width="14" height="7" opacity=".6" /><rect x="5" y="13" width="14" height="7" /></svg>;
const Regla = () => <svg {...ic}><path d="m4 16 12-12 4 4L8 20z" /><path d="m8 12 2 2M11 9l2 2M14 6l2 2" /></svg>;
const Iman = () => <svg {...ic}><path d="M6 4v8a6 6 0 0 0 12 0V4h-4v8a2 2 0 0 1-4 0V4z" /></svg>;
const Ojo = () => <svg {...ic}><path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z" /><circle cx="12" cy="12" r="3" /></svg>;
const Ojo0 = () => <svg {...ic}><path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z" opacity=".4" /><path d="M4 4l16 16" /></svg>;
const Papelera = () => <svg {...ic}><path d="M5 7h14M10 7V4h4v3M7 7l1 13h8l1-13" /></svg>;
const Atras = () => <svg {...ic}><path d="M9 7 4 12l5 5M4 12h11a5 5 0 0 1 0 10" transform="translate(0 -3)" /></svg>;
const Adelante = () => <svg {...ic}><path d="m15 7 5 5-5 5M20 12H9a5 5 0 0 0 0 10" transform="translate(0 -3)" /></svg>;
const Engranaje = () => <svg {...ic}><circle cx="12" cy="12" r="3" /><path d="M12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6l2.1 2.1M16.3 16.3l2.1 2.1M5.6 18.4l2.1-2.1M16.3 7.7l2.1-2.1" /></svg>;

// [id de la herramienta, nombre en el menú]. Las de siempre y las nuevas (lib/drawingTools/nuevas.js).
const FAMILIAS = [
  { id: 'lineas', Icono: Linea, titulo: 'Líneas', secciones: [
    { t: 'Líneas', items: [['linea', 'Línea de tendencia'], ['rayo', 'Rayo'], ['lineaInfo', 'Línea de información'], ['lineaExt', 'Línea extendida'], ['angulo', 'Ángulo de tendencia'],
      ['lineaH', 'Línea horizontal'], ['rayoH', 'Rayo horizontal'], ['lineaV', 'Línea vertical'], ['cruz', 'Línea cruzada']] },
    { t: 'Canales', items: [['canal', 'Canal paralelo'], ['regresion', 'Tendencia de regresión'], ['canalPlano', 'Canal de techo/suelo plano']] },
    { t: 'Tridentes', items: [['tridente', 'Tridente'], ['tridenteSchiff', 'Tridente de Schiff']] },
  ] },
  { id: 'fib', Icono: Fib, titulo: 'Fibonacci y Gann', secciones: [
    { t: 'Fibonacci', items: [['fibRetroceso', 'Retroceso de Fibonacci'], ['fibExtension', 'Extensión de Fibonacci (3 puntos)'], ['fibCanal', 'Canal de Fibonacci'],
      ['fibTiempo', 'Zona temporal de Fibonacci'], ['fibCirculos', 'Círculos de Fibonacci'], ['fibAbanico', 'Abanico de Fibonacci']] },
    { t: 'Gann', items: [['gann', 'Abanico de Gann']] },
  ] },
  { id: 'formas', Icono: Rect, titulo: 'Formas', secciones: [{ t: 'Formas', items: [['rectangulo', 'Rectángulo'], ['rectRotado', 'Rectángulo rotado'], ['circulo', 'Círculo'], ['elipse', 'Elipse'],
    ['triangulo', 'Triángulo'], ['polilinea', 'Polilínea (Enter para terminar)'], ['trayectoria', 'Trayectoria (Enter para terminar)']] }] },
  { id: 'flechas', Icono: Flecha, titulo: 'Flechas', secciones: [{ t: 'Flechas', items: [['flecha', 'Flecha'], ['marcadorFlecha', 'Marcador de flecha'], ['flechaArriba', 'Marca de flecha hacia arriba'], ['flechaAbajo', 'Marca de flecha hacia abajo']] }] },
  { id: 'prediccion', Icono: Posicion, titulo: 'Predicción y medición', secciones: [
    { t: 'Predicción', items: [['posicionLong', 'Posición larga'], ['posicionShort', 'Posición corta']] },
    { t: 'Medición', items: [['regla', 'Regla (precio, % y velas)']] },
  ] },
];

function Boton({ activo, titulo, onClick, children, disabled, testid }) {
  return (
    <button type="button" title={titulo} aria-label={titulo} onClick={onClick} disabled={disabled} data-testid={testid}
      className={`flex h-9 w-9 items-center justify-center rounded transition-colors disabled:opacity-30 ${activo ? 'bg-[#2f3a52] text-slate-100' : 'text-slate-400 hover:bg-[#1f2533] hover:text-slate-200'}`}>
      {children}
    </button>
  );
}

/**
 * @param {object} d   estado de los dibujos (useDibujos)
 * @param {{abierto:boolean, alternar:Function}} posicion  el engranaje de la posición (colocación, stop, R:R, riesgo)
 */
export default function BarraLateral({ d, posicion }) {
  const [menu, setMenu] = useState(null);
  const raiz = useRef(null);
  useEffect(() => {
    if (!menu) return undefined;
    const fuera = (e) => { if (!raiz.current?.contains(e.target)) setMenu(null); };
    document.addEventListener('mousedown', fuera);
    return () => document.removeEventListener('mousedown', fuera);
  }, [menu]);
  const elegir = (id) => { d.setHerramienta((v) => (v === id ? null : id)); setMenu(null); };

  return (
    <div ref={raiz} className="relative flex w-11 shrink-0 flex-col items-center gap-0.5 rounded-md border border-[#272b38] bg-[#0b0d11] py-1.5" data-testid="mapa-pro-barra-lateral">
      <Boton activo={!d.herramienta} titulo="Cursor: seleccionar un dibujo (Supr lo borra)" onClick={() => { d.setHerramienta(null); setMenu(null); }}><Cruz /></Boton>
      {FAMILIAS.map(({ id, Icono, titulo, secciones }) => {
        const activa = secciones.some((s) => s.items.some(([h]) => h === d.herramienta));
        return (
          <div key={id} className="relative">
            <Boton activo={activa || menu === id} titulo={titulo} onClick={() => setMenu((m) => (m === id ? null : id))} testid={`mp-fam-${id}`}><Icono /></Boton>
            {menu === id && (
              <div className="absolute left-full top-0 z-30 ml-1 w-64 max-h-[70vh] overflow-y-auto rounded-md border border-[#2a3040] bg-[#141720] py-1.5 shadow-xl" role="menu">
                {secciones.map((s) => (
                  <div key={s.t}>
                    <div className="px-3 pb-1 pt-1.5 text-[10px] uppercase tracking-wider text-[#6f7a93]">{s.t}</div>
                    {s.items.map(([h, nombre]) => (
                      <button key={h} type="button" role="menuitem" onClick={() => elegir(h)}
                        className={`flex w-full items-center gap-2 px-3 py-1.5 text-left text-[12px] hover:bg-[#1f2533] ${d.herramienta === h ? 'text-white' : 'text-slate-300'}`}>
                        {d.herramienta === h && <span aria-hidden="true">✓</span>}{nombre}
                      </button>
                    ))}
                  </div>
                ))}
              </div>
            )}
          </div>
        );
      })}
      <div className="my-1 h-px w-6 bg-[#272b38]" />
      <Boton activo={d.iman} titulo="Imán: los puntos se pegan al open/high/low/close de la vela más cercana" onClick={() => d.setIman((v) => !v)}><Iman /></Boton>
      <Boton activo={d.ocultar} titulo={d.ocultar ? 'Mostrar los dibujos' : 'Ocultar los dibujos (no se borran)'} onClick={() => d.setOcultar((v) => !v)}>{d.ocultar ? <Ojo0 /> : <Ojo />}</Boton>
      <Boton titulo="Deshacer (Ctrl+Z)" onClick={d.deshacer} disabled={!d.hayPasado}><Atras /></Boton>
      <Boton titulo="Rehacer (Ctrl+Y)" onClick={d.rehacer} disabled={!d.hayFuturo}><Adelante /></Boton>
      <Boton titulo="Borrar todos los dibujos de este símbolo (se puede deshacer)" onClick={d.borrarTodo} disabled={!d.dibujos.length}><Papelera /></Boton>
      <div className="my-1 h-px w-6 bg-[#272b38]" />
      <Boton activo={posicion.abierto} titulo="Ajustes de la posición: colocación, stop, R:R y riesgo" onClick={posicion.alternar} testid="mapa-pro-ajustes-posicion-btn"><Engranaje /></Boton>
    </div>
  );
}
