import { useEffect, useRef } from 'react';
import { COLORES, MOVIMIENTO } from '../../lib/graficos/tema.js';
import { animar, debeAnimar } from '../../lib/graficos/movimiento.js';
import { alCargarFuentes, conAlfa, fuenteCanvas } from '../../lib/graficos/canvas.js';

/**
 * Serie de barras divergentes alrededor del cero (flujos diarios de ETF).
 *
 * Canvas y no SVG: son ~180 barras que se repintan cuando cambia el dato.
 * Con SVG serían 180 nodos en el DOM para algo que no necesita ser
 * interactivo por elemento; el hover se resuelve con una sola búsqueda por
 * índice sobre el ancho.
 *
 * La primera vez las barras crecen desde el cero (sólo si el usuario no pidió menos movimiento). El estado final es el dato
 * exacto; redimensionar redibuja ese estado final sin animar. Las barras no se suavizan nunca: cada una es un valor.
 */
export default function BarSeriesChart({
  data,
  height = 130,
  valueKey = 'value',
  labelKey = 'date',
  format = (v) => v.toFixed(2),
}) {
  const canvasRef = useRef(null);
  const wrapRef = useRef(null);
  const tipRef = useRef(null);
  const yaEntro = useRef(false);

  useEffect(() => {
    const canvas = canvasRef.current;
    const wrap = wrapRef.current;
    if (!canvas || !wrap || !data?.length) return undefined;

    /** p = 0..1: cuánto de su altura final tiene cada barra. */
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

      const padT = 6;
      const padB = 14;
      const h = cssH - padT - padB;
      const zeroY = padT + h / 2;
      // Serie toda en cero: sin este piso, la división daría Infinity.
      const maxAbs = Math.max(1, ...data.map((d) => Math.abs(d[valueKey])));
      const slot = cssW / data.length;
      const barW = Math.max(1, slot * 0.7);

      ctx.strokeStyle = conAlfa(COLORES.cruz, 0.18);
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(0, zeroY + 0.5);
      ctx.lineTo(cssW, zeroY + 0.5);
      ctx.stroke();

      data.forEach((d, i) => {
        const v = d[valueKey];
        const bh = Math.max(0.6, (Math.abs(v) / maxAbs) * (h / 2 - 2)) * p;
        ctx.fillStyle = conAlfa(v >= 0 ? COLORES.pos : COLORES.neg, 0.88);
        ctx.fillRect(i * slot + (slot - barW) / 2, v >= 0 ? zeroY - bh : zeroY, barW, bh);
      });

      ctx.fillStyle = conAlfa(COLORES.eje, 0.9);
      ctx.font = fuenteCanvas(10);
      ctx.textAlign = 'center';
      const ticks = Math.min(6, data.length);
      for (let t = 0; t < ticks; t++) {
        const i = Math.round((t * (data.length - 1)) / (ticks - 1 || 1));
        ctx.fillText(String(d_label(data[i], labelKey)).slice(5), i * slot + slot / 2, cssH - 2);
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
  }, [data, height, valueKey, labelKey]);

  const onMove = (e) => {
    const wrap = wrapRef.current;
    const tip = tipRef.current;
    if (!wrap || !tip || !data?.length) return;
    const r = wrap.getBoundingClientRect();
    const x = e.clientX - r.left;
    const i = Math.max(0, Math.min(data.length - 1, Math.floor((x / r.width) * data.length)));
    const row = data[i];
    tip.style.opacity = '1';
    tip.textContent = `${d_label(row, labelKey)} · ${format(row[valueKey])}`;
    tip.style.left = `${Math.min(Math.max(0, x - (tip.offsetWidth || 120) / 2), r.width - (tip.offsetWidth || 120))}px`;
  };

  if (!data?.length) return null;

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

const d_label = (row, key) => row?.[key] ?? '';
