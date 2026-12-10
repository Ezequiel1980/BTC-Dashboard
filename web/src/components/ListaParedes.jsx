import { fmtCorto } from '../lib/mapaSimple.js';

const pct = (v) => `${v >= 0 ? '+' : '−'}${Math.abs(v * 100).toFixed(1)}%`;
const usd = (v) => (v == null ? '—' : `$${fmtCorto(v)}`);
const precio = (v) => (v == null ? '—' : v.toLocaleString('en-US', { maximumFractionDigits: v < 10 ? 4 : 2 }));

/** Las paredes más fuertes a cada lado del precio (de lib/repeticion.js::paredesCercanas). Compartido por la repetición diaria y la intradía. */
export default function ListaParedes({ titulo, lista }) {
  return (
    <div>
      <h3 className="mb-2 text-[length:var(--fs-2xs)] uppercase tracking-wider text-faint">{titulo}</h3>
      {!lista.length ? (
        <p className="text-sm text-faint">Nada dentro del rango.</p>
      ) : (
        <table className="lt-table lt-table--compact">
          <thead>
            <tr>
              <th className="font-normal">Precio</th>
              <th className="font-normal">Distancia</th>
              <th className="is-num font-normal">Liquidez</th>
            </tr>
          </thead>
          <tbody>
            {lista.map((w) => (
              <tr key={w.fila}>
                <td>{precio(w.precio)}</td>
                <td className="lt-secondary">{pct(w.dist)}</td>
                <td className="is-num">{usd(w.total)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
