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
 * Uso: node smoke-test.mjs
 */
import { existsSync, readFileSync } from 'node:fs';
import { JSDOM, VirtualConsole } from 'jsdom';
import { build } from 'vite';
import react from '@vitejs/plugin-react';

/**
 * Páginas a probar. Los fixtures son POR PÁGINA y no globales a propósito:
 * /informe/ y /cycle/ piden las dos el mismo path relativo ('data.json'), así
 * que un mapa global le serviría a Cycle los datos del Informe y el test
 * pasaría probando algo que no es.
 */
const PAGES = [
  { entry: 'src/main.jsx', label: 'Mapa de liquidaciones', fixtures: {
      '/api/liq-levels.json': 'dev-data/liq-levels.json',
      '/api/liq-heatmap.json': 'dev-data/liq-heatmap.json',
      '/api/liq-heatmap-index.json': 'dev-data/liq-heatmap-index.json',
      '/api/liq-heatmap-BTCUSDT.json': 'dev-data/liq-heatmap-BTCUSDT.json',
      '/informe/data.json': 'dev-data/informe-data.json',
      '/cycle/data.json': 'dev-data/cycle-data.json',
      'paper-trades.json': 'dev-data/paper-trades.json',
      'liq-levels.json': 'dev-data/liq-levels.json',
    } },
  { entry: 'src/main-journal.jsx', label: 'Trading Journal', fixtures: {
      '/api/liq-levels.json': 'dev-data/liq-levels.json',
      '/informe/data.json': 'dev-data/informe-data.json',
      '/cycle/data.json': 'dev-data/cycle-data.json',
      '/api/journal/health': 'dev-data/journal-health.json',
      '/api/journal/summary': 'dev-data/journal-summary.json',
      '/api/journal/trades': 'dev-data/journal-trades.json',
      '/api/journal/filters': 'dev-data/journal-filters.json',
    } },
  { entry: 'src/main-smart-money.jsx', label: 'Smart Money', fixtures: {
      '/api/liq-levels.json': 'dev-data/liq-levels.json',
      '/informe/data.json': 'dev-data/informe-data.json',
      '/cycle/data.json': 'dev-data/cycle-data.json',
      'whale_state.json': 'dev-data/whale_state.json',
      '/api/hlwhale/health': 'dev-data/hlwhale-health.json',
      '/api/hlwhale/wallets': 'dev-data/hlwhale-wallets.json',
      '/api/hlwhale/alerts': 'dev-data/hlwhale-alerts.json',
      '/api/hlwhale/fills': 'dev-data/hlwhale-fills.json',
      '/api/hlwhale/consensus': 'dev-data/hlwhale-consensus.json',
    } },
  { entry: 'src/main-contexto.jsx', label: 'Contexto', fixtures: {
      '/api/liq-levels.json': 'dev-data/liq-levels.json',
      '/informe/data.json': 'dev-data/informe-data.json',
      '/cycle/data.json': 'dev-data/cycle-data.json',
      'data.json': 'dev-data/informe-data.json',
    } },
  { entry: 'src/main-whales.jsx', label: 'Ballenas', fixtures: {
      '/api/liq-levels.json': 'dev-data/liq-levels.json',
      '/informe/data.json': 'dev-data/informe-data.json',
      '/cycle/data.json': 'dev-data/cycle-data.json',
      'whale_state.json': 'dev-data/whale_state.json',
    } },
  { entry: 'src/main-informe.jsx', label: 'Informe diario', fixtures: {
      '/api/liq-levels.json': 'dev-data/liq-levels.json',
      '/informe/data.json': 'dev-data/informe-data.json',
      '/cycle/data.json': 'dev-data/cycle-data.json',
      'data.json': 'dev-data/informe-data.json',
    } },
  { entry: 'src/main-cycle.jsx', label: 'BTC Cycle', fixtures: {
      '/api/liq-levels.json': 'dev-data/liq-levels.json',
      '/informe/data.json': 'dev-data/informe-data.json',
      '/cycle/data.json': 'dev-data/cycle-data.json',
      'data.json': 'dev-data/cycle-data.json',
    } },
  // El fixture de quant va POBLADO, no vacío: el estado vacío es el camino
  // trivial y no ejercita el render de la tabla ni los tres estados de celda,
  // que es justo donde se puede romper.
  { entry: 'src/main-quant.jsx', label: 'Quant · Forward', fixtures: {
      '/api/liq-levels.json': 'dev-data/liq-levels.json',
      '/informe/data.json': 'dev-data/informe-data.json',
      '/cycle/data.json': 'dev-data/cycle-data.json',
      '/api/hl/forward-returns': 'dev-data/hl-forward-returns.json',
      '/api/hl/health': 'dev-data/hl-health.json',
      '/api/hlpaper/summary': 'dev-data/hlpaper-summary.json',
      '/api/hlpaper/positions': 'dev-data/hlpaper-positions.json',
      // Los dos bloques del fixture traen veredictos DISTINTOS
      // (sin_evidencia / sin_muestra) para que el render de ambos estados se
      // ejercite, no sólo el camino feliz.
      '/api/hlpaper/significance': 'dev-data/hlpaper-significance.json',
    } },
  { entry: 'src/main-whale-tracker.jsx', label: 'Whale Tracker', fixtures: {
      '/api/liq-levels.json': 'dev-data/liq-levels.json',
      '/informe/data.json': 'dev-data/informe-data.json',
      '/cycle/data.json': 'dev-data/cycle-data.json',
      '/api/hlwhale/health': 'dev-data/hlwhale-health.json',
      '/api/hlwhale/wallets': 'dev-data/hlwhale-wallets.json',
      '/api/hlwhale/alerts': 'dev-data/hlwhale-alerts.json',
      '/api/hlwhale/fills': 'dev-data/hlwhale-fills.json',
      '/api/hlwhale/consensus': 'dev-data/hlwhale-consensus.json',
    } },
];

