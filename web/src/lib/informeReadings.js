/**
 * Interpretación de cada métrica del informe.
 *
 * Vive separado del componente a propósito: son reglas de negocio (qué
 * significa un funding de 0,06%, dónde empieza la "euforia" en NUPL) que se
 * pueden leer, discutir y testear sin abrir JSX. Cada función devuelve texto
 * corto para el tooltip o el delta de la KPI, nunca un párrafo: la teoría
 * larga va en GLOSARIO.
 */

export const fmt = (n, d = 0) =>
  n == null ? '—' : n.toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });

export const pct = (n, d = 2) => (n == null ? '—' : `${n >= 0 ? '+' : ''}${n.toFixed(d)}%`);

/** Fase psicológica según NUPL. Los cortes son los del análisis on-chain clásico. */
export function nuplPhase(n) {
  if (n == null) return null;
  if (n < 0) return 'Capitulación';
  if (n < 0.25) return 'Esperanza';
  if (n < 0.5) return 'Optimismo';
  if (n < 0.75) return 'Creencia/Ansiedad';
  return 'Euforia';
}

/**
 * Hace cuántos días es el dato de ETF, y si ya hay que avisarlo.
 *
 * SoSoValue quedó bloqueado por Cloudflare desde la IP de la VM (mismo
 * síntoma que tuvo Farside, que por eso se había descartado antes) y sirvió
 * el mismo valor del 2026-10-08 durante 14 días bajo el rótulo "hoy": el
 * collector reintenta y cachea, así que un bloqueo persistente no es
 * distinguible de un día tranquilo si nadie mira la fecha del dato.
 *
 * 2 días y no 1 por la misma razón que en healthcheck.py: SoSoValue publica
 * con hasta un día de atraso en operación normal.
 */
const ETF_STALE_DIAS = 2;

export function etfStaleness(etf) {
  if (!etf?.date) return null;
  const dias = (Date.now() - new Date(`${etf.date}T00:00:00Z`).getTime()) / 86400000;
  if (dias < ETF_STALE_DIAS) return null;
  return `dato del ${etf.date}, ${Math.floor(dias)} días sin actualizar`;
}

export function fundingReading(v) {
  if (v == null) return null;
  if (v > 0.05) return 'longs pagando caro';
  if (v < 0) return 'shorts pagando · base de squeeze';
  return 'costo bajo, sin exceso';
}

export function mvrvReading(v) {
  if (v == null) return null;
  if (v < 0) return 'suelo histórico';
  if (v > 3.5) return 'techo terminal';
  return 'zona media';
}

export function dvolReading(v) {
  if (v == null) return null;
  if (v < 40) return 'complacencia';
  if (v > 90) return 'pánico';
  return 'zona media';
}

export function putCallReading(v) {
  if (v == null) return null;
  if (v < 0.4) return 'complacencia';
  if (v > 1) return 'miedo extremo';
  return 'zona neutral';
}

export function fngReading(v) {
  if (v == null) return null;
  if (v < 20) return 'miedo extremo · zona de suelos';
  if (v > 85) return 'codicia extrema · zona de techos';
  return 'zona neutral';
}

export function us10yReading(v) {
  if (v == null) return null;
  if (v < 3.5) return 'favorece activos de riesgo';
  if (v > 4.5) return 'drena liquidez';
  return 'zona neutral';
}

export function chgReading(v) {
  if (v == null) return null;
  const a = Math.abs(v);
  return a > 5 ? 'movimiento fuerte' : a > 2 ? 'movimiento moderado' : 'rango tranquilo';
}

/** Distancia del precio al Realized Price, en %. */
export function realizedDistance(price, realizedPrice) {
  if (price == null || !realizedPrice) return null;
  return (price / realizedPrice - 1) * 100;
}

/**
 * Glosario: la explicación larga de cada métrica, que antes ocupaba la
 * pantalla como párrafo y ahora vive detrás del ícono (?) de cada KPI.
 */
