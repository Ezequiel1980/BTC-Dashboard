/**
 * Smoke test de montaje real, para todas las páginas de la app.
 *
 * Existe por una lección concreta (2026-08-30): `npm run build` en verde y
 * un `curl` devolviendo 200 NO prueban que la app arranque. Un `const` usado
 * antes de su declaración (TDZ) dentro del store compilaba perfecto, servía
 * un 200, y dejaba la pantalla en blanco. Este test lo habría agarrado.
 *
 * Cómo funciona: bundlea cada entry a IIFE con la API de Vite (el bundle de
 * producción es ESM con chunks compartidos, y jsdom no soporta
 * <script type="module">), lo ejecuta en jsdom con la red y el canvas
 * stubeados, y falla si #root queda vacío o si React entra en loop.
 *
 * Qué falla una página:
 *   - #root queda vacío (menos de 200 chars) o React entra en loop
 *   - pidió un JSON que no está declarado en sus fixtures
 *   - escribió algo en console.error
 *
 * Uso: node smoke-test.mjs
 */
import { existsSync, readFileSync } from 'node:fs';
import { JSDOM, VirtualConsole } from 'jsdom';
import { build } from 'vite';
import react from '@vitejs/plugin-react';

/**
 * Páginas a probar, con los JSON que cada una tiene derecho a pedir.
 *
 * Las claves son RUTAS ABSOLUTAS EXACTAS, y eso es parte de la prueba. Antes
 * había un fixture suelto `'data.json'` que, por el `includes()` del lookup,
 * atrapaba cualquier pedido terminado así. El resultado fue que el test pasó
 * en verde mientras /contexto/ estaba roto en producción (2026-10-15):
 * CyclePage e InformePage pedían 'data.json' con ruta relativa, que resolvía
 * a /contexto/data.json, que nginx contestaba con el index.html y un 200
 * text/html. El front moría con "Unexpected token '<'".
 *
 * El test no lo vio porque su fixture respondía lo que producción no
 * respondía. Un fixture más permisivo que el servidor real no prueba nada:
 * prueba que el test es amable.
 *
 * Ahora cualquier URL sin fixture exacto FALLA la página, con la URL en el
 * mensaje. Agregar un fetch nuevo obliga a declararlo acá, que es el momento
 * de notar si la ruta está bien.
 */
