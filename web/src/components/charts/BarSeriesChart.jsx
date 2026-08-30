import { useEffect, useRef } from 'react';

/**
 * Serie de barras divergentes alrededor del cero (flujos diarios de ETF).
 *
 * Canvas y no SVG: son ~180 barras que se repintan cuando cambia el dato.
 * Con SVG serían 180 nodos en el DOM para algo que no necesita ser
 * interactivo por elemento; el hover se resuelve con una sola búsqueda por
 * índice sobre el ancho.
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

  useEffect(() => {
    const canvas = canvasRef.current;
    const wrap = wrapRef.current;
    if (!canvas || !wrap || !data?.length) return;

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

      const padT = 6;
      const padB = 14;
      const h = cssH - padT - padB;
      const zeroY = padT + h / 2;
      // Serie toda en cero: sin este piso, la división daría Infinity.
      const maxAbs = Math.max(1, ...data.map((d) => Math.abs(d[valueKey])));
      const slot = cssW / data.length;
      const barW = Math.max(1, slot * 0.7);

      ctx.strokeStyle = 'rgba(255,255,255,.14)';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(0, zeroY + 0.5);
      ctx.lineTo(cssW, zeroY + 0.5);
      ctx.stroke();

      data.forEach((d, i) => {
        const v = d[valueKey];
        const bh = Math.max(0.6, (Math.abs(v) / maxAbs) * (h / 2 - 2));
        ctx.fillStyle = v >= 0 ? 'rgba(0,230,118,.85)' : 'rgba(255,82,82,.85)';
        ctx.fillRect(i * slot + (slot - barW) / 2, v >= 0 ? zeroY - bh : zeroY, barW, bh);
      });

      ctx.fillStyle = 'rgba(138,151,171,.85)';
      ctx.font = '9px IBM Plex Mono, monospace';
      ctx.textAlign = 'center';
      const ticks = Math.min(6, data.length);
      for (let t = 0; t < ticks; t++) {
        const i = Math.round((t * (data.length - 1)) / (ticks - 1 || 1));
        ctx.fillText(String(d_label(data[i], labelKey)).slice(5), i * slot + slot / 2, cssH - 2);
      }
    };

    draw();
    const ro = new ResizeObserver(draw);
    ro.observe(wrap);
    return () => ro.disconnect();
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
    tip.style.left = `${Math.min(Math.max(0, x - 60), r.width - 120)}px`;
    tip.textContent = `${d_label(row, labelKey)} · ${format(row[valueKey])}`;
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
      <div
        ref={tipRef}
        className="pointer-events-none absolute top-0 w-[120px] rounded border border-line bg-surface-3 px-2 py-1 text-center text-[10px] text-dim opacity-0 transition-opacity"
      />
    </div>
  );
}

const d_label = (row, key) => row?.[key] ?? '';