export const GLOSARIO = {
  price: 'Precio spot de BTC/USDT y su variación en 24 horas.',
  oi: 'Open Interest: contratos de futuros abiertos en Binance. Mide el apalancamiento total del mercado, no la dirección por sí solo.',
  funding:
    'Lo que pagan los longs a los shorts cada 8 horas (o al revés si es negativo). Positivo y alto significa sesgo alcista con costo creciente; negativo puede ser la base de un short squeeze si se revierte.',
  ls: 'Proporción de CUENTAS long vs short en Binance. Cuenta cuentas, no tamaño: pocas cuentas grandes del otro lado pueden pesar más de lo que este número sugiere.',
  spotVol:
    'Volumen spot en Coinbase, referencia de flujo institucional/US real, en contraste con el volumen apalancado de futuros. No es todo el volumen spot del mercado.',
  netLiq:
    'Dinero disponible en el sistema financiero de EE.UU.: balance de la Fed menos la cuenta del Tesoro menos el reverse repo. Más liquidez, más combustible para activos de riesgo como BTC.',
  us10y: 'Tasa de referencia de EE.UU. a 10 años. Tasas altas drenan liquidez de los activos de riesgo.',
  dxy: 'Fortaleza del dólar contra una canasta de monedas. Un dólar fuerte típicamente presiona a la baja a BTC; uno débil es viento a favor.',
  mvrv:
    'Compara el valor de mercado contra el valor realizado (lo que pagó cada holder en promedio, ajustado por dispersión). Mide qué tan caro o barato está el mercado en términos históricos.',
  nupl: 'Ganancia o pérdida no realizada de todos los holders. Mide la fase psicológica del mercado.',
  realized:
    'Precio promedio al que se movió por última vez cada bitcoin en circulación. Funciona como piso psicológico de ciclo.',
  dvol: 'Volatilidad implícita de opciones de BTC en Deribit, el equivalente al VIX. Cuanto más alta, más movimiento espera el mercado.',
  putCall:
    'Relación entre opciones put (protección/apuesta bajista) y calls (apuesta alcista) abiertas en Deribit. Por encima de 1 suele indicar miedo, que a veces coincide con suelos.',
  etfDaily:
    'Flujo neto diario hacia (o desde) los ETFs spot de Bitcoin en EE.UU. Es demanda institucional regulada, no apalancada.',
  etfWeek:
    '"Sostenido" no es un solo día positivo (podría ser una creación grande puntual) sino mayoría de las últimas 7 ruedas.',
  aum: 'Activos totales bajo gestión de los ETFs spot de BTC en EE.UU.',
  fng: 'Índice compuesto de sentimiento: volatilidad, momentum, redes sociales, encuestas y dominancia.',
  cot: 'Posición neta de los grandes especuladores apalancados (hedge funds) en futuros de Bitcoin del CME. Reporte semanal del CFTC, siempre rezagado.',
  regime:
    'Síntesis de las capas duras (macro, on-chain, derivados) más el newsflow del día. El newsflow nunca decide el régimen solo: sólo confirma o pone en duda lo que ya dicen los datos duros.',
  newsflow:
    'Cobertura de prensa de las figuras con más peso en política monetaria y fiscal de EE.UU., clasificada por si el tono empuja a políticas más restrictivas (hawkish) o más laxas (dovish).',
};

/** Nombres legibles de cada fuente, para el pie del informe. */
export const SOURCE_NAMES = {
  price: 'Binance',
  funding: 'Binance Futuros',
  onchain: 'bitcoin-data.com',
  derivs: 'Deribit',
  long_short: 'Binance Futuros',
  net_liquidity: 'FRED',
  fng: 'Alternative.me',
  etf_flows: 'SoSoValue',
  macro: 'FRED',
  cot: 'CFTC (Socrata)',
  newsflow: 'Google News RSS + Fed',
  spot_volume: 'Coinbase',
};

export const sourceOk = (v) =>
  typeof v === 'string' && (v.startsWith('ok') || v === 'no aplica hoy (sólo lunes)');

/**
 * "Qué mirar hoy": condiciones concretas con el valor actual y qué cambiaría
 * si se cruza el umbral. Son escenarios condicionales con los mismos umbrales
 * que usan las lecturas de arriba, no predicciones. Sólo entra lo que tiene dato.
 */
export function queMirar(d) {
  const out = [];
  const f = d.funding?.fundingPct;
  if (f != null) {
    out.push({
      clave: 'funding', titulo: 'Funding', actual: `${f.toFixed(4)}%`,
      si: 'Sobre +0,05% los longs pagan caro (cascada de longs más probable); bajo 0 pagan los shorts y crece la base de un squeeze.',
    });
  }
  const nl = d.net_liquidity;
  if (nl?.direction) {
    out.push({
      clave: 'liquidez', titulo: 'Liquidez neta de la Fed', actual: nl.direction,
      si: nl.direction === 'expandiendo'
        ? 'Si pasa a contraerse, se va el viento de cola para los activos de riesgo.'
        : 'Si pasa a expandirse, mejora el contexto de liquidez; mientras siga contrayéndose, presiona.',
    });
  }
  const y = d.macro?.us10y;
  if (y != null) {
    out.push({
      clave: 'us10y', titulo: 'UST 10Y', actual: `${y.toFixed(2)}%`,
      si: 'Sobre 4,5% drena liquidez; bajo 3,5% favorece a los activos de riesgo.',
    });
  }
  const dist = realizedDistance(d.price, d.onchain?.realizedPrice);
  if (dist != null) {
    out.push({
      clave: 'realized', titulo: 'Precio vs. realized price', actual: `${dist >= 0 ? '+' : ''}${dist.toFixed(1)}%`,
      si: `Cuanto más se acerca al realized price ($${Math.round(d.onchain.realizedPrice).toLocaleString('es-AR')}), más cerca de la zona de piso histórica del ciclo.`,
    });
  }
  if (d.etf_flows && !etfStaleness(d.etf_flows)) {
    out.push({
      clave: 'etf', titulo: 'Flujo de ETF spot', actual: d.etf_flows.sostenido ? 'sostenido' : 'no sostenido',
      si: 'Mientras no sea sostenido, el flujo institucional no respalda el precio; que se sostenga varios días cambia esa lectura.',
    });
  }
  return out.slice(0, 4);
}