const PAGES = [
  { entry: 'src/main.jsx', label: 'Mapa de liquidaciones', fixtures: {
      '/api/liq-levels.json': 'dev-data/liq-levels.json',
      '/api/liq-heatmap.json': 'dev-data/liq-heatmap.json',
      '/api/liq-heatmap-index.json': 'dev-data/liq-heatmap-index.json',
      '/api/liq-heatmap-BTCUSDT.json': 'dev-data/liq-heatmap-BTCUSDT.json',
      '/api/liq-eventos-BTCUSDT.json': 'dev-data/liq-eventos-BTCUSDT.json',
      // El fallback de velas. El smoke test corre sin salida a internet, así
      // que la request a Binance falla siempre y la página SIEMPRE llega
      // acá: o sea que esta línea no es decorativa, es la que verifica que
      // el plan B existe y devuelve algo usable.
      '/api/velas-BTCUSDT-4h.json': 'dev-data/velas-BTCUSDT-4h.json',
      '/api/informe.json': 'dev-data/informe-data.json',
      '/api/ciclo.json': 'dev-data/cycle-data.json',
      '/api/paper-trades.json': 'dev-data/paper-trades.json',
    } },
  { entry: 'src/main-journal.jsx', label: 'Trading Journal', fixtures: {
      '/api/liq-levels.json': 'dev-data/liq-levels.json',
      '/api/informe.json': 'dev-data/informe-data.json',
      '/api/ciclo.json': 'dev-data/cycle-data.json',
      '/api/journal/health': 'dev-data/journal-health.json',
      '/api/journal/summary': 'dev-data/journal-summary.json',
      '/api/journal/trades': 'dev-data/journal-trades.json',
      '/api/journal/filters': 'dev-data/journal-filters.json',
    } },
  { entry: 'src/main-repeticion.jsx', label: 'Repetición del mapa', debeContener: 'Estado al cierre', fixtures: {
      '/api/liq-levels.json': 'dev-data/liq-levels.json',
      '/api/informe.json': 'dev-data/informe-data.json',
      '/api/ciclo.json': 'dev-data/cycle-data.json',
      '/api/liq-eventos-BTCUSDTLARGO.json': 'dev-data/liq-eventos-BTCUSDTLARGO.json',
      '/api/velas-BTCUSDT-1d.json': 'dev-data/velas-BTCUSDT-1d.json',
    } },
  { entry: 'src/main-smart-money.jsx', label: 'Smart Money', fixtures: {
      '/api/liq-levels.json': 'dev-data/liq-levels.json',
      '/api/informe.json': 'dev-data/informe-data.json',
      '/api/ciclo.json': 'dev-data/cycle-data.json',
      '/whales/whale_state.json': 'dev-data/whale_state.json',
      '/api/hlwhale/health': 'dev-data/hlwhale-health.json',
      '/api/hlwhale/wallets': 'dev-data/hlwhale-wallets.json',
      '/api/hlwhale/alerts': 'dev-data/hlwhale-alerts.json',
      '/api/hlwhale/fills': 'dev-data/hlwhale-fills.json',
      '/api/hlwhale/consensus': 'dev-data/hlwhale-consensus.json',
      '/api/hlwhale/positions': 'dev-data/hlwhale-positions.json',
      '/api/hlwhale/muestra-posiciones': 'dev-data/hlwhale-muestra-posiciones.json',
      '/api/hlwhale/ranking': 'dev-data/hlwhale-ranking.json',
      '/api/flujos.json': 'dev-data/flujos.json',
      '/api/capitalizaciones.json': 'dev-data/capitalizaciones.json',
      '/api/rescates.json': 'dev-data/rescates.json',
    } },
  { entry: 'src/main-contexto.jsx', label: 'Contexto', fixtures: {
      '/api/liq-levels.json': 'dev-data/liq-levels.json',
      '/api/informe.json': 'dev-data/informe-data.json',
      '/api/ciclo.json': 'dev-data/cycle-data.json',
      '/api/macro-contexto.json': 'dev-data/macro-contexto.json',
      '/api/treasury-drain.json': 'dev-data/treasury-drain.json',
      '/api/analisis-macro.json': 'dev-data/analisis-macro.json',
      '/api/analisis-macro-semanal.json': 'dev-data/analisis-macro-semanal.json',
    } },
  // El fixture trae una virtual: el historial de la cuenta demo no la lista y avisa cuántas oculta.
  { entry: 'src/main-bot.jsx', label: 'LIQ-Bot', debeContener: 'virtuales no se listan', fixtures: {
      '/api/liq-levels.json': 'dev-data/liq-levels.json',
      '/api/informe.json': 'dev-data/informe-data.json',
      '/api/ciclo.json': 'dev-data/cycle-data.json',
      '/api/bot-status.json': 'dev-data/bot-status.json',
      '/api/bot-vivo.json': 'dev-data/bot-status.json',
      '/api/otros-bots.json': 'dev-data/otros-bots.json',
      '/api/flujos.json': 'dev-data/flujos.json',
    } },
];

// Las pestañas del LIQ-Bot viajan en el hash: cada una se monta aparte, porque la de por defecto no ejercita
// el código de las otras dos (un error ahí no aparecería hasta que alguien haga clic).
const bot = PAGES.find((p) => p.entry === 'src/main-bot.jsx');
PAGES.push({ ...bot, label: 'LIQ-Bot · Análisis', hash: '#analisis', debeContener: null },
           // Investigación vive en su propia página; reusa los JSON del bot (el shell pide los mismos).
           { entry: 'src/main-investigacion.jsx', label: 'Investigación', fixtures: bot.fixtures },
           // Instancia real del bot: misma página, su propio JSON (acá, el mismo ejemplo del demo).
           { ...bot, entry: 'src/main-bot-real.jsx', label: 'LIQ-Bot real', fixtures: { ...bot.fixtures, '/api/bot-real-status.json': 'dev-data/bot-status.json', '/api/bot-real-vivo.json': 'dev-data/bot-status.json' }, debeContener: null });
