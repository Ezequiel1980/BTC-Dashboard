import { useEffect, useState } from 'react';

/**
 * BotonReanudar — levanta el kill switch del LIQ-Bot desde el panel.
 *
 * Reanudar es la decisión de una persona (ver execution/kill_switch.py): el freno dice que algo que
 * el bot creía no era cierto. Por eso el botón:
 *   - pide confirmar, expresamente, que se revisó la cuenta en Bybit;
 *   - pide el token del panel (archivo ~/liq-bot/panel_token en la VM) SALVO que el servidor diga que no hace falta:
 *     desde la red propia y con el bot en DEMO no se pide (el servidor decide, no este componente);
 *   - NO levanta el freno a ciegas: el servidor verifica en vivo que Bybit y el bot coinciden y que no hay
 *     posiciones sin stop. Si algo falla, devuelve la lista de problemas y el freno sigue puesto.
 *
 * Después de reanudar, el ciclo siguiente revalida las siete condiciones: si la que lo disparó sigue
 * presente, vuelve a frenar.
 */

const CLAVE = 'liq_panel_token';

const leer = () => { try { return localStorage.getItem(CLAVE) || ''; } catch { return ''; } };
const guardar = (v) => { try { if (v) localStorage.setItem(CLAVE, v); else localStorage.removeItem(CLAVE); } catch { /* sin storage */ } };

export default function BotonReanudar() {
  const [abierto, setAbierto] = useState(false);
  const [token, setToken] = useState(leer);
  const [recordar, setRecordar] = useState(() => !!leer());
  const [reviso, setReviso] = useState(false);
  const [estado, setEstado] = useState(null);
  // null = todavía no se sabe: se trata como "hace falta" (falla cerrado).
  const [requiereToken, setRequiereToken] = useState(null);

  useEffect(() => {
    if (!abierto) return;
    let vivo = true;
    fetch('/api/bot-control/salud', { cache: 'no-store' })
      .then((r) => (r.ok ? r.json() : null))
      .then((j) => { if (vivo) setRequiereToken(j ? j.requiere_token !== false : true); })
      .catch(() => { if (vivo) setRequiereToken(true); });
    return () => { vivo = false; };
  }, [abierto]);

  const enviar = async () => {
    setEstado({ tipo: 'enviando' });
    try {
      const r = await fetch('/api/bot-control/reanudar', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-Panel-Token': token.trim() },
        body: JSON.stringify({ confirmo: true }),
      });
      let j = {};
      try { j = await r.json(); } catch { /* respuesta sin cuerpo */ }
      if (r.ok && j.ok) {
        guardar(recordar ? token.trim() : '');
        setEstado({ tipo: 'ok', mensaje: j.mensaje });
      } else if (r.status === 401) {
        setEstado({ tipo: 'error', mensaje: 'El token es incorrecto.' });
      } else if (r.status === 429) {
        setEstado({ tipo: 'error', mensaje: j.mensaje || 'Demasiados intentos. Probá en 10 minutos.' });
      } else {
        setEstado({ tipo: 'error', mensaje: j.mensaje || `No se pudo reanudar (HTTP ${r.status}).`, problemas: j.problemas });
      }
    } catch (e) {
      setEstado({ tipo: 'error', mensaje: `No se pudo contactar al servidor: ${e.message}` });
    }
  };

  if (estado?.tipo === 'ok') {
    return (
      <div className="mt-3 rounded border border-emerald-500/30 bg-emerald-500/10 p-3 text-sm text-emerald-200">
        <p className="font-medium">Bot reanudado</p>
        <p className="mt-1 text-xs text-emerald-100/80">{estado.mensaje}</p>
      </div>
    );
  }

  if (!abierto) {
    return (
      <button
        type="button"
        onClick={() => setAbierto(true)}
        className="mt-3 rounded border border-rose-400/40 bg-rose-500/20 px-3 py-1.5 text-sm font-medium text-rose-100 hover:bg-rose-500/30"
      >
        Reanudar el bot…
      </button>
    );
  }

  const hayQuePedirToken = requiereToken !== false;
  const puedeEnviar = reviso && (!hayQuePedirToken || token.trim().length >= 16) && estado?.tipo !== 'enviando';

  return (
    <div className="mt-3 rounded border border-white/15 bg-black/30 p-3 text-xs text-slate-300">
      <p className="mb-2 font-medium text-slate-100">Antes de reanudar</p>
      <p className="mb-2 leading-relaxed text-slate-400">
        El freno se disparó porque algo que el bot creía no era cierto. Al confirmar, el servidor
        compara Bybit contra el bot y verifica que toda posición tenga su stop: si algo no cuadra,
        <b> no reanuda</b> y te dice qué es. Si todo está en orden, el próximo ciclo revalida las
        condiciones y, si la que lo frenó sigue presente, vuelve a frenar.
      </p>

      <label className="mb-2 flex items-start gap-2">
        <input type="checkbox" checked={reviso} onChange={(e) => setReviso(e.target.checked)} className="mt-0.5" />
        <span>
          Revisé la cuenta en Bybit y no hay posiciones ni órdenes que no reconozca.
        </span>
      </label>

      {hayQuePedirToken ? (
        <>
          <label className="mb-1 block text-slate-400">Token del panel</label>
          <input
            type="password"
            autoComplete="off"
            value={token}
            onChange={(e) => setToken(e.target.value)}
            placeholder="el contenido de ~/liq-bot/panel_token"
            className="mb-2 w-full rounded border border-white/15 bg-black/40 px-2 py-1 font-mono text-xs text-slate-100"
          />
          <label className="mb-3 flex items-center gap-2 text-slate-500">
            <input type="checkbox" checked={recordar} onChange={(e) => setRecordar(e.target.checked)} />
            recordar el token en este navegador
          </label>
        </>
      ) : (
        <p className="mb-3 text-slate-500">
          No hace falta token: estás en tu red y el bot está en DEMO. Desde afuera de tu red, o con el bot en mainnet, se vuelve a pedir.
        </p>
      )}

      {estado?.tipo === 'error' && (
        <div className="mb-3 rounded border border-rose-500/30 bg-rose-500/10 p-2 text-rose-200">
          <p className="font-medium">{estado.mensaje}</p>
          {estado.problemas?.length > 0 && (
            <ul className="mt-1 list-disc space-y-0.5 pl-4 text-rose-100/80">
              {estado.problemas.map((p, i) => <li key={i}>{p}</li>)}
            </ul>
          )}
        </div>
      )}

      <div className="flex gap-2">
        <button
          type="button"
          disabled={!puedeEnviar}
          onClick={enviar}
          className="rounded border border-emerald-400/40 bg-emerald-500/20 px-3 py-1.5 font-medium text-emerald-100 enabled:hover:bg-emerald-500/30 disabled:cursor-not-allowed disabled:opacity-40"
        >
          {estado?.tipo === 'enviando' ? 'Verificando…' : 'Verificar y reanudar'}
        </button>
        <button
          type="button"
          onClick={() => { setAbierto(false); setEstado(null); }}
          className="rounded border border-white/15 px-3 py-1.5 text-slate-400 hover:text-slate-200"
        >
          Cancelar
        </button>
      </div>
    </div>
  );
}
