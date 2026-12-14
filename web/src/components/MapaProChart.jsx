import { forwardRef, useEffect, useImperativeHandle, useMemo, useRef } from 'react';
import * as echarts from 'echarts/core';
import { BarChart, CandlestickChart, LineChart } from 'echarts/charts';
import { AxisPointerComponent, DataZoomComponent, GridComponent, TooltipComponent } from 'echarts/components';
import { CanvasRenderer } from 'echarts/renderers';
import {
  SEG_TF, alinearConVelas, anchoParaDibujosAlBorde, casillerosDerecha, escalarRango, extenderVivos, esMarca, firmaDeRango, fmtM, fmtPrecio, fmtPrecioEje, rangoVertical, grillaIntensidad, grillasDeValor, imagenDeGrilla, lecturaDeCelda, pasoDeMarcas, vistaDeRango,
} from '../lib/mapaPro.js';
import { dibujarCalor, dibujarCalorRectangulos, dibujarGrilla, dibujarNiveles, dibujarPerfil } from '../lib/mapaProDibujo.js';
import { fmtCompacto, lecturaEnPrecio } from '../lib/perfilEventos.js';
import { carrilPerfil } from '../lib/layoutDerecha.js';
import { DrawingToolsPrimitive } from '../lib/drawingTools/DrawingToolsPrimitive.js';
import { instalarEdicion } from '../lib/drawingTools/interaccion.js';
import { defDe, puntosDe, tipoDe } from '../lib/drawingTools/herramientas.js';
import { opcionesPorDefecto } from '../lib/drawingTools/nuevas.js';
import { imanPrecio, nuevoId, velaMasCercana } from '../lib/drawingTools/edicion.js';
import { armarPosicion } from '../lib/mapaProPosicion.js';

// Sólo lo que se usa: ECharts completo pesa ~1 MB, este recorte (velas, ejes, zoom, puntero, canvas) ronda un tercio.
echarts.use([BarChart, CandlestickChart, LineChart, GridComponent, DataZoomComponent, TooltipComponent, AxisPointerComponent, CanvasRenderer]);

const TEMA = { fondo: '#000000', texto: '#8b90a3', borde: '#272b38', grilla: '#1e222d', sube: '#26a69a', baja: '#ef5350' };
// left/top en 0: así las coordenadas del gráfico y las del contenedor coinciden y las herramientas de dibujo (hechas para el panel de lightweight-charts) andan sin cambios.
const MARGEN = { left: 0, right: 70, top: 0, bottom: 28 };      // el eje de precios mide 70 px y el de tiempo 28, como en el mapa principal
const FACTOR_CALOR_TERMINAL = 0.28;                 // estilo Terminal: el calor es un fondo suave y las velas mandan
const VELAS_TERMINAL = 130;                        // estilo Terminal: cuántas velas se ven al encuadrar (velas anchas y legibles)
export const HUECO_DERECHO = 150;                         // casilleros de FUTURO disponibles a la derecha de la última vela: ahí se apoya el perfil y se puede arrastrar el gráfico hacia la izquierda para dejar lugar a dibujos hacia adelante

const pad2 = (n) => String(n).padStart(2, '0');
function fmtFecha(tSeg, conDia = true) {
  const d = new Date(tSeg * 1000);
  const hora = `${pad2(d.getUTCHours())}:${pad2(d.getUTCMinutes())}`;
  return conDia ? `${pad2(d.getUTCDate())}/${pad2(d.getUTCMonth() + 1)} ${hora}` : hora;
}

/**
 * El gráfico del Mapa Pro. Cuatro capas apiladas:
 *   1. canvas del MAPA DE CALOR (una imagen escalada por cuadro)        — abajo
 *   2. ECharts: velas, ejes, zoom y cruz del puntero (fondo transparente)
 *   3. canvas del PERFIL lateral, los niveles clave y la etiqueta del precio (no recibe el mouse)
 *   4. caja del tooltip
 * Las capas 1 y 3 se repintan en el evento `rendered` de ECharts, o sea en el MISMO cuadro en que ECharts mueve las velas: no se desfasan al arrastrar.
 */
