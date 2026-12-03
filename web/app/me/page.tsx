import Link from "next/link";
import BarChart from "@/components/BarChart";
import Kpi from "@/components/Kpi";
import PageHead, { currentMonth, monthName } from "@/components/PageHead";
import { FISCAL_LABELS, FLAG_LABELS, dateTime, money } from "@/lib/format";
import { describeFlag } from "@/lib/flags";
import { getSupabase, type MyData, type MyReceipt } from "@/lib/supabase";

export const dynamic = "force-dynamic";
export const metadata = { robots: { index: false, follow: false } };

const KIND_LABELS: Record<string, string> = {
  fiscal: "Fiskal chek",
  cashier: "Kassa cheki",
  card_slip: "Terminal cheki",
  other: "Chek",
};

type Group = { key: string; purchaseId: number | null; receipts: MyReceipt[] };

function groupByPurchase(receipts: MyReceipt[]): Group[] {
  const groups: Group[] = [];
  const byPurchase = new Map<number, Group>();
  for (const r of receipts) {
    if (r.purchase_id === null) {
      groups.push({ key: `r${r.id}`, purchaseId: null, receipts: [r] });
      continue;
    }
    let g = byPurchase.get(r.purchase_id);
    if (!g) {
      g = { key: `p${r.purchase_id}`, purchaseId: r.purchase_id, receipts: [] };
      byPurchase.set(r.purchase_id, g);
      groups.push(g);
    }
    g.receipts.push(r);
  }
  return groups;
}

function ReceiptRow({ r, token }: { r: MyReceipt; token: string }) {
  const items = r.items ?? [];
  const problems = r.flags.map((f) => describeFlag(f.type, f.detail));
  return (
    <div style={{ borderTop: "1px solid var(--border)", padding: "10px 0" }}>
      <div className="receipt" style={{ borderTop: "none", padding: 0 }}>
        <span>
          {KIND_LABELS[r.receipt_kind ?? "other"] ?? "Chek"}
          {r.fiscal_status ? <span className="muted"> · {FISCAL_LABELS[r.fiscal_status] ?? r.fiscal_status}</span> : null}{" "}
          {r.flags.map((f, i) => (
            <span key={i} className={`pill ${f.type === "overcharge" ? "warn" : "bad"}`} style={{ marginLeft: 4 }}>{FLAG_LABELS[f.type] ?? f.type}</span>
          ))}
        </span>
        <strong>{money(r.total)}</strong>
      </div>
      <Link href={`/me/${r.id}?t=${encodeURIComponent(token)}`} style={{ fontSize: 14 }}>Batafsil: rasm, soliq.uz, mahsulotlar →</Link>
      {problems.some((p) => p.length) ? (
        <ul className="problems">
          {problems.flatMap((lines, i) => lines.map((line, j) => (
            <li key={`${i}-${j}`} className={line.startsWith("– ") ? "sub" : undefined}>{line}</li>
          )))}
        </ul>
      ) : null}
      {items.length ? (
        <details className="receipt-more">
          <summary>{items.length} ta mahsulot</summary>
          <table className="items"><tbody>
            {items.map((it, i) => (
              <tr key={i}>
                <td>{it.name}{it.qty !== null && Number(it.qty) !== 1 ? <span className="muted"> × {Number(it.qty)}</span> : null}</td>
                <td>{money(it.line_total)}</td>
              </tr>
            ))}
            {r.vat ? <tr><td className="muted">shu jumladan QQS</td><td className="muted">{money(r.vat)}</td></tr> : null}
          </tbody></table>
        </details>
      ) : null}
    </div>
  );
}

function Message({ text }: { text: string }) {
  return (
    <>
      <PageHead title="Mening cheklarim" />
      <p className="note">{text}</p>
    </>
  );
}

/** One status per receipt for the table, like the bot card. */
function status(r: MyReceipt): { label: string; tone: string } {
  const types = new Set(r.flags.map((f) => f.type));
  if (types.has("fiscal") || types.has("math") || types.has("vat")) return { label: "Xato bor", tone: "bad" };
  if (types.has("overcharge")) return { label: "Narx yuqori", tone: "warn" };
  if (types.has("cross_check")) return { label: "Cheklar mos emas", tone: "warn" };
  if (r.fiscal_status === "verified") return { label: "Tasdiqlandi", tone: "good" };
  if (r.fiscal_status === "no_qr") return { label: "QR yo‘q", tone: "bad" };
  return { label: "Tekshirilmagan", tone: "" };
}

const shortDate = (iso: string) =>
  new Date(iso).toLocaleDateString("ru-RU", { timeZone: "Asia/Tashkent", day: "2-digit", month: "2-digit", year: "numeric" });

