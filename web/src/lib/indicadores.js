// Indicadores técnicos de Mapa Pro: cálculo puro (sin DOM). Cada función recibe las velas {time, open, high, low, close, volume} y devuelve arreglos del MISMO largo
// que las velas, con `null` donde todavía no hay valor (ECharts deja el hueco). Son los cálculos estándar (los mismos de cualquier plataforma); no cambian ningún modelo.

const nulos = (n) => new Array(n).fill(null);

export function sma(valores, periodo) {
  const n = valores.length;
  const out = nulos(n);
  if (!(periodo >= 1)) return out;
  let suma = 0;
  let cuenta = 0;
  for (let i = 0; i < n; i++) {
    const v = valores[i];
    if (v == null || !Number.isFinite(v)) { suma = 0; cuenta = 0; continue; }
    suma += v; cuenta++;
    if (cuenta > periodo) { suma -= valores[i - periodo]; cuenta = periodo; }
    if (cuenta === periodo) out[i] = suma / periodo;
  }
  return out;
}

/** Media exponencial, sembrada con la media simple de las primeras `periodo` muestras (como TradingView). */
export function ema(valores, periodo) {
  const n = valores.length;
  const out = nulos(n);
  if (!(periodo >= 1) || n < periodo) return out;
  const k = 2 / (periodo + 1);
  let prev = 0;
  for (let i = 0; i < periodo; i++) prev += valores[i];
  prev /= periodo;
  out[periodo - 1] = prev;
  for (let i = periodo; i < n; i++) { prev = valores[i] * k + prev * (1 - k); out[i] = prev; }
  return out;
}

/** RSI de Wilder (media móvil suavizada con alfa 1/periodo). */
export function rsi(cierres, periodo = 14) {
  const n = cierres.length;
  const out = nulos(n);
  if (n <= periodo || !(periodo >= 1)) return out;
  let ganancia = 0;
  let perdida = 0;
  for (let i = 1; i <= periodo; i++) {
    const d = cierres[i] - cierres[i - 1];
    if (d >= 0) ganancia += d; else perdida -= d;
  }
  ganancia /= periodo; perdida /= periodo;
  const val = () => (perdida === 0 ? (ganancia === 0 ? 50 : 100) : 100 - 100 / (1 + ganancia / perdida));
  out[periodo] = val();
  for (let i = periodo + 1; i < n; i++) {
    const d = cierres[i] - cierres[i - 1];
    ganancia = (ganancia * (periodo - 1) + (d > 0 ? d : 0)) / periodo;
    perdida = (perdida * (periodo - 1) + (d < 0 ? -d : 0)) / periodo;
    out[i] = val();
  }
  return out;
}

/** Bandas de Bollinger: media simple ± mult desvíos estándar (poblacional, como TradingView). */
export function bollinger(cierres, periodo = 20, mult = 2) {
  const n = cierres.length;
  const medio = sma(cierres, periodo);
  const sup = nulos(n);
  const inf = nulos(n);
  for (let i = periodo - 1; i < n; i++) {
    if (medio[i] == null) continue;
    let s = 0;
    for (let j = i - periodo + 1; j <= i; j++) s += (cierres[j] - medio[i]) ** 2;
    const sd = Math.sqrt(s / periodo);
    sup[i] = medio[i] + mult * sd;
    inf[i] = medio[i] - mult * sd;
  }
  return { medio, sup, inf };
}

/** MACD: EMA rápida − EMA lenta, su señal y el histograma. */
export function macd(cierres, rapida = 12, lenta = 26, senal = 9) {
  const n = cierres.length;
  const a = ema(cierres, rapida);
  const b = ema(cierres, lenta);
  const linea = a.map((v, i) => (v != null && b[i] != null ? v - b[i] : null));
  const desde = linea.findIndex((v) => v != null);
  const sig = nulos(n);
  if (desde >= 0) {
    const e = ema(linea.slice(desde), senal);
    for (let i = 0; i < e.length; i++) sig[desde + i] = e[i];
  }
  const hist = linea.map((v, i) => (v != null && sig[i] != null ? v - sig[i] : null));
  return { linea, senal: sig, hist };
}

