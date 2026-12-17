import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

/**
 * En producción nginx sirve /api/liq-levels.json haciendo alias al archivo que
 * escribe el collector en la VM. En desarrollo no existe ese archivo, así que:
 *
 *   - Si VITE_API_TARGET está seteado (ej. http://openclaw-vm2), se proxea ahí
 *     y trabajás contra los datos reales de la VM.
 *   - Si no, se sirve el snapshot de dev-data/ para poder trabajar offline.
 *
 * El snapshot vive fuera de public/ a propósito: si estuviera en public/ se
 * copiaría a dist/ y en producción taparía al archivo real de nginx.
 */
function serveDevDataFile(server, urlPath, fileName, hint) {
  server.middlewares.use(urlPath, (_req, res) => {
    const file = path.resolve(import.meta.dirname, 'dev-data', fileName);
    if (!fs.existsSync(file)) {
      // paper-trades.json en particular es normal que falte (es opcional,
      // signal_tracker.py todavía no corrió) — 404 silencioso, no ruidoso.
      res.statusCode = 404;
      res.setHeader('Content-Type', 'application/json');
      res.end(JSON.stringify({ error: `Falta web/dev-data/${fileName}. ${hint}` }));
      return;
    }
    res.setHeader('Content-Type', 'application/json');
    res.end(fs.readFileSync(file));
  });
}