// Mapa avanzado: la pestaña "calor" viaja en el hash; la de por defecto (simple) no ejercita el código de la otra.
const fx = (extra) => ({
  '/api/liq-levels.json': 'dev-data/liq-levels.json', '/api/informe.json': 'dev-data/informe-data.json', '/api/ciclo.json': 'dev-data/cycle-data.json',
  '/api/liq-eventos-BTCUSDT.json': 'dev-data/liq-eventos-BTCUSDT.json', ...extra,
});
PAGES.push({ entry: 'src/main-mapa-avanzado.jsx', label: 'Mapa avanzado · Simple', debeContener: 'Mapa de liquidaciones simple', fixtures: fx({}) },
           { entry: 'src/main-mapa-avanzado.jsx', label: 'Mapa avanzado · Calor', hash: '#calor', debeContener: 'Disposiciones guardadas',
             fixtures: fx({ '/api/velas-BTCUSDT-1h.json': 'dev-data/velas-BTCUSDT-1h.json' }) });
// Mapa Pro: gráfico de ECharts + capas de canvas + panel de lecturas. Las velas de Binance (externas) fallan en el test y entra el plan B (archivo de velas de la VM).
PAGES.push({ entry: 'src/main-mapa-pro.jsx', label: 'Mapa Pro', debeContener: 'Combustible por distancia',
             fixtures: fx({ '/api/velas-BTCUSDT-1h.json': 'dev-data/velas-BTCUSDT-1h.json' }) });
// Repetición: la pestaña intradía viaja en el hash. Sin cuadros publicados tiene que montar igual y decirlo (el índice vacío es el estado inicial real).
const repeticion = PAGES.find((p) => p.entry === 'src/main-repeticion.jsx');
PAGES.push({ ...repeticion, label: 'Repetición · Intradía', hash: '#intradia', debeContener: 'Todavía no hay cuadros intradía',
  fixtures: { ...repeticion.fixtures, '/api/replay/BTCUSDT/indice.json': 'dev-data/replay-indice-vacio.json', '/api/velas-BTCUSDT-4h.json': 'dev-data/velas-BTCUSDT-4h.json' } });
// Brief matinal: página propia; el JSON de ejemplo de dev-data tiene que dibujar el contenido y las oportunidades condicionales.
PAGES.push({ entry: 'src/main-brief.jsx', label: 'Reporte matutino', debeContener: 'Oportunidades del día', fixtures: { ...bot.fixtures, '/api/brief-diario.json': 'dev-data/brief-diario.json' } });
// Contexto: la pestaña "Macro y liquidez" viaja en el hash y se monta aparte (la de por defecto no ejercita su código).
const contexto = PAGES.find((p) => p.entry === 'src/main-contexto.jsx');
PAGES.push({ ...contexto, label: 'Contexto · Macro', hash: '#macro', debeContener: 'Liquidez neta de la Fed' });
// La pestaña del ciclo (GexProfile, SignalChecklist) tampoco se montaba nunca.
PAGES.push({ ...contexto, label: 'Contexto · Ciclo', hash: '#ciclo' });
// Pestañas del Journal que se eligen por estado: se mueven con un clic.
const journal = PAGES.find((p) => p.entry === 'src/main-journal.jsx');
PAGES.push({ ...journal, label: 'Journal · Calculadora', clic: 'Calculadora', debeContener: 'Aciertos mínimos' });
// Smart Money también: su pestaña por defecto es el libro de órdenes y el Whale Tracker (flujos, ranking,
// posiciones de ballenas) no se montaba nunca.
const smart = PAGES.find((p) => p.entry === 'src/main-smart-money.jsx');
PAGES.push({ ...smart, label: 'Smart Money · Capitalización', hash: '#capitalizacion' },
           { ...smart, label: 'Smart Money · Ballenas', hash: '#ballenas', debeContener: 'Liquidación real de' },
           { ...smart, label: 'Smart Money · Flujos', hash: '#flujos' },
           { ...smart, label: 'Smart Money · Actividad', hash: '#actividad' });

/**
 * Busca el fixture por el PATHNAME exacto de la URL pedida.
 *
 * Exacto y no por `includes()`: un lookup por subcadena le da la razón a
 * rutas equivocadas. '/contexto/data.json' incluye 'data.json', así que un
 * fixture con esa clave respondía a una URL que en producción devuelve HTML.
 *
 * La query string se ignora (el journal pasa filtros por query), y
 * las URLs absolutas a dominios externos se dejan pasar como no encontradas:
 * las APIs de terceros se stubean aparte o no se piden en el test.
 */
