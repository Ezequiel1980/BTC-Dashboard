import { fmtCorto } from '../lib/mapaSimple.js';

const pct = (v) => `${v >= 0 ? '+' : '−'}${Math.abs(v * 100).toFixed(1)}%`;
const usd = (v) => (v == null ? '—' : `$${fmtCorto(v)}`);
const precio = (v) => (v == null ? '—' : v.toLocaleString('en-US', { maximumFractionDigits: v < 10 ? 4 : 2 }));

/** Las paredes más fuertes a cada lado del precio (de lib/repeticion.js::paredesCercanas). Compartido por la repetición diaria y la intradía. */
export default function ListaParedes({ titulo, lista }) {
  return (
    <div>
      <h3 className="mb-2 text-[11px] uppercase tracking-wider text-faint">{titulo}</h3>
      {!lista.length ? (
        <p className="text-sm text-faint">Nada dentro del rango.</p>
      ) : (
        <table className="w-full text-xs">
          <thead>
            <tr className="text-left text-faint">
              <th className="py-1 font-normal">Precio</th>
              <th className="font-normal">Distancia</th>
              <th className="text-right font-normal">Liquidez</th>
            </tr>
          </thead>
          <tbody>
            {lista.map((w) => (
              <tr key={w.fila} className="border-t border-line">
                <td className="py-1 text-gray-200">{precio(w.precio)}</td>
                <td className="text-gray-400">{pct(w.dist)}</td>
                <td className="text-right text-gray-200">{usd(w.total)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
