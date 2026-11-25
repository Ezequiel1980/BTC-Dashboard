// Macro y liquidez: LECTURAS (no pronósticos) y explicaciones de cada dato.
//
// Cada lectura convierte un número en un estado — favorable / neutral / adverso — con una regla FIJA y visible (umbrales de uso común en
// el mercado, no calibrados contra BTC). Dicen cómo está hoy el "clima" de liquidez y riesgo, no qué va a hacer el precio: nada de esto se
// validó contra el retorno de BTC (ver aviso del colector). Los percentiles comparan cada dato sólo con su propia historia.

import { percentil } from './macroContexto.js';

export const ESTADOS = { favorable: 'Favorable', neutral: 'Neutral', adverso: 'Adverso', 'sin-dato': 'Sin dato' };

/** Qué es, cómo leerlo y qué cuidado tener, por tema. Texto para quien no es del palo financiero. */
export const EXPLICACIONES = {
  liquidez: {
    que: 'Cuánto dinero "suelto" hay en el sistema financiero de EE. UU. Se calcula como el balance de la Reserva Federal (WALCL) menos la cuenta del Tesoro en la Fed (TGA) menos el reverse repo (ON RRP). Es lo que queda disponible para bancos y mercados.',
    como: 'Si sube, hay más dinero circulando y los activos de riesgo suelen tener viento a favor; si baja, el sistema se seca. La cuenta del Tesoro absorbe dinero cuando sube (el Tesoro recauda o emite deuda) y lo devuelve cuando gasta. Mirá la dirección a 4 y a 13 semanas, no el nivel.',
    ojo: 'Es un clima general, no un gatillo: el precio de BTC se mueve por muchas cosas más y con retrasos que no están medidos acá.',
  },
  fondeo: {
    que: 'El repo es el mercado donde bancos y fondos se prestan efectivo de un día para otro dejando bonos del Tesoro como garantía. SOFR, BGCR y TGCR son las tasas de ese mercado; IORB es lo que la Fed paga a los bancos por dejar reservas en ella.',
    como: 'Si hay efectivo de sobra, SOFR queda igual o por debajo de IORB. Si SOFR sube por encima de IORB de forma sostenida, el efectivo escasea y hay fricción. El percentil 99 (la cola de los que más pagan) es lo primero que se mueve en una escasez. Si SOFR se despega de TGCR, la fricción es de colateral.',
    ojo: 'Hay picos normales a fin de mes, de trimestre y en fechas de pago de impuestos. Una sola jornada alta no es una señal; importa que persista.',
  },
  curva: {
    que: 'La curva compara lo que paga el bono a 10 años con el de 2 años. Normalmente el plazo largo paga más.',
    como: 'Invertida (10 años por debajo de 2 años) significa que el mercado espera recortes de tasas por debilidad económica. Empinada significa lo contrario.',
    ojo: 'La inversión anticipa recesiones con meses o años de adelanto y muy variables: no sirve para fechar nada.',
  },
  credito: {
    que: 'Los spreads de crédito miden cuánto más rinde un bono de empresas respecto de un bono del Tesoro equivalente. High Yield (HY) son empresas con más riesgo; Investment Grade (IG), las más sólidas.',
    como: 'Spreads bajos y estables: los inversores no exigen prima por riesgo. Spreads que se ensanchan rápido: el mercado empieza a temer impagos y suele coincidir con caídas de activos de riesgo. HY por encima de 5% se considera tensión; por encima de 7%, estrés severo.',
    ojo: 'FRED sólo publica unos 3 años de estos índices (limitación de licencia de ICE): los percentiles son contra esa ventana.',
  },
  volatilidad: {
    que: 'El VIX mide la volatilidad esperada de las acciones de EE. UU. y el MOVE, la de los bonos del Tesoro. Son el "miedo" de cada mercado.',
    como: 'VIX bajo 20: calma; 20–30: nerviosismo; sobre 30: pánico. MOVE bajo 80: calma; 80–120: normal-alto; sobre 120: estrés en bonos, que es el mercado del que cuelga todo el sistema de garantías.',
    ojo: 'El MOVE viene de Yahoo Finance (fuente no oficial); si falla, se omite sin romper el resto.',
  },
  condiciones: {
    que: 'NFCI (Chicago Fed) y el índice de estrés de St. Louis resumen en un solo número decenas de indicadores financieros: tasas, crédito, volatilidad, apalancamiento.',
    como: 'Por debajo de cero: condiciones más laxas que el promedio histórico. Por encima de cero: más estrictas. Cuanto más alto, más difícil es conseguir financiamiento.',
    ojo: 'Son semanales y se publican con unos días de atraso.',
  },
  dolar: {
    que: 'El índice amplio del dólar y las líneas swap de la Fed. Las líneas swap son préstamos de dólares de la Fed a otros bancos centrales cuando falta dólar fuera de EE. UU.',
    como: 'Un dólar que sube rápido aprieta a quienes deben en dólares en el resto del mundo y suele coincidir con menos apetito de riesgo. Las líneas swap casi no se usan en calma (cientos de millones); miles de millones es señal de escasez de dólares en el exterior.',
    ojo: 'La medida directa de esa escasez es la base cruzada de divisas (cross-currency basis), que sólo se publica en terminales pagas. Acá se usa el uso de swaps como aproximación.',
  },
  cotUst: {
    que: 'La CFTC publica cada semana quién está comprado o vendido en los futuros de bonos del Tesoro de 2, 5 y 10 años. Los fondos apalancados (hedge funds) suelen estar cortos en futuros y largos en el bono real: es la "base trade", un arbitraje pequeño que sólo da dinero con mucho apalancamiento financiado en repo.',
    como: 'Mientras más corto neto tienen esos fondos (como % del interés abierto) respecto de su propia historia, más grande es la base trade. Una base trade enorme es frágil: si el repo se encarece o los bonos se mueven fuerte, hay que deshacerla de golpe y eso drena liquidez (así pasó en marzo de 2020).',
    ojo: 'Un corto en futuros no distingue una base trade de una apuesta direccional. Es un indicio de apalancamiento, no una medición exacta. El reporte es del martes y se publica el viernes.',
  },
  cotCripto: {
    que: 'La CFTC publica cada semana cómo están posicionados, por tipo de participante, en los futuros de Bitcoin y Ether que cotizan en el CME (el mercado regulado de EE. UU.).',
    como: 'Mirá el neto (largos menos cortos) de cada categoría contra su propia historia. Los fondos apalancados suelen estar cortos porque hacen la base trade (largo en ETF o spot, corto en futuros): un corto grande ahí no es una apuesta bajista. Los gestores de activos son el dinero institucional "de largo plazo".',
    ojo: 'El neto de una categoría no se resta del de otra y el reporte es del martes (se publica el viernes): llega con días de atraso.',
  },
  mmf: {
    que: 'Los fondos del mercado monetario son el gran "estacionamiento" de efectivo: guardan billones en letras del Tesoro y repos. Los publica la OFR (Oficina de Investigación Financiera del Tesoro), con atraso de unas semanas.',
    como: 'Si el total crece mucho, hay efectivo refugiado fuera de activos de riesgo (que puede volver). Si cae, ese efectivo se está yendo a otro lado. Cuánto va a repos muestra cuánto efectivo se presta a corto plazo al sistema.',
    ojo: 'Es mensual: sirve para tendencia, no para el día a día.',
  },
};

