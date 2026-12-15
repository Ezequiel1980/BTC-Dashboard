import { Card } from './shell/AppShell.jsx';
import Estado from './lt/Estado.jsx';
import Frescura from './lt/Frescura.jsx';
import { fmtUsd, snapshotIso, lecturaActivo } from '../lib/ballenasVista.js';
import { etiquetaSesgo, flechaSesgo } from '../lib/ballenasTabla.js';

const PRINCIPALES = ['BTC', 'ETH'];
const MAX_OTROS = 5;

/** Activos que se ofrecen en el selector: BTC y ETH siempre, y después los de más dinero direccional. */
export function activosDelSelector(assets) {
  const con = (assets ?? []).filter((a) => a.dir_total_usd > 0).sort((a, b) => b.dir_total_usd - a.dir_total_usd);
  const otros = con.filter((a) => !PRINCIPALES.includes(a.coin)).slice(0, MAX_OTROS).map((a) => a.coin);
  return [...PRINCIPALES, ...otros];
}

/**
 * Lo primero de la pestaña: cómo está posicionado el dinero direccional de las ballenas en UN activo (el que se elige acá y que
 * gobierna también el mapa de liquidación de abajo). Una sola cosa destacada: la etiqueta de sesgo con su flecha, que también está
 * escrita en texto. Carry va aparte y nunca se suma.
 */
export default function CabeceraActivo({ r, coin, onCoin, nWallets, onReintentar }) {
  const data = r?.data;
  const asset = (data?.assets ?? []).find((a) => a.coin === coin);
  const l = lecturaActivo(asset);
  const pctLargo = l ? 100 - (asset.dir_pct_short != null ? asset.dir_pct_short * 100 : (asset.dir_short_usd / asset.dir_total_usd) * 100) : null;
  const pctCorto = pctLargo == null ? null : 100 - pctLargo;
  const etiqueta = etiquetaSesgo(pctLargo);

  return (
    <Card
      icon="derivatives"
      title={`${coin} · posicionamiento direccional de las ballenas`}
      actions={
        <>
          <div className="lt-seg" role="group" aria-label="Activo">
            {activosDelSelector(data?.assets).map((c) => (
              <button key={c} type="button" className="lt-seg__btn" aria-pressed={coin === c} onClick={() => onCoin(c)}>{c}</button>
            ))}
          </div>
          {data?.snapshot_at && <Frescura iso={snapshotIso(data.snapshot_at)} cadaMin={15} etiqueta="snapshot" />}
        </>
      }
    >
      {r?.error && (
        <Estado
          tipo="error"
          compacto
          titulo={data ? 'Consenso: no se pudo actualizar, se muestra la última lectura' : 'Consenso: no se pudo consultar'}
          detalle={r.error}
          onReintentar={onReintentar}
        />
      )}
      {!data ? (
        !r?.error && <Estado tipo="cargando" filas={2} />
      ) : !l ? (
        <Estado tipo="vacio" compacto titulo={`Ninguna ballena direccional tiene posiciones abiertas en ${coin} ahora`} texto="Probá con otro activo arriba." />
      ) : (
        <>
          <div className="flex flex-wrap items-end justify-between gap-x-8 gap-y-3">
            <div className="min-w-0 flex-1" style={{ minWidth: 260 }}>
              <p className="tabular text-[length:var(--fs-3xl)] font-semibold leading-none text-txt" aria-label={`Sesgo: ${etiqueta}`}>
                <span aria-hidden="true" className="mr-2">{flechaSesgo(etiqueta)}</span>
                {etiqueta}
              </p>
              <div
                className="mt-3 flex overflow-hidden rounded-[var(--r-sm)]"
                style={{ height: 22 }}
                role="img"
                aria-label={`${Math.round(pctLargo)} % largo, ${Math.round(pctCorto)} % corto`}
              >
                <div className="lt-ancho bg-bull flex items-center pl-2 text-[length:var(--fs-xs)] font-semibold" style={{ width: `${pctLargo}%`, color: 'var(--bg-app)' }}>
                  {pctLargo >= 14 ? `${Math.round(pctLargo)} % largo` : ''}
                </div>
                <div className="lt-ancho bg-bear flex items-center justify-end pr-2 text-[length:var(--fs-xs)] font-semibold" style={{ width: `${pctCorto}%`, color: 'var(--bg-app)' }}>
                  {pctCorto >= 14 ? `${Math.round(pctCorto)} % corto` : ''}
                </div>
              </div>
            </div>

            <dl className="m-0 flex flex-wrap gap-x-8 gap-y-2">
              <div>
                <dt className="lt-section-label">Ballenas</dt>
                <dd className="tabular m-0 text-[length:var(--fs-lg)] text-txt">{l.nLargo} largas · {l.nCorto} cortas</dd>
              </div>
              <div>
                <dt className="lt-section-label">Dinero direccional</dt>
                <dd className="tabular m-0 text-[length:var(--fs-lg)] text-txt">{fmtUsd(l.total)}</dd>
              </div>
              <div>
                <dt className="lt-section-label">La mayor concentra</dt>
                <dd className="tabular m-0 text-[length:var(--fs-lg)] text-txt">
                  {l.topPct == null ? '—' : `${l.topPct} %`}
                  {l.unaSolaBallena && <span className="ml-2 text-[length:var(--fs-xs)] text-warn">una sola ballena</span>}
                </dd>
              </div>
            </dl>
          </div>

          <p className="mt-3 text-[length:var(--fs-xs)] text-faint">
            {nWallets != null ? `${nWallets} wallets seguidas` : 'Wallets seguidas'} · no es todo Hyperliquid · sin market makers.
            {l.carryUsd > 0 ? ` Carry aparte: ${fmtUsd(l.carryUsd)} (cortos cubiertos con spot, no son dirección).` : ''}
            {' '}Describe cómo están posicionadas hoy, no hacia dónde va el precio.
          </p>
        </>
      )}
    </Card>
  );
}