function makeFixtureLookup(fixtures) {
  const porRuta = new Map();
  for (const [ruta, file] of Object.entries(fixtures)) porRuta.set(ruta, file);

  return (url) => {
    let ruta;
    try {
      ruta = new URL(String(url), 'http://localhost/').pathname;
    } catch {
      return { encontrado: false, ruta: String(url) };
    }
    const file = porRuta.get(ruta);
    if (!file) return { encontrado: false, ruta };
    if (!existsSync(file)) return { encontrado: false, ruta, fixtureFaltante: file };
    return { encontrado: true, ruta, body: readFileSync(file, 'utf8') };
  };
}

/**
 * El CSS no se evalúa en el test (no verificamos estilos, y Tailwind necesita
 * su propio plugin). Se resuelve a un módulo virtual vacío con un plugin en
 * vez de un alias: un alias con ruta absoluta de Windows se concatena mal
 * (queda "./index/C:/Users/...") y el build no encuentra el archivo.
 */
function stubCss() {
  const VIRTUAL = '\0smoke-empty-css';
  return {
    name: 'smoke-stub-css',
    enforce: 'pre',
    resolveId: (id) => (id.endsWith('.css') ? VIRTUAL : null),
    load: (id) => (id === VIRTUAL ? 'export default {};' : null),
  };
}

async function bundleToIife(entry) {
  const result = await build({
    configFile: false,
    logLevel: 'silent',
    plugins: [stubCss(), react()],
    // React lee process.env.NODE_ENV; en jsdom no existe `process`.
    // Se fija en development a propósito: así React sí emite los warnings de
    // "Maximum update depth exceeded" que este test busca detectar.
    define: { 'process.env.NODE_ENV': '"development"' },
    build: {
      write: false,
      minify: false,
      lib: { entry, formats: ['iife'], name: 'SmokeApp', fileName: () => 'smoke.js' },
    },
  });
  const output = Array.isArray(result) ? result[0].output : result.output;
  return output.find((o) => o.type === 'chunk').code;
}