const fmt = (v, d = 2) => (v == null || !Number.isFinite(v) ? '—' : v.toFixed(d));
const sgn = (v, d = 2) => (v == null || !Number.isFinite(v) ? '—' : `${v >= 0 ? '+' : '−'}${Math.abs(v).toFixed(d)}`);

/** Devuelve un item de `credito.items` por id, o null. */
export function itemCredito(d, id) {
  return d?.credito?.items?.find((x) => x.id === id) ?? null;
}

function sd(id, grupo, titulo, tema) {
  return { id, grupo, titulo, tema, estado: 'sin-dato', valor: '—', lectura: 'Sin datos en este momento.', regla: '' };
}

/** Clasifica `x` con dos cortes: bajo `a` favorable, hasta `b` neutral, desde `b` adverso. */
const tramos = (x, a, b) => (x < a ? 'favorable' : x < b ? 'neutral' : 'adverso');

/**
 * Las lecturas, a partir de lo que escribe contexto_macro.py. Una por indicador; si falta el dato, estado 'sin-dato' (no se inventa).
 * @returns {Array<{id,grupo,titulo,tema,estado,valor,lectura,regla,percentil?}>}
 */
export function senales(d) {
  const out = [];

  // ── Liquidez de la Fed ──
  {
    const s = sd('liquidez', 'Liquidez', 'Liquidez neta de la Fed', 'liquidez');
    const r = d?.liquidez_neta?.resumen;
    if (r?.cambio_4s_t != null) {
      const c4 = r.cambio_4s_t, c13 = r.cambio_13s_t;
      s.valor = `${fmt(r.neta_t)} T · 4 sem ${sgn(c4, 2)} T`;
      s.regla = 'Favorable: sube más de 0,05 T en 4 semanas y no cae en 13. Adverso: baja más de 0,05 T en 4 semanas y no sube en 13. Resto: neutral.';
      if (c4 > 0.05 && (c13 == null || c13 >= 0)) { s.estado = 'favorable'; s.lectura = 'El sistema tiene más dinero que hace un mes y la tendencia de fondo acompaña.'; }
      else if (c4 < -0.05 && (c13 == null || c13 <= 0)) { s.estado = 'adverso'; s.lectura = 'El sistema se está secando: menos dinero que hace un mes y la tendencia de fondo también baja.'; }
      else { s.estado = 'neutral'; s.lectura = 'Cambios chicos o mensajes cruzados entre el corto y el largo plazo: sin dirección clara.'; }
    }
    out.push(s);
  }

  // ── Fondeo ──
  {
    const s = sd('fondeo', 'Fondeo', 'Fricción en el repo (SOFR − IORB)', 'fondeo');
    const f = d?.fondeo;
    if (f?.sofr_iorb_pb != null) {
      const hist = (f.serie ?? []).map((x) => x[1]);
      s.valor = `${sgn(f.sofr_iorb_pb, 1)} pb · cola p99 ${sgn(f.p99_iorb_pb, 1)} pb`;
      s.regla = 'Favorable: SOFR ≤ IORB. Neutral: hasta +8 pb. Adverso: más de +8 pb.';
      s.estado = f.sofr_iorb_pb <= 0 ? 'favorable' : f.sofr_iorb_pb <= 8 ? 'neutral' : 'adverso';
      s.lectura = s.estado === 'favorable' ? 'Hay efectivo de sobra: el repo paga igual o menos que la Fed.'
        : s.estado === 'neutral' ? 'Fondeo algo más caro que la Fed pero dentro de lo normal; sin escasez.'
          : 'El efectivo escasea: el repo paga bastante más que la Fed. Mirar si persiste varios días.';
      s.percentil = percentil(f.sofr_iorb_pb, hist, 60);
    }
    out.push(s);
  }

  // ── Curva ──
  {
    const s = sd('curva', 'Fondeo', 'Curva de tasas 10 − 2 años', 'curva');
    const c = d?.tasas?.curva_10_2_pb;
    if (c != null) {
      s.valor = `${sgn(c, 0)} pb`;
      s.regla = 'Adverso: invertida (menor que 0). Neutral: positiva.';
      s.estado = c < 0 ? 'adverso' : 'neutral';
      s.lectura = c < 0 ? 'Curva invertida: el mercado descuenta recortes por debilidad económica.' : 'Curva con pendiente normal (positiva).';
    }
    out.push(s);
  }

  // ── Crédito ──
  {
    const s = sd('hy', 'Crédito y estrés', 'Spread High Yield', 'credito');
    const it = itemCredito(d, 'hy');
    if (it) {
      s.valor = `${fmt(it.ultimo)} % · 4 sem ${sgn(it.cambio_4, 2)}`;
      s.regla = 'Favorable: menor que 4 %. Neutral: 4–5 %. Adverso: 5 % o más.';
      s.estado = tramos(it.ultimo, 4, 5);
      s.lectura = s.estado === 'favorable' ? 'El mercado exige poca prima por riesgo de crédito.'
        : s.estado === 'neutral' ? 'Prima por riesgo normal-alta; atención si se ensancha rápido.' : 'El crédito empieza a descontar impagos: tensión.';
      if (it.cambio_4 != null && it.cambio_4 >= 0.5) s.lectura += ' Se ensanchó 0,5 puntos o más en 4 semanas.';
      s.percentil = percentil(it.ultimo, it.serie.map((x) => x[1]));
    }
    out.push(s);
  }
  {
    const s = sd('vix', 'Crédito y estrés', 'VIX (acciones)', 'volatilidad');
    const it = itemCredito(d, 'vix');
    if (it) {
      s.valor = `${fmt(it.ultimo, 1)} · 4 sem ${sgn(it.cambio_4, 1)}`;
      s.regla = 'Favorable: menor que 20. Neutral: 20–30. Adverso: 30 o más.';
      s.estado = tramos(it.ultimo, 20, 30);
      s.lectura = s.estado === 'favorable' ? 'Mercado de acciones en calma.' : s.estado === 'neutral' ? 'Nerviosismo moderado en acciones.' : 'Pánico en acciones: el riesgo se está vendiendo.';
      s.percentil = percentil(it.ultimo, it.serie.map((x) => x[1]));
    }
    out.push(s);
  }
  {
    const s = sd('move', 'Crédito y estrés', 'MOVE (bonos)', 'volatilidad');
    const it = itemCredito(d, 'move');
    if (it) {
      s.valor = `${fmt(it.ultimo, 1)} · 4 sem ${sgn(it.cambio_4, 1)}`;
      s.regla = 'Favorable: menor que 80. Neutral: 80–120. Adverso: 120 o más.';
      s.estado = tramos(it.ultimo, 80, 120);
      s.lectura = s.estado === 'favorable' ? 'Mercado de bonos tranquilo.' : s.estado === 'neutral' ? 'Volatilidad de bonos normal-alta, sin estrés.' : 'Estrés en el mercado de bonos del Tesoro, del que cuelga el sistema de garantías.';
      s.percentil = percentil(it.ultimo, it.serie.map((x) => x[1]));
    }
    out.push(s);
  }
  {
    const s = sd('nfci', 'Crédito y estrés', 'Condiciones financieras (NFCI)', 'condiciones');
    const it = itemCredito(d, 'nfci');
    if (it) {
      s.valor = `${sgn(it.ultimo, 2)} · 4 sem ${sgn(it.cambio_4, 2)}`;
      s.regla = 'Favorable: menor que 0 (más laxas que el promedio). Neutral: 0–0,5. Adverso: 0,5 o más.';
      s.estado = tramos(it.ultimo, 0, 0.5);
      s.lectura = s.estado === 'favorable' ? 'Financiarse es más fácil que el promedio histórico.' : s.estado === 'neutral' ? 'Condiciones algo más estrictas que el promedio.' : 'Condiciones claramente estrictas: financiarse cuesta.';
      s.percentil = percentil(it.ultimo, it.serie.map((x) => x[1]));
    }
    out.push(s);
  }

  // ── Dólar y swaps ──
  {
    const s = sd('dolar', 'Dólar global', 'Dólar amplio (4 semanas)', 'dolar');
    const it = itemCredito(d, 'dolar');
    if (it && it.cambio_4 != null) {
      const pct = (it.cambio_4 / (it.ultimo - it.cambio_4)) * 100;
      s.valor = `${fmt(it.ultimo, 1)} · ${sgn(pct, 1)} % en 4 sem`;
      s.regla = 'Adverso: sube más de 2 % en 4 semanas. Favorable: baja más de 2 %. Resto: neutral.';
      s.estado = pct > 2 ? 'adverso' : pct < -2 ? 'favorable' : 'neutral';
      s.lectura = s.estado === 'adverso' ? 'Dólar que se fortalece rápido: aprieta a los deudores en dólares del resto del mundo.'
        : s.estado === 'favorable' ? 'Dólar que se debilita: alivia las condiciones globales.' : 'Dólar sin movimientos bruscos.';
    }
    out.push(s);
  }
  {
    const s = sd('swaps', 'Dólar global', 'Líneas swap de la Fed (uso)', 'dolar');
    const it = itemCredito(d, 'swaps');
    if (it) {
      s.valor = `${Math.round(it.ultimo).toLocaleString('es-ES')} M USD`;
      s.regla = 'Favorable: menos de 1.000 M. Neutral: 1.000–10.000 M. Adverso: más de 10.000 M.';
      s.estado = it.ultimo < 1000 ? 'favorable' : it.ultimo <= 10000 ? 'neutral' : 'adverso';
      s.lectura = s.estado === 'favorable' ? 'Prácticamente sin uso: no hay corrida por dólares fuera de EE. UU.'
        : s.estado === 'neutral' ? 'Uso moderado de las líneas swap.' : 'Uso alto: faltan dólares en el exterior (señal de estrés).';
    }
    out.push(s);
  }

  // ── Apalancamiento: base trade ──
  {
    const s = sd('basetrade', 'Apalancamiento', 'Base trade en bonos del Tesoro', 'cotUst');
    const ms = d?.cot_ust?.mercados ?? {};
    const ps = [];
    for (const m of Object.values(ms)) {
      const ser = (m.serie ?? []).filter((x) => x.oi > 0);
      if (!ser.length) continue;
      const corto = (x) => (x.lev[1] - x.lev[0]) / x.oi;                      // corto neto de los fondos apalancados / interés abierto
      const p = percentil(corto(ser[ser.length - 1]), ser.map(corto));
      if (p != null) ps.push(p);
    }
    if (ps.length) {
      const prom = ps.reduce((a, b) => a + b, 0) / ps.length;
      s.valor = `percentil ${prom.toFixed(0)} (promedio 2, 5 y 10 años)`;
      s.regla = 'Adverso: percentil 80 o más del corto neto de fondos apalancados. Favorable: menor que 30. Resto: neutral.';
      s.estado = prom >= 80 ? 'adverso' : prom < 30 ? 'favorable' : 'neutral';
      s.lectura = s.estado === 'adverso' ? 'Apalancamiento alto en la base trade: es frágil si el repo se tensa.'
        : s.estado === 'favorable' ? 'Posicionamiento bajo contra su historia: poco que desarmar.' : 'Posicionamiento intermedio contra su propia historia.';
      s.percentil = prom;
    }
    out.push(s);
  }

  return out;
}

