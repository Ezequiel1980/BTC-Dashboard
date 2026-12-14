import { useCallback, useEffect, useRef, useState } from 'react';
import { dibujoValido, nuevoId } from '../../lib/drawingTools/edicion.js';

/**
 * El estado de las herramientas de dibujo de Mapa Pro: la MISMA lógica que el mapa principal (LiquidationChart.jsx) —lista de dibujos, selección, herramienta
 * activa, deshacer/rehacer, imán, ocultar, clonar— y la MISMA clave de almacenamiento (`liqmap.dibujos.<símbolo>`): lo que se dibuja acá aparece en el mapa
 * principal y al revés. Los refs espejan el estado para que los controladores de mouse y teclado, que se instalan una vez, lean siempre lo vigente.
 */
export function useDibujos(simbolo) {
  const [herramienta, setHerramienta] = useState(null);
  const [dibujos, setDibujos] = useState([]);
  const [seleccionado, setSeleccionado] = useState(null);
  const [iman, setIman] = useState(false);
  const [ocultar, setOcultar] = useState(false);
  const [, setVersion] = useState(0);
  const refs = useRef({ dibujos: [], seleccionado: null, herramienta: null, iman: false, pasado: [], futuro: [] });
  const cargado = useRef(null);

  const confirmar = useCallback((lista) => {
    const r = refs.current;
    r.pasado = [...r.pasado.slice(-99), r.dibujos];
    r.futuro = [];
    r.dibujos = lista;
    setDibujos(lista);
    setVersion((n) => n + 1);
  }, []);
  const deshacer = useCallback(() => {
    const r = refs.current;
    const previo = r.pasado[r.pasado.length - 1];
    if (!previo) return;
    r.pasado = r.pasado.slice(0, -1);
    r.futuro = [...r.futuro, r.dibujos];
    r.dibujos = previo;
    setDibujos(previo);
    if (!previo.some((d) => d.id === r.seleccionado)) setSeleccionado(null);
    setVersion((n) => n + 1);
  }, []);
  const rehacer = useCallback(() => {
    const r = refs.current;
    const sig = r.futuro[r.futuro.length - 1];
    if (!sig) return;
    r.futuro = r.futuro.slice(0, -1);
    r.pasado = [...r.pasado, r.dibujos];
    r.dibujos = sig;
    setDibujos(sig);
    setVersion((n) => n + 1);
  }, []);
  const editarSeleccionado = useCallback((cambios) => {
    const r = refs.current;
    confirmar(r.dibujos.map((d) => (d.id === r.seleccionado ? { ...d, ...cambios } : d)));
  }, [confirmar]);
  const clonarSeleccionado = useCallback(() => {
    const r = refs.current;
    const d = r.dibujos.find((q) => q.id === r.seleccionado);
    if (!d) return;
    const copia = { ...d, id: nuevoId(), points: d.points.map((p) => ({ ...p, price: p.price * 1.002 })), locked: false };   // corrido un poco para no tapar al original
    confirmar([...r.dibujos, copia]);
    setSeleccionado(copia.id);
  }, [confirmar]);
  const borrarSeleccionado = useCallback(() => {
    const r = refs.current;
    const d = r.dibujos.find((q) => q.id === r.seleccionado);
    if (!d || d.locked) return;
    confirmar(r.dibujos.filter((q) => q.id !== r.seleccionado));
    setSeleccionado(null);
  }, [confirmar]);
  const borrarTodo = useCallback(() => { confirmar([]); setSeleccionado(null); }, [confirmar]);

  // Cargar al entrar o al cambiar de símbolo. No se guarda antes de haber cargado: pisaría el almacenamiento del símbolo nuevo con la lista vacía del anterior.
  useEffect(() => {
    let lista = [];
    try {
      const crudo = window.localStorage.getItem(`liqmap.dibujos.${simbolo}`);
      if (crudo) lista = JSON.parse(crudo);
    } catch { /* sin almacenamiento se arranca vacío */ }
    // Sólo los dibujos con forma válida: uno corrupto no debe romper el pintado (ver dibujoValido).
    const limpia = Array.isArray(lista) ? lista.filter(dibujoValido) : [];
    const r = refs.current;
    r.dibujos = limpia; r.pasado = []; r.futuro = [];
    setDibujos(limpia);
    setSeleccionado(null);
    cargado.current = simbolo;
  }, [simbolo]);
  useEffect(() => {
    if (cargado.current !== simbolo) return;
    try { window.localStorage.setItem(`liqmap.dibujos.${simbolo}`, JSON.stringify(dibujos)); } catch { /* idem */ }
  }, [dibujos, simbolo]);
  useEffect(() => {
    const r = refs.current;
    r.dibujos = dibujos; r.seleccionado = seleccionado; r.herramienta = herramienta; r.iman = iman;
  }, [dibujos, seleccionado, herramienta, iman]);

  const r = refs.current;
  return {
    herramienta, setHerramienta, dibujos, seleccionado, setSeleccionado, iman, setIman, ocultar, setOcultar,
    confirmar, deshacer, rehacer, editarSeleccionado, clonarSeleccionado, borrarSeleccionado, borrarTodo,
    hayPasado: r.pasado.length > 0, hayFuturo: r.futuro.length > 0,
    seleccionadoObj: dibujos.find((d) => d.id === seleccionado) || null,
    refs,
  };
}
