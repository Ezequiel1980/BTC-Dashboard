/**
 * WebSocket combinado de Binance Futures, directo desde el browser.
 *
 * Un solo socket trae las dos cosas que hacen que el terminal se mueva:
 *   btcusdt@trade      — cada trade, o sea el precio en vivo
 *   btcusdt@forceOrder — cada liquidación que Binance ejecuta
 *
 * OJO con @trade vs @aggTrade: en futuros, @aggTrade abre la conexión y
 * después no manda absolutamente nada — ni error, ni close. @trade sí
 * entrega. Verificado contra la API: @trade y @depth funcionan, mientras
 * @aggTrade, @markPrice y @kline quedan mudos. Si algún día el precio deja
 * de latir, revisar esto antes que el código de React.
 *
 * El daemon liq_listener.py escucha forceOrder en la VM para tener histórico
 * persistente; esto es la vista en vivo, sin pasar por el backend.
 */

const WS_BASE = 'wss://fstream.binance.com/stream?streams=';

const MAX_BACKOFF = 30000;

/**
 * Traduce el lado de la orden de liquidación al lado del que la sufrió.
 *
 * Binance manda el lado de la ORDEN que ejecuta la liquidación, no el de la
 * posición liquidada, y son opuestos: para liquidar un long hay que venderlo.
 *   SELL -> se liquidaron LONGS  (cascada bajista)
 *   BUY  -> se liquidaron SHORTS (cascada alcista)
 */
export function liquidatedSide(orderSide) {
  return orderSide === 'SELL' ? 'long' : 'short';
}

/**
 * @returns {() => void} función para cerrar el socket y cortar los reintentos
 */
export function createMarketSocket({
  symbol = 'btcusdt',
  onTrade,
  onLiquidation,
  onStatus,
}) {
  let ws = null;
  let disposed = false;
  let backoff = 1000;
  let retryTimer = null;

  const streams = `${symbol}@trade/${symbol}@forceOrder`;

  function connect() {
    if (disposed) return;
    onStatus?.('connecting');

    ws = new WebSocket(`${WS_BASE}${streams}`);

    ws.onopen = () => {
      backoff = 1000;
      onStatus?.('live');
    };

    ws.onmessage = (event) => {
      let payload;
      try {
        payload = JSON.parse(event.data);
      } catch {
        return;
      }

      const d = payload.data ?? payload;

      if (d.e === 'trade') {
        const price = Number(d.p);
        // El stream manda de vez en cuando un "trade" con p:"0" — no es un
        // error de parseo nuestro, es basura real del feed (confirmado
        // capturando los mensajes crudos: ~3 de cada 465). Un trade real
        // nunca tiene precio 0, así que se descarta acá, antes de que
        // contamine el estado — sin este filtro el precio del dashboard
        // "convulsiona" a $0.00 por un instante cada vez que llega uno.
        if (price > 0) {
          onTrade?.({ price, quantity: Number(d.q), time: d.T / 1000 });
        }
        return;
      }

      if (d.e === 'forceOrder' && d.o) {
        const o = d.o;
        onLiquidation?.({
          // ap es el precio promedio de ejecución; p es el de la orden
          price: Number(o.ap) || Number(o.p),
          // z es la cantidad efectivamente ejecutada; q la original
          quantity: Number(o.z) || Number(o.q),
          side: liquidatedSide(o.S),
          timestamp: new Date(d.E).toISOString(),
          time: d.E / 1000,
        });
      }
    };

    // No hace falta actuar acá: a un error siempre le sigue un close
    ws.onerror = () => {};

    ws.onclose = () => {
      if (disposed) return;
      onStatus?.('reconnecting');
      retryTimer = setTimeout(() => {
        backoff = Math.min(backoff * 2, MAX_BACKOFF);
        connect();
      }, backoff);
    };
  }

  connect();

  return () => {
    disposed = true;
    clearTimeout(retryTimer);
    // Evita que el close dispare una reconexión
    if (ws) {
      ws.onclose = null;
      ws.close();
    }
  };
}
