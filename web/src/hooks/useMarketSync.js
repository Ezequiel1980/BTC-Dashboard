import { useEffect, useRef } from 'react';
import { createMarketSocket } from '../lib/binanceSocket.js';
import { useMarketStore } from '../store/marketStore.js';

const PRICE_FLUSH_MS = 250;

/**
 * Puente WebSocket -> store global. Se monta UNA sola vez, en el shell.
 *
 * Mantiene el throttle que ya tenía useLiveMarket: aggTrade manda decenas de
 * mensajes por segundo y volcarlos todos al store haría que hasta los
 * selectores estrechos disparen 40 renders/s sin diferencia visible.
 *
 * Convive con useLiveMarket (que sigue sirviendo a LiquidationMap con las
 * liquidaciones); este hook sólo alimenta lo que es global: precio, tick y
 * estado de conexión.
 */
export function useMarketSync(symbol = 'btcusdt') {
  const setPrice = useMarketStore((s) => s.setPrice);
  const setConnection = useMarketStore((s) => s.setConnection);
  const latest = useRef(null);

  useEffect(() => {
    const dispose = createMarketSocket({
      symbol,
      onStatus: setConnection,
      onTrade: ({ price }) => {
        latest.current = price;
      },
    });

    const flush = window.setInterval(() => {
      if (latest.current != null) setPrice(latest.current);
    }, PRICE_FLUSH_MS);

    return () => {
      dispose();
      window.clearInterval(flush);
    };
  }, [symbol, setPrice, setConnection]);
}
