import { useEffect, useState } from 'react';
import LtShell from '../components/lt/LtShell.jsx';
import LtTabs from '../components/lt/LtTabs.jsx';
import { Card } from '../components/shell/AppShell.jsx';
import MapaSimpleCompleto from '../components/MapaSimpleCompleto.jsx';
import MapaPersonalizado, { SIMBOLOS } from '../components/MapaPersonalizado.jsx';
import { cargarUltima, guardarUltima } from '../lib/mapaAvanzado.js';

/**
 * Mapa avanzado: dos vistas del MISMO mapa por eventos que ya calcula el modelo, en una página aparte para no tocar el mapa principal.
 *  - Mapa simple completo: barras por precio, ventana de rango arbitraria y exportación.
 *  - Mapa de calor personalizable: controles de vista que se recuerdan y disposiciones guardadas.
 * Nada de acá cambia el modelo ni sus cifras: es vista.
 */
const PESTANAS = [
  { id: 'simple', label: 'Mapa simple', desc: 'barras por precio, rango y exportar' },
  { id: 'calor', label: 'Mapa de calor', desc: 'controles que se recuerdan' },
];
const POLL_MS = 5 * 60 * 1000;
const almacen = () => { try { return window.localStorage; } catch { return null; } };

export default function MapaAvanzadoPage() {
  const [modo, setModo] = useState(() => ((window.location.hash || '').replace('#', '') === 'calor' ? 'calor' : 'simple'));
  const [cfg, setCfg] = useState(() => cargarUltima(almacen()));
  const [datos, setDatos] = useState(null);
  const [error, setError] = useState(null);

  // la última configuración se recuerda sola (si el navegador no deja guardar, la página funciona igual)
  useEffect(() => { guardarUltima(almacen(), cfg); }, [cfg]);

  useEffect(() => {
    let vivo = true;
    setDatos(null);
    setError(null);
    const pedir = () => fetch(`/api/liq-eventos-${cfg.simbolo}.json`, { cache: 'no-store' })
      .then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
      .then((j) => { if (vivo) { setDatos(j); setError(null); } })
      .catch((e) => { if (vivo) setError(`no se pudo leer el mapa de ${cfg.simbolo}: ${e.message}`); });
    pedir();
    const id = window.setInterval(pedir, POLL_MS);
    return () => { vivo = false; window.clearInterval(id); };
  }, [cfg.simbolo]);

  const cambiarModo = (id) => {
    setModo(id);
    try { window.history.replaceState(null, '', `#${id}`); } catch { /* sin history, funciona igual */ }
  };

  return (
    <LtShell title="Mapa avanzado" activeHref="/mapa-avanzado/">
      <div style={{ display: 'flex', flexDirection: 'column', gap: 'var(--sp-4)' }}>
        <LtTabs tabs={PESTANAS} active={modo} onChange={cambiarModo} />
        <header className="lt-page__head">
          <div style={{ maxWidth: '86ch' }}>
            <h2 className="lt-page__title">Mapa avanzado</h2>
            <p className="lt-page__sub" style={{ lineHeight: 1.6 }}>
              El mismo mapa de liquidaciones por eventos que calcula el modelo, con más control sobre cómo mirarlo. Todo lo de acá es vista: no cambia el modelo ni sus cifras.
            </p>
          </div>
        </header>
        <Card>
          <label className="flex w-fit flex-col gap-1">
            <span className="text-[10px] uppercase tracking-wider text-faint">Símbolo</span>
            <select value={cfg.simbolo} onChange={(e) => setCfg((c) => ({ ...c, simbolo: e.target.value }))} className="rounded border border-line bg-surface-2 px-2 py-1.5 text-xs text-gray-200">
              {SIMBOLOS.map((s) => <option key={s} value={s}>{s.replace('USDT', '')}</option>)}
            </select>
          </label>
        </Card>
        {error && <Card><p className="text-sm text-bear">{error}</p></Card>}
        {modo === 'calor' ? <MapaPersonalizado datos={datos} cfg={cfg} setCfg={setCfg} /> : <MapaSimpleCompleto datos={datos} simbolo={cfg.simbolo} />}
      </div>
    </LtShell>
  );
}