async function testPage({ entry, label, fixtures, hash = '', clic = null, debeContener = null }) {
  const fixtureFor = makeFixtureLookup(fixtures ?? {});
  let code;
  try {
    code = await bundleToIife(entry);
  } catch (e) {
    console.log(`FALLA ${label.padEnd(24)} no bundlea: ${e.message.slice(0, 160)}`);
    return false;
  }

  const errors = [];
  const vc = new VirtualConsole();
  vc.on('jsdomError', (e) => errors.push(`jsdomError: ${e.message}`));
  vc.on('error', (...a) => errors.push(`console.error: ${a.join(' ')}`));

  const dom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>', {
    runScripts: 'outside-only',
    pretendToBeVisual: true,
    virtualConsole: vc,
    url: `http://localhost/${hash}`,
  });
  const { window } = dom;

  // Nada de esto existe en jsdom: se stubea para medir lo que importa (que
  // el árbol monte), no la red ni el motor gráfico.
  window.WebSocket = class {
    constructor() {
      this.readyState = 1;
      setTimeout(() => this.onopen?.({}), 0);
    }
    send() {}
    close() {}
  };
  window.HTMLCanvasElement.prototype.getContext = () => ({
    canvas: { width: 800, height: 400 },
    scale() {}, clearRect() {}, beginPath() {}, moveTo() {}, lineTo() {}, stroke() {},
    fill() {}, fillRect() {}, arc() {}, fillText() {}, measureText: () => ({ width: 10 }),
    save() {}, restore() {}, translate() {}, setTransform() {}, closePath() {},
    createLinearGradient: () => ({ addColorStop() {} }), rect() {}, clip() {},
    // Mapa Pro (imagen del mapa de calor y capas de ECharts)
    createImageData: (w, h) => ({ data: new Uint8ClampedArray(w * h * 4), width: w, height: h }), putImageData() {}, drawImage() {}, setLineDash() {},
    getImageData: (x, y, w, h) => ({ data: new Uint8ClampedArray(w * h * 4) }), createPattern: () => ({}), strokeRect() {}, bezierCurveTo() {}, quadraticCurveTo() {}, transform() {}, rotate() {},
  });
  window.matchMedia = () => ({
    matches: false, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {},
  });
  window.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} };
  // Las URLs que la página pidió y no estaban declaradas. Cada una es una
  // ruta que nadie verificó contra el servidor real, que es exactamente de
  // donde salió el bug de /contexto/.
  const sinFixture = [];
  const pedidos = [];

  window.fetch = (url) => {
    const r = fixtureFor(url);
    pedidos.push(r.ruta);

    if (!r.encontrado) {
      // Externas (Binance para las velas) no cuentan: no son nuestras rutas.
      const externa = /^https?:\/\//.test(String(url))
        && !String(url).startsWith('http://localhost');
      if (!externa) {
        sinFixture.push(r.fixtureFaltante
          ? `${r.ruta} (falta el archivo ${r.fixtureFaltante})`
          : r.ruta);
      }
      return Promise.resolve({
        ok: false, status: 404,
        headers: { get: (h) => (h.toLowerCase() === 'content-type'
          ? 'application/json' : null) },
        json: () => Promise.resolve({}),
        text: () => Promise.resolve('{}'),
      });
    }

    // Se sirve con el content-type real y el body sin parsear: `json()` hace
    // el JSON.parse de verdad, así que un fixture que no sea JSON válido
    // rompe la página igual que lo haría en producción.
    return Promise.resolve({
      ok: true,
      status: 200,
      headers: { get: (h) => (h.toLowerCase() === 'content-type'
        ? 'application/json' : null) },
      json: () => Promise.resolve(JSON.parse(r.body)),
      text: () => Promise.resolve(r.body),
    });
  };

  try {
    window.eval(code);
  } catch (e) {
    errors.push(`throw al ejecutar: ${e.message}`);
  }

  // React monta async y los fetch resuelven en microtasks posteriores.
  await new Promise((r) => setTimeout(r, 1200));

  // Pestañas que se eligen por estado (no por hash), como las del Journal: se hace clic en el botón con ese texto y se espera a
  // que aparezca `debeContener`. Sin esto la pestaña no se monta nunca y un error en ella no aparece hasta que alguien hace clic.
  if (clic) {
    const boton = [...window.document.querySelectorAll('button')].find((b) => b.textContent.trim() === clic);
    if (!boton) errors.push(`no se encontró el botón "${clic}"`);
    else {
      boton.click();
      await new Promise((r) => setTimeout(r, 500));
    }
  }

  const rootHtml = window.document.getElementById('root')?.innerHTML ?? '';
  const loop = errors.filter((e) => /Maximum update depth|Too many re-renders|infinite/i.test(e));
  dom.window.close(); // sin esto quedan timers vivos y node no termina

  // Las alertas viven en el header, que monta AppShell: si no aparecen en
  // ninguna página, el feed se rompió sin que nada más lo note.
  const hasAlerts = /Señales activas/.test(rootHtml);

  // Un console.error no declarado también falla la página. Antes se imprimían
  // los errores pero el test pasaba igual: eso convierte el reporte en algo
  // que nadie lee.
  const unicosSinFixture = [...new Set(sinFixture)];
  const ok = rootHtml.length >= 200
    && (!debeContener || rootHtml.includes(debeContener))
    && loop.length === 0
    && unicosSinFixture.length === 0
    && errors.length === 0;

  console.log(
    `${ok ? 'OK   ' : 'FALLA'} ${label.padEnd(24)} root=${String(rootHtml.length).padStart(6)} chars` +
      `  json=${pedidos.length}  alertas=${hasAlerts ? 'sí' : 'no'}`
  );
  if (unicosSinFixture.length) {
    console.log('       ↳ pidió rutas no declaradas (¿ruta relativa?):');
    unicosSinFixture.forEach((u) => console.log(`         · ${u}`));
  }
  if (errors.length) errors.slice(0, 5).forEach((e) => console.log(`       ↳ ${e.slice(0, 200)}`));
  return ok;
}

let failed = false;
for (const page of PAGES) {
  if (!(await testPage(page))) failed = true;
}
console.log(failed ? '\nHAY FALLAS' : '\nTodas las páginas montan');
process.exit(failed ? 1 : 0);
