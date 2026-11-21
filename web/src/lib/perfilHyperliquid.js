// Perfil de liquidaciones REALES de Hyperliquid: dónde se liquidarían las posiciones que el Whale Tracker sigue hoy.
//
// Es la única fuente "sin modelo" del proyecto: cada barra es la suma de posiciones abiertas de verdad, con el precio de liquidación que
// informa el exchange. Pero es una MUESTRA (las wallets que seguimos, no todo Hyperliquid) y se rotula así. No se compara en magnitud con el
// mapa inferido de Binance: son poblaciones distintas.
//
// Los libros de CARRY (cortos en perpetuos cubiertos con spot para cobrar funding) se separan y por defecto NO entran: su liquidación está
// lejos y una liquidación de la pata corta no es una apuesta que se rompe (ver docstring de positions.py del tracker).

const finito = (x) => typeof x === 'number' && Number.isFinite(x);
const mediana = (v) => {
  if (!v.length) return null;
  const s = [...v].sort((a, b) => a - b);
  const m = s.length >> 1;
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
};

/** Precio de marca estimado de un activo: entrada + PnL no realizado / tamaño (vale para largos y cortos); mediana entre las posiciones. */
export function precioMarca(posiciones) {
  const marcas = [];
  for (const p of posiciones) {
    if (finito(p.entry_px) && finito(p.unrealized_pnl) && finito(p.szi) && p.szi !== 0) {
      const m = p.entry_px + p.unrealized_pnl / p.szi;
      if (m > 0) marcas.push(m);
    }
  }
  return mediana(marcas);
}

/** Activos con posiciones en la muestra, de más a menos exposición. */
export function activosDisponibles(wallets) {
  const por = new Map();
  for (const w of wallets ?? []) {
    for (const p of w.positions ?? []) {
      const a = por.get(p.coin) || { coin: p.coin, usd: 0, n: 0 };
      a.usd += p.position_value_usd || 0;
      a.n += 1;
      por.set(p.coin, a);
    }
  }
  return [...por.values()].sort((a, b) => b.usd - a.usd);
}

/**
 * @param {object[]} wallets  `wallets` de /api/hlwhale/positions
 * @param {string} coin
 * @param {object} opts
 * @param {boolean} opts.incluirCarry  sumar también los libros de carry (por defecto no)
 * @param {number}  opts.rangoPct      mitad del rango de precios, como fracción de la marca (0,4 = ±40%)
 * @param {number}  opts.bins          cantidad de filas del perfil
 */
export function perfilReal(wallets, coin, { incluirCarry = false, rangoPct = 0.4, bins = 40 } = {}) {
  const todas = [];
  for (const w of wallets ?? []) {
    for (const p of w.positions ?? []) {
      if (p.coin !== coin || !finito(p.position_value_usd)) continue;
      todas.push({
        wallet: w.wallet, carry: w.book_style === 'carry', szi: p.szi, usd: p.position_value_usd, entrada: p.entry_px,
        liq: finito(p.liquidation_px) && p.liquidation_px > 0 ? p.liquidation_px : null,
        apal: p.leverage ?? null, pnl: p.unrealized_pnl ?? 0, lado: p.szi >= 0 ? 'long' : 'short',
      });
    }
  }
  if (!todas.length) return null;
  const marca = precioMarca((wallets ?? []).flatMap((w) => (w.positions ?? []).filter((p) => p.coin === coin)));
  if (!(marca > 0)) return null;

  const suma = (l) => ({ n: l.length, usd: l.reduce((s, x) => s + x.usd, 0) });
  const carry = incluirCarry ? [] : todas.filter((x) => x.carry);
  const candidatas = incluirCarry ? todas : todas.filter((x) => !x.carry);
  const sinLiq = candidatas.filter((x) => x.liq == null);
  const conLiq = candidatas.filter((x) => x.liq != null);
  const lo = marca * (1 - rangoPct);
  const hi = marca * (1 + rangoPct);
  const dentro = conLiq.filter((x) => x.liq >= lo && x.liq <= hi);
  const fuera = conLiq.filter((x) => x.liq < lo || x.liq > hi);

  const ancho = (hi - lo) / bins;
  const filas = Array.from({ length: bins }, (_, i) => ({
    desde: lo + i * ancho, hasta: lo + (i + 1) * ancho, long: 0, short: 0, n: 0, posiciones: [],
  }));
  for (const x of dentro) {
    const i = Math.min(bins - 1, Math.floor((x.liq - lo) / ancho));
    const f = filas[i];
    f[x.lado] += x.usd;
    f.n += 1;
    f.posiciones.push(x);
  }
  filas.reverse();                                           // de arriba (precio alto) hacia abajo, como el eje de precios
  for (const f of filas) f.posiciones.sort((a, b) => b.usd - a.usd);

  return {
    coin, marca, rangoPct, filas,
    maxUsd: Math.max(0, ...filas.map((f) => f.long + f.short)),
    muestra: { wallets: new Set(todas.map((x) => x.wallet)).size, ...suma(todas) },
    incluidas: suma(dentro),
    excluidas: { carry: suma(carry), sinLiq: suma(sinLiq), fueraRango: suma(fuera) },
  };
}
