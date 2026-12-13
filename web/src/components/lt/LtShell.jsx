import { useEffect, useState } from 'react';
import { fijarMovimientoReducido, movimientoDelSistema, movimientoReducido } from '../../lib/graficos/movimiento.js';
import { useMarketStore } from '../../store/marketStore.js';
import { useDashboardFeed } from '../../hooks/useDashboardFeed.js';
import { MODULES } from '../shell/Sidebar.jsx';
import LtIcon from './LtIcon.jsx';

/**
 * Marco del diseño nuevo (barra lateral + barra superior con cinta de precio + señales activas).
 *
 * Convive con `AppShell`, que sigue siendo el marco de las páginas que todavía no migraron (entre ellas el mapa de
 * liquidaciones). Hace lo mismo que AppShell —misma navegación, mismo feed, mismas alertas—, sólo cambia cómo se ve.
 * Estilos en `src/lt/lt.css`, que cada página migrada importa en su entrada: así las demás no lo cargan ni lo notan.
 */
const ICONOS = {
  '/': 'waves',
  '/brief/': 'sun',
  '/contexto/': 'link',
  '/smart-money/': 'coins',
  '/journal/': 'target',
  '/repeticion/': 'clock',
  '/mapa-avanzado/': 'waves',
  '/mapa-pro/': 'layers',
  '/bot/': 'bot',
  '/bot-real/': 'bot',
  '/investigacion/': 'flask',
};

// Páginas con letra de lectura más grande (ver bloque "lt-leer" en lt.css).
const PAGINAS_LEER = ['/bot/', '/bot-real/', '/smart-money/', '/journal/', '/investigacion/', '/brief/', '/repeticion/'];
// Mapas: sólo los controles HTML de afuera del dibujo (botones, desplegables, tablas); ver "lt-leer-ctl" en lt.css.
const PAGINAS_LEER_CTL = ['/mapa-avanzado/', '/mapa-pro/'];

const fmtUsd = (n, d = 0) =>
  n == null ? '—' : n.toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });

export default function LtShell({ title, activeHref, children, wide = false }) {
  useDashboardFeed();
  const [abierto, setAbierto] = useState(false);
  // Menú lateral contraído a un riel de iconos (sólo escritorio): deja el ancho para el mapa. Se recuerda entre visitas.
  const [riel, setRiel] = useState(() => { try { return window.localStorage.getItem('lt.sidebar.riel') === '1'; } catch { return false; } });
  // Interruptor de movimiento de los gráficos (no afecta al mapa): se recuerda entre visitas y se aplica a <html> al cargar.
  const sistemaReduce = movimientoDelSistema();
  const [reducido, setReducido] = useState(() => movimientoReducido());
  useEffect(() => { document.documentElement.classList.toggle('lt-sin-movimiento', reducido); }, [reducido]);
  const alternarMovimiento = () => { const n = !reducido; fijarMovimientoReducido(n); setReducido(n); };
  const alternarRiel = () => setRiel((v) => { const n = !v; try { window.localStorage.setItem('lt.sidebar.riel', n ? '1' : '0'); } catch { /* sin almacenamiento sigue andando */ } return n; });

  return (
    <div className={`lt-app lt-shell${riel ? ' lt-shell--riel' : ''}`}>
      <aside className={`lt-sidebar${abierto ? ' is-open' : ''}`}>
        <div className="lt-sidebar__brand">
          <a className="lt-brand" href="/">
            <span className="lt-brand__mark">LT</span>LIQ-TERMINAL
          </a>
        </div>
        <nav className="lt-sidenav" aria-label="Secciones">
          {MODULES.map((m) => (
            <div key={m.id} className="lt-sidenav__group">
              <span className="lt-sidenav__label">{m.label}</span>
              {m.items.map((it) => (
                <a
                  key={it.href}
                  className="lt-sidenav__link"
                  href={it.href}
                  aria-current={it.href === activeHref ? 'page' : undefined}
                  title={it.label}
                >
                  <LtIcon name={ICONOS[it.href]} />
                  {it.label}
                </a>
              ))}
            </div>
          ))}
        </nav>
      </aside>
      {abierto && <div className="lt-scrim" onClick={() => setAbierto(false)} aria-hidden="true" />}

      <div className="lt-main">
        <header className="lt-topbar lt-topbar--app">
          <div className="lt-topbar__inner">
            <button
              className="lt-btn lt-btn--ghost lt-btn--icon lt-menu-btn"
              type="button"
              aria-label={abierto ? 'Cerrar menú' : 'Abrir menú'}
              aria-expanded={abierto}
              onClick={() => setAbierto((v) => !v)}
            >
              <LtIcon name="menu" />
            </button>
            <button
              className="lt-btn lt-btn--ghost lt-btn--icon lt-colapsar-btn"
              type="button"
              aria-label={riel ? 'Expandir el menú' : 'Contraer el menú'}
              aria-pressed={riel}
              title={riel ? 'Expandir el menú' : 'Contraer el menú (más ancho para el mapa)'}
              onClick={alternarRiel}
              data-testid="lt-colapsar-menu"
            >
              <LtIcon name="menu" />
            </button>
            <h1 className="lt-topbar__title">{title}</h1>
            <Cinta />
            <button
              className="lt-btn lt-btn--ghost"
              type="button"
              aria-pressed={!reducido}
              disabled={sistemaReduce}
              title={sistemaReduce ? 'Tu sistema ya pide menos movimiento' : reducido ? 'Activar las animaciones de los gráficos' : 'Desactivar las animaciones de los gráficos'}
              onClick={alternarMovimiento}
              data-testid="lt-movimiento"
            >
              <span className="lt-motion-largo">Animaciones: {reducido || sistemaReduce ? 'desactivadas' : 'activadas'}</span>
              <span className="lt-motion-corto" aria-hidden="true">Anim. {reducido || sistemaReduce ? 'off' : 'on'}</span>
            </button>
          </div>
        </header>
        <Senales />
        <main className={`lt-content${wide ? ' lt-content--wide' : ''}${PAGINAS_LEER.includes(activeHref) ? ' lt-leer' : ''}${PAGINAS_LEER_CTL.includes(activeHref) ? ' lt-leer-ctl' : ''}`}>{children}</main>
      </div>
    </div>
  );
}