function devApi() {
  return {
    name: 'dev-api',
    apply: 'serve',
    configureServer(server) {
      serveDevDataFile(server, '/api/liq-levels.json', 'liq-levels.json', 'Generalo con: python collector.py');
      serveDevDataFile(server, '/api/liq-heatmap.json', 'liq-heatmap.json', 'Generalo con: python liq_heatmap.py');
      // Cuadros del replay intradía generados en esta máquina (qa/replay_intradia.py -> replay_frames/<SIM>/). En producción los sirve nginx desde la VM.
      server.middlewares.use((req, res, next) => {
        const m = /^\/api\/replay\/([A-Za-z0-9]+)\/(indice\.json|\d{8}T\d{4}Z\.json\.gz)$/.exec((req.url || '').split('?')[0]);
        if (!m) return next();
        const file = path.resolve(import.meta.dirname, '..', 'replay_frames', m[1], m[2]);
        if (!fs.existsSync(file)) { res.statusCode = 404; res.setHeader('Content-Type', 'application/json'); res.end('{"error":"sin cuadro"}'); return; }
        res.setHeader('Content-Type', m[2].endsWith('.gz') ? 'application/gzip' : 'application/json');
        res.end(fs.readFileSync(file));
      });
      serveDevDataFile(server, '/api/macro-contexto.json', 'macro-contexto.json', 'Generalo con: python contexto_macro.py (o copialo de la VM)');
      serveDevDataFile(server, '/api/capitalizaciones.json', 'capitalizaciones.json', 'Ejemplo de desarrollo; el real lo escribe la VM');
      serveDevDataFile(server, '/api/rescates.json', 'rescates.json', 'Ejemplo de desarrollo; el real lo escribe la VM');
      serveDevDataFile(server, '/api/otros-bots.json', 'otros-bots.json', 'Ejemplo de desarrollo; el real lo escribe otros_bots.py en la VM');
      serveDevDataFile(server, '/api/bot-status.json', 'bot-status.json', 'Ejemplo de desarrollo; el real lo escribe el bot en la VM');
      serveDevDataFile(server, '/api/bot-vivo.json', 'bot-status.json', 'Ejemplo de desarrollo: generado_at viejo, asi que el panel lo ignora y muestra lo del ciclo');
      serveDevDataFile(server, '/api/bot-real-status.json', 'bot-status.json', 'Ejemplo de desarrollo (el mismo del bot demo); el real lo escribe la instancia real en la VM');
      serveDevDataFile(server, '/api/bot-real-vivo.json', 'bot-status.json', 'Ejemplo de desarrollo: generado_at viejo, asi que el panel lo ignora y muestra lo del ciclo');
      serveDevDataFile(server, '/api/treasury-drain.json', 'treasury-drain.json', 'Generalo con: python treasury_drain.py (o copialo de la VM)');
      serveDevDataFile(server, '/api/analisis-macro.json', 'analisis-macro.json', 'Ejemplo de desarrollo; el real lo escribe analisis_macro_mensual.py en la VM');
      serveDevDataFile(server, '/api/analisis-macro-semanal.json', 'analisis-macro-semanal.json', 'Ejemplo de desarrollo; el real lo escribe analisis_macro_semanal.py en la VM');
      serveDevDataFile(server, '/api/brief-diario.json', 'brief-diario.json', 'Ejemplo de desarrollo (datos de muestra); el real lo escribe brief_diario.py en la VM');
      // Mapa denso por símbolo. En producción lo resuelve un location regex de
      // nginx; acá hace falta un middleware porque el nombre es variable.
      server.middlewares.use((req, res, next) => {
        const m = /^\/api\/liq-heatmap-([A-Za-z0-9]+)\.json$/.exec((req.url || '').split('?')[0]);
        if (!m) return next();
        const file = path.resolve(import.meta.dirname, 'dev-data', `liq-heatmap-${m[1]}.json`);
        if (!fs.existsSync(file)) {
          res.statusCode = 404;
          res.setHeader('Content-Type', 'application/json');
          res.end(JSON.stringify({ error: `Falta web/dev-data/liq-heatmap-${m[1]}.json. Generalo con: python liq_heatmap.py` }));
          return;
        }
        res.setHeader('Content-Type', 'application/json');
        res.end(fs.readFileSync(file));
      });
      // Velas por símbolo e intervalo. En producción las escribe la VM; acá, si
      // existe el caché de investigación (investigacion/cache/<SIM>_<int>.json,
      // velas reales hasta hace pocos días), se sirve ese —convertido al formato
      // de klines de Binance, últimas 1000— para que el gráfico calce con el mapa
      // de hoy. Si no hay, se cae al snapshot de dev-data/ (puede ser viejo).
      server.middlewares.use((req, res, next) => {
        const m = /^\/api\/velas-([A-Za-z0-9]+)-(\w+)\.json$/.exec((req.url || '').split('?')[0]);
        if (!m) return next();
        const [, sim, intervalo] = m;
        const cache = path.resolve(import.meta.dirname, '..', 'investigacion', 'cache', `${sim}_${intervalo}.json`);
        const snapshot = path.resolve(import.meta.dirname, 'dev-data', `velas-${sim}-${intervalo}.json`);
        res.setHeader('Content-Type', 'application/json');
        if (fs.existsSync(cache)) {
          const filas = JSON.parse(fs.readFileSync(cache, 'utf8')).slice(-1000)
            .map((k) => [Math.round(k[0] * 1000), String(k[1]), String(k[2]), String(k[3]), String(k[4]), String(k[5])]);
          res.end(JSON.stringify(filas));
        } else if (fs.existsSync(snapshot)) {
          res.end(fs.readFileSync(snapshot));
        } else {
          res.statusCode = 404;
          res.end(JSON.stringify({ error: `Sin velas para ${sim} ${intervalo}` }));
        }
      });
      // Mapa por eventos por símbolo (y el de prueba del mapa largo, <SIM>LARGO,
      // que genera mapa_largo_generar.py). Sin esto el dev devolvía el index.html
      // con 200 y el gráfico decía "no tiene mapa por eventos".
      server.middlewares.use((req, res, next) => {
        const m = /^\/api\/liq-eventos-([A-Za-z0-9]+)\.json$/.exec((req.url || '').split('?')[0]);
        if (!m) return next();
        const file = path.resolve(import.meta.dirname, 'dev-data', `liq-eventos-${m[1]}.json`);
        res.setHeader('Content-Type', 'application/json');
        if (!fs.existsSync(file)) {
          res.statusCode = 404;
          res.end(JSON.stringify({ error: `Falta web/dev-data/liq-eventos-${m[1]}.json` }));
          return;
        }
        res.end(fs.readFileSync(file));
      });
      serveDevDataFile(server, '/api/paper-trades.json', 'paper-trades.json', 'Generalo con: python signal_tracker.py');
      serveDevDataFile(server, '/whales/whale_state.json', 'whale_state.json', 'Copialo de la VM: scp openclaw-vm2:/home/ubuntu/liq-collector/whale_state.json web/dev-data/');
      serveDevDataFile(server, '/informe/data.json', 'informe-data.json', 'Copialo de la VM: curl http://172.29.28.8/informe/data.json -o web/dev-data/informe-data.json');
      serveDevDataFile(server, '/cycle/data.json', 'cycle-data.json', 'Copialo de la VM: curl http://172.29.28.8/cycle/data.json -o web/dev-data/cycle-data.json');
      // Las páginas nuevas (/contexto/) leen estas rutas bajo /api/.
      serveDevDataFile(server, '/api/informe.json', 'informe-data.json', 'Copialo de la VM: curl http://172.29.28.8/informe/data.json -o web/dev-data/informe-data.json');
      serveDevDataFile(server, '/api/ciclo.json', 'cycle-data.json', 'Copialo de la VM: curl http://172.29.28.8/cycle/data.json -o web/dev-data/cycle-data.json');
      // El servicio de Hyperliquid corre en su propio contenedor; en producción
      // nginx proxea /api/hl/* a 127.0.0.1:8088. Acá se sirve un snapshot.
      serveDevDataFile(server, '/api/hl/forward-returns', 'hl-forward-returns.json', 'Copialo de la VM: curl http://127.0.0.1:8088/api/forward-returns');
      serveDevDataFile(server, '/api/hl/health', 'hl-health.json', 'Copialo de la VM: curl http://127.0.0.1:8088/api/health');
      // Simulador de paper trading (hyperliquid-paper-trader), mismo patrón,
      // proxeado en producción como /api/hlpaper/* a 127.0.0.1:8089.
      serveDevDataFile(server, '/api/hlpaper/summary', 'hlpaper-summary.json', 'Copialo de la VM: curl http://127.0.0.1:8089/api/summary');
      serveDevDataFile(server, '/api/hlpaper/positions', 'hlpaper-positions.json', 'Copialo de la VM: curl http://127.0.0.1:8089/api/positions');
      serveDevDataFile(server, '/api/hlpaper/significance', 'hlpaper-significance.json', 'Copialo de la VM: curl http://127.0.0.1:8089/api/significance');
      // hyperliquid-whale-tracker corre en su propio contenedor Docker
      // aislado; en producción nginx proxea /api/hlwhale/* a 127.0.0.1:8090/api/*.
      serveDevDataFile(server, '/api/hlwhale/muestra-posiciones', 'hlwhale-muestra-posiciones.json', 'Copialo de la VM: curl http://127.0.0.1:8090/api/muestra-posiciones');
      serveDevDataFile(server, '/api/hlwhale/health', 'hlwhale-health.json', 'Copialo de la VM: curl http://127.0.0.1:8090/api/health');
      serveDevDataFile(server, '/api/hlwhale/wallets', 'hlwhale-wallets.json', 'Copialo de la VM: curl http://127.0.0.1:8090/api/wallets');
      serveDevDataFile(server, '/api/hlwhale/alerts', 'hlwhale-alerts.json', 'Copialo de la VM: curl http://127.0.0.1:8090/api/alerts');
      serveDevDataFile(server, '/api/hlwhale/fills', 'hlwhale-fills.json', 'Copialo de la VM: curl http://127.0.0.1:8090/api/fills');
      serveDevDataFile(server, '/api/hlwhale/consensus', 'hlwhale-consensus.json', 'Copialo de la VM: curl http://127.0.0.1:8090/api/consensus');
      serveDevDataFile(server, '/api/hlwhale/positions', 'hlwhale-positions.json', 'Copialo de la VM: curl http://127.0.0.1:8090/api/positions');
      serveDevDataFile(server, '/api/hlwhale/ranking', 'hlwhale-ranking.json', 'Copialo de la VM: curl http://127.0.0.1:8090/api/ranking');
      // trading-journal, mismo patrón: en producción nginx proxea
      // /api/journal/* a 127.0.0.1:8091/api/*.
      serveDevDataFile(server, '/api/journal/health', 'journal-health.json', 'Copialo de la VM: curl http://127.0.0.1:8091/api/health');
      serveDevDataFile(server, '/api/journal/summary', 'journal-summary.json', 'Copialo de la VM: curl http://127.0.0.1:8091/api/summary');
      serveDevDataFile(server, '/api/journal/trades', 'journal-trades.json', 'Copialo de la VM: curl http://127.0.0.1:8091/api/trades');
      serveDevDataFile(server, '/api/journal/filters', 'journal-filters.json', 'Copialo de la VM: curl http://127.0.0.1:8091/api/filters');
    },
  };
}

