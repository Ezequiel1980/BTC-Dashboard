/** Agrupa series diarias. modo 'dia' | 'semana' (lunes) | 'mes'. tipo 'suma' (flujos) | 'ultimo' (precios). */
export function agrupar(fechas, valores, modo, tipo) {
  if (modo === 'dia') return { fechas, datos: valores };
  const clave = (f) => {
    if (modo === 'mes') return f.slice(0, 7);
    const d = new Date(`${f}T00:00:00Z`);
    d.setUTCDate(d.getUTCDate() - ((d.getUTCDay() + 6) % 7));
    return d.toISOString().slice(0, 10);
  };
  const orden = [];
  const acc = new Map();
  fechas.forEach((f, i) => {
    const k = clave(f);
    if (!acc.has(k)) { acc.set(k, null); orden.push(k); }
    const v = valores[i];
    if (tipo === 'suma') acc.set(k, (acc.get(k) ?? 0) + (v ?? 0));
    else if (v != null) acc.set(k, v);
  });
  return { fechas: orden, datos: orden.map((k) => acc.get(k)) };
}
