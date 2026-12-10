import { useEffect, useMemo, useState } from 'react';
import { Card } from './shell/AppShell.jsx';
import KpiCard, { KpiGrid } from './ui/KpiCard.jsx';
import { analizar, compararConMedido, MIN_OPERACIONES } from '../lib/calculadoraRiesgo.js';

const CLAVE = 'liq.calculadoraRiesgo.v1';
const POR_DEFECTO = { capital: '10000', objetivo: '24', tradesMes: '10', riesgo: '1', payoff: '2', costo: '0' };

const num = (s) => (s === '' || s == null ? NaN : Number(String(s).replace(',', '.')));
const pct = (v) => (v == null ? '—' : `${(v * 100).toFixed(1)}%`);

function leerGuardado() {
  try {
    const crudo = window.localStorage.getItem(CLAVE);
    return crudo ? { ...POR_DEFECTO, ...JSON.parse(crudo) } : POR_DEFECTO;
  } catch {
    return POR_DEFECTO;
  }
}

function Campo({ label, hint, value, onChange, sufijo }) {
  return (
    <label className="flex flex-col gap-1">
      <span className="text-[length:var(--fs-2xs)] uppercase tracking-wider text-faint">{label}</span>
      <span className="flex items-center gap-1">
        <input
          inputMode="decimal"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          className="w-full rounded border border-line bg-surface-2 px-2 py-1.5 text-xs text-gray-200"
        />
        {sufijo && <span className="text-[length:var(--fs-2xs)] text-faint">{sufijo}</span>}
      </span>
      {hint && <span className="text-[length:var(--fs-2xs)] text-faint">{hint}</span>}
    </label>
  );
}

const MENSAJES = {
  sin_datos: (n) => `Todavía no se sabe: hay ${n} operaciones decididas y hacen falta al menos ${MIN_OPERACIONES} para comparar. Con menos, un porcentaje de aciertos no se distingue del azar.`,
  imposible: () => 'Con ese R:R la meta pide más de 100% de aciertos: no es alcanzable. Hay que subir el R:R, bajar la meta o arriesgar más por operación.',
  por_encima: () => 'Tu porcentaje de aciertos medido supera lo necesario, incluso en el extremo bajo del intervalo. No garantiza que siga así.',
  por_debajo: () => 'Tu porcentaje de aciertos medido queda por debajo de lo necesario, incluso en el extremo alto del intervalo.',
  indistinto: () => 'Lo necesario cae dentro del intervalo de lo que mediste: con esta muestra no se puede decir si lo alcanzás o no.',
};

/**
 * @param summary el resumen del Journal (puede ser null o {empty:true}): se usa sólo para comparar.
 */
export default function CalculadoraRiesgo({ summary }) {
  const [f, setF] = useState(leerGuardado);
  useEffect(() => {
    try {
      window.localStorage.setItem(CLAVE, JSON.stringify(f));
    } catch {
      /* sin almacenamiento: la calculadora funciona igual */
    }
  }, [f]);
  const set = (k) => (v) => setF((x) => ({ ...x, [k]: v }));

  const r = useMemo(
    () =>
      analizar({
        capital: num(f.capital),
        objetivoAnualPct: num(f.objetivo),
        tradesPorMes: num(f.tradesMes),
        riesgoPct: num(f.riesgo),
        payoff: num(f.payoff),
        costoR: num(f.costo) || 0,
      }),
    [f],
  );

  const medido = summary && !summary.empty ? summary : null;
  const decididas = medido ? (medido.wins ?? 0) + (medido.losses ?? 0) : 0;
  const cmp = r ? compararConMedido({ pMin: r.pMin, ganadas: medido?.wins ?? 0, decididas }) : null;

  return (
    <div className="flex flex-col gap-4">
      <Card title="Calculadora de riesgo" icon="gamma">
        <p className="mb-3 text-[length:var(--fs-2xs)] text-faint">
          Aritmética, no predicción: dice qué porcentaje de aciertos haría falta para llegar a tu meta con un R:R dado. No dice si lo vas a lograr.
          Promedio con riesgo fijo por operación, sin interés compuesto.
        </p>
        <div className="grid gap-3" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))' }}>
          <Campo label="Capital" value={f.capital} onChange={set('capital')} sufijo="USDT" />
          <Campo label="Meta anual" value={f.objetivo} onChange={set('objetivo')} sufijo="%" />
          <Campo label="Operaciones por mes" value={f.tradesMes} onChange={set('tradesMes')} />
          <Campo label="Riesgo por operación" value={f.riesgo} onChange={set('riesgo')} sufijo="% del capital" />
          <Campo
            label="R:R (ganancia media / pérdida media)"
            value={f.payoff}
            onChange={set('payoff')}
            hint={medido?.payoff && decididas >= MIN_OPERACIONES ? `Tu payoff medido: ${medido.payoff}×` : null}
          />
          <Campo label="Costo por operación" value={f.costo} onChange={set('costo')} sufijo="R" hint="comisiones + deslizamiento" />
        </div>
      </Card>

      {!r && (
        <Card>
          <p className="text-sm text-faint">Completá todos los campos con números mayores que cero (el costo puede ser 0).</p>
        </Card>
      )}

      {r && (
        <Card title="Resultado" icon="liquidity">
          <KpiGrid min={190}>
            <KpiCard
              label="Aciertos mínimos para la meta"
              value={r.viable ? pct(r.pMin) : 'imposible'}
              status={r.viable ? 'con ese R:R y esos costos' : `pediría ${pct(r.pMin)}`}
              statusTone={r.viable ? undefined : 'bear'}
              info="Esperanza por operación = aciertos × R:R − (1 − aciertos) − costo. Se despeja el porcentaje de aciertos que deja la esperanza necesaria para la meta."
            />
            <KpiCard
              label="Aciertos mínimos para no perder"
              value={r.pEquilibrio <= 1 ? pct(r.pEquilibrio) : 'imposible'}
              status="equilibrio, con costos"
            />
            <KpiCard
              label="Ganancia media necesaria"
              value={`${r.expectativaR.toFixed(2)}R`}
              status="por operación, en promedio"
            />
          </KpiGrid>
        </Card>
      )}

      {r && cmp && (
        <Card title="Contra lo que midió tu Journal" icon="flows">
          <p className="text-sm text-gray-300">{MENSAJES[cmp.estado](cmp.n)}</p>
          {cmp.lo != null && (
            <p className="mt-2 text-[length:var(--fs-2xs)] text-faint">
              Medido: {pct(cmp.p)} de aciertos en {cmp.n} operaciones decididas · intervalo al 95%: {pct(cmp.lo)} a {pct(cmp.hi)} · necesario: {pct(r.pMin)}.
              El R:R que ingresaste arriba puede no ser el que lograste en la práctica.
            </p>
          )}
        </Card>
      )}
    </div>
  );
}
