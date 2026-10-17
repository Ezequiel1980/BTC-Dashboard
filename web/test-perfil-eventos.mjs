/**
 * Verifica el perfil del modelo por eventos sin abrir un browser.
 *
 * El perfil es la capa que contesta "cuánta liquidez hay en este precio" con
 * barras apiladas por apalancamiento, más las curvas acumuladas desde el
 * precio. Nada de eso necesita pantalla para comprobarse: son sumas sobre
 * los segmentos del JSON, y las sumas tienen invariantes.
 *
 * Por qué existe este test y no sólo el de píxeles: el de píxeles corre
 * contra la VM y depende de que Binance entregue las velas. El 2026-10-16 la
 * IP quedó baneada 30 minutos y el test dio 0,00% en los dos timeframes sin
 * que hubiera ningún bug. Un test que sólo mide por pantalla deja de hablar
 * justo cuando algo falla.
 *
 *     node test-perfil-eventos.mjs
 */
import { readFileSync, existsSync } from 'node:fs';
import { perfilDesde } from './src/lib/perfilEventos.js';

const RUTA = 'dev-data/liq-eventos-BTCUSDT.json';
if (!existsSync(RUTA)) {
  console.log(`  SALTEADO: no está ${RUTA}`);
  process.exit(0);
}

const doc = JSON.parse(readFileSync(RUTA, 'utf8'));
const TIERS = ['x10', 'x25', 'x50', 'x100'];
let fallas = 0;

const falla = (msg) => { console.log(`  FALLA: ${msg}`); fallas++; };

for (const nombre of Object.keys(doc.timeframes)) {
  const tf = doc.timeframes[nombre];
  const p = perfilDesde(tf);
  console.log(`\n  ${doc.symbol} · ${nombre}`);

  if (!p || !p.niveles.length) {
    falla(`${nombre}: el perfil salió vacío y el JSON tiene ` +
      `${Object.keys(tf.segments).length} tiers con segmentos`);
    continue;
  }

  // 1. La barra apilada mide el total del nivel: si los tramos no suman el
  //    total, la longitud de la barra miente sobre la liquidez del precio.
  let maxError = 0;
  for (const n of p.niveles) {
    const suma = TIERS.reduce((a, t) => a + (n.porTier[t] || 0), 0);
    maxError = Math.max(maxError, Math.abs(suma - n.total) / (n.total || 1));
  }
  if (maxError > 1e-9) {
    falla(`los tramos por tier no suman el total (error ${maxError.toExponential(1)})`);
  } else {
    console.log(`  OK  ${p.niveles.length} niveles, los tramos suman el total`);
  }

  // 2. Las curvas acumulan en la dirección correcta y desde el precio: una
  //    curva que no es monótona no es un acumulado, es un perfil mal sumado.
  for (const [lado, cmp] of [['short', (a, b) => a <= b], ['long', (a, b) => a >= b]]) {
    const curva = p.acumulados[lado];
    if (!curva.length) { console.log(`  --  curva ${lado} vacía`); continue; }
    let previo = 0;
    let ok = true;
    for (const punto of curva) {
      if (punto.acumulado < previo) ok = false;
      if (!cmp(p.precio, punto.precio) && !cmp(punto.precio, p.precio)) ok = false;
      previo = punto.acumulado;
    }
    const ladoCorrecto = curva.every(
      (x) => (lado === 'short' ? x.precio >= p.precio : x.precio <= p.precio));
    if (!ok || !ladoCorrecto) {
      falla(`la curva ${lado} no es un acumulado monótono del lado correcto`);
    } else {
      console.log(`  OK  curva ${lado}: ${curva.length} puntos, ` +
        `${(previo / 1e6).toFixed(1)}M acumulados`);
    }
  }

  // 3. Filtrar tiers no puede agregar liquidez.
  const total = p.niveles.reduce((a, n) => a + n.total, 0);
  const soloAlto = perfilDesde(tf, { niveles: ['x100'] });
  const totalAlto = soloAlto ? soloAlto.niveles.reduce((a, n) => a + n.total, 0) : 0;
  if (totalAlto > total * (1 + 1e-9)) {
    falla(`filtrando a x100 el total SUBE (${totalAlto} > ${total})`);
  } else {
    console.log(`  OK  filtro x100: ${(totalAlto / 1e6).toFixed(1)}M de ` +
      `${(total / 1e6).toFixed(1)}M`);
  }

  // 4. El perfil y el servidor tienen que dar lo MISMO.
  //
  //    Durante un tiempo no coincidían: el servidor calculaba `acumulados`
  //    con el máximo histórico de cada celda en la ventana y el perfil del
  //    front usaba la última foto. En 4h eso daba 126,3M contra 67,4M — dos
  //    respuestas a la misma pregunta, y la pared que marca el servidor
  //    podía caer donde el perfil no mostraba nada. Ahora los dos usan la
  //    última foto, y esto lo verifica en cada deploy en vez de confiar.
  const servidorShort = (tf.acumulados?.short || []).at(-1)?.acumulado || 0;
  const propioShort = p.acumulados.short.at(-1)?.acumulado || 0;
  if (servidorShort) {
    const dif = Math.abs(servidorShort - propioShort) / servidorShort;
    if (dif > 0.01) {
      falla(`el perfil y el servidor no miden lo mismo: ` +
        `${(propioShort / 1e6).toFixed(1)}M contra ` +
        `${(servidorShort / 1e6).toFixed(1)}M (${(dif * 100).toFixed(1)}%)`);
    } else {
      console.log(`  OK  perfil y servidor coinciden: ` +
        `${(propioShort / 1e6).toFixed(1)}M acumulados short`);
    }
  }
}

console.log('');
console.log(fallas ? `HAY ${fallas} FALLAS` : 'OK: el perfil por eventos cierra');
process.exit(fallas ? 1 : 0);
