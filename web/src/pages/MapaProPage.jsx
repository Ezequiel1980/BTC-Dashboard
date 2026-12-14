import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import LtShell from '../components/lt/LtShell.jsx';
import { Card } from '../components/shell/AppShell.jsx';
import MapaProChart, { HUECO_DERECHO } from '../components/MapaProChart.jsx';
import { AjustesPosicion, BarraSeleccion } from '../components/mapaPro/BarraDibujo.jsx';
import BarraLateral from '../components/mapaPro/BarraLateral.jsx';
import MenuIndicadores from '../components/mapaPro/MenuIndicadores.jsx';
import PanelIndicador from '../components/mapaPro/PanelIndicador.jsx';
import { nuevoIndicador, panelesDe, seriesSobrePrecio } from '../lib/indicadores.js';
import { Boton, Deslizador, Grupo } from '../components/mapaPro/ui.jsx';
import { useDibujos } from '../components/mapaPro/useDibujos.js';
import { usePosicionCfg } from '../components/mapaPro/usePosicionCfg.js';
import { SIMBOLOS } from '../components/MapaPersonalizado.jsx';
import { expandirEventos } from '../lib/eventosMapa.js';
import { nivelesClave, perfilDesde } from '../lib/perfilEventos.js';
import { TIERS } from '../lib/mapaSimple.js';
import { normalizarConfig, contarCeldas, filtrarPorLiquidezMinima } from '../lib/mapaAvanzado.js';
import { ESCALONES, SEG_TF, aplicarTick, fmtM, fmtPrecio, lecturasDe } from '../lib/mapaPro.js';
import { useLiveMarket } from '../hooks/useLiveMarket.js';
import { cargarVelas } from '../lib/mapaProDatos.js';

/**
 * Mapa Pro: el mapa de liquidaciones por eventos dibujado con Apache ECharts, en página aparte. Mismos datos, misma paleta y mismas reglas que el mapa
 * principal (que no se toca); lo que cambia es CÓMO se dibuja (una imagen por cuadro) y cuánto se lee de él (tooltip con acumulados, panel de lecturas).
 */
const TFS = ['5m', '15m', '1h', '4h'];
const FUSION_POR_TF = { '5m': 1, '15m': 1, '1h': 1, '4h': 1 };       // grano fino, como el mapa principal por defecto (antes 3/2/2/1: filas fusionadas)
const POLL_MODELO_MS = 60 * 1000;
const POLL_MODELO_SIN_ETAG_MS = 5 * 60 * 1000;
const POLL_VELAS_MS = 60 * 1000;                                      // el archivo de la VM se actualiza cada pocos minutos: no hace falta más
const FRESCO_MS = 3 * 3600 * 1000;                                    // un modelo de menos de 3 h se trata como en vivo
const CLAVE = 'liq.mapaPro.ultima.v2';   // v2: grano fino por defecto (la v1 guardaba filas fusionadas)
const DEFECTO = { simbolo: 'BTCUSDT', tf: '1h', fusion: FUSION_POR_TF['1h'], escala: 'global', umbralQ: 0.5, opacidad: 1, minUsd: 0, edadHoras: 0 };

const almacen = () => { try { return window.localStorage; } catch { return null; } };
function cargarCfg() {
  try {
    const crudo = JSON.parse(almacen()?.getItem(CLAVE) ?? 'null');
    return normalizarConfig({ ...DEFECTO, ...(crudo && typeof crudo === 'object' ? crudo : {}) });
  } catch { return normalizarConfig(DEFECTO); }
}
function guardarCfg(cfg) { try { almacen()?.setItem(CLAVE, JSON.stringify(cfg)); } catch { /* sin almacenamiento la página funciona igual */ } }

const ETIQ_TF = { '5m': '5m', '15m': '15m', '1h': '1H', '4h': '4H' };

const hace = (iso) => {
  const t = Date.parse(iso);
  if (!Number.isFinite(t)) return '—';
  const m = Math.max(0, Math.round((Date.now() - t) / 60000));
  if (m < 90) return `hace ${m} min`;
  if (m < 48 * 60) return `hace ${Math.round(m / 60)} h`;
  return `hace ${Math.round(m / 1440)} días`;
};
const pct = (v, d = 2) => `${v >= 0 ? '+' : ''}${v.toFixed(d).replace('.', ',')}%`;