/**
 * VWAP anclado al inicio de cada día UTC: precio típico (H+L+C)/3 ponderado por volumen, acumulado desde las 00:00 UTC. Las bandas son ± `mult` desvíos ponderados.
 * Sin volumen no hay VWAP (devuelve nulls).
 */
export function vwap(velas, mult = 1) {
  const n = velas.length;
  const medio = nulos(n);
  const sup = nulos(n);
  const inf = nulos(n);
  let dia = null;
  let sv = 0;
  let spv = 0;
  let spv2 = 0;
  for (let i = 0; i < n; i++) {
    const v = velas[i];
    const d = Math.floor(v.time / 86400);
    if (d !== dia) { dia = d; sv = 0; spv = 0; spv2 = 0; }
    const vol = Number.isFinite(v.volume) ? v.volume : 0;
    const tp = (v.high + v.low + v.close) / 3;
    sv += vol; spv += tp * vol; spv2 += tp * tp * vol;
    if (sv > 0) {
      const m = spv / sv;
      const sd = Math.sqrt(Math.max(0, spv2 / sv - m * m));
      medio[i] = m; sup[i] = m + mult * sd; inf[i] = m - mult * sd;
    }
  }
  return { medio, sup, inf };
}

// ───────── catálogo y armado de las series que dibuja el gráfico ─────────

export const COLORES_IND = ['#f5a623', '#42a5f5', '#ab47bc', '#26c6da', '#ec407a', '#9ccc65', '#ffee58', '#ff7043'];

/** Qué indicadores existen, con sus parámetros por defecto. `lugar`: 'precio' se dibuja sobre las velas; 'panel' en un panel propio debajo. */
export const CATALOGO = {
  volumen: { nombre: 'Volumen', lugar: 'precio', params: {} },
  sma: { nombre: 'Media móvil simple (SMA)', lugar: 'precio', params: { periodo: 50 } },
  ema: { nombre: 'Media móvil exponencial (EMA)', lugar: 'precio', params: { periodo: 21 } },
  vwap: { nombre: 'VWAP (por día UTC)', lugar: 'precio', params: { bandas: 1 } },
  bollinger: { nombre: 'Bandas de Bollinger', lugar: 'precio', params: { periodo: 20, mult: 2 } },
  rsi: { nombre: 'RSI', lugar: 'panel', params: { periodo: 14, media: 14 } },
  macd: { nombre: 'MACD', lugar: 'panel', params: { rapida: 12, lenta: 26, senal: 9 } },
};

const num = (v, def, min = 1, max = 500) => { const x = Number(v); return Number.isFinite(x) ? Math.min(max, Math.max(min, x)) : def; };

/** Título corto con los parámetros, como la leyenda de TradingView: "EMA 21", "RSI 14 14". */
export function tituloIndicador(ind) {
  const p = ind.params ?? {};
  switch (ind.tipo) {
    case 'sma': return `SMA ${p.periodo}`;
    case 'ema': return `EMA ${p.periodo}`;
    case 'vwap': return 'VWAP';
    case 'bollinger': return `BB ${p.periodo} ${p.mult}`;
    case 'rsi': return `RSI ${p.periodo} ${p.media}`;
    case 'macd': return `MACD ${p.rapida} ${p.lenta} ${p.senal}`;
    default: return CATALOGO[ind.tipo]?.nombre ?? ind.tipo;
  }
}

