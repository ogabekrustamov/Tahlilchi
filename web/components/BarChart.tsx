export type Bar = { label: string; value: number; display: string; highlight?: boolean };

/** Vertical bars in plain HTML/CSS. One bar can be highlighted (dark), the rest are grey. */
export default function BarChart({ bars, height = 180 }: { bars: Bar[]; height?: number }) {
  const max = Math.max(1, ...bars.map((b) => b.value));
  return (
    <div className="vbars" style={{ height: height + 28 }}>
      {bars.map((b) => (
        <div className="vbar" key={b.label} title={`${b.label}: ${b.display}`}>
          <div className="vbar-col" style={{ height }}>
            <span className="vbar-val">{b.display}</span>
            <div className={`vbar-fill${b.highlight ? " hl" : ""}`} style={{ height: `${Math.max(2, (b.value / max) * 100)}%` }} />
          </div>
          <div className="vbar-label">{b.label}</div>
        </div>
      ))}
    </div>
  );
}