/** Cinta de mercado. Cada campo se suscribe a UN valor del store (el precio cambia varias veces por segundo). */
function Cinta() {
  const price = useMarketStore((s) => s.price);
  const tick = useMarketStore((s) => s.tick);
  const chg = useMarketStore((s) => s.chg24h);
  const vol = useMarketStore((s) => s.volume24h);
  const dom = useMarketStore((s) => s.dominance);
  const conexion = useMarketStore((s) => s.connection);

  const colorPrecio = tick > 0 ? 'lt-pos' : tick < 0 ? 'lt-neg' : '';
  const colorChg = chg > 0 ? 'lt-pos' : chg < 0 ? 'lt-neg' : 'lt-muted';
  const flecha = chg > 0 ? '▲ ' : chg < 0 ? '▼ ' : '';
  const live =
    conexion === 'live'
      ? ['lt-live--ok', 'en vivo']
      : conexion === 'error' || conexion === 'closed' || conexion == null
        ? ['lt-live--down', conexion === 'error' ? 'error' : 'sin conexión']
        : ['lt-live--stale', conexion === 'reconnecting' ? 'reconectando' : 'conectando'];

  return (
    <div className="lt-ticker">
      <span className="lt-ticker__item">
        <span className="lt-ticker__label">BTC</span>
        <span className={`lt-ticker__price ${colorPrecio}`}>${fmtUsd(price)}</span>
      </span>
      <span className={`lt-ticker__item ${colorChg}`}>
        <span className="lt-ticker__label">24H</span>
        {chg == null ? '—' : `${flecha}${chg >= 0 ? '+' : ''}${chg.toFixed(2)}%`}
      </span>
      <span className="lt-ticker__item lt-ticker__item--opt">
        <span className="lt-ticker__label">VOL 24H</span>${vol != null ? fmtUsd(vol / 1e9, 1) : '—'}B
      </span>
      <span className="lt-ticker__item lt-ticker__item--opt">
        <span className="lt-ticker__label">DOM</span>
        {dom != null ? `${dom.toFixed(1)}%` : '—'}
      </span>
      <span className={`lt-live ${live[0]}`}>{live[1]}</span>
    </div>
  );
}

const TONO_CHIP = { bull: 'lt-chip--pos', bear: 'lt-chip--neg', warn: 'lt-chip--warn', info: 'lt-chip--accent' };

/** Señales activas del algoritmo. Si no hay, no ocupa lugar. */
function Senales() {
  const alertas = useMarketStore((s) => s.alerts);
  if (!alertas?.length) return null;
  return (
    <div className="lt-signals">
      <span className="lt-section-label">Señales activas</span>
      {alertas.map((a) => (
        <span key={a.id} style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
          <span className={`lt-chip ${TONO_CHIP[a.severity] || ''}`} title={a.detail || undefined}>● {a.title}</span>
          {a.detail && <span className="lt-signal-detalle">{a.detail}</span>}
        </span>
      ))}
    </div>
  );
}
