import { useEffect, useRef } from 'react';
import { COLORES, MOVIMIENTO } from '../../lib/graficos/tema.js';
import { animar, debeAnimar } from '../../lib/graficos/movimiento.js';
import { usarSuave } from '../../lib/graficos/curvas.js';
import { alCargarFuentes, conAlfa, fuenteCanvas, trazarEnCanvas } from '../../lib/graficos/canvas.js';

/**
 * Línea sobre bandas de zona horizontales (Fear & Greed).
 *
 * Las bandas no son decoración: son los mismos cortes con los que
 * alternative.me clasifica el índice, así que leer en qué franja cae la
 * línea equivale a leer la etiqueta ("Miedo extremo", "Codicia"…) sin tener
 * que mostrarla en texto.
 *
 * La línea se revela de izquierda a derecha la primera vez (sólo si el usuario no pidió menos movimiento) y es una curva
 * monótona cuando hay aire entre puntos: pasa por cada dato y no inventa extremos. Redimensionar redibuja el estado final.
 */
const ZONES = [
  [0, 25, conAlfa(COLORES.neg, 0.14)],
  [25, 45, conAlfa(COLORES.warn, 0.11)],
  [45, 55, conAlfa(COLORES.eje, 0.08)],
  [55, 75, conAlfa(COLORES.pos, 0.09)],
  [75, 100, conAlfa(COLORES.pos, 0.17)],
];

const colorFor = (v) => (v < 20 ? COLORES.neg : v < 40 ? COLORES.warn : v < 60 ? COLORES.eje : COLORES.pos);

export default function ZoneLineChart({ data, height = 130, min = 0, max = 100 }) {
  const canvasRef = useRef(null);
  const wrapRef = useRef(null);
  const tipRef = useRef(null);
  const yaEntro = useRef(false);

  useEffect(() => {
    const canvas = canvasRef.current;
    const wrap = wrapRef.current;
    if (!canvas || !wrap || !data || data.length < 2) return undefined;

    /** p = 0..1: cuánto de la línea se ve (1 = el dato completo). */
    const draw = (p = 1) => {
      const cssW = wrap.clientWidth;
      const cssH = height;
      const dpr = window.devicePixelRatio || 1;
      canvas.width = Math.max(1, cssW * dpr);
      canvas.height = Math.max(1, cssH * dpr);
      canvas.style.width = `${cssW}px`;
      canvas.style.height = `${cssH}px`;

      const ctx = canvas.getContext('2d');
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, cssW, cssH);

      const padT = 4;
      const padB = 14;
      const h = cssH - padT - padB;
      const span = max - min || 1;
      const yFor = (v) => padT + h - ((v - min) / span) * h;
      const xFor = (i) => (i * cssW) / (data.length - 1);

      ZONES.forEach(([lo, hi, color]) => {
        ctx.fillStyle = color;
        ctx.fillRect(0, yFor(hi), cssW, yFor(lo) - yFor(hi));
      });

      const pts = data.map((d, i) => ({ x: xFor(i), y: yFor(d.value) }));
      ctx.save();
      ctx.beginPath();
      ctx.rect(0, 0, cssW * p, cssH);
      ctx.clip();
      ctx.beginPath();
      trazarEnCanvas(ctx, pts, usarSuave(data.length, cssW));
      ctx.strokeStyle = COLORES.serie[0];
      ctx.lineWidth = 1.8;
      ctx.lineJoin = 'round';
      ctx.lineCap = 'round';
      ctx.stroke();
      ctx.restore();

      if (p >= 1) {
        const last = data[data.length - 1];
        ctx.fillStyle = colorFor(last.value);
        ctx.beginPath();
        ctx.arc(xFor(data.length - 1), yFor(last.value), 3, 0, Math.PI * 2);
        ctx.fill();
      }

      ctx.fillStyle = conAlfa(COLORES.eje, 0.9);
      ctx.font = fuenteCanvas(10);
      ctx.textAlign = 'center';
      const ticks = Math.min(6, data.length);
      for (let t = 0; t < ticks; t++) {
        const i = Math.round((t * (data.length - 1)) / (ticks - 1 || 1));
        ctx.fillText(String(data[i].date).slice(5), xFor(i), cssH - 2);
      }
    };

    let cancelar = null;
    if (!yaEntro.current && debeAnimar(data.length)) {
      yaEntro.current = true;
      cancelar = animar({ duracion: MOVIMIENTO.entrada, alCuadro: draw });
    } else {
      yaEntro.current = true;
      draw(1);
    }
    alCargarFuentes(() => draw(1));
    const ro = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(() => { cancelar?.(); cancelar = null; draw(1); });
    ro?.observe(wrap);
    return () => { cancelar?.(); ro?.disconnect(); };
  }, [data, height, min, max]);

  const onMove = (e) => {
    const wrap = wrapRef.current;
    const tip = tipRef.current;
    if (!wrap || !tip || !data?.length) return;
    const r = wrap.getBoundingClientRect();
    const x = e.clientX - r.left;
    const i = Math.max(0, Math.min(data.length - 1, Math.round((x / r.width) * (data.length - 1))));
    tip.style.opacity = '1';
    tip.textContent = `${data[i].date} · ${data[i].value}`;
    tip.style.left = `${Math.min(Math.max(0, x - (tip.offsetWidth || 110) / 2), r.width - (tip.offsetWidth || 110))}px`;
  };

  if (!data || data.length < 2) return null;

  return (
    <div
      ref={wrapRef}
      className="relative"
      onMouseMove={onMove}
      onMouseLeave={() => tipRef.current && (tipRef.current.style.opacity = '0')}
    >
      <canvas ref={canvasRef} className="block w-full" />
      <div ref={tipRef} className="lt-chart-tip" style={{ top: 0, opacity: 0 }} />
    </div>
  );
}