export default defineConfig(() => {
  const target = process.env.VITE_API_TARGET;

  return {
    plugins: [react(), tailwindcss(), ...(target ? [] : [devApi()])],
    server: {
      port: 5173,
      proxy: target ? { '/api': { target, changeOrigin: true } } : undefined,
    },
    build: {
      outDir: 'dist',
      /**
       * Multi-page: cada sección conserva su propia URL (nginx la sirve como
       * archivo estático, igual que antes) pero comparte design system,
       * componentes y chunks con el resto. Se eligió esto en vez de un router
       * SPA para no tener que cambiar la config de nginx ni romper links ya
       * existentes; el sidebar navega con <a> normales.
       *
       * Cada entry nuevo va acá y su HTML vive en web/<sección>/index.html,
       * para que el build lo emita en dist/<sección>/index.html y se pueda
       * deployar sobre la carpeta que ya existe en la VM.
       */
      rollupOptions: {
        input: {
          main: fileURLToPath(new URL('./index.html', import.meta.url)),
          journal: fileURLToPath(new URL('./journal/index.html', import.meta.url)),
          // Repetición (replay) del mapa de largo plazo 1D: cómo estaba el mapa al cierre de cada día.
          repeticion: fileURLToPath(new URL('./repeticion/index.html', import.meta.url)),
          // Mapa avanzado: Mapa Simple completo (rango arbitrario, exportar) y mapa de calor con controles persistentes.
          'mapa-avanzado': fileURLToPath(new URL('./mapa-avanzado/index.html', import.meta.url)),
          // Mapa Pro: el mismo mapa por eventos dibujado con ECharts (prueba, página aparte).
          'mapa-pro': fileURLToPath(new URL('./mapa-pro/index.html', import.meta.url)),
          // Páginas fusionadas: /whales/ + /whale-tracker/ -> /smart-money/,
          // /cycle/ + /informe/ -> /contexto/. Las viejas siguen existiendo
          // como redirect (ver nginx) para no romper links guardados.
          'smart-money': fileURLToPath(new URL('./smart-money/index.html', import.meta.url)),
          contexto: fileURLToPath(new URL('./contexto/index.html', import.meta.url)),
          // Estado del LIQ-Bot. Página de sólo lectura: no tiene controles
          // para frenar ni reanudar, eso se hace desde la VM a propósito.
          bot: fileURLToPath(new URL('./bot/index.html', import.meta.url)),
          // Instancia paralela del bot con la cuenta real (misma página, otro estado).
          'bot-real': fileURLToPath(new URL('./bot-real/index.html', import.meta.url)),
          // Sombras y experimentos preregistrados (antes una pestaña de /bot/).
          investigacion: fileURLToPath(new URL('./investigacion/index.html', import.meta.url)),
          // Brief matinal: el reporte diario (noticias, calendario, tablero, oportunidades condicionales). Lo escribe brief_diario.py.
          brief: fileURLToPath(new URL('./brief/index.html', import.meta.url)),
        },
      },
    },
  };
});