/** Recuento y frase de conjunto. Las lecturas sin dato no cuentan. */
export function balance(lecturas) {
  const c = { favorable: 0, neutral: 0, adverso: 0 };
  for (const l of lecturas) if (c[l.estado] != null) c[l.estado] += 1;
  const n = c.favorable + c.neutral + c.adverso;
  let texto;
  if (n === 0) texto = 'Sin datos suficientes para una lectura de conjunto.';
  else if (c.adverso >= Math.ceil(n / 2)) texto = 'Predominan las lecturas adversas: el clima de liquidez y riesgo está tenso.';
  else if (c.favorable >= Math.ceil(n / 2)) texto = 'Predominan las lecturas favorables: el clima de liquidez y riesgo es holgado.';
  else texto = 'Lecturas mezcladas: no hay un clima dominante.';
  return { ...c, total: n, texto };
}

/**
 * Escenarios MECÁNICOS de la liquidez neta: es aritmética (neta = WALCL − TGA − RRP), no un pronóstico. Dice cuánto valdría la liquidez neta
 * SI la cuenta del Tesoro se moviera a otro valor, dejando lo demás igual. Cuál de ellos pasa, no lo sabemos.
 */
export function escenariosLiquidez(d) {
  const r = d?.liquidez_neta?.resumen;
  const serie = d?.liquidez_neta?.serie ?? [];
  if (!r?.componentes) return null;
  const { walcl_t, tga_t, rrp_t } = r.componentes;
  const neta = (tga) => walcl_t - tga - rrp_t;
  const filas = [
    { id: 'hoy', texto: 'Hoy', tga_t, neta_t: neta(tga_t) },
    { id: 'tga-', texto: 'El Tesoro gasta 200 mil millones de su cuenta', tga_t: tga_t - 0.2, neta_t: neta(tga_t - 0.2) },
    { id: 'tga+', texto: 'El Tesoro acumula 200 mil millones más (emite deuda)', tga_t: tga_t + 0.2, neta_t: neta(tga_t + 0.2) },
  ];
  const tgas = serie.slice(-52).map((x) => x.tga_t).filter(Number.isFinite).sort((a, b) => a - b);
  if (tgas.length >= 26) {
    const med = tgas[Math.floor(tgas.length / 2)];
    filas.push({ id: 'mediana', texto: `La cuenta del Tesoro vuelve a su mediana de 1 año (${med.toFixed(2)} T)`, tga_t: med, neta_t: neta(med) });
  }
  return filas.map((f) => ({ ...f, delta_t: f.neta_t - neta(tga_t) }));
}
