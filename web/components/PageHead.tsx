const MONTHS = ["Yanvar", "Fevral", "Mart", "Aprel", "May", "Iyun", "Iyul", "Avgust", "Sentabr", "Oktabr", "Noyabr", "Dekabr"];

export function monthName(ym: string, short = false): string {
  const m = Number(ym.slice(5, 7)) - 1;
  const name = MONTHS[m] ?? ym;
  return short ? name.slice(0, 3) : name;
}

export function currentMonth(): string {
  return new Date().toLocaleDateString("sv-SE", { timeZone: "Asia/Tashkent" }).slice(0, 7);
}

export default function PageHead({ title, lead, right }: { title: string; lead?: React.ReactNode; right?: React.ReactNode }) {
  const ym = currentMonth();
  return (
    <div className="page-head">
      <div>
        <h1>{title}</h1>
        {lead ? <p className="lead">{lead}</p> : null}
      </div>
      {right ?? <span className="chip">{monthName(ym)} {ym.slice(0, 4)}</span>}
    </div>
  );
}
