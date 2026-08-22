import { useEffect, useRef, useState } from 'react';
import { createMarketSocket } from '../lib/binanceSocket.js';

const PRICE_FLUSH_MS = 250;
const MAX_LIQUIDATIONS = 120;

/**
 * Precio y liquidaciones en vivo desde Binance.
 *
 * El stream de aggTrade puede mandar decenas de mensajes por segundo. Pasar
 * cada uno a estado de React re-renderiza todo el árbol y no se nota la
 * diferencia visual, así que el precio se acumula en un ref y se vuelca cada
 * PRICE_FLUSH_MS. Las liquidaciones son raras: esas van directo.
 */
export function useLiveMarket(symbol = 'btcusdt') {
  const [price, setPrice] = useState(null);
  const [tick, setTick] = useState(0); // +1 sube, -1 baja: para el color
  const [liquidations, setLiquidations] = useState([]);
  const [status, setStatus] = useState('connecting');

  const latest = useRef(null);
  const shown = useRef(null);

  // ?demo=1 inventa liquidaciones cada pocos segundos.
  //
  // No es sólo una demo: el stream forceOrder puede estar mudo según desde
  // qué red te conectes (ver check_streams.py), y entonces los marcadores y
  // el destello nunca se ejercitan. Esto permite verificar que andan sin
  // depender de que el mercado liquide a alguien justo ahora.
  useEffect(() => {
    if (!new URLSearchParams(window.location.search).has('demo')) return;

    const id = window.setInterval(() => {
      const base = latest.current ?? shown.current;
      if (!base) return;

      const side = Math.random() > 0.5 ? 'long' : 'short';
      const drift = (Math.random() * 0.012 + 0.001) * (side === 'long' ? -1 : 1);

      setLiquidations((prev) =>
        [
          ...prev,
          {
            price: Math.round(base * (1 + drift) * 10) / 10,
            quantity: Math.round(Math.random() * 400) / 100 + 0.05,
            side,
            timestamp: new Date().toISOString(),
            time: Date.now() / 1000,
            demo: true,
          },
        ].slice(-MAX_LIQUIDATIONS)
      );
    }, 2500);

    return () => window.clearInterval(id);
  }, []);

  useEffect(() => {
    const dispose = createMarketSocket({
      symbol,
      onStatus: setStatus,
      onTrade: ({ price: p }) => {
        latest.current = p;
      },
      onLiquidation: (liq) => {
        setLiquidations((prev) => [...prev, liq].slice(-MAX_LIQUIDATIONS));
      },
    });

    const flush = window.setInterval(() => {
      const p = latest.current;
      if (p === null || p === shown.current) return;
      setTick(shown.current === null ? 0 : Math.sign(p - shown.current));
      shown.current = p;
      setPrice(p);
    }, PRICE_FLUSH_MS);

    return () => {
      dispose();
      window.clearInterval(flush);
    };
  }, [symbol]);

  return { price, tick, liquidations, status };
}
