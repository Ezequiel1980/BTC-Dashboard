/**
 * Perfil de gamma por strike — dónde se concentra la exposición, no sólo el
 * número neto total. Verde = ese strike suma gamma positiva bajo la
 * convención de signo del glosario (calls dominan); rojo = negativa (puts
 * dominan). Ver GLOSARIO.gex para el disclaimer completo: la convención de
 * signo es la de SPX, sin validar para BTC.
 *
 * Filtra a ±15% del spot y cap de 20 filas: el gamma decae fuerte con la
 * distancia (ver bs_gamma en el collector), así que fuera de esa banda son
 * strikes casi vacíos que sólo agregan ruido visual.
 */
export default function GexProfile({ profile, spot }) {
  if (!profile || !profile.length || !spot) {
    return <p className="text-xs text-faint">Sin cadena de opciones todavía.</p>;
  }

  const band = profile.filter((r) => Math.abs(r.strike / spot - 1) <= 0.15);
  let rows = (band.length ? band : profile).slice().sort((a, b) => a.strike - b.strike);
  if (rows.length > 20) {
    rows = rows
      .slice()
      .sort((a, b) => Math.abs(a.strike - spot) - Math.abs(b.strike - spot))
      .slice(0, 20)
      .sort((a, b) => a.strike - b.strike);
  }

  const maxAbs = Math.max(1, ...rows.map((r) => Math.abs(r.net_gex)));
  let nearestIdx = 0;
  let nearestDist = Infinity;
  rows.forEach((r, i) => {
    const dist = Math.abs(r.strike - spot);
    if (dist < nearestDist) {
      nearestDist = dist;
      nearestIdx = i;
    }
  });

  return (
    <div className="mt-3 space-y-1">
      {rows.map((r, i) => {
        const widthPct = (Math.abs(r.net_gex) / maxAbs) * 100;
        const isBull = r.net_gex >= 0;
        const isNearest = i === nearestIdx;
        return (
          <div key={r.strike} className="flex items-center gap-2">
            <span
              className={`tabular w-16 shrink-0 text-right text-[10px] ${isNearest ? 'font-bold text-txt' : 'text-faint'}`}
            >
              ${Math.round(r.strike).toLocaleString('en-US')}
            </span>
            <div className="relative h-3 flex-1 overflow-hidden rounded bg-surface-3">
              <div
                className="h-full rounded"
                style={{
                  width: `${widthPct}%`,
                  background: isBull ? 'var(--color-bull)' : 'var(--color-bear)',
                  opacity: isNearest ? 0.95 : 0.6,
                }}
              />
            </div>
            {isNearest && (
              <span className="shrink-0 text-[9px] uppercase tracking-wide text-info">spot</span>
            )}
          </div>
        );
      })}
    </div>
  );
}
