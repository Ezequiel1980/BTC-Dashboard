import { useEffect, useRef, useState } from 'react';
import MapaSimpleCompleto from './MapaSimpleCompleto.jsx';

/**
 * Mapa simple COMPLETO (rango arbitrario + exportar) debajo de los mapas de liquidaciones. Antes vivía en la página "Mapa avanzado" (/mapa-avanzado/#simple),
 * que se sacó del menú (2026-12-01, a pedido). Es vista sobre el mismo mapa por eventos del modelo: no recalcula nada. Sigue el símbolo elegido arriba.
 *
 * El archivo del mapa pesa ~10 MB y el mapa de arriba ya lo usa: esta sección NO lo pide hasta que se acerca a la pantalla (IntersectionObserver), para no
 * duplicar la descarga en cada carga de la página principal. Si el archivo no se puede leer, lo dice con una línea y no rompe la página.
 */
const POLL_MS = 5 * 60 * 1000;

export default function MapaSimpleAbajo({ symbol }) {
  const raiz = useRef(null);
  const [visible, setVisible] = useState(() => typeof IntersectionObserver === 'undefined');   // sin el API (o en el test de humo) se carga de una
  const [datos, setDatos] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    if (visible || !raiz.current) return undefined;
    const obs = new IntersectionObserver((es) => { if (es.some((e) => e.isIntersecting)) { setVisible(true); obs.disconnect(); } }, { rootMargin: '600px 0px' });
    obs.observe(raiz.current);
    return () => obs.disconnect();
  }, [visible]);

  useEffect(() => {
    if (!visible) return undefined;
    let vivo = true;
    setDatos(null);
    setError(null);
    const pedir = () => fetch(`/api/liq-eventos-${symbol}.json`, { cache: 'no-store' })
      .then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
      .then((j) => { if (vivo) { setDatos(j); setError(null); } })
      .catch((e) => { if (vivo) setError(`no se pudo leer el mapa de ${symbol}: ${e.message}`); });
    pedir();
    const id = window.setInterval(pedir, POLL_MS);
    return () => { vivo = false; window.clearInterval(id); };
  }, [symbol, visible]);

  return (
    <div className="mt-4" ref={raiz} data-testid="mapa-simple-abajo">
      {error && <p className="mb-2 text-sm text-dim">{error}</p>}
      {visible
        ? <MapaSimpleCompleto datos={datos} simbolo={symbol} />
        : <div className="h-40 rounded-lg border border-dashed border-line" aria-hidden="true" />}
    </div>
  );
}
