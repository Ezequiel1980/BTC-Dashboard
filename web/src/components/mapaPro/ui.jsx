// Los mismos Grupo / Boton / Deslizador de la barra del mapa principal (LiquidationChart.jsx), para que la barra de Mapa Pro se vea igual.
// Se copian porque ese archivo no se toca y no los exporta.

export function Grupo({ titulo, children }) {
  return (
    <div className="flex min-w-0 items-center gap-1">
      {titulo && <span className="whitespace-nowrap text-[10px] uppercase tracking-wide text-gray-500">{titulo}</span>}
      <div className="flex overflow-hidden rounded border border-[#2a3040]">{children}</div>
    </div>
  );
}

export function Boton({ activo, onClick, titulo, children, disabled }) {
  return (
    <button
      type="button" onClick={onClick} title={titulo} disabled={disabled}
      className={`whitespace-nowrap px-2 py-1 text-[11px] font-medium transition-colors disabled:opacity-40 ${
        activo ? 'bg-[#2f3a52] text-slate-100' : 'bg-[#171b26] text-slate-400 hover:bg-[#1f2533] hover:text-slate-200'}`}
    >
      {children}
    </button>
  );
}

export function Deslizador({ etiqueta, valor, min, max, step, value, onChange, titulo }) {
  return (
    <label title={titulo} className="flex items-center gap-1.5 whitespace-nowrap text-[11px] text-slate-400">
      <span>{etiqueta}</span>
      <input type="range" min={min} max={max} step={step} value={value} onChange={(e) => onChange(Number(e.target.value))} className="w-16 accent-[#5b6478]" />
      <span className="w-8 text-slate-300">{valor}</span>
    </label>
  );
}
