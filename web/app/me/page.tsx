import Nav from "@/components/Nav";
import StackedBars, { Legend } from "@/components/StackedBars";
import {
  CATEGORY_COLORS, CATEGORY_LABELS, FISCAL_LABELS, FLAG_LABELS, dateTime, money,
} from "@/lib/format";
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

function Message({ text }: { text: string }) {
  return (
    <>
      <Nav active="/me" />
      <h1>Mening cheklarim</h1>
      <p className="note">{text}</p>
    </>
  );
}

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

  const months = [...new Set(my.monthly.map((m) => m.month))].sort();
  const categories = [...new Set(my.monthly.map((m) => m.category))];
  const monthRows = months.map((month) => {
    const segments = categories.map((c) => {
      const amount = my.monthly.find((m) => m.month === month && m.category === c)?.amount ?? 0;
      return {
        key: c, value: Number(amount), color: CATEGORY_COLORS[c] ?? "var(--c5)",
        title: `${CATEGORY_LABELS[c] ?? c}: ${money(Number(amount))}`,
      };
    });
    return { label: month, segments, display: money(segments.reduce((s, x) => s + x.value, 0)) };
  });

  return (
    <>
      <Nav active="/me" />
      <h1>Mening cheklarim</h1>
      <p className="lead">Faqat sizga ko‘rinadi. Havola 24 soat amal qiladi.</p>

      <h2>Oylik xarajat</h2>
      {monthRows.length === 0 ? (
        <p className="note">Hali ma’lumot yo‘q.</p>
      ) : (
        <div className="card">
          <Legend items={categories.map((c) => ({ label: CATEGORY_LABELS[c] ?? c, color: CATEGORY_COLORS[c] ?? "var(--c5)" }))} />
          <StackedBars rows={monthRows} />
        </div>
      )}

      <h2>Xaridlar</h2>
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
                <div className="receipt" key={r.id}>
                  <span>
                    {KIND_LABELS[r.receipt_kind ?? "other"] ?? "Chek"}
                    {r.fiscal_status ? <span className="muted"> · {FISCAL_LABELS[r.fiscal_status] ?? r.fiscal_status}</span> : null}{" "}
                    {r.flags.map((f, i) => (
                      <span key={i} className="pill bad" style={{ marginLeft: 4 }}>{FLAG_LABELS[f.type] ?? f.type}</span>
                    ))}
                  </span>
                  <strong>{money(r.total)}</strong>
                </div>
              ))}
            </div>
          );
        })
      )}
    </>
  );
}
