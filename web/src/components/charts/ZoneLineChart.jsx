import { useEffect, useRef } from 'react';

/**
 * Línea sobre bandas de zona horizontales (Fear & Greed).
 *
 * Las bandas no son decoración: son los mismos cortes con los que
 * alternative.me clasifica el índice, así que leer en qué franja cae la
 * línea equivale a leer la etiqueta ("Miedo extremo", "Codicia"…) sin tener
 * que mostrarla en texto.
 */
const ZONES = [
  [0, 25, 'rgba(255,82,82,.14)'],
  [25, 45, 'rgba(255,179,0,.11)'],
  [45, 55, 'rgba(138,151,171,.08)'],
  [55, 75, 'rgba(0,230,118,.09)'],
  [75, 100, 'rgba(0,230,118,.17)'],
];

const colorFor = (v) => (v < 20 ? '#ff5252' : v < 40 ? '#ffb300' : v < 60 ? '#8a97ab' : '#00e676');

export default function ZoneLineChart({ data, height = 130, min = 0, max = 100 }) {
  const canvasRef = useRef(null);
  const wrapRef = useRef(null);
  const tipRef = useRef(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    const wrap = wrapRef.current;
    if (!canvas || !wrap || !data || data.length < 2) return;

    const draw = () => {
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

      ctx.beginPath();
      data.forEach((d, i) => (i === 0 ? ctx.moveTo(xFor(i), yFor(d.value)) : ctx.lineTo(xFor(i), yFor(d.value))));
      ctx.strokeStyle = '#ffb300';
      ctx.lineWidth = 1.5;
      ctx.stroke();

      const last = data[data.length - 1];
      ctx.fillStyle = colorFor(last.value);
      ctx.beginPath();
      ctx.arc(xFor(data.length - 1), yFor(last.value), 2.6, 0, Math.PI * 2);
      ctx.fill();

      ctx.fillStyle = 'rgba(138,151,171,.85)';
      ctx.font = '9px IBM Plex Mono, monospace';
      ctx.textAlign = 'center';
      const ticks = Math.min(6, data.length);
      for (let t = 0; t < ticks; t++) {
        const i = Math.round((t * (data.length - 1)) / (ticks - 1 || 1));
        ctx.fillText(String(data[i].date).slice(5), xFor(i), cssH - 2);
      }
    };

    draw();
    const ro = new ResizeObserver(draw);
    ro.observe(wrap);
    return () => ro.disconnect();
  }, [data, height, min, max]);

  const onMove = (e) => {
    const wrap = wrapRef.current;
    const tip = tipRef.current;
    if (!wrap || !tip || !data?.length) return;
    const r = wrap.getBoundingClientRect();
    const x = e.clientX - r.left;
    const i = Math.max(0, Math.min(data.length - 1, Math.round((x / r.width) * (data.length - 1))));
    tip.style.opacity = '1';
    tip.style.left = `${Math.min(Math.max(0, x - 55), r.width - 110)}px`;
    tip.textContent = `${data[i].date} · ${data[i].value}`;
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
      <div
        ref={tipRef}
        className="pointer-events-none absolute top-0 w-[110px] rounded border border-line bg-surface-3 px-2 py-1 text-center text-[10px] text-dim opacity-0 transition-opacity"
      />
    </div>
  );
}
