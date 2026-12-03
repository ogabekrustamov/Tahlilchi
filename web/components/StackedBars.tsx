export type Segment = { key: string; value: number; color: string; title: string };
export type BarRow = { label: string; segments: Segment[]; display?: string };

/** Horizontal stacked bars in plain HTML/CSS (no chart library). */
export default function StackedBars({ rows }: { rows: BarRow[] }) {
  const max = Math.max(1, ...rows.map((r) => r.segments.reduce((s, x) => s + x.value, 0)));
  return (
    <div className="bars">
      {rows.map((r) => {
        const total = r.segments.reduce((s, x) => s + x.value, 0);
        return (
          <div className="bar-row" key={r.label}>
            <div className="bar-label" title={r.label}>{r.label}</div>
            <div className="bar-track" role="img" aria-label={`${r.label}: ${r.display ?? total}`}>
              {r.segments.filter((s) => s.value > 0).map((s) => (
                <div
                  key={s.key}
                  className="bar-seg"
                  title={s.title}
                  style={{ width: `${(s.value / max) * 100}%`, background: s.color }}
                />
              ))}
            </div>
            <div className="bar-value">{r.display ?? total}</div>
          </div>
        );
      })}
    </div>
  );
}

export function Legend({ items }: { items: { label: string; color: string }[] }) {
  return (
    <div className="legend">
      {items.map((i) => (
        <span key={i.label}><span className="swatch" style={{ background: i.color }} />{i.label}</span>
      ))}
    </div>
  );
}
