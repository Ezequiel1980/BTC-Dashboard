import { Card } from './shell/AppShell.jsx';

/**
 * Todo lo que explica cómo leer la pestaña Ballenas, en un solo desplegable al final. Es texto fijo: los datos que
 * cambian (cuántas posiciones quedaron fuera, la ventana del ranking) se quedan junto a su tarjeta.
 */
export default function NotasBallenas() {
  return (
    <Card icon="regime" title="Cómo leer esta pestaña">
      <details>
        <summary className="cursor-pointer text-[length:var(--fs-xs)] text-info hover:underline">Ver las notas y los límites de los datos</summary>
        <dl className="mt-3 space-y-3 text-[length:var(--fs-xs)] leading-relaxed text-dim">
          <div>
            <dt className="font-semibold text-txt">Qué se está viendo</dt>
            <dd>
              Las ballenas que sigue el tracker (wallets curadas y una muestra de cuentas grandes seguidas sólo por sus posiciones, elegidas por
              tamaño y no por desempeño), sin market makers. No es todo Hyperliquid. Es material de research para decisión humana, no una señal
              de compra ni de venta: el servicio es de sólo lectura, no firma transacciones y no tiene wallet.
            </dd>
          </div>
          <div>
            <dt className="font-semibold text-txt">Sesgo</dt>
            <dd>
              Es la proporción del dinero abierto que está largo: muy largo 80 % o más, largo 60-80 %, parejo 40-60 %, corto 20-40 %, muy corto
              menos de 20 %. Describe cómo está posicionada la cuenta hoy, no hacia dónde va el precio. La exposición es el valor abierto
              dividido por el equity: 2x es tener abierto el doble de su capital.
            </dd>
          </div>
          <div>
            <dt className="font-semibold text-txt">Carry</dt>
            <dd>
              La mayor parte del dinero corto no es una apuesta bajista: son mesas de carry que cobran la tasa de funding y están cubiertas con
              spot, una pata que desde acá no se ve (en la medición del 9/9/2026 cobraron $108M de funding mientras perdían $138M en precio).
              Por eso se separan de lo direccional y nunca se suman: mezclados, BTC aparecería "98 % corto" cuando lo direccional real es bastante
              más parejo. Sólo se ven las posiciones de perpetuos.
            </dd>
          </div>
          <div>
            <dt className="font-semibold text-txt">Concentración</dt>
            <dd>Varios "100 % corto" son una sola ballena, no un consenso: por eso se muestra cuánto pesa la mayor.</dd>
          </div>
          <div>
            <dt className="font-semibold text-txt">Mapa de liquidación y distancia a liquidarse</dt>
            <dd>
              Usa el precio de liquidación que informa Hyperliquid para cada posición de la muestra. No se compara en magnitud con el mapa
              inferido de Binance. El precio de marca es una estimación (entrada + PnL / tamaño), así que la distancia a la liquidación es
              aproximada y una posición puede aparecer del lado contrario de la marca.
            </dd>
          </div>
          <div>
            <dt className="font-semibold text-txt">Ranking</dt>
            <dd>
              Sólo cuentan las entradas hechas después de empezar a seguir a cada wallet: antes fue elegida por haber ganado, y eso mediría el
              filtro, no la habilidad. Se ordena por el límite inferior de la ventaja a 24 h, así que pocas entradas no alcanzan para subir.
              pb = puntos básicos (100 pb = 1 %). Es material de research, no una recomendación.
            </dd>
          </div>
        </dl>
      </details>
    </Card>
  );
}