/** La leyenda de arriba a la izquierda, como la de TradingView: símbolo · timeframe y open/high/low/close de la última vela con su variación contra el cierre anterior. */
function LeyendaOhlc({ velas, simbolo, tf }) {
  const u = velas[velas.length - 1];
  if (!u) return null;
  const prev = velas.length > 1 ? velas[velas.length - 2].close : u.open;
  const dif = u.close - prev;
  const color = dif >= 0 ? '#26a69a' : '#ef5350';
  const f = (v) => fmtPrecio(v);
  return (
    <div className="pointer-events-none absolute left-2 top-1.5 z-[6] flex flex-wrap items-baseline gap-x-2 text-[12px] leading-tight text-slate-300" style={{ textShadow: '0 0 4px #000' }} data-testid="mapa-pro-leyenda">
      <b className="text-slate-100">{simbolo.replace('USDT', '')}USDT · {ETIQ_TF[tf] ?? tf}</b>
      {[['O', u.open], ['H', u.high], ['L', u.low], ['C', u.close]].map(([k, v]) => <span key={k} style={{ color }}><span className="text-slate-500">{k}</span>{f(v)}</span>)}
      <span style={{ color }}>{pct((dif / prev) * 100)}</span>
    </div>
  );
}

export default function MapaProPage() {
  const [cfg, setCfg] = useState(cargarCfg);
  const [datos, setDatos] = useState(null);
  const [velas, setVelas] = useState([]);
  const [origenVelas, setOrigenVelas] = useState(null);
  // Dos orígenes de error independientes: que las velas carguen bien no debe borrar el aviso del modelo (ni al revés).
  const [errorModelo, setErrorModelo] = useState(null);
  const [errorVelas, setErrorVelas] = useState(null);
  const error = errorModelo || errorVelas;
  const [hud, setHud] = useState({ ms: 0, fps: 0, columnas: 0, filas: 0 });
  const [estilo, setEstilo] = useState(() => { try { return window.localStorage.getItem('lt.mapaPro.estilo') === 'clasico' ? 'clasico' : 'terminal'; } catch { return 'terminal'; } });
  const [mostrarNiveles, setMostrarNiveles] = useState(estilo !== 'terminal');
  const [mostrarPerfil, setMostrarPerfil] = useState(estilo !== 'terminal');
  const [ajustes, setAjustes] = useState(false);
  // Indicadores: nada fijo. Se agregan desde el menú, se recuerdan entre visitas y cada uno se puede ocultar, editar o quitar.
  const [indicadores, setIndicadores] = useState(() => {
    try {
      const g = JSON.parse(window.localStorage.getItem('lt.mapaPro.indicadores.v1') ?? 'null');
      if (Array.isArray(g)) return g.filter((i) => i && typeof i.id === 'string' && typeof i.tipo === 'string');
    } catch { /* sin guardado */ }
    return [nuevoIndicador('volumen', [])];
  });
  useEffect(() => { try { window.localStorage.setItem('lt.mapaPro.indicadores.v1', JSON.stringify(indicadores)); } catch { /* sin almacenamiento sigue andando */ } }, [indicadores]);
  const agregarIndicador = (tipo) => setIndicadores((l) => [...l, nuevoIndicador(tipo, l)]);
  const quitarIndicador = (id) => setIndicadores((l) => l.filter((i) => i.id !== id));
  const cambiarIndicador = (id, parche) => setIndicadores((l) => l.map((i) => (i.id === id ? { ...i, ...parche } : i)));
  const [posAbierto, setPosAbierto] = useState(false);
  const cambiarEstilo = (e) => {
    setEstilo(e);
    try { window.localStorage.setItem('lt.mapaPro.estilo', e); } catch { /* sin almacenamiento sigue andando */ }
    setMostrarNiveles(e !== 'terminal');
    setMostrarPerfil(e !== 'terminal');
    setTimeout(() => grafico.current?.encuadrar({ alcance }), 0);
  };
  const dib = useDibujos(cfg.simbolo);
  const [posCfg, setPosCfg] = usePosicionCfg();
  const [integrado, setIntegrado] = useState(() => { try { return window.localStorage.getItem('lt.mapa.integrado') !== '0'; } catch { return true; } });
  const alternarIntegrado = (v) => { setIntegrado(v); try { window.localStorage.setItem('lt.mapa.integrado', v ? '1' : '0'); } catch { /* sin almacenamiento */ } };
  const [cartel, setCartel] = useState(false);                // el cartel que sigue al mouse tapaba el gráfico: apagado por defecto
  const detalleRef = useRef(null);
  const [modoCalor, setModoCalor] = useState('imagen');
  const [medicion, setMedicion] = useState(null);
  const [comparacion, setComparacion] = useState(null);
  const [midiendo, setMidiendo] = useState(false);
  const [memoria, setMemoria] = useState(null);
  const grafico = useRef(null);
  const precioTickRef = useRef(null);                                  // el último precio en vivo: al recargar el archivo de velas se vuelve a aplicar
  const [alcance, setAlcance] = useState('auto');
  const aplicarAlcance = (a) => { setAlcance(a); grafico.current?.encuadrar({ alcance: a }); };
  const cambiar = (parcial) => setCfg((c) => normalizarConfig({ ...c, ...parcial }));
  useEffect(() => { guardarCfg(cfg); }, [cfg]);

  // El modelo. Se revalida cada minuto con ETag: si la VM no lo recalculó, el servidor contesta 304 y no se baja ni se procesa de nuevo (son ~7 MB); cuando lo
  // recalcula (cada ~5 min), llega enseguida y no hasta 5 minutos después. Si el servidor no manda ETag (el modo de desarrollo sin VM), se mantiene el ciclo de 5 min.
  useEffect(() => {
    let vivo = true;
    let ultimaMarca = null;
    let ultimaCarga = 0;
    let conMarca = false;
    setDatos(null);
    setErrorModelo(null);
    const pedir = () => {
      if (!conMarca && ultimaCarga && Date.now() - ultimaCarga < POLL_MODELO_SIN_ETAG_MS) return;
      return fetch(`/api/liq-eventos-${cfg.simbolo}.json`, { cache: 'no-cache' })
        .then((r) => {
          if (!r.ok) throw new Error(`HTTP ${r.status}`);
          const marca = r.headers.get('etag') || r.headers.get('last-modified');
          conMarca = !!marca;
          ultimaCarga = Date.now();
          if (vivo) setErrorModelo(null);                              // contestó bien (aunque sea 304): un corte pasajero no queda pegado
          if (marca && marca === ultimaMarca) return null;            // no cambió: no se procesa
          ultimaMarca = marca;
          return r.json();
        })
        .then((j) => { if (vivo && j) setDatos(j); })
        .catch((e) => { if (vivo) setErrorModelo(`no se pudo leer el mapa de ${cfg.simbolo}: ${e.message}`); });
    };
    pedir();
    const id = window.setInterval(pedir, POLL_MODELO_MS);
    return () => { vivo = false; window.clearInterval(id); };
  }, [cfg.simbolo]);

  const tf = datos?.timeframes?.[cfg.tf] ?? null;
  // El reloj de la página: sin esto `enVivo` sólo se evaluaba al llegar un modelo nuevo y, con la VM caída, seguía en true
  // pasadas las 3 h (precio vivo aplicado sobre un mapa viejo y el aviso de datos viejos nunca aparecía).
  const [ahora, setAhora] = useState(() => Date.now());
  useEffect(() => { const id = window.setInterval(() => setAhora(Date.now()), 60_000); return () => window.clearInterval(id); }, []);
  const enVivo = useMemo(() => {
    const t = Date.parse(datos?.generado_at ?? '');
    return Number.isFinite(t) && ahora - t < FRESCO_MS;
  }, [datos, ahora]);

  // las velas: las del archivo de la VM (como el mapa principal); se releen cada minuto si el modelo es fresco
  // Dos efectos a propósito: cambiar de símbolo o timeframe VACÍA el gráfico y carga; pasar de "viejo" a "en vivo" (o al revés)
  // sólo enciende o apaga el refresco, sin vaciar las velas (antes parpadeaba y pedía el archivo dos veces).
  const pedirVelas = useCallback((activo) => cargarVelas({ simbolo: cfg.simbolo, tf: cfg.tf })
    .then((v) => { if (activo.vivo) { setVelas(precioTickRef.current ? aplicarTick(v, precioTickRef.current, Math.floor(Date.now() / 1000), SEG_TF[cfg.tf]) : v); setOrigenVelas('vm'); setErrorVelas(null); } })
    .catch((e) => { if (activo.vivo) setErrorVelas(`no se pudieron leer las velas: ${e.message}`); }), [cfg.simbolo, cfg.tf]);
  useEffect(() => {
    const activo = { vivo: true };
    setVelas([]);
    setErrorVelas(null);
    pedirVelas(activo);
    return () => { activo.vivo = false; };
  }, [pedirVelas]);
  useEffect(() => {
    if (!enVivo) return undefined;
    const activo = { vivo: true };
    const id = window.setInterval(() => pedirVelas(activo), POLL_VELAS_MS);
    return () => { activo.vivo = false; window.clearInterval(id); };
  }, [pedirVelas, enVivo]);

  // El precio EN VIVO: el mismo stream de Binance que usa el mapa principal (WebSocket @trade, que no consume peso de la API REST). Cada tick extiende la última
  // vela o abre una nueva; el spot, las etiquetas y las lecturas siguen al precio. Sólo si el modelo es fresco: con un archivo de hace días un precio en vivo
  // no tendría sentido (las velas y el precio de ahora no se tocan).
  const live = useLiveMarket(cfg.simbolo.toLowerCase());
  const precioTick = enVivo ? live.price : null;
  precioTickRef.current = precioTick;
  useEffect(() => {
    if (!precioTick) return;
    setVelas((prev) => aplicarTick(prev, precioTick, Math.floor(Date.now() / 1000), SEG_TF[cfg.tf]));
  }, [precioTick, cfg.tf]);

  // el mapa (celdas) y el perfil
  const completo = useMemo(
    () => (tf ? expandirEventos(tf, { niveles: cfg.niveles, sides: cfg.lados, clusters: false, fusion: cfg.fusion, edadMaxHoras: cfg.edadHoras }) : null),
    [tf, cfg.niveles, cfg.lados, cfg.fusion, cfg.edadHoras],
  );
  const { mapa, quitadas } = useMemo(() => filtrarPorLiquidezMinima(completo, cfg.minUsd), [completo, cfg.minUsd]);
  const celdas = contarCeldas(mapa);
  const perfil = useMemo(() => (tf ? perfilDesde(tf, { niveles: cfg.niveles, sides: cfg.lados, edadMaxHoras: cfg.edadHoras }) : null), [tf, cfg.niveles, cfg.lados, cfg.edadHoras]);
  // Como en el mapa principal: el mayor pool de arriba y el mayor de abajo, no cinco.
  const claves = useMemo(() => nivelesClave(perfil, { n: 2, porLado: 1 }), [perfil]);
  // La curva de percentiles absolutos escala con las filas fusionadas (cada celda suma k filas), igual que en el mapa principal.
  const escalaAbs = useMemo(() => {
    const e = tf?.escala_abs;
    if (!e || !Array.isArray(e.v)) return e ?? null;
    const k = cfg.fusion;
    return k === 1 ? e : { ...e, v: e.v.map((x) => x * k) };
  }, [tf, cfg.fusion]);

  const precioVivo = useMemo(() => {
    if (enVivo && velas.length) return velas[velas.length - 1].close;
    return perfil?.precio ?? (velas.length ? velas[velas.length - 1].close : null);
  }, [enVivo, velas, perfil]);
  const lect = useMemo(() => lecturasDe(perfil, precioVivo ?? undefined), [perfil, precioVivo]);
  // Lo que dibujan los indicadores activos (se recalcula sólo si cambian las velas o la lista).
  const overlays = useMemo(() => seriesSobrePrecio(velas, indicadores), [velas, indicadores]);
  const paneles = useMemo(() => panelesDe(velas, indicadores), [velas, indicadores]);
  const volumenVisible = useMemo(() => indicadores.some((i) => i.tipo === 'volumen' && i.visible), [indicadores]);
  // Los casilleros del eje horizontal del gráfico (las velas y el hueco de futuro a la derecha): los paneles usan los mismos para quedar alineados.
  const tiemposGrafico = useMemo(() => {
    if (!velas.length) return [];
    const paso = SEG_TF[cfg.tf] ?? 3600;
    const ult = velas[velas.length - 1].time;
    const t = velas.map((v) => v.time);
    for (let k = 1; k <= HUECO_DERECHO; k++) t.push(ult + k * paso);
    return t;
  }, [velas, cfg.tf]);

  const alHud = useCallback((h) => setHud((p) => (Math.abs(p.ms - h.ms) < 0.05 && p.fps === h.fps && p.columnas === h.columnas ? p : h)), []);

  // memoria del navegador (sólo Chrome la expone)
  useEffect(() => {
    const id = window.setInterval(() => {
      const m = performance?.memory;
      setMemoria(m ? Math.round(m.usedJSHeapSize / 1048576) : null);
    }, 2000);
    return () => window.clearInterval(id);
  }, []);

  const medir = async () => {
    setMidiendo(true);
    setMedicion(null);
    try { setMedicion(await grafico.current?.medirFluidez({ cuadros: 300 })); } finally { setMidiendo(false); }
  };

  // Mide las dos técnicas con los mismos datos y la misma vista, alternadas 3 veces cada una (para que el orden y el calentamiento no favorezcan a ninguna).
  const comparar = async () => {
    setMidiendo(true);
    setComparacion(null);
    const res = { imagen: [], rectangulos: [] };
    try {
      for (let ronda = 0; ronda < 3; ronda++) {
        for (const modo of ['imagen', 'rectangulos']) {
          setModoCalor(modo);
          await new Promise((ok) => setTimeout(ok, 250));
          const m = await grafico.current?.medirFluidez({ cuadros: 200 });
          if (m) res[modo].push(m);
        }
      }
      const med = (a, k) => { const v = a.map((x) => x[k]).sort((p, q) => p - q); return v[Math.floor(v.length / 2)]; };
      setComparacion(Object.fromEntries(Object.entries(res).map(([k, a]) => [k, { capas: med(a, 'msDibujoCapas'), cuadro: med(a, 'msPorCuadro'), p95: med(a, 'p95') }])));
    } finally { setModoCalor('imagen'); setMidiendo(false); }
  };

  const sel = 'rounded border border-line bg-surface-2 px-2 py-1.5 text-xs text-gray-200';
  const lbl = 'text-[10px] uppercase tracking-wider text-faint';
  const alternar = (campo, valor, todos) => {
    const actuales = cfg[campo];
    const nuevos = actuales.includes(valor) ? actuales.filter((v) => v !== valor) : [...actuales, valor];
    cambiar({ [campo]: todos.filter((t) => nuevos.includes(t)) });
  };

  return (
    <LtShell title="Mapa Pro" activeHref="/mapa-pro/" wide>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 'var(--sp-4)' }}>
        <header className="lt-page__head">
          <div style={{ maxWidth: '90ch' }}>
            <h2 className="lt-page__title">Mapa Pro <span className="text-[11px] font-normal text-faint">prueba</span></h2>
            <p className="lt-page__sub" style={{ lineHeight: 1.6 }}>
              El mismo mapa de liquidaciones por eventos, dibujado con Apache ECharts: el mapa de calor se pinta como una sola imagen por cuadro y el perfil, los niveles y las lecturas viajan en el mismo
              cuadro que las velas. Mismos datos y misma paleta que el mapa principal; no cambia el modelo.
            </p>
          </div>
        </header>

        <Card>
          <div className="min-w-0 space-y-1.5" data-testid="mapa-pro-controles">
            <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1.5">
              <label className="flex items-center gap-1 text-[10px] uppercase tracking-wide text-gray-500">Símbolo
                <select value={cfg.simbolo} onChange={(e) => cambiar({ simbolo: e.target.value })} className="rounded border border-[#2a3040] bg-[#171b26] px-1.5 py-1 text-[11px] normal-case text-slate-300">
                  {SIMBOLOS.map((sm) => <option key={sm} value={sm}>{sm.replace('USDT', '')}</option>)}</select></label>
              <Grupo titulo="Timeframe">
                {TFS.map((t) => <Boton key={t} activo={cfg.tf === t} onClick={() => cambiar({ tf: t, fusion: FUSION_POR_TF[t] })}>{ETIQ_TF[t]}</Boton>)}
              </Grupo>
              <Grupo titulo="Lado">
                <Boton activo={cfg.lados.length === 2} onClick={() => cambiar({ lados: ['long', 'short'] })}>Ambos</Boton>
                <Boton activo={cfg.lados.length === 1 && cfg.lados[0] === 'long'} onClick={() => cambiar({ lados: ['long'] })}>Longs</Boton>
                <Boton activo={cfg.lados.length === 1 && cfg.lados[0] === 'short'} onClick={() => cambiar({ lados: ['short'] })}>Shorts</Boton>
              </Grupo>
              <Grupo titulo="Alcance">
                <Boton activo={alcance === 'auto'} onClick={() => aplicarAlcance('auto')}>Auto</Boton>
                <Boton activo={alcance === 'amplio'} onClick={() => aplicarAlcance('amplio')}>Amplio</Boton>
                <Boton activo={alcance === 'maximo'} onClick={() => aplicarAlcance('maximo')}>Máximo</Boton>
              </Grupo>
              <Grupo titulo="Estilo">
                <Boton activo={estilo === 'terminal'} onClick={() => cambiarEstilo('terminal')} titulo="velas grandes al frente, calor suave de fondo, sin perfil ni niveles">Terminal</Boton>
                <Boton activo={estilo === 'clasico'} onClick={() => cambiarEstilo('clasico')} titulo="el mapa completo como en el mapa principal">Clásico</Boton>
              </Grupo>
              <Grupo>
                <Boton activo={mostrarPerfil} onClick={() => setMostrarPerfil((v) => !v)} titulo="perfil de liquidez a la derecha">Perfil</Boton>
                <Boton activo={mostrarNiveles} onClick={() => setMostrarNiveles((v) => !v)} titulo="línea y cifra de los pools más grandes">Niveles</Boton>
                <Boton activo={cartel} onClick={() => setCartel((v) => !v)} titulo="cartel que sigue al mouse (apagado: la lectura va en la línea de arriba y en el panel de Lecturas)">Cartel</Boton>
              </Grupo>
              <MenuIndicadores lista={indicadores} agregar={agregarIndicador} quitar={quitarIndicador} cambiar={cambiarIndicador} />
              <button type="button" onClick={() => setAjustes((v) => !v)} aria-expanded={ajustes} data-testid="mapa-pro-ajustes" title="apalancamientos, antigüedad, escala, umbral, opacidad y pools"
                className={`rounded border border-[#2a3040] px-2 py-1 text-[11px] font-medium ${ajustes ? 'bg-[#2f3a52] text-slate-100' : 'bg-[#171b26] text-slate-400 hover:text-slate-200'}`}>Ajustes {ajustes ? '▴' : '▾'}</button>
              <span className="text-[11px] text-gray-500">{datos?.generado_at ? hace(datos.generado_at) : ''}</span>
            </div>
            {ajustes && (
            <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1.5" data-testid="mapa-pro-ajustes-panel">
              <Grupo>
                {TIERS.map((t) => (
                  <Boton key={t} activo={cfg.niveles.includes(t)} onClick={() => alternar('niveles', t, TIERS)} titulo="mostrar u ocultar este apalancamiento">
                    {t.toUpperCase()} <span className="opacity-70">{fmtM(tf?.totales_por_nivel?.[t] ?? 0)}</span>
                  </Boton>
                ))}
              </Grupo>
              <Grupo titulo="Antigüedad">
                <Boton activo={cfg.edadHoras === 0} onClick={() => cambiar({ edadHoras: 0 })}>Todos</Boton>
                <Boton activo={cfg.edadHoras === 6} onClick={() => cambiar({ edadHoras: 6 })}>6 h</Boton>
                <Boton activo={cfg.edadHoras === 72} onClick={() => cambiar({ edadHoras: 72 })}>72</Boton>
              </Grupo>
              <Grupo titulo="Escala">
                <Boton activo={cfg.escala === 'abs'} onClick={() => cambiar({ escala: 'abs' })}>Absoluta</Boton>
                <Boton activo={cfg.escala === 'apal'} onClick={() => cambiar({ escala: 'apal' })}>Por apal.</Boton>
                <Boton activo={cfg.escala === 'global'} onClick={() => cambiar({ escala: 'global' })}>Global</Boton>
              </Grupo>
              <Deslizador etiqueta="Umbral" valor={`p${Math.round(cfg.umbralQ * 100)}`} min={0} max={0.9} step={0.05} value={cfg.umbralQ} onChange={(v) => cambiar({ umbralQ: v })} titulo="el porcentaje más bajo de lo visible no se pinta" />
              <Deslizador etiqueta="Opacidad" valor={`${Math.round(cfg.opacidad * 100)}%`} min={0.1} max={1} step={0.05} value={cfg.opacidad} onChange={(v) => cambiar({ opacidad: v })} />
              <Grupo titulo="Pools">
                <Boton activo={integrado} onClick={() => alternarIntegrado(true)} titulo="los pools de filas y columnas vecinas se funden en un degradé continuo">Integrados</Boton>
                <Boton activo={!integrado} onClick={() => alternarIntegrado(false)} titulo="cada celda con su propio color, sin integrar">Crudos</Boton>
              </Grupo>
            </div>
            )}
            {posAbierto && <AjustesPosicion pos={{ cfg: posCfg, setCfg: setPosCfg }} />}
          </div>
        </Card>

        {error && <Card><p className="text-sm text-bear" role="alert">{error}</p></Card>}
        {datos && !enVivo && (
          <div className="rounded border border-[#5a4a1a] bg-[#2a2310] px-3 py-2 text-sm text-[#f0c14b]" role="alert" data-testid="mapa-pro-aviso-viejo">
            <b>Datos viejos, no es el mercado de hoy.</b> Este mapa se calculó {hace(datos.generado_at)} (precio del modelo {fmtPrecio(datos.precio)}). Si el mapa principal muestra otro precio,
            esta página está leyendo un archivo de desarrollo y no el de la VM: abrila desde la VM o con el servidor de desarrollo apuntado a ella.
          </div>
        )}

        <div className="mp-fila">
          <Card>
            <div className="mb-1 text-right text-[11px] text-faint">Rueda: zoom del tiempo · Shift + rueda: zoom del precio · Arrastrar: mover · Arrastrar la barra de precios o la de tiempo: achicar o agrandar · Doble clic: reencuadrar</div>
            <div className="flex items-start gap-1.5">
            <BarraLateral d={dib} posicion={{ abierto: posAbierto, alternar: () => setPosAbierto((v) => !v) }} />
            <div className="relative min-w-0 flex-1" onDoubleClick={(e) => { if (!dib.herramienta && e.target.closest('[data-testid="mapa-pro-grafico"]') && !dib.seleccionado) grafico.current?.encuadrar({ alcance }); }}>
              <BarraSeleccion d={dib} pos={{ cfg: posCfg, setCfg: setPosCfg }} />
              <LeyendaOhlc velas={velas} simbolo={cfg.simbolo} tf={cfg.tf} />
            <MapaProChart
              ref={grafico} velas={velas} overlays={overlays} volumen={volumenVisible} mapa={mapa} perfil={mostrarPerfil ? perfil : null} escalaAbs={escalaAbs} cfg={{ ...cfg, modoCalor, cartel, estilo }} precioVivo={precioVivo}
              nivelesClave={claves} mostrarNiveles={mostrarNiveles} integrado={integrado} simbolo={cfg.simbolo} alHud={alHud} dib={dib} posCfg={posCfg} detalleRef={detalleRef}
            />
            {paneles.map((p) => (
              <PanelIndicador key={p.id} grafico={grafico} panel={p} tiempos={tiemposGrafico} alQuitar={() => quitarIndicador(p.id)} />
            ))}
            </div>
            </div>
            <div className="mp-leyenda" aria-label="Leyenda de color">
              <span className="text-[10px] uppercase tracking-wider text-faint">Menos liquidez</span>
              {ESCALONES.map((e, i) => <i key={i} style={{ background: `rgb(${e.color.join(',')})` }} title={`desde el percentil ${Math.round(e.desde * 100)}`} />)}
              <span className="text-[10px] uppercase tracking-wider text-faint">Más liquidez</span>
              <span className="ml-3 text-[10px] text-faint">Perfil: barras violeta = liquidez por nivel (x10 claro → x100 oscuro) · curvas = lo que se liquida si el precio llega hasta ahí (rojo arriba, verde abajo)</span>
            </div>
            <div className="mp-hud" data-testid="mapa-pro-hud">
              <span title="Cuadros por segundo del dibujo mientras se mueve o se hace zoom">{hud.fps} cuadros/s</span>
              <span title="Lo que tarda repintar las capas (mapa de calor, perfil, niveles) en el último cuadro">capas {hud.ms.toFixed(2)} ms</span>
              <span title="Celdas del modelo que entran al mapa / columnas y filas visibles del mapa dibujado">{celdas.toLocaleString('es-AR')} celdas · {hud.columnas}×{hud.filas} visibles</span>
              {memoria != null && <span>memoria JS {memoria} MB</span>}
              <span>velas: {velas.length} ({origenVelas ?? '—'})</span>
              <span title="El precio en vivo llega por el mismo WebSocket que usa el mapa principal">{enVivo ? `precio en vivo: ${live.status === 'open' || live.price ? 'conectado' : live.status}` : 'sin precio en vivo (modelo viejo)'}</span>
              <span>modelo {datos?.generado_at ? hace(datos.generado_at) : '—'}{!enVivo && datos ? ' (no está en vivo)' : ''}</span>
              {quitadas > 0 && <span>{quitadas.toLocaleString('es-AR')} celdas ocultas por el mínimo</span>}
              <button type="button" className="lt-btn" disabled={midiendo || !velas.length} onClick={medir}>{midiendo ? 'Midiendo…' : 'Medir fluidez (300 cuadros)'}</button>
              <button type="button" className="lt-btn" disabled={midiendo || !velas.length} onClick={comparar} title="Alterna el dibujo por imagen (nuevo) y por rectángulos (como el mapa principal) con los mismos datos">Comparar con el dibujo actual</button>
              {comparacion && (
                <span data-testid="mapa-pro-comparacion" className="mp-medicion">
                  mapa de calor por cuadro — imagen: {comparacion.imagen.capas.toFixed(2)} ms · rectángulos: {comparacion.rectangulos.capas.toFixed(2)} ms ({(comparacion.rectangulos.capas / Math.max(comparacion.imagen.capas, 0.001)).toFixed(1)}×) · cuadro completo mediano: {comparacion.imagen.cuadro.toFixed(1)} vs {comparacion.rectangulos.cuadro.toFixed(1)} ms
                </span>
              )}
              {medicion && (
                <span data-testid="mapa-pro-medicion" className="mp-medicion">
                  {medicion.fps.toFixed(0)} cuadros/s · {medicion.msPorCuadro.toFixed(1)} ms/cuadro · p95 {medicion.p95.toFixed(1)} ms · peor {medicion.peor.toFixed(1)} ms · capas {medicion.msDibujoCapas.toFixed(2)} ms
                </span>
              )}
            </div>
          </Card>

          <Card title="Lecturas" icon="gamma">
            {!lect ? <p className="text-xs text-faint">Cargando el mapa…</p> : (
              <div className="mp-lect">
                <h4 className="mp-lect__h" style={{ marginTop: 0 }}>Bajo el cursor</h4>
                <div ref={detalleRef} className="mp-puntero" data-testid="mapa-pro-puntero"><span className="mp-puntero__vacio">Pasá el mouse por el gráfico para ver la celda y cuánto se liquida hasta ese precio.</span></div>
                <p className="mp-lect__precio">{fmtPrecio(lect.precio)} <span className="text-faint">{simboloCorto(cfg.simbolo)}</span></p>

                <h4 className="mp-lect__h">Combustible por distancia</h4>
                <table className="mp-tabla">
                  <thead><tr><th /><th>Shorts ↑</th><th>Longs ↓</th></tr></thead>
                  <tbody>
                    {lect.distancias.map((d) => {
                      const m = Math.max(d.arriba, d.abajo, 1);
                      return (
                        <tr key={d.pct}>
                          <th scope="row">±{d.pct}%</th>
                          <td><i className="mp-barra mp-barra--up" style={{ width: `${(d.arriba / m) * 100}%` }} />{fmtM(d.arriba)}</td>
                          <td><i className="mp-barra mp-barra--dn" style={{ width: `${(d.abajo / m) * 100}%` }} />{fmtM(d.abajo)}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
                <p className="mp-lect__nota">
                  A ±5%: {Math.abs(lect.sesgo) < 0.1 ? 'parejo entre arriba y abajo' : lect.sesgo > 0 ? `más liquidez de shorts arriba (${Math.round((0.5 + lect.sesgo / 2) * 100)}%)` : `más liquidez de longs abajo (${Math.round((0.5 - lect.sesgo / 2) * 100)}%)`}.
                </p>

                <Zonas titulo="Zonas arriba (shorts)" zonas={lect.zonasArriba} lado="up" alElegir={(p) => grafico.current?.irAPrecio(p)} />
                <Zonas titulo="Zonas abajo (longs)" zonas={lect.zonasAbajo} lado="dn" alElegir={(p) => grafico.current?.irAPrecio(p)} />

                <h4 className="mp-lect__h">Por apalancamiento</h4>
                <ul className="mp-niv">
                  {Object.entries(tf?.totales_por_nivel ?? {}).sort((a, b) => Number(a[0].slice(1)) - Number(b[0].slice(1))).map(([k, v]) => <li key={k}><b>{k}</b> {fmtM(v)}</li>)}
                </ul>
                <p className="mp-lect__nota">Valores en USD estimados por el modelo. Muestra dónde hay liquidez; no dice hacia dónde irá el precio.</p>
              </div>
            )}
          </Card>
        </div>
      </div>
    </LtShell>
  );
}

const simboloCorto = (s) => s.replace('USDT', '');

function Zonas({ titulo, zonas, lado, alElegir }) {
  return (
    <>
      <h4 className="mp-lect__h">{titulo}</h4>
      {!zonas.length ? <p className="mp-lect__nota">Ninguna dentro de ±10%.</p> : (
        <ul className="mp-zonas">
          {zonas.map((z) => (
            <li key={`${z.desde}-${z.hasta}`}>
              <button type="button" onClick={() => alElegir((z.desde + z.hasta) / 2)} title="Centrar el gráfico en esta zona">
                <span className="mp-zonas__d">{pct(z.distPct)}</span>
                <span className="mp-zonas__p">{fmtPrecio(z.desde)}{z.hasta !== z.desde ? `–${fmtPrecio(z.hasta)}` : ''}</span>
                <span className="mp-zonas__v">{fmtM(z.notional)}</span>
                <i className={`mp-barra mp-barra--${lado}`} style={{ width: `${Math.max(4, z.fraccionDelMayor * 100)}%` }} />
                <span className="mp-zonas__t">{z.niveles.join('/')}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
