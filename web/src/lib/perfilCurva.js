// Curvas acumuladas del mapa de liquidación real de Hyperliquid (lo que se dibuja en GraficoLiquidacion).
//
// Entra `perfil.filas` tal como lo deja `perfilReal` (de precio ALTO a BAJO) y el precio de marca. Sale en orden ascendente de precio, con:
//   - accLargo: dinero de largos que se liquida entre el precio de marca y ese tramo, si el precio BAJA hasta ahí (acumulado hacia abajo).
//   - accCorto: dinero de cortos que se liquida entre el precio de marca y ese tramo, si el precio SUBE hasta ahí (acumulado hacia arriba).
// Es una lectura condicional ("si el precio llegara a X, en la muestra se liquidarían $Y"), no una predicción de que vaya a pasar.
//
// Un largo cuya liquidación queda POR ENCIMA de la marca (o un corto por debajo) no tiene sentido físico: pasa porque la marca es una
// estimación. Esas posiciones se ven en las barras pero no entran a las curvas, y su total se devuelve en `fueraDeLado` para decirlo.

/** @returns {null|{buckets:object[], idxMarca:number, totalLargo:number, totalCorto:number, maxAcum:number, maxBarra:number, fueraDeLado:{largo:number, corto:number}}} */
export function curvaLiquidacion(filas, marca) {
  if (!Array.isArray(filas) || !filas.length || !(marca > 0)) return null;
  const buckets = [...filas].reverse().map((f) => ({
    desde: f.desde, hasta: f.hasta, largo: f.long || 0, corto: f.short || 0, n: f.n || 0, posiciones: f.posiciones || [], accLargo: 0, accCorto: 0,
  }));
  let idx = buckets.findIndex((b) => b.desde <= marca && marca < b.hasta);
  if (idx < 0) idx = marca >= buckets[buckets.length - 1].hasta ? buckets.length - 1 : 0;

  let a = 0;
  for (let i = idx; i >= 0; i--) { a += buckets[i].largo; buckets[i].accLargo = a; }
  const totalLargo = a;
  a = 0;
  for (let i = idx; i < buckets.length; i++) { a += buckets[i].corto; buckets[i].accCorto = a; }
  const totalCorto = a;

  let largoArriba = 0;
  let cortoAbajo = 0;
  for (let i = 0; i < buckets.length; i++) {
    if (i > idx) largoArriba += buckets[i].largo;
    if (i < idx) cortoAbajo += buckets[i].corto;
  }
  return {
    buckets,
    idxMarca: idx,
    totalLargo,
    totalCorto,
    maxAcum: Math.max(totalLargo, totalCorto),
    maxBarra: Math.max(0, ...buckets.map((b) => b.largo + b.corto)),
    fueraDeLado: { largo: largoArriba, corto: cortoAbajo },
  };
}

/** Qué parte del dinero de un tramo es de su ballena más grande (suma por wallet). null si el tramo está vacío. */
export function concentracionTramo(posiciones) {
  if (!posiciones?.length) return null;
  const por = new Map();
  let total = 0;
  for (const p of posiciones) {
    const u = p.usd || 0;
    por.set(p.wallet, (por.get(p.wallet) || 0) + u);
    total += u;
  }
  if (!(total > 0)) return null;
  let wallet = null;
  let max = -1;
  for (const [w, u] of por) if (u > max) { max = u; wallet = w; }
  return { wallet, pct: (max / total) * 100, nWallets: por.size };
}