const MapaProChart = forwardRef(function MapaProChart({
  velas, mapa: mapaModelo, perfil, escalaAbs, cfg, precioVivo, overlays = [], volumen = true, nivelesClave, mostrarNiveles, simbolo, alHud, dib, posCfg, detalleRef, integrado = true,
}, ref) {
  const integradoRef = useRef(integrado);
  integradoRef.current = integrado;
  const caja = useRef(null);
  const calorEl = useRef(null);
  const capaEl = useRef(null);
  const ecEl = useRef(null);
  const tipEl = useRef(null);
  const chartRef = useRef(null);
  const est = useRef({});                          // estado mutable de dibujo: no dispara renders de React
  const vivo = useRef({});                         // las funciones de ESTE render: los manejadores de ECharts se registran una vez y deben llamar a las últimas
  const cfgRef = useRef(cfg);
  cfgRef.current = cfg;
  const dibRef = useRef(dib);
  dibRef.current = dib;
  const velasRef = useRef(velas);
  velasRef.current = velas;
  const primRef = useRef(null);
  const edicionRef = useRef(null);
  const draftRef = useRef([]);
  const posCfgRef = useRef(posCfg);
  posCfgRef.current = posCfg;
  const leyendaEl = useRef(null);

  // El calor sólo depende del RANGO (mínimo y máximo) de las velas, no de su cierre. Con el precio en vivo `velas` es una lista nueva en cada tick, pero casi
  // siempre el rango no cambia: si se reconstruyera la imagen en cada tick el mapa "temblaría" sin que nada haya pasado. Esta firma cambia sólo cuando cambia algo
  // que el calor sí usa: cuántas velas hay, el período de las últimas y su mínimo y máximo.
  const firmaRango = useMemo(() => firmaDeRango(velas), [velas]);
  const firmaEje = `${velas.length}|${velas[0]?.time ?? ''}`;                       // la alineación columna<->vela sólo cambia si cambian la cantidad o el primer período
  // Los pools vivos avanzan con las velas que llegaron después del último cálculo del modelo (se cortan en la vela que los toca). Sin esto quedaban "atrás".
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const mapa = useMemo(() => extenderVivos(mapaModelo, velas), [mapaModelo, firmaRango]);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const velasMap = useMemo(() => new Map(velas.map((v) => [v.time, [v.low, v.high]])), [firmaRango]);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const alineacion = useMemo(() => (mapa && velas.length ? alinearConVelas(mapa.times, velas) : null), [mapa, firmaEje]);
  const valores = useMemo(() => (mapa ? grillasDeValor(mapa) : null), [mapa]);

  // ───────── imagen del mapa de calor ─────────
  // Se reconstruye cuando cambian los datos o los controles de color. Con las escalas 'apal' y 'global' el percentil depende de lo visible, así que además se
  // recalcula (con un pequeño retraso) cuando se mueve la vista.
  const construirImagen = (vista) => {
    const e = est.current;
    if (!mapa) { e.imagen = null; return; }
    const t0 = performance.now();
    const c = cfgRef.current;
    // Pools integrados (como en el mapa principal): se suaviza entre filas y columnas vecinas según el tamaño en píxeles de una celda.
    const tr = e.tr ?? medir();
    const suavizar = integradoRef.current
      ? { altoPx: tr ? Math.abs(tr.dy) * mapa.bucket : 3, anchoPx: tr ? Math.abs(tr.dx) : 6 }
      : null;
    const t = grillaIntensidad(mapa, { velas: velasMap, escala: c.escala, escalaAbs, umbralQ: c.estilo === 'terminal' ? Math.max(c.umbralQ, 0.8) : c.umbralQ, vista, suavizar });
    const img = imagenDeGrilla(t, mapa.nRows, mapa.nCols, c.opacidad * (c.estilo === 'terminal' ? FACTOR_CALOR_TERMINAL : 1), integradoRef.current);
    let cv = e.imagen;
    if (!cv || cv.width !== img.width || cv.height !== img.height) {
      cv = document.createElement('canvas');
      cv.width = img.width;
      cv.height = img.height;
    }
    const c2 = cv.getContext('2d');
    const px = c2.createImageData(img.width, img.height);
    px.data.set(img.data);
    c2.putImageData(px, 0, 0);
    e.imagen = cv;
    e.grilla = t;
    e.msImagen = performance.now() - t0;
    e.vistaImagen = vista;
  };

  // ───────── transformación de coordenadas ─────────
  const medir = () => {
    const ch = chartRef.current;
    if (!ch || !velas.length || !est.current.refPrecio) return null;
    try {
      // Antes del primer setOption el modelo de ECharts todavía no existe: no hay nada que medir.
      const grid = ch.getModel?.()?.getComponent('grid', 0)?.coordinateSystem?.getRect?.();
      if (!grid) return null;
      const x0p = ch.convertToPixel({ xAxisIndex: 0 }, 0);
      const x1p = ch.convertToPixel({ xAxisIndex: 0 }, 1);
      const pa = est.current.refPrecio;
      const ya = ch.convertToPixel({ yAxisIndex: 0 }, pa);
      const yb = ch.convertToPixel({ yAxisIndex: 0 }, pa * 1.01);
      if (![x0p, x1p, ya, yb].every(Number.isFinite) || yb === ya) return null;
      const dy = (yb - ya) / (pa * 0.01);
      return { x0: x0p, dx: x1p - x0p, y0: ya - pa * dy, dy, plot: { x: grid.x, y: grid.y, w: grid.width, h: grid.height } };
    } catch {
      return null;
    }
  };

  /** Columnas y filas del mapa visibles ahora (para las escalas que dependen de lo visible); null si todavía no se puede medir. */
  const vistaActual = () => {
    const ch = chartRef.current;
    const tr = est.current.tr ?? medir();
    if (!ch || !tr || !mapa || !(alineacion?.idx0 >= 0)) return null;
    try {
      const iz = ch.convertFromPixel({ xAxisIndex: 0 }, tr.plot.x);
      const de = ch.convertFromPixel({ xAxisIndex: 0 }, tr.plot.x + tr.plot.w);
      const pMax = ch.convertFromPixel({ yAxisIndex: 0 }, tr.plot.y);
      const pMin = ch.convertFromPixel({ yAxisIndex: 0 }, tr.plot.y + tr.plot.h);
      if (![iz, de, pMax, pMin].every(Number.isFinite)) return null;
      return vistaDeRango(mapa, alineacion.idx0, iz, de, pMin, pMax);
    } catch {
      return null;
    }
  };

  const prepararCanvas = (cv, w, h, dpr) => {
    if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) {
      cv.width = Math.round(w * dpr);
      cv.height = Math.round(h * dpr);
      cv.style.width = `${w}px`;
      cv.style.height = `${h}px`;
    }
    const ctx = cv.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    return ctx;
  };

  const redibujar = () => {
    const e = est.current;
    const ch = chartRef.current;
    const el = caja.current;
    if (!ch || !el || !calorEl.current || !capaEl.current) return;
    const t0 = performance.now();
    const tr = medir();
    const w = el.clientWidth;
    const h = el.clientHeight;
    const dpr = window.devicePixelRatio || 1;
    const cCalor = prepararCanvas(calorEl.current, w, h, dpr);
    const cCapa = prepararCanvas(capaEl.current, w, h, dpr);
    e.tr = tr;
    if (!tr) return;

    cCalor.fillStyle = cfgRef.current.estilo === 'terminal' ? '#0b0d11' : TEMA.fondo;
    cCalor.fillRect(0, 0, w, h);
    // grilla (debajo del mapa de calor: las celdas la tapan, como en el mapa principal)
    try {
      const ejeY = ch.getModel().getComponent('yAxis', 0)?.axis;
      const yTicks = ejeY ? ejeY.scale.getTicks().map((t) => t.value) : [];
      const paso = SEG_TF[cfgRef.current.tf] ?? 3600;
      const k = pasoDeMarcas(tr.dx);
      const xTicks = [];
      const v = velasRef.current;
      const i0 = Math.max(0, Math.floor((tr.plot.x - tr.x0) / tr.dx));
      const i1 = Math.min(v.length - 1, Math.ceil((tr.plot.x + tr.plot.w - tr.x0) / tr.dx));
      for (let i = i0; i <= i1; i++) if (esMarca(v[i].time, k, paso)) xTicks.push(i);
      e.marcaK = k;
      dibujarGrilla(cCalor, tr, { yTicks, xTicks });
    } catch { /* sin grilla si ECharts todavía no tiene los ejes */ }
    let dib = { columnas: 0, filas: 0 };
    if (mapa && alineacion?.idx0 >= 0 && e.imagen) {
      const g = { nCols: mapa.nCols, nRows: mapa.nRows, prices: mapa.prices, bucket: mapa.bucket, idx0: alineacion.idx0 };
      dib = cfgRef.current.modoCalor === 'rectangulos'
        ? dibujarCalorRectangulos(cCalor, e.grilla, g, tr, { opacidad: cfgRef.current.opacidad * (cfgRef.current.estilo === 'terminal' ? FACTOR_CALOR_TERMINAL : 1), dpr })
        : dibujarCalor(cCalor, e.imagen, g, tr, { dpr, rayas: cfgRef.current.estilo !== 'terminal' });
    }
    e.cajasPerfil = dibujarPerfil(cCapa, perfil, tr);
    dibujarNiveles(cCapa, mostrarNiveles ? nivelesClave : [], precioVivo, velasRef.current[velasRef.current.length - 1], tr, { fmtTotal: fmtCompacto, fmtP: fmtPrecioEje, margenDer: MARGEN.right });
    // Las herramientas de dibujo, por encima de todo: la primitiva original de producción, pintada sobre el canvas de capas. Esa primitiva corta donde empieza el perfil;
    // acá se le da un ancho tal que ese corte caiga en el borde del gráfico, así las posiciones y los rayos avanzan hacia adelante por encima del perfil.
    if (primRef.current) {
      cCapa.save();
      cCapa.translate(tr.plot.x, tr.plot.y);
      primRef.current.paneViews()[0].renderer().draw({ useMediaCoordinateSpace: (fn) => fn({ context: cCapa, mediaSize: { width: anchoParaDibujosAlBorde(tr.plot.w, carrilPerfil), height: tr.plot.h } }) });
      cCapa.restore();
    }

    // métricas del HUD
    const ahora = performance.now();
    const ms = ahora - t0;
    e.ms = e.ms || [];
    e.ms.push(ms);
    if (e.ms.length > 120) e.ms.shift();
    e.cuadros = e.cuadros || [];
    e.cuadros.push(ahora);
    while (e.cuadros.length && ahora - e.cuadros[0] > 1000) e.cuadros.shift();
    e.ultimoDibujo = dib;
    alHud?.({ ms, fps: e.cuadros.length, columnas: dib.columnas, filas: dib.filas });

    // ¿cambió la vista lo bastante como para recalcular el percentil de lo visible?
    if (cfgRef.current.escala !== 'abs') programarRecalculo(tr);
  };

  const programarRecalculo = (tr) => {
    const e = est.current;
    clearTimeout(e.timerRecalculo);
    e.timerRecalculo = setTimeout(() => {
      const ch = chartRef.current;
      if (!ch || !mapa || alineacion?.idx0 < 0) return;
      const iz = ch.convertFromPixel({ xAxisIndex: 0 }, tr.plot.x);
      const de = ch.convertFromPixel({ xAxisIndex: 0 }, tr.plot.x + tr.plot.w);
      const pMax = ch.convertFromPixel({ yAxisIndex: 0 }, tr.plot.y);
      const pMin = ch.convertFromPixel({ yAxisIndex: 0 }, tr.plot.y + tr.plot.h);
      const vista = vistaDeRango(mapa, alineacion.idx0, iz, de, pMin, pMax);
      const v0 = e.vistaImagen;
      if (v0 && v0.c0 === vista.c0 && v0.c1 === vista.c1 && v0.f0 === vista.f0 && v0.f1 === vista.f1) return;
      vivo.current.construirImagen(vista);
      vivo.current.redibujar();
    }, 140);
  };

  // ───────── crear el gráfico (una vez) ─────────
  useEffect(() => {
    const ch = echarts.init(ecEl.current, null, { renderer: 'canvas' });
    chartRef.current = ch;
    ch.on('rendered', () => vivo.current.redibujar?.());

    const zr = ch.getZr();
    let pendiente = null;
    const mover = (ev) => {
      pendiente = ev;
      if (est.current.raf) return;
      est.current.raf = requestAnimationFrame(() => {
        est.current.raf = 0;
        vivo.current.pintarTooltip?.(pendiente);
      });
    };
    zr.on('mousemove', mover);
    zr.on('globalout', () => vivo.current.limpiarPuntero?.());

    // ── Herramientas de dibujo ────────────────────────────────────────────────
    // La primitiva y el controlador de mouse son los del mapa principal, sin cambios. Esperan una API mínima de lightweight-charts (conversión tiempo<->x y
    // precio<->y); acá se la da un adaptador sobre las escalas de ECharts. Las coordenadas son las del contenedor (el gráfico arranca en 0,0).
    const base = () => {
      const tr = est.current.tr;
      const v = velasRef.current;
      return tr && v.length ? { tr, t0: v[0].time, paso: SEG_TF[cfgRef.current.tf] ?? 3600 } : null;
    };
    const chartFalso = {
      timeScale: () => ({
        timeToCoordinate: (t) => { const b = base(); return b ? b.tr.x0 + ((t - b.t0) / b.paso) * b.tr.dx - b.tr.plot.x : null; },
        coordinateToTime: (x) => { const b = base(); return b ? b.t0 + Math.round((x + b.tr.plot.x - b.tr.x0) / b.tr.dx) * b.paso : null; },
      }),
      // arrastrar un dibujo no tiene que mover también las velas
      applyOptions: ({ handleScroll }) => { ch.setOption({ dataZoom: [{ disabled: !handleScroll }, { disabled: !handleScroll }] }); },
    };
    const serieFalsa = {
      priceToCoordinate: (p) => { const b = base(); return b ? b.tr.y0 + p * b.tr.dy - b.tr.plot.y : null; },
      coordinateToPrice: (y) => { const b = base(); return b ? (y + b.tr.plot.y - b.tr.y0) / b.tr.dy : null; },
    };
    const prim = new DrawingToolsPrimitive();
    let rafPrim = 0;
    prim.attached({ chart: chartFalso, series: serieFalsa, requestUpdate: () => { if (!rafPrim) rafPrim = requestAnimationFrame(() => { rafPrim = 0; vivo.current.redibujar?.(); }); } });
    primRef.current = prim;
    prim.setData(dibRef.current?.dibujos ?? []);

    const cajaEl0 = caja.current;
    const D = () => dibRef.current;
    const R = () => dibRef.current.refs.current;
    const edicion = instalarEdicion({
      container: cajaEl0,
      getChart: () => chartFalso,
      getSeries: () => serieFalsa,
      getPrim: () => prim,
      getDibujos: () => R().dibujos,
      getHerramienta: () => R().herramienta,
      getIman: () => R().iman,
      getVelas: () => velasRef.current,
      onSeleccionar: (id) => D().setSeleccionado(id),
      onCommit: (lista) => D().confirmar(lista),
    });
    edicionRef.current = edicion;

    const puntoDesde = (ev) => {
      const rect = cajaEl0.getBoundingClientRect();
      const time = chartFalso.timeScale().coordinateToTime(ev.clientX - rect.left);
      const price = serieFalsa.coordinateToPrice(ev.clientY - rect.top);
      if (time === null || price === null) return null;
      const precio = R().iman ? imanPrecio(velaMasCercana(velasRef.current, time), price, (v) => serieFalsa.priceToCoordinate(v)) : price;
      return { time, price: precio };
    };
    const armarDraft = (puntos) => {
      const def = defDe(R().herramienta);
      const opciones = opcionesPorDefecto(def);
      return { type: tipoDe(R().herramienta), points: puntos, ...(def?.side ? { side: def.side } : {}), ...(opciones ? { opciones } : {}) };
    };
    const onClick = (ev) => {
      if (edicion.huboArrastreReciente()) return;                 // el click que cierra un arrastre no re-selecciona
      const herramienta = R().herramienta;
      const lado = herramienta === 'posicionLong' ? 'long' : herramienta === 'posicionShort' ? 'short' : null;
      if (lado && posCfgRef.current?.modo === 'un-clic') {
        // Un clic fija la entrada; el stop y el objetivo salen de la configuración (engranaje). El dibujo queda seleccionado para ajustarlo.
        const p = puntoDesde(ev);
        if (!p) return;
        const nuevo = { id: nuevoId(), type: 'posicion', side: lado, points: armarPosicion({ side: lado, entrada: p.price, time: p.time, stopPct: posCfgRef.current.stopPct, rr: posCfgRef.current.rr }) };
        D().confirmar([...R().dibujos, nuevo]);
        draftRef.current = [];
        prim.setDraft(null);
        D().setHerramienta(null);
        D().setSeleccionado(nuevo.id);
        return;
      }
      if (!herramienta) {
        const rect = cajaEl0.getBoundingClientRect();
        D().setSeleccionado(prim.buscarEn(ev.clientX - rect.left, ev.clientY - rect.top) ?? null);
        return;
      }
      const p = puntoDesde(ev);
      if (!p) return;
      const puntos = [...draftRef.current, p];
      draftRef.current = puntos;
      if (puntos.length < puntosDe(herramienta)) { prim.setDraft(armarDraft(puntos)); return; }
      const def = defDe(herramienta);
      const opciones = opcionesPorDefecto(def);
      D().confirmar([...R().dibujos, {
        id: nuevoId(), type: tipoDe(herramienta), points: puntos, ...(def?.side ? { side: def.side } : {}),
        ...(herramienta === 'regla' || def?.intervalo ? { intervaloSeg: SEG_TF[cfgRef.current.tf] } : {}),
        ...(opciones ? { opciones } : {}),
      }]);
      draftRef.current = [];
      prim.setDraft(null);
      D().setHerramienta(null);                                   // una herramienta por dibujo, como en TradingView
    };
    const onMoveDibujo = (ev) => {
      const h = R().herramienta;
      const ladoPrevia = h === 'posicionLong' ? 'long' : h === 'posicionShort' ? 'short' : null;
      if (ladoPrevia && posCfgRef.current?.modo === 'un-clic') {
        const p = puntoDesde(ev);
        if (p) prim.setDraft({ type: 'posicion', side: ladoPrevia, points: armarPosicion({ side: ladoPrevia, entrada: p.price, time: p.time, stopPct: posCfgRef.current.stopPct, rr: posCfgRef.current.rr }) });
        return;
      }
      if (!h || !draftRef.current.length) return;
      const p = puntoDesde(ev);
      if (p) prim.setDraft(armarDraft([...draftRef.current, p]));
    };
    const onKeyDown = (ev) => {
      if (['INPUT', 'TEXTAREA', 'SELECT'].includes(ev.target?.tagName)) return;
      const ctrl = ev.ctrlKey || ev.metaKey;
      if (ctrl && ev.key.toLowerCase() === 'z') { ev.preventDefault(); if (ev.shiftKey) D().rehacer(); else D().deshacer(); }
      else if (ctrl && ev.key.toLowerCase() === 'y') { ev.preventDefault(); D().rehacer(); }
      else if ((ev.key === 'Delete' || ev.key === 'Backspace') && R().seleccionado) D().borrarSeleccionado();
      else if (ev.key === 'Enter' && R().herramienta && puntosDe(R().herramienta) === Infinity && draftRef.current.length >= 2) {
        // Polilínea y trayectoria no tienen un número fijo de puntos: Enter las termina.
        const herramienta = R().herramienta;
        const def = defDe(herramienta);
        const opciones = opcionesPorDefecto(def);
        D().confirmar([...R().dibujos, { id: nuevoId(), type: tipoDe(herramienta), points: draftRef.current, ...(opciones ? { opciones } : {}) }]);
        draftRef.current = [];
        prim.setDraft(null);
        D().setHerramienta(null);
      }
      else if (ev.key === 'Escape') { draftRef.current = []; prim.setDraft(null); D().setHerramienta(null); D().setSeleccionado(null); }
    };
    cajaEl0.addEventListener('click', onClick);
    cajaEl0.addEventListener('mousemove', onMoveDibujo);
    const alSalir = () => { const h = R().herramienta; if ((h === 'posicionLong' || h === 'posicionShort') && posCfgRef.current?.modo === 'un-clic') prim.setDraft(null); };
    cajaEl0.addEventListener('mouseleave', alSalir);
    window.addEventListener('keydown', onKeyDown);

    // ── Escalar con los EJES, como en TradingView ─────────────────────────────
    // Arrastrar sobre la barra de PRECIOS (la columna de la derecha) achica o agranda la escala vertical; sobre la barra de TIEMPO (la de abajo), la horizontal.
    // La rueda sobre cada barra hace lo mismo, y doble clic sobre la de precios la restablece. Todo alrededor del centro de la vista. ECharts sólo maneja el
    // arrastre y la rueda DENTRO del área del gráfico, así que fuera de ella no hay conflicto.
    const zonaDe = (x, y) => {
      const t = est.current.tr;
      if (!t) return null;
      const { plot } = t;
      if (x > plot.x + plot.w && y <= plot.y + plot.h) return 'precio';
      if (y > plot.y + plot.h && x <= plot.x + plot.w) return 'tiempo';
      return null;
    };
    const rangoDe = (zona) => {
      const t = est.current.tr;
      if (!t) return null;
      const { plot } = t;
      try {
        if (zona === 'precio') return { lo: ch.convertFromPixel({ yAxisIndex: 0 }, plot.y + plot.h), hi: ch.convertFromPixel({ yAxisIndex: 0 }, plot.y) };
        return { lo: ch.convertFromPixel({ xAxisIndex: 0 }, plot.x), hi: ch.convertFromPixel({ xAxisIndex: 0 }, plot.x + plot.w) };
      } catch { return null; }
    };
    const escalarEje = (zona, rango, factor) => {
      const ref = est.current.refPrecio || 1;
      if (zona === 'precio') {
        const r = escalarRango(rango.lo, rango.hi, factor, { minAncho: ref * 0.002, maxAncho: ref * 1.2 });
        ch.dispatchAction({ type: 'dataZoom', dataZoomIndex: 1, startValue: r.lo, endValue: r.hi });
      } else {
        const r = escalarRango(rango.lo, rango.hi, factor, { minAncho: 8, maxAncho: velasRef.current.length + HUECO_DERECHO });
        ch.dispatchAction({ type: 'dataZoom', dataZoomIndex: 0, startValue: r.lo, endValue: r.hi });
      }
    };
    let ejeDrag = null;
    const posRel = (ev) => { const r = cajaEl0.getBoundingClientRect(); return { x: ev.clientX - r.left, y: ev.clientY - r.top }; };
    const alBajarEje = (ev) => {
      if (ev.button !== 0) return;
      const { x, y } = posRel(ev);
      const zona = zonaDe(x, y);
      const rango = zona && rangoDe(zona);
      if (!rango) return;
      ejeDrag = { zona, x0: x, y0: y, rango };
      cajaEl0.dataset.eje = zona;
      ev.preventDefault();
      ev.stopPropagation();
    };
    const alMoverEje = (ev) => {
      const { x, y } = posRel(ev);
      if (!ejeDrag) {
        const z = zonaDe(x, y);
        if (z) cajaEl0.dataset.eje = z; else delete cajaEl0.dataset.eje;
        return;
      }
      // abajo / a la derecha = ver más (el gráfico se achica); arriba / a la izquierda = ver menos (se agranda)
      const delta = ejeDrag.zona === 'precio' ? y - ejeDrag.y0 : x - ejeDrag.x0;
      escalarEje(ejeDrag.zona, ejeDrag.rango, Math.exp(delta / 180));
    };
    const alSoltarEje = () => { if (ejeDrag) { ejeDrag = null; delete cajaEl0.dataset.eje; } };
    const alRuedaEje = (ev) => {
      const { x, y } = posRel(ev);
      const zona = zonaDe(x, y);
      const rango = zona && rangoDe(zona);
      if (!rango) return;
      ev.preventDefault();
      escalarEje(zona, rango, Math.exp(ev.deltaY / 600));
    };
    const alDobleClicEje = (ev) => {
      const { x, y } = posRel(ev);
      const zona = zonaDe(x, y);
      if (!zona) return;
      ev.stopPropagation();                                       // que no lo tome el "doble clic reencuadra todo" de la página
      vivo.current.encuadrar?.({ soloVertical: zona === 'precio' });
    };
    cajaEl0.addEventListener('mousedown', alBajarEje, true);
    cajaEl0.addEventListener('wheel', alRuedaEje, { passive: false });
    cajaEl0.addEventListener('dblclick', alDobleClicEje);
    window.addEventListener('mousemove', alMoverEje);
    window.addEventListener('mouseup', alSoltarEje);

    const frenarRueda = (ev) => ev.preventDefault();               // la rueda es del gráfico: que no desplace también la página
    caja.current.addEventListener('wheel', frenarRueda, { passive: false });
    const cajaEl = caja.current;
    const ro = new ResizeObserver(() => { ch.resize(); vivo.current.redibujar?.(); });
    ro.observe(caja.current);
    return () => {
      cajaEl0.removeEventListener('mousedown', alBajarEje, true);
      cajaEl0.removeEventListener('wheel', alRuedaEje);
      cajaEl0.removeEventListener('dblclick', alDobleClicEje);
      window.removeEventListener('mousemove', alMoverEje);
      window.removeEventListener('mouseup', alSoltarEje);
      cajaEl0.removeEventListener('click', onClick);
      cajaEl0.removeEventListener('mousemove', onMoveDibujo);
      cajaEl0.removeEventListener('mouseleave', alSalir);
      window.removeEventListener('keydown', onKeyDown);
      edicion.destruir();
      cancelAnimationFrame(rafPrim);
      prim.detached();
      primRef.current = null;
      ro.disconnect();
      cajaEl.removeEventListener('wheel', frenarRueda);
      clearTimeout(est.current.timerRecalculo);
      cancelAnimationFrame(est.current.raf);
      ch.dispose();
      chartRef.current = null;
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // ───────── opciones de ECharts (velas y ejes) ─────────
  useEffect(() => {
    const ch = chartRef.current;
    if (!ch || !velas.length) return;
    const e = est.current;
    const n = velas.length;
    const ref = precioVivo || velas[n - 1].close;
    e.refPrecio = ref;
    const pasoSeg = SEG_TF[cfg.tf] ?? 3600;
    // El nombre completo de cada casillero (lo que muestra la cruz del puntero) y, aparte, cómo se rotula el eje: la hora, y el número del día en negrita a las 00:00.
    const todos = velas.map((v) => v.time);
    for (let k = 1; k <= HUECO_DERECHO; k++) todos.push(velas[n - 1].time + k * pasoSeg);
    e.tiempos = todos;
    const etiquetas = todos.map((t) => String(t));          // el nombre de cada casillero es su hora en segundos: así los rótulos no dependen del índice que pase ECharts
    const rotulo = (t) => {
      const d = new Date(t * 1000);
      if (d.getUTCHours() === 0 && d.getUTCMinutes() === 0) return `{dia|${d.getUTCDate()}}`;
      return `${pad2(d.getUTCHours())}:${pad2(d.getUTCMinutes())}`;
    };
    const datos = velas.map((v) => [v.open, v.close, v.low, v.high]);
    const volMax = velas.reduce((m, v) => (v.volume > m ? v.volume : m), 0);

    ch.setOption({
      animation: false,
      backgroundColor: 'transparent',
      grid: { ...MARGEN, containLabel: false },
      xAxis: {
        type: 'category', data: etiquetas, boundaryGap: true, axisLine: { lineStyle: { color: TEMA.borde } }, axisTick: { show: false },
        axisLabel: {
          color: TEMA.texto, fontSize: 11, hideOverlap: true, margin: 8,
          interval: (_i, v) => esMarca(Number(v), pasoDeMarcas(est.current.tr?.dx ?? 12), pasoSeg),
          formatter: (v) => rotulo(Number(v)),
          rich: { dia: { fontWeight: 'bold', color: '#c9cdd8', fontSize: 11 } },
        },
        splitLine: { show: false },
        axisPointer: { label: { formatter: ({ value }) => fmtFecha(Number(value)), backgroundColor: TEMA.grilla, color: '#c9cdd8' } },
      },
      yAxis: [{
        type: 'value', position: 'right', min: ref * 0.3, max: ref * 1.7, scale: true,
        axisLine: { show: true, lineStyle: { color: TEMA.borde } }, axisTick: { show: false },
        axisLabel: { color: TEMA.texto, fontSize: 11, showMinLabel: false, showMaxLabel: false, formatter: (v) => fmtPrecioEje(v) }, splitLine: { show: false },
        // una marca cada ~40 px, como el eje del mapa principal
        splitNumber: Math.max(4, Math.round((caja.current?.clientHeight ?? 560) / 40)),
        axisPointer: { label: { formatter: ({ value }) => fmtPrecioEje(value), backgroundColor: TEMA.grilla, color: '#c9cdd8' } },
      },
      // Eje oculto del volumen: las barras ocupan sólo el quinto de abajo, como en TradingView (no se mueven con el zoom del precio).
      { type: 'value', show: false, min: 0, max: volMax * 5, axisPointer: { show: false }, splitLine: { show: false } }],
      dataZoom: [
        // Rueda = zoom del tiempo; Shift + rueda = zoom del precio; arrastrar = mover en los dos sentidos.
        { type: 'inside', xAxisIndex: 0, filterMode: 'none', zoomOnMouseWheel: true, moveOnMouseMove: true, preventDefaultMouseMove: true, minValueSpan: 8, zoomLock: false },
        { type: 'inside', yAxisIndex: 0, filterMode: 'none', zoomOnMouseWheel: 'shift', moveOnMouseMove: true, minValueSpan: ref * 0.002 },
      ],
      tooltip: { trigger: 'axis', showContent: false, axisPointer: { type: 'cross', snap: false, lineStyle: { color: TEMA.texto, type: 'dashed' }, crossStyle: { color: TEMA.texto, type: 'dashed' } } },
      series: [...(volMax > 0 && volumen ? [{
        type: 'bar', yAxisIndex: 1, silent: true, barMaxWidth: 14, z: 2, large: n > 3000,
        data: velas.map((v) => ({ value: v.volume || 0, itemStyle: { color: v.close >= v.open ? 'rgba(38,166,154,0.35)' : 'rgba(239,83,80,0.35)' } })),
      }] : []),
      ...overlays.map((o) => ({
        type: 'line', silent: true, symbol: 'none', z: 4, connectNulls: false, data: o.datos.map((v) => (Number.isFinite(v) ? v : null)),
        lineStyle: { color: o.color, width: o.ancho ?? 1.2, opacity: o.claro ? 0.7 : 1 },
      })),
      {
        type: 'candlestick', data: datos, large: n > 3000, barMaxWidth: 14,
        itemStyle: { color: TEMA.sube, color0: TEMA.baja, borderColor: TEMA.sube, borderColor0: TEMA.baja },
        z: 5,
      }],
    }, { replaceMerge: ['series'] }); // sin esto, al quitar un indicador (o las bandas del VWAP) su serie vieja quedaba dibujada

    // Encuadre inicial (sólo al cambiar de símbolo o timeframe, no en cada refresco de velas).
    const clave = `${simbolo}|${cfg.tf}`;
    if (e.claveEncuadre !== clave) {
      e.claveEncuadre = clave;
      e.encuadradoConMapa = false;
      encuadrar();
    }
  }, [velas, cfg.tf, cfg.estilo, simbolo, overlays, volumen]); // eslint-disable-line react-hooks/exhaustive-deps

  // la imagen del mapa y el repintado, cuando cambian datos o controles
  useEffect(() => {
    const e = est.current;
    // si las velas llegaron antes que el mapa, el primer encuadre fue provisional: se rehace cuando el mapa ya está (y sólo esa vez: no pisa el zoom de nadie)
    const pendiente = !e.encuadradoConMapa && alineacion?.idx0 >= 0 && velas.length;
    // La imagen se arma contra lo VISIBLE desde el primer cuadro (si no, la primera imagen usa los percentiles de todo el mapa y 140 ms después se rehace con los de
    // lo visible: los colores saltan). La escala absoluta no depende de la vista.
    construirImagen(cfgRef.current.escala === 'abs' ? null : vistaActual());
    // El encuadre adaptativo lee la grilla ya armada: primero la imagen, después encuadrar, y si el encuadre movió la vista se rehace con lo que ahora es visible.
    if (pendiente) {
      encuadrar();
      construirImagen(cfgRef.current.escala === 'abs' ? null : vistaActual());
    }
    redibujar();
  }, [mapa, velasMap, escalaAbs, cfg.escala, cfg.umbralQ, cfg.opacidad, cfg.estilo, alineacion, integrado]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { redibujar(); }, [perfil, nivelesClave, mostrarNiveles, precioVivo, cfg.modoCalor]); // eslint-disable-line react-hooks/exhaustive-deps

  // los dibujos: lo que cambia en el estado de la página llega a la primitiva
  useEffect(() => { primRef.current?.setData(dib?.dibujos ?? []); }, [dib?.dibujos]);
  useEffect(() => { primRef.current?.setVelas(velas); }, [velas]);
  useEffect(() => { primRef.current?.setSeleccionado(dib?.seleccionado ?? null); }, [dib?.seleccionado]);
  useEffect(() => { primRef.current?.setOcultar(!!dib?.ocultar); }, [dib?.ocultar]);
  useEffect(() => { draftRef.current = []; primRef.current?.setDraft(null); }, [dib?.herramienta]);

  // ───────── acciones ─────────
  function encuadrar({ rango = null, alcance = 'auto', soloVertical = false } = {}) {
    const ch = chartRef.current;
    const n = velas.length;
    if (!ch || !n) return;
    const ref = est.current.refPrecio || velas[n - 1].close;
    const rangoDatos = Number.isFinite(mapa?.rangoPct) ? mapa.rangoPct / 100 : 0.2;
    const r = rango ?? rangoVertical(cfg.tf, alcance, rangoDatos);
    // Horizontal como el mapa principal: desde la PRIMERA columna del mapa (sin aire a la izquierda) hasta la última vela más el margen que deja el perfil después de ella.
    let desde = alineacion?.idx0 >= 0 ? alineacion.idx0 : Math.max(0, n - 150);
    let rLo = r;
    let rHi = r;
    // Encuadre adaptativo (sólo en Auto): arranca en la primera columna con contenido visible y el eje de precios abarca las velas de la vista y los pools visibles
    // (mismo criterio que el mapa principal). Si todavía no hay grilla se usa el encuadre fijo de siempre.
    const g = est.current.grilla;
    if (rango == null && alcance === 'auto' && g && mapa && alineacion?.idx0 >= 0 && mapa.nCols > 40) {
      const { nRows, nCols, prices } = mapa;
      const tope = Math.min(rangoDatos, r * 2.5);
      const dentro = (f) => prices[f] >= ref * (1 - r) && prices[f] <= ref * (1 + r);
      let c0min = nCols - 1;
      for (let f = 0; f < nRows; f++) {
        if (!dentro(f)) continue;
        const base = f * nCols;
        for (let c = 0; c < c0min; c++) if (g[base + c] > 0) { c0min = c; break; }
      }
      const margen = Math.ceil(nCols * 0.03);
      const col = Math.max(0, Math.min(c0min - margen, nCols - Math.max(40, Math.round(nCols * 0.2))));
      const idxIni = alineacion.idx0 + col;
      if (!soloVertical) desde = Math.max(desde, idxIni);
      let lo = Infinity;
      let hi = -Infinity;
      for (let k = Math.max(0, desde); k < n; k++) { if (velas[k].low < lo) lo = velas[k].low; if (velas[k].high > hi) hi = velas[k].high; }
      const cIni = Math.max(0, desde - alineacion.idx0);
      for (let f = 0; f < nRows; f++) {
        if (prices[f] < ref * (1 - tope) || prices[f] > ref * (1 + tope)) continue;
        const base = f * nCols;
        let hay = false;
        for (let c = cIni; c < nCols; c++) if (g[base + c] > 0) { hay = true; break; }
        if (hay) { if (prices[f] < lo) lo = prices[f]; if (prices[f] > hi) hi = prices[f]; }
      }
      if (Number.isFinite(lo) && Number.isFinite(hi) && hi > lo) {
        const aire = (hi - lo) * 0.06;
        rLo = Math.min(tope, Math.max(r * 0.35, (ref - (lo - aire)) / ref));
        rHi = Math.min(tope, Math.max(r * 0.35, ((hi + aire) - ref) / ref));
      }
    }
    if (rango == null && alcance === 'auto' && cfg.estilo === 'terminal') {
      // Estilo Terminal: se encuadran las velas (no el mapa entero). Así las velas se ven grandes y el calor queda de fondo.
      if (!soloVertical) desde = Math.max(0, n - VELAS_TERMINAL);
      let lo = Infinity;
      let hi = -Infinity;
      for (let k = Math.max(0, desde); k < n; k++) { if (velas[k].low < lo) lo = velas[k].low; if (velas[k].high > hi) hi = velas[k].high; }
      if (Number.isFinite(lo) && Number.isFinite(hi) && hi > lo) {
        const aire = (hi - lo) * 0.12;
        rLo = (ref - (lo - aire)) / ref;
        rHi = ((hi + aire) - ref) / ref;
      }
    }
    const anchoPlot = (caja.current?.clientWidth ?? 0) - MARGEN.left - MARGEN.right;
    const derecha = Math.min(HUECO_DERECHO, casillerosDerecha(anchoPlot, n - 1 - desde, carrilPerfil(anchoPlot).ancho));
    if (!soloVertical) ch.dispatchAction({ type: 'dataZoom', dataZoomIndex: 0, startValue: desde, endValue: n - 1 + derecha });
    ch.dispatchAction({ type: 'dataZoom', dataZoomIndex: 1, startValue: ref * (1 - rLo), endValue: ref * (1 + rHi) });
    est.current.encuadradoConMapa = alineacion?.idx0 >= 0;
  }

  function irAPrecio(p) {
    const ch = chartRef.current;
    const t = est.current.tr;
    if (!ch || !t) return;
    const pMax = ch.convertFromPixel({ yAxisIndex: 0 }, t.plot.y);
    const pMin = ch.convertFromPixel({ yAxisIndex: 0 }, t.plot.y + t.plot.h);
    const mitad = (pMax - pMin) / 2;
    ch.dispatchAction({ type: 'dataZoom', dataZoomIndex: 1, startValue: p - mitad, endValue: p + mitad });
  }

  /** Mueve y hace zoom automáticamente durante unos segundos y mide cuánto tarda cada cuadro. Sirve para comparar con el mapa de producción. */
  async function medirFluidez({ cuadros = 300 } = {}) {
    const ch = chartRef.current;
    const n = velas.length;
    if (!ch || n < 40) return null;
    const ref = est.current.refPrecio;
    const e = est.current;
    e.ms = [];
    const deltas = [];
    let previo = performance.now();
    for (let i = 0; i < cuadros; i++) {
      const fase = i / cuadros;
      const ancho = 60 + 50 * Math.sin(fase * Math.PI * 6);                // zoom que respira entre ~10 y ~110 velas
      const centro = (n - 1) - (n * 0.35) * (0.5 + 0.5 * Math.sin(fase * Math.PI * 4));
      const r = rangoVertical(cfg.tf) * (1 + 0.5 * Math.sin(fase * Math.PI * 2));
      ch.dispatchAction({ type: 'dataZoom', dataZoomIndex: 0, startValue: Math.max(0, centro - ancho / 2), endValue: centro + ancho / 2 });
      ch.dispatchAction({ type: 'dataZoom', dataZoomIndex: 1, startValue: ref * (1 - r), endValue: ref * (1 + r) });
      await new Promise((ok) => requestAnimationFrame(ok));
      const t = performance.now();
      deltas.push(t - previo);
      previo = t;
    }
    encuadrar();
    const orden = [...deltas].sort((a, b) => a - b);
    const prom = (a) => (a.length ? a.reduce((s, v) => s + v, 0) / a.length : 0);
    return {
      cuadros, msPorCuadro: prom(deltas), fps: 1000 / prom(deltas), p95: orden[Math.floor(orden.length * 0.95)], peor: orden[orden.length - 1],
      msDibujoCapas: prom(e.ms ?? []),
    };
  }

  vivo.current = { redibujar, pintarTooltip, construirImagen, limpiarPuntero, encuadrar };

  useImperativeHandle(ref, () => ({ encuadrar, irAPrecio, medirFluidez, chart: () => chartRef.current, estado: () => est.current }));

  // ───────── lectura del puntero ─────────
  // Antes era un cartel que seguía al mouse y tapaba el gráfico. Ahora: una línea chica fija arriba a la izquierda (fecha, precio y vela) y el detalle (celda, cuánto
  // se liquida hasta ese precio) en el panel de Lecturas. El cartel flotante sigue disponible con el botón "Cartel".
  const TEXTO_VACIO = 'Pasá el mouse por el gráfico para ver la celda y cuánto se liquida hasta ese precio.';
  function limpiarPuntero() {
    if (tipEl.current) tipEl.current.style.display = 'none';
    if (leyendaEl.current) leyendaEl.current.style.display = 'none';
    if (detalleRef?.current) detalleRef.current.innerHTML = `<span class="mp-puntero__vacio">${TEXTO_VACIO}</span>`;
  }

  function pintarTooltip(ev) {
    const ch = chartRef.current;
    const e = est.current;
    if (!ch || !ev || !e.tr) return;
    const { plot } = e.tr;
    const px = ev.offsetX;
    const py = ev.offsetY;
    if (px < plot.x || px > plot.x + plot.w || py < plot.y || py > plot.y + plot.h) { limpiarPuntero(); return; }
    const idx = Math.round(ch.convertFromPixel({ xAxisIndex: 0 }, px));
    const precio = ch.convertFromPixel({ yAxisIndex: 0 }, py);
    const v = velas[idx];
    const ref = precioVivo || perfil?.precio;
    const dist = ref ? ((precio / ref - 1) * 100) : null;
    const distHtml = dist != null ? `<span class="${dist >= 0 ? 'mp-up' : 'mp-down'}">${dist >= 0 ? '+' : ''}${dist.toFixed(2).replace('.', ',')}%</span>` : '';

    // 1) la línea chica del gráfico
    if (leyendaEl.current) {
      const col = v && v.close >= v.open ? 'mp-up' : 'mp-down';
      leyendaEl.current.innerHTML = `${v ? `${fmtFecha(v.time)} UTC` : '—'}  <b>${fmtPrecio(precio)}</b> ${distHtml}`
        + (v ? `  <span class="mp-leg__v">A ${fmtPrecio(v.open)} M ${fmtPrecio(v.high)} m ${fmtPrecio(v.low)} C <span class="${col}">${fmtPrecio(v.close)}</span></span>` : '');
      leyendaEl.current.style.display = 'block';
    }

    // 2) el detalle: la celda bajo el puntero y lo que dice el perfil a ese precio
    const det = [];
    if (mapa && alineacion?.idx0 >= 0) {
      const col = idx - alineacion.idx0;
      const fila = Math.round((precio - mapa.prices[0]) / mapa.bucket);
      if (col >= 0 && col < mapa.nCols && fila >= 0 && fila < mapa.nRows) {
        const cel = lecturaDeCelda(valores, mapa.nCols, col, fila);
        if (cel) {
          const tiers = Object.entries(cel.porTier).sort((a, b) => b[1] - a[1]).map(([t, x]) => `${t} ${fmtM(x)}`).join(' · ');
          det.push(`<div class="mp-tip__s">Celda en esa vela: <b>${fmtM(cel.total)}</b></div><div class="mp-tip__f">${tiers}</div>`);
        }
      }
    }
    const lec = perfil ? lecturaEnPrecio(perfil, precio) : null;
    if (lec) {
      det.push(`<div class="mp-tip__s">${lec.lado === 'short' ? 'Si sube hasta acá se liquidan' : 'Si baja hasta acá se liquidan'} <b class="${lec.lado === 'short' ? 'mp-down' : 'mp-up'}">${fmtM(lec.acumulado)}</b> de ${lec.lado === 'short' ? 'shorts' : 'longs'}</div>`);
      if (lec.nivel) {
        const tiers = Object.entries(lec.nivel.porTier).sort((a, b) => b[1] - a[1]).map(([t, x]) => `${t} ${fmtM(x)}`).join(' · ');
        det.push(`<div class="mp-tip__f">En este nivel ahora: <b>${fmtM(lec.nivel.total)}</b> (${tiers})</div>`);
      }
    }
    const detalleHtml = det.length ? det.join('') : '<span class="mp-puntero__vacio">Sin liquidez modelada en este punto.</span>';
    if (detalleRef?.current) detalleRef.current.innerHTML = detalleHtml;

    // 3) el cartel flotante, sólo si se pidió
    const tip = tipEl.current;
    if (!tip) return;
    if (!cfgRef.current.cartel) { tip.style.display = 'none'; return; }
    tip.innerHTML = `<div class="mp-tip__t">${v ? fmtFecha(v.time) : '—'} UTC</div><div class="mp-tip__p">${fmtPrecio(precio)} ${distHtml}</div>${detalleHtml}`;
    tip.style.display = 'block';
    const ancho = tip.offsetWidth;
    const alto = tip.offsetHeight;
    const caja0 = caja.current.getBoundingClientRect();
    let x = px + 16;
    if (x + ancho > caja0.width - 6) x = px - ancho - 16;
    let y = py + 16;
    if (y + alto > caja0.height - 6) y = py - alto - 16;
    tip.style.left = `${Math.max(4, x)}px`;
    tip.style.top = `${Math.max(4, y)}px`;
  }

  // El calor se dibuja sólo si la primera columna del modelo cae sobre una vela cargada. Si no (el archivo de velas no llega tan atrás
  // como la ventana del modelo, o hay un desfase), el canvas quedaba sin calor y sin explicación: parecía un bug de datos.
  const calorSinAlinear = !!mapa && velas.length > 0 && alineacion != null && alineacion.idx0 < 0;

  return (
    <div ref={caja} className="mp-caja" data-testid="mapa-pro-grafico">
      {calorSinAlinear && (
        <div className="lt-alert lt-alert--warn" role="status" style={{ position: 'absolute', top: 8, left: 8, right: 8, zIndex: 5, pointerEvents: 'none' }}>
          El mapa de calor no se dibuja: su período no coincide con las velas cargadas (faltan velas anteriores o están desfasadas). Los precios y el perfil siguen siendo válidos.
        </div>
      )}
      <canvas ref={calorEl} className="mp-capa" aria-hidden="true" />
      <div ref={ecEl} className="mp-capa mp-ec" />
      <canvas ref={capaEl} className="mp-capa mp-sinmouse" aria-hidden="true" />
      <div ref={leyendaEl} className="mp-leg" aria-live="off" />
      <div ref={tipEl} className="mp-tip" role="tooltip" />
    </div>
  );
});

export default MapaProChart;