/**
 * Ordena por needle más largo primero: '/informe/data.json' tiene que ganarle
 * a 'data.json', si no el feed de alertas (que pide rutas absolutas) recibe
 * el fixture de la página relativa y se prueba algo que no es.
 */
function makeFixtureLookup(fixtures) {
  const entries = Object.entries(fixtures).sort((a, b) => b[0].length - a[0].length);
  return (url) => {
    for (const [needle, file] of entries) {
      if (String(url).includes(needle) && existsSync(file)) return readFileSync(file, 'utf8');
    }
    return null;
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

async function testPage({ entry, label, fixtures }) {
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
    url: 'http://localhost/',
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
  });
  window.matchMedia = () => ({
    matches: false, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {},
  });
  window.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} };
  window.fetch = (url) => {
    const body = fixtureFor(url);
    return body
      ? Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(JSON.parse(body)) })
      : Promise.resolve({ ok: false, status: 404, json: () => Promise.resolve({}) });
  };

  try {
    window.eval(code);
  } catch (e) {
    errors.push(`throw al ejecutar: ${e.message}`);
  }

  // React monta async y los fetch resuelven en microtasks posteriores.
  await new Promise((r) => setTimeout(r, 1200));

  const rootHtml = window.document.getElementById('root')?.innerHTML ?? '';
  const loop = errors.filter((e) => /Maximum update depth|Too many re-renders|infinite/i.test(e));
  dom.window.close(); // sin esto quedan timers vivos y node no termina

  // Las alertas viven en el header, que monta AppShell: si no aparecen en
  // ninguna página, el feed se rompió sin que nada más lo note.
  const hasAlerts = /Señales activas/.test(rootHtml);

  const ok = rootHtml.length >= 200 && loop.length === 0;
  console.log(
    `${ok ? 'OK   ' : 'FALLA'} ${label.padEnd(24)} root=${String(rootHtml.length).padStart(6)} chars` +
      `  alertas=${hasAlerts ? 'sí' : 'no'}`
  );
  if (errors.length) errors.slice(0, 5).forEach((e) => console.log(`       ↳ ${e.slice(0, 200)}`));
  return ok;
}

let failed = false;
for (const page of PAGES) {
  if (!(await testPage(page))) failed = true;
}
console.log(failed ? '\nHAY FALLAS' : '\nTodas las páginas montan');
process.exit(failed ? 1 : 0);
