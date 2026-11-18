/** Pestañas del diseño nuevo. `tabs`: [{ id, label, desc? }]. Con `desc` usa la variante de dos líneas. */
export default function LtTabs({ tabs, active, onChange, label = 'Secciones' }) {
  return (
    <div className="lt-tabs" role="tablist" aria-label={label} style={{ marginBottom: 'var(--sp-4)' }}>
      {tabs.map((t) => (
        <button
          key={t.id}
          type="button"
          role="tab"
          aria-selected={active === t.id}
          className={`lt-tab${t.desc ? ' lt-tab--rich' : ''}`}
          onClick={() => onChange(t.id)}
        >
          {t.label}
          {t.desc && <span className="lt-tab__sub">{t.desc}</span>}
        </button>
      ))}
    </div>
  );
}