/** Las líneas que van SOBRE las velas: [{ id, nombre, color, datos, ancho, estilo }]. */
export function seriesSobrePrecio(velas, indicadores) {
  const cierres = velas.map((v) => v.close);
  const out = [];
  for (const ind of indicadores) {
    if (!ind.visible || CATALOGO[ind.tipo]?.lugar !== 'precio') continue;
    const p = ind.params ?? {};
    const color = ind.color;
    if (ind.tipo === 'sma') out.push({ id: ind.id, nombre: tituloIndicador(ind), color, datos: sma(cierres, num(p.periodo, 50)), ancho: 1.4 });
    else if (ind.tipo === 'ema') out.push({ id: ind.id, nombre: tituloIndicador(ind), color, datos: ema(cierres, num(p.periodo, 21)), ancho: 1.4 });
    else if (ind.tipo === 'vwap') {
      const v = vwap(velas, 1);
      out.push({ id: `${ind.id}:m`, nombre: 'VWAP', color: '#3b82f6', datos: v.medio, ancho: 2 });
      if (Number(p.bandas) !== 0) {
        out.push({ id: `${ind.id}:s`, nombre: 'VWAP +1σ', color: '#7c6fd6', datos: v.sup, ancho: 1 });
        out.push({ id: `${ind.id}:i`, nombre: 'VWAP −1σ', color: '#7c6fd6', datos: v.inf, ancho: 1 });
      }
    } else if (ind.tipo === 'bollinger') {
      const b = bollinger(cierres, num(p.periodo, 20), num(p.mult, 2, 0.1, 10));
      out.push({ id: `${ind.id}:m`, nombre: 'BB media', color, datos: b.medio, ancho: 1.2 });
      out.push({ id: `${ind.id}:s`, nombre: 'BB sup', color, datos: b.sup, ancho: 1, claro: true });
      out.push({ id: `${ind.id}:i`, nombre: 'BB inf', color, datos: b.inf, ancho: 1, claro: true });
    }
  }
  return out;
}

/** Los paneles debajo del gráfico: [{ id, titulo, rango, guias, lineas:[{nombre,color,datos}], barras:{datos,positivo,negativo}|null }]. */
export function panelesDe(velas, indicadores) {
  const cierres = velas.map((v) => v.close);
  const out = [];
  for (const ind of indicadores) {
    if (!ind.visible || CATALOGO[ind.tipo]?.lugar !== 'panel') continue;
    const p = ind.params ?? {};
    if (ind.tipo === 'rsi') {
      const r = rsi(cierres, num(p.periodo, 14));
      out.push({
        id: ind.id, tipo: 'rsi', titulo: tituloIndicador(ind), rango: [0, 100], guias: [30, 70],
        lineas: [{ nombre: 'RSI', color: '#8b6fd6', datos: r }, { nombre: 'Media', color: '#f5c518', datos: sma(r.map((x) => (x == null ? NaN : x)), num(p.media, 14)) }],
        barras: null,
      });
    } else if (ind.tipo === 'macd') {
      const m = macd(cierres, num(p.rapida, 12), num(p.lenta, 26), num(p.senal, 9));
      out.push({
        id: ind.id, tipo: 'macd', titulo: tituloIndicador(ind), rango: null, guias: [0],
        lineas: [{ nombre: 'MACD', color: '#42a5f5', datos: m.linea }, { nombre: 'Señal', color: '#f5a623', datos: m.senal }],
        barras: { datos: m.hist, positivo: 'rgba(38,166,154,0.6)', negativo: 'rgba(239,83,80,0.6)' },
      });
    }
  }
  return out;
}

/** Un indicador nuevo con sus valores por defecto y un color que no repita los ya usados. */
export function nuevoIndicador(tipo, existentes = []) {
  const usados = new Set(existentes.map((i) => i.color));
  const color = COLORES_IND.find((c) => !usados.has(c)) ?? COLORES_IND[existentes.length % COLORES_IND.length];
  return { id: `${tipo}-${Date.now().toString(36)}${Math.random().toString(36).slice(2, 5)}`, tipo, visible: true, color, params: { ...CATALOGO[tipo].params } };
}
