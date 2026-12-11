/**
 * Piezas del Informe diario como "parte de lectura": cabecera con veredicto,
 * secciones separadas por líneas finas y métricas en filas (sin cajas dentro
 * de cajas). Sólo tokens de lt.css; no toca KpiCard ni nada del mapa.
 */
import { toneForStatus } from '../ui/Badge.jsx';

const TONO_VAR = { bull: 'var(--pos)', bear: 'var(--neg)', warn: 'var(--warn)', info: 'var(--accent)', muted: 'var(--tx-secondary)' };

/** Número es-AR con coma decimal y signo menos real. */
export function num(n, dec = 0) {
  if (n == null || Number.isNaN(n)) return '—';
  const s = Math.abs(n).toLocaleString('es-AR', { minimumFractionDigits: dec, maximumFractionDigits: dec });
  return n < 0 ? `−${s}` : s;
}

/** Dinero con signo delante del $: −$201,8 / +$12,0. */
export function dinero(n, dec = 1, conSigno = true) {
  if (n == null || Number.isNaN(n)) return '—';
  const s = Math.abs(n).toLocaleString('es-AR', { minimumFractionDigits: dec, maximumFractionDigits: dec });
  const signo = n < 0 ? '−' : (conSigno ? '+' : '');
  return `${signo}$${s}`;
}

const estilo = (i) => ({ '--i': i });

export function InformeHero({ regimen, miradas, contexto, rotuloIzq = 'Régimen', rotuloDer = 'Qué mirar hoy', idPrefijo = 'inf' }) {
  return (
    <header className="lt-informe-hero lt-entra" style={estilo(0)}>
      <section aria-labelledby={`${idPrefijo}-regimen`}>
        <p className="lt-eyebrow" id={`${idPrefijo}-regimen`}>{rotuloIzq}</p>
        <p className="lt-informe-hero__valor" style={{ color: regimen?.color ?? TONO_VAR[toneForStatus(regimen?.status)] }}>
          {regimen?.status ?? 'SIN DATO'}
        </p>
        {regimen?.sub && <span className="lt-informe-hero__sub">{regimen.sub}</span>}
        {regimen?.note && <p className="lt-informe-nota">{regimen.note}</p>}
      </section>
      <section className="lt-informe-hero__tesis" aria-labelledby={`${idPrefijo}-mirar`}>
        <p className="lt-eyebrow" id={`${idPrefijo}-mirar`}>{rotuloDer}</p>
        {miradas?.length > 0 ? (
          <ul className="lt-mirar">
            {miradas.map((m) => (
              <li key={m.clave}>
                <span className="lt-mirar__fila">
                  <span className="lt-mirar__titulo">{m.titulo}</span>
                  <span className="lt-mirar__actual">{m.actual}</span>
                </span>
                {m.si && <span className={`lt-mirar__si${m.tono === 'warn' ? ' lt-mirar__si--warn' : ''}`}>{m.si}</span>}
              </li>
            ))}
          </ul>
        ) : <p className="lt-informe-nota">Sin datos suficientes para armar la lista.</p>}
      </section>
      {contexto && <p className="lt-informe-ctx">{contexto}</p>}
    </header>
  );
}

export function Seccion({ titulo, aviso, indice = 1, acciones, children }) {
  return (
    <section className="lt-seccion lt-entra" style={estilo(indice)}>
      {acciones ? (
        <div className="lt-seccion__cab">
          <h3 className="lt-seccion__titulo">{titulo}</h3>
          {acciones}
        </div>
      ) : <h3 className="lt-seccion__titulo">{titulo}</h3>}
      {children}
      {aviso && <p className="lt-seccion__aviso" role="note">{aviso}</p>}
    </section>
  );
}

export function Metricas({ children }) {
  return <div className="lt-metricas">{children}</div>;
}

function Spark({ serie }) {
  const v = (serie ?? []).map((p) => (typeof p === 'number' ? p : p?.value)).filter((x) => x != null);
  if (v.length < 2) return null;
  const min = Math.min(...v); const max = Math.max(...v); const r = max - min || 1;
  const pts = v.map((y, i) => `${((i / (v.length - 1)) * 64).toFixed(1)},${(18 - ((y - min) / r) * 16).toFixed(1)}`).join(' ');
  return (
    <svg className="lt-metrica__spark" width="64" height="20" viewBox="0 0 64 20" aria-hidden="true">
      <polyline points={pts} fill="none" stroke="currentColor" strokeWidth="1.25" strokeLinejoin="round" strokeLinecap="round" />
    </svg>
  );
}

/** Fila de métrica. `tono` sólo para variaciones reales (precio, flujo). */
export function Metrica({ rotulo, valor, unidad, nota, tono, ayuda, serie, vieja }) {
  const vacio = valor == null || valor === '—';
  return (
    <div className={`lt-metrica${vieja ? ' lt-metrica--vieja' : ''}`}>
      <span className="lt-metrica__rotulo" title={ayuda}>{rotulo}</span>
      <span className="lt-metrica__derecha">
        {serie && <Spark serie={serie} />}
        <span className="lt-metrica__valor lt-fade" key={String(valor)}>
          {vacio ? <span className="lt-muted">—</span> : valor}
          {!vacio && unidad && <span className="lt-metrica__unidad">{unidad}</span>}
        </span>
      </span>
      {nota && <span className={`lt-metrica__nota${tono ? ` lt-metrica__nota--${tono}` : ''}`}>{nota}</span>}
    </div>
  );
}

export function BloqueGrafico({ titulo, rango, leyenda, children }) {
  return (
    <div className="lt-grafico">
      <div className="lt-grafico__cab">
        <span>{titulo}</span>
        <span className="lt-num">{rango}</span>
      </div>
      {children}
      {leyenda && (
        <div className="lt-grafico__leyenda">
          {leyenda.map(([color, texto]) => (
            <span key={texto}><i style={{ background: color }} />{texto}</span>
          ))}
        </div>
      )}
    </div>
  );
}
