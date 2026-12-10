import { useMemo, useState } from 'react';
import Badge from '../ui/Badge.jsx';

const fmtM = (n) => (n == null ? '—' : `$${(n / 1e6).toFixed(2)}M`);
const fmtPrice = (n) => (n == null ? '—' : n.toLocaleString('en-US', { maximumFractionDigits: 0 }));

function ageLabel(iso, nowMs) {
  const s = (nowMs - Date.parse(iso)) / 1000;
  if (!Number.isFinite(s)) return '';
  if (s < 60) return `${Math.round(s)}s`;
  if (s < 3600) return `${Math.round(s / 60)}m`;
  if (s < 86400) return `${(s / 3600).toFixed(1)}h`;
  return `${(s / 86400).toFixed(1)}d`;
}

/**
 * Visualizador de book con barras de profundidad.
 *
 * Dos diferencias con la versión de whales/index.html:
 *
 * 1. La barra es de volumen ACUMULADO, no del tamaño individual de la pared.
 *    Es lo que hace legible un book: lo que importa para saber si el precio
 *    puede atravesar un nivel no es cuánto hay EN ese nivel, sino cuánto hay
 *    entre el precio actual y ese nivel. La barra individual sigue disponible
 *    como el borde izquierdo coloreado, con intensidad proporcional.
 *
 * 2. Filtros en vivo (umbral, búsqueda, agrupación) — con 40+ paredes por
 *    lado, la lista plana obliga a leer todo para encontrar algo.
 *
 * El orden se mantiene descendente por precio en AMBOS lados, con asks
 * arriba y bids abajo, para que el precio actual quede en la costura entre
 * los dos bloques (así se lee un book real; ordenar por tamaño rompe eso).
 */
export default function OrderbookVisualizer({ market, label, nowMs = Date.now() }) {
  const [minUsd, setMinUsd] = useState(0);
  const [query, setQuery] = useState('');
  const [clusterPct, setClusterPct] = useState(0);

  const { asks, bids, maxCum, gone, maxGone } = useMemo(() => {
    const all = market?.walls ?? [];
    const walls = all.filter((w) => w.status === 'active');
    const mid = market?.mid_price;

    // Las que ya no están: útiles para leer si un nivel se defendió o se
    // retiró. Se muestran aparte y colapsadas — son contexto, no el dato.
    const goneRows = all
      .filter((w) => w.status === 'gone')
      .sort((a, b) => Date.parse(b.gone_at) - Date.parse(a.gone_at))
      .slice(0, 6)
      .map((w) => ({ ...w, cum: w.usd }));

    let rows = walls.filter((w) => w.usd >= minUsd);
    if (query.trim()) {
      const q = query.replace(/[^\d]/g, '');
      if (q) rows = rows.filter((w) => String(Math.round(w.price)).includes(q));
    }
    if (clusterPct > 0 && mid) rows = clusterWalls(rows, mid, clusterPct);

    const byPriceDesc = (a, b) => b.price - a.price;
    const a = rows.filter((w) => w.side === 'ask').sort(byPriceDesc);
    const b = rows.filter((w) => w.side === 'bid').sort(byPriceDesc);

    // Acumulado desde el precio actual hacia afuera: para asks se recorre de
    // abajo (más cerca del mid) hacia arriba; para bids, de arriba hacia abajo.
    let run = 0;
    for (let i = a.length - 1; i >= 0; i--) { run += a[i].usd; a[i] = { ...a[i], cum: run }; }
    const maxAsk = run;
    run = 0;
    for (let i = 0; i < b.length; i++) { run += b[i].usd; b[i] = { ...b[i], cum: run }; }

    return {
      asks: a,
      bids: b,
      maxCum: Math.max(maxAsk, run, 1),
      gone: goneRows,
      maxGone: Math.max(1, ...goneRows.map((w) => w.usd)),
    };
  }, [market, minUsd, query, clusterPct]);

  if (!market) {
    return (
      <div className="rounded-[var(--r-lg)] border border-line bg-surface p-5">
        <h3 className="font-display text-sm font-bold uppercase tracking-wide text-dim">{label}</h3>
        <p className="mt-2 text-xs italic text-faint">sin dato</p>
      </div>
    );
  }

  return (
    <div className="overflow-hidden rounded-[var(--r-lg)] border border-line bg-surface">
      <div className="border-b border-line-soft px-4 py-3">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="font-display text-sm font-bold uppercase tracking-wide text-dim">{label}</h3>
          <Badge tone={market.synced ? 'bull' : 'bear'}>{market.synced ? '● en vivo' : '○ desconectado'}</Badge>
          <span className="tabular ml-auto text-xs text-faint">${fmtPrice(market.mid_price)}</span>
        </div>

        <div className="mt-3 flex flex-wrap items-center gap-2">
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="buscar precio…"
            className="w-28 rounded-md border border-line bg-surface-2 px-2 py-1 text-[11px] text-txt placeholder:text-faint focus:border-info focus:outline-none"
          />
          <select
            value={minUsd}
            onChange={(e) => setMinUsd(Number(e.target.value))}
            className="rounded-md border border-line bg-surface-2 px-2 py-1 text-[11px] text-dim focus:border-info focus:outline-none"
          >
            <option value={0}>umbral: todo</option>
            <option value={5e6}>≥ $5M</option>
            <option value={1e7}>≥ $10M</option>
            <option value={2.5e7}>≥ $25M</option>
          </select>
          <select
            value={clusterPct}
            onChange={(e) => setClusterPct(Number(e.target.value))}
            className="rounded-md border border-line bg-surface-2 px-2 py-1 text-[11px] text-dim focus:border-info focus:outline-none"
          >
            <option value={0}>sin agrupar</option>
            <option value={0.1}>agrupar 0.1%</option>
            <option value={0.25}>agrupar 0.25%</option>
            <option value={0.5}>agrupar 0.5%</option>
          </select>
        </div>
      </div>

      <div className="p-3">
        {/* Sin sincronizar, lo que se ve abajo es la última foto buena, no el
            book de ahora — y las distancias al precio ni siquiera se pueden
            calcular porque mid_price viene null. Decirlo explícitamente:
            paredes sin aviso se leen como vigentes. */}
        {!market.synced && (
          <p className="mb-2 rounded-md border border-warn/30 bg-warn-soft px-2.5 py-1.5 text-[10.5px] leading-snug text-warn">
            Book desconectado — esto es la última foto sincronizada, no el estado actual. Reintentando solo.
          </p>
        )}
        <SideBlock title={`Resistencia (asks) — ${asks.length}`} rows={asks} maxCum={maxCum} mid={market.mid_price} nowMs={nowMs} />
        <div className="my-2 flex items-center gap-2 px-1">
          <div className="h-px flex-1 bg-line" />
          <span className="tabular text-[10.5px] font-bold text-warn">${fmtPrice(market.mid_price)}</span>
          <div className="h-px flex-1 bg-line" />
        </div>
        <SideBlock title={`Soporte (bids) — ${bids.length}`} rows={bids} maxCum={maxCum} mid={market.mid_price} nowMs={nowMs} />

        {gone.length > 0 && (
          <details className="mt-3 border-t border-line-soft pt-2">
            <summary className="cursor-pointer list-none text-[9.5px] uppercase tracking-wider text-faint hover:text-dim">
              ▸ se fueron recientemente ({gone.length})
            </summary>
            <div className="mt-1.5 opacity-60">
              {gone.map((w) => (
                <WallRow key={`gone-${w.side}-${w.price}`} wall={w} maxCum={maxGone} mid={market.mid_price} nowMs={nowMs} gone />
              ))}
            </div>
          </details>
        )}
      </div>
    </div>
  );
}