export default async function MyReceiptsPage({ searchParams }: { searchParams: Promise<{ t?: string }> }) {
  const { t: token } = await searchParams;
  const supabase = getSupabase();
  if (!supabase) return <Message text="Supabase ulanmagan." />;
  if (!token) return <Message text="Bu sahifa botdagi /dashboard havolasi orqali ochiladi." />;

  const { data, error } = await supabase.rpc("dashboard_my_receipts", { p_token: token });
  if (error) return <Message text={`Ma’lumotni yuklab bo‘lmadi: ${error.message}`} />;
  if (!data) return <Message text="Havola eskirgan yoki noto‘g‘ri. Botda /dashboard ni qayta yuboring." />;

  const my = data as MyData;
  const groups = groupByPurchase(my.receipts);
  const purchaseFlags = new Map<number, number>();
  for (const f of my.purchase_flags) purchaseFlags.set(f.purchase_id, (purchaseFlags.get(f.purchase_id) ?? 0) + 1);

  const thisMonth = currentMonth();
  const totals = new Map<string, number>();
  for (const m of my.monthly) totals.set(m.month, (totals.get(m.month) ?? 0) + Number(m.amount));
  const months = [...totals.keys()].sort().slice(-6);
  const monthSpent = totals.get(thisMonth) ?? 0;
  const withProblems = my.receipts.filter((r) => r.flags.length > 0).length + my.purchase_flags.length;
  const verified = my.receipts.filter((r) => r.fiscal_status === "verified").length;
  const overcharges = my.receipts.flatMap((r) =>
    r.flags.filter((f) => f.type === "overcharge").map((f) => ({ r, d: f.detail as Record<string, any> })));
  const extraPaid = overcharges.reduce((s, o) => s + Math.max(0, Number(o.d.price ?? 0) - Number(o.d.median ?? 0)), 0);
  const recent = [...my.receipts]
    .sort((a, b) => b.purchased_at.localeCompare(a.purchased_at))
    .slice(0, 8);

  return (
    <>
      <PageHead title="Mening cheklarim" lead="Faqat sizga ko‘rinadi. Havola 24 soat amal qiladi." />

      <div className="kpis">
        <Kpi label="Shu oy xarajat" value={money(monthSpent)} sub={`${monthName(thisMonth)}, cheklar bo‘yicha`} />
        <Kpi label="Topilgan xatolar" value={withProblems} tone={withProblems ? "warn" : undefined} sub={`${my.receipts.length} ta chekdan`} />
        <Kpi label="soliq.uz bilan mos" value={verified} tone="good" sub="rasmiy chek bilan tasdiqlangan" />
        <Kpi label="Ortiqcha to‘langan" value={money(extraPaid)} sub="odatdagi narxga nisbatan" />
      </div>

      <div className="grid-main">
        <div className="card">
          <div className="card-head"><h2>Oylik xarajatlar</h2><span className="muted">so‘m</span></div>
          {months.length === 0 ? (
            <p className="muted">Hali ma’lumot yo‘q.</p>
          ) : (
            <BarChart bars={months.map((m) => ({
              label: monthName(m, true), value: totals.get(m) ?? 0, display: money(totals.get(m) ?? 0).replace(" so'm", ""),
              highlight: m === thisMonth || (m === months[months.length - 1] && !totals.has(thisMonth)),
            }))} />
          )}
        </div>
        <div className="card">
          <div className="card-head"><h2>Narx ogohlantirishlari</h2></div>
          {overcharges.length === 0 ? (
            <p className="muted">Qimmat narx topilmadi.</p>
          ) : (
            <ul className="alerts">
              {overcharges.slice(0, 5).map(({ r, d }, i) => (
                <li key={i}>
                  <span>
                    <span className="t">{String(d.name ?? "Mahsulot")}</span>
                    <span className="s">{r.store_name ?? "Do‘kon"}: {money(Number(d.price))}, odatda {money(Number(d.median))}</span>
                  </span>
                  <span className="pill warn">+{String(d.percent_above)}%</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>

      <div className="card section">
        <div className="card-head"><h2>So‘nggi cheklar</h2><span className="muted">batafsil uchun bosing</span></div>
        {recent.length === 0 ? (
          <p className="muted">Hali chek yo‘q. Botga chek rasmini yuboring.</p>
        ) : (
          <div className="scroll">
            <table className="list">
              <thead><tr><th>Do‘kon</th><th className="hide-sm">Sana</th><th>Summa</th><th className="hide-sm">QQS</th><th>Holat</th></tr></thead>
              <tbody>
                {recent.map((r) => {
                  const st = status(r);
                  const href = `/me/${r.id}?t=${encodeURIComponent(token)}`;
                  return (
                    <tr key={r.id} className="link">
                      <td><Link href={href}>{r.store_name ?? "Noma’lum do‘kon"}</Link></td>
                      <td className="muted hide-sm">{shortDate(r.purchased_at)}</td>
                      <td>{money(r.total)}</td>
                      <td className="muted hide-sm">{r.vat ? money(r.vat) : "—"}</td>
                      <td><Link href={href}><span className={`pill ${st.tone}`}>{st.label}</span></Link></td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <h2 className="section" style={{ marginBottom: 12 }}>Xaridlar</h2>
      {groups.length === 0 ? (
        <p className="note">Hali chek yo‘q. Botga chek rasmini yuboring.</p>
      ) : (
        groups.map((g) => {
          const first = g.receipts[0];
          const status = first.cross_check_status;
          const crossFlags = g.purchaseId !== null ? purchaseFlags.get(g.purchaseId) ?? 0 : 0;
          return (
            <div className="card purchase" key={g.key}>
              <h3>
                <span>{first.store_name ?? "Noma’lum do‘kon"}</span>
                <span className="muted">{dateTime(first.purchased_at)}</span>
              </h3>
              {g.receipts.length > 1 ? (
                <p className="muted" style={{ margin: "0 0 6px" }}>
                  {g.receipts.length} ta chek bitta xarid{" "}
                  {status === "match" ? <span className="pill good">Mos</span> : null}
                  {crossFlags > 0 ? <span className="pill bad">{crossFlags} ta farq</span> : null}
                </p>
              ) : null}
              {g.receipts.map((r) => (
                <ReceiptRow key={r.id} r={r} token={token} />
              ))}
              {g.purchaseId !== null && crossFlags > 0 ? (
                <ul className="problems">
                  {my.purchase_flags.filter((f) => f.purchase_id === g.purchaseId)
                    .flatMap((f, i) => describeFlag("cross_check", f.detail).map((line, j) => <li key={`${i}-${j}`}>{line}</li>))}
                </ul>
              ) : null}
            </div>
          );
        })
      )}
    </>
  );
}
