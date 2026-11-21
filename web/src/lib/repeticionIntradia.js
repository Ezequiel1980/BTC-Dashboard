// Repetición intradía (1h, 4h...): el front sólo ELIGE y MUESTRA cuadros que ya reconstruyó qa/replay_intradia.py corriendo el modelo y el render reales con los datos
// recortados en cada instante. Acá no se calcula nada del mapa: lo que hace falta es no mostrar nada posterior al instante elegido (las velas) y leer los cuadros.

export const PASO_TF_SEG = { '5m': 300, '15m': 900, '1h': 3600, '4h': 14400 };

/** Velas ya CERRADAS en el instante `tSeg` (apertura + paso <= t): la que seguía en curso no se conocía completa. */
export function velasCerradas(velas, tSeg, pasoSeg) {
  return (velas ?? []).filter((v) => v.time + pasoSeg <= tSeg);
}

/** Índice del último cuadro con t <= tMs (el cuadro "vigente" en ese momento); -1 si todavía no hay ninguno. `cuadros` ascendente por t. */
export function indiceVigente(cuadros, tMs) {
  let lo = 0;
  let hi = (cuadros?.length ?? 0) - 1;
  let res = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (cuadros[mid].t <= tMs) { res = mid; lo = mid + 1; } else hi = mid - 1;
  }
  return res;
}

/** 'YYYY-MM-DD HH:MM UTC' de un instante en ms. */
export function etiquetaInstante(tMs) {
  return `${new Date(tMs).toISOString().slice(0, 16).replace('T', ' ')} UTC`;
}

/**
 * Los instantes que tienen cuadro, ordenados y sin repetidos. Se ignora todo lo que no tenga la forma esperada: un índice a medio escribir no tiene que romper la pantalla.
 */
export function cuadrosValidos(indice) {
  const vistos = new Set();
  return (indice?.cuadros ?? [])
    .filter((c) => c && Number.isFinite(c.t) && typeof c.archivo === 'string' && /^\d{8}T\d{4}Z\.json\.gz$/.test(c.archivo))
    .filter((c) => (vistos.has(c.t) ? false : (vistos.add(c.t), true)))
    .sort((a, b) => a.t - b.t);
}

/** Descomprime un .json.gz (ArrayBuffer) y lo parsea. Usa DecompressionStream del navegador (y de Node 18+): no hace falta ninguna librería. */
export async function leerGzJson(buffer) {
  const flujo = new Blob([buffer]).stream().pipeThrough(new DecompressionStream('gzip'));
  return JSON.parse(await new Response(flujo).text());
}

/** Caché chica de cuadros ya leídos (cada uno pesa del orden del MB una vez descomprimido): al pasar de largo se descartan los más viejos. */
export function crearCache(max = 8) {
  const m = new Map();
  return {
    get(k) {
      if (!m.has(k)) return undefined;
      const v = m.get(k);
      m.delete(k);
      m.set(k, v);                       // lo usado recién pasa a ser el más nuevo
      return v;
    },
    set(k, v) {
      m.delete(k);
      m.set(k, v);
      while (m.size > max) m.delete(m.keys().next().value);
    },
    get size() { return m.size; },
  };
}