function SideBlock({ title, rows, maxCum, mid, nowMs }) {
  return (
    <div>
      <div className="mb-1 px-1 text-[9.5px] uppercase tracking-wider text-faint">{title}</div>
      {rows.length === 0 ? (
        <p className="px-1 py-2 text-[11px] italic text-faint">ninguna confirmada</p>
      ) : (
        rows.map((w) => <WallRow key={`${w.side}-${w.price}`} wall={w} maxCum={maxCum} mid={mid} nowMs={nowMs} />)
      )}
    </div>
  );
}

function WallRow({ wall, maxCum, mid, nowMs, gone = false }) {
  const isBid = wall.side === 'bid';
  const dist = mid ? (wall.price / mid - 1) * 100 : null;
  const depthPct = Math.min(100, (wall.cum / maxCum) * 100);
  const color = isBid ? 'var(--color-bull)' : 'var(--color-bear)';

  return (
    <div className="group relative mb-[3px] flex items-center gap-2.5 overflow-hidden rounded-md px-2 py-1.5 text-[11.5px]">
      {/* Barra de profundidad ACUMULADA (fondo, de derecha a izquierda). */}
      <div
        className="absolute inset-y-0 right-0 transition-[width] duration-500"
        style={{ width: `${depthPct}%`, background: color, opacity: 0.13 }}
      />
      {/* Marca del tamaño individual de esta pared. */}
      <div className="absolute inset-y-0 left-0 w-[2.5px]" style={{ background: color, opacity: 0.85 }} />

      <span className="tabular relative z-10 min-w-[62px] font-semibold text-txt">${fmtPrice(wall.price)}</span>
      <span className="tabular relative z-10 min-w-[60px] font-semibold" style={{ color }}>
        {fmtM(wall.usd)}
      </span>
      <span className="tabular relative z-10 min-w-[50px] text-dim">
        {dist != null ? `${dist >= 0 ? '+' : ''}${dist.toFixed(2)}%` : ''}
      </span>
      <span className="tabular relative z-10 ml-auto text-[10px] text-faint" title="volumen acumulado hasta este nivel">
        Σ {fmtM(wall.cum)}
      </span>
      <span className={`relative z-10 hidden text-[10px] lg:inline ${gone ? 'text-bear' : 'text-faint'}`}>
        {gone ? `se fue hace ${ageLabel(wall.gone_at, nowMs)}` : ageLabel(wall.first_seen, nowMs)}
      </span>
    </div>
  );
}

/**
 * Agrupa paredes cercanas en una sola fila.
 *
 * Suma el USD y usa el precio ponderado por tamaño (no el promedio simple):
 * si una pared de $50M está a 79.000 y una de $2M a 79.100, el nivel que
 * importa es prácticamente 79.000, no el punto medio.
 */
function clusterWalls(walls, mid, pct) {
  const out = [];
  for (const side of ['bid', 'ask']) {
    const group = walls.filter((w) => w.side === side).sort((a, b) => a.price - b.price);
    let bucket = [];
    const flush = () => {
      if (!bucket.length) return;
      const usd = bucket.reduce((s, w) => s + w.usd, 0);
      out.push({
        ...bucket[0],
        price: bucket.reduce((s, w) => s + w.price * w.usd, 0) / usd,
        usd,
        first_seen: bucket.reduce((a, w) => (Date.parse(w.first_seen) < Date.parse(a) ? w.first_seen : a), bucket[0].first_seen),
      });
      bucket = [];
    };
    for (const w of group) {
      if (bucket.length && Math.abs(w.price - bucket[0].price) / mid > pct / 100) flush();
      bucket.push(w);
    }
    flush();
  }
  return out;
}
