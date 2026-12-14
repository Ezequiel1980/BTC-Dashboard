/**
 * Interacción con los dibujos ya puestos: resaltar al pasar, arrastrar una
 * manija para estirar, arrastrar el cuerpo para mover. Es la parte que hace
 * "dinámicas" las herramientas, como en TradingView.
 *
 * QUÉ HACE Y QUÉ NO
 *   - Sólo actúa en modo cursor (sin herramienta activa). Crear dibujos sigue
 *     siendo cosa del click por puntos de LiquidationChart.
 *   - Durante el arrastre NO toca React: actualiza la primitive en vivo
 *     (`setData`) y recién al soltar llama a `onCommit(lista)` UNA vez, así
 *     cada gesto es un solo paso de deshacer.
 *   - Mientras se arrastra apaga el desplazamiento y el zoom del chart; si no,
 *     arrastrar un dibujo movería también las velas.
 *   - El mousedown se atrapa en fase de captura y se corta ahí sólo si cae
 *     sobre un dibujo editable; sobre el vacío el chart sigue funcionando igual.
 */
import { moverAncla, trasladar, imanPrecio, velaMasCercana } from './edicion.js';

const UMBRAL_ARRASTRE_PX = 3;

export function instalarEdicion({
  container, getChart, getSeries, getPrim,
  getDibujos, getHerramienta, getIman, getVelas,
  onSeleccionar, onCommit,
}) {
  let drag = null;          // { tipo, original, anclaId?, ptsOrigen?, x0, y0, movido, ultimo }
  let ultimoArrastreTs = 0;

  const rel = (ev) => {
    const r = container.getBoundingClientRect();
    return { x: ev.clientX - r.left, y: ev.clientY - r.top };
  };

  // `conIman` = false cuando se MUEVE el cuerpo de un dibujo: el imán engancha cada punto a su vela por separado y deformaba
  // la figura (cambiaba la pendiente de una línea y el R:R de una posición). El imán sólo vale al poner o al arrastrar una manija.
  const aTP = (x, y, conIman = true) => {
    const chart = getChart(), series = getSeries();
    if (!chart || !series) return null;
    const time = chart.timeScale().coordinateToTime(x);
    let price = series.coordinateToPrice(y);
    if (time === null || price === null) return null;
    if (conIman && getIman()) {
      price = imanPrecio(velaMasCercana(getVelas(), time), price, (p) => series.priceToCoordinate(p));
    }
    return { time, price };
  };

  const cursor = (v) => {
    if (v) container.dataset.cursorDibujo = v;
    else delete container.dataset.cursorDibujo;
  };

  const bloquearChart = (bloquear) => {
    getChart()?.applyOptions({ handleScroll: !bloquear, handleScale: !bloquear });
  };

  const terminar = (confirmar) => {
    if (!drag) return;
    const d = drag;
    drag = null;
    bloquearChart(false);
    cursor(null);
    if (confirmar && d.movido && d.ultimo) {
      ultimoArrastreTs = Date.now();
      onCommit(getDibujos().map((x) => (x.id === d.original.id ? d.ultimo : x)));
    } else {
      if (d.movido) ultimoArrastreTs = Date.now();
      getPrim()?.setData(getDibujos());          // se cancela: vuelve a lo guardado
    }
  };

  const onDown = (ev) => {
    if (ev.button !== 0 || getHerramienta()) return;
    const prim = getPrim();
    if (!prim) return;
    const { x, y } = rel(ev);

    const ancla = prim.anclaEn(x, y);
    if (ancla) {
      const sel = getDibujos().find((d) => d.id === prim._seleccionado);
      if (sel) {
        drag = { tipo: 'ancla', original: sel, anclaId: ancla.id, x0: x, y0: y, movido: false, ultimo: null };
        bloquearChart(true);
        cursor('ancla');
        ev.stopPropagation();
        ev.preventDefault();
        return;
      }
    }

    const id = prim.buscarEn(x, y);
    if (!id) return;                              // vacío: el chart hace lo suyo (pan, deselección en click)
    const d = getDibujos().find((q) => q.id === id);
    if (!d) return;
    onSeleccionar(id);
    if (d.locked) return;                         // bloqueado: se selecciona pero no se mueve
    drag = { tipo: 'cuerpo', original: d, ptsOrigen: prim.puntosPx(d), x0: x, y0: y, movido: false, ultimo: null };
    bloquearChart(true);
    cursor('move');
    ev.stopPropagation();
    ev.preventDefault();
  };

  const onMove = (ev) => {
    const prim = getPrim();
    if (!prim) return;
    if (drag) {
      const { x, y } = rel(ev);
      if (!drag.movido && Math.hypot(x - drag.x0, y - drag.y0) < UMBRAL_ARRASTRE_PX) return;
      drag.movido = true;
      let nuevo = null;
      if (drag.tipo === 'ancla') {
        const p = aTP(x, y);
        if (p) nuevo = moverAncla(drag.original, drag.anclaId, p);
      } else if (drag.ptsOrigen) {
        nuevo = trasladar(drag.original, drag.ptsOrigen, x - drag.x0, y - drag.y0, (px, py) => aTP(px, py, false));
      }
      if (nuevo) {
        drag.ultimo = nuevo;
        prim.setData(getDibujos().map((d) => (d.id === nuevo.id ? nuevo : d)));
      }
      return;
    }
    if (getHerramienta()) { prim.setHover(null); cursor(null); return; }
    const { x, y } = rel(ev);
    if (prim.anclaEn(x, y)) { prim.setHover(null); cursor('ancla'); return; }
    const id = prim.buscarEn(x, y);
    prim.setHover(id);
    cursor(id ? 'move' : null);
  };

  // Al soltar se aplica primero la posición final del cursor: con movimientos
  // rápidos el último mousemove puede haber quedado atrás del mouseup.
  const onUp = (ev) => {
    if (drag) onMove(ev);
    terminar(true);
  };
  const onKey = (ev) => { if (ev.key === 'Escape' && drag) { terminar(false); ev.stopPropagation(); } };
  const onLeave = () => { getPrim()?.setHover(null); if (!drag) cursor(null); };

  container.addEventListener('mousedown', onDown, true);
  container.addEventListener('mouseleave', onLeave);
  window.addEventListener('mousemove', onMove);
  window.addEventListener('mouseup', onUp);
  window.addEventListener('keydown', onKey, true);

  return {
    /** ¿Se acaba de soltar un arrastre? El click que sigue al mouseup no debe re-seleccionar. */
    huboArrastreReciente: () => Date.now() - ultimoArrastreTs < 250,
    arrastrando: () => !!drag,
    destruir() {
      container.removeEventListener('mousedown', onDown, true);
      container.removeEventListener('mouseleave', onLeave);
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
      window.removeEventListener('keydown', onKey, true);
      bloquearChart(false);
      cursor(null);
    },
  };
}
