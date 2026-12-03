import Link from "next/link";
import BarChart from "@/components/BarChart";
import Kpi from "@/components/Kpi";
import PageHead from "@/components/PageHead";
import { FLAG_LABELS, dateTime, money, unitLabel } from "@/lib/format";
import { getSupabase, type PriceRow, type PublicStats, type RecentFlag, type StoreFlagRow } from "@/lib/supabase";

export const revalidate = 60;

const BOT_URL = process.env.NEXT_PUBLIC_BOT_URL;

const n = (v: number | undefined) => Number(v ?? 0).toLocaleString("ru-RU").replace(/ /g, " ");
const pct = (part: number, whole: number) => (whole > 0 ? `${Math.round((part / whole) * 100)}%` : "—");

const FLAG_TONE: Record<string, string> = { overcharge: "warn", fiscal: "bad", math: "bad", vat: "bad", cross_check: "warn" };

type Spread = { name: string; unit: string; size: number; min: PriceRow; max: PriceRow; gap: number };

function spreads(rows: PriceRow[]): Spread[] {
  const byProduct = new Map<number, PriceRow[]>();
  for (const r of rows) byProduct.set(r.product_id, [...(byProduct.get(r.product_id) ?? []), r]);
  const out: Spread[] = [];
  for (const list of byProduct.values()) {
    if (list.length < 2) continue;
    const sorted = [...list].sort((a, b) => a.median_unit_price - b.median_unit_price);
    const min = sorted[0];
    const max = sorted[sorted.length - 1];
    if (!min.median_unit_price) continue;
    out.push({
      name: min.canonical_name, unit: min.unit, size: min.unit_size, min, max,
      gap: Math.round(((max.median_unit_price - min.median_unit_price) / min.median_unit_price) * 100),
    });
  }
  return out.sort((a, b) => b.gap - a.gap);
}

export default async function HomePage() {
  const supabase = getSupabase();
  let stats: PublicStats | null = null;
  let prices: PriceRow[] = [];
  let byStore: StoreFlagRow[] = [];
  let recent: RecentFlag[] = [];
  let error: string | null = null;
  if (supabase) {
    const [s, p, f, r] = await Promise.all([
      supabase.from("v_public_stats").select("*").maybeSingle(),
      supabase.from("v_prices_by_store").select("*").limit(5000),
      supabase.from("v_flags_by_store").select("*").limit(5000),
      supabase.from("v_recent_flags").select("*").limit(8),
    ]);
    error = s.error?.message ?? p.error?.message ?? null;
    stats = (s.data as PublicStats | null) ?? null;
    prices = (p.data ?? []) as PriceRow[];
    byStore = (f.data ?? []) as StoreFlagRow[];
    recent = (r.data ?? []) as RecentFlag[];
  }

  const storeTotals = new Map<string, number>();
  for (const r of byStore) storeTotals.set(r.store_name, (storeTotals.get(r.store_name) ?? 0) + Number(r.flag_count));
  const topStores = [...storeTotals.entries()].sort((a, b) => b[1] - a[1]).slice(0, 7);
  const topGaps = spreads(prices).slice(0, 5);

  return (
    <>
      <PageHead
        title="Boshqaruv paneli"
        lead="Tahlilchi boti tekshirgan cheklar va do‘konlardagi narxlar. Faqat umumiy raqamlar, shaxsiy ma’lumotlarsiz."
      />

      {!supabase ? (
        <p className="note">Supabase ulanmagan: NEXT_PUBLIC_SUPABASE_URL va NEXT_PUBLIC_SUPABASE_ANON_KEY ni kiriting.</p>
      ) : error ? (
        <p className="note">Ma’lumotni yuklab bo‘lmadi: {error}</p>
      ) : null}

      <div className="kpis">
        <Kpi label="Tekshirilgan cheklar" value={n(stats?.receipts_checked)} sub="jami" />
        <Kpi
          label="Muammo topilgan cheklar" value={n(stats?.receipts_with_problems)} tone="warn"
          sub={stats ? `${pct(stats.receipts_with_problems, stats.receipts_checked)} cheklarda` : undefined}
        />
        <Kpi
          label="soliq.uz bilan mos" value={n(stats?.fiscal_verified)} tone="good"
          sub={stats ? `${n(stats.fiscal_mismatch)} ta farq, ${n(stats.fiscal_no_qr)} ta fiskal chek yo‘q` : undefined}
        />
        <Kpi
          label="Qimmat narxlar" value={n(stats?.overcharges)}
          sub={stats ? `${n(stats.products_with_prices)} mahsulot, ${n(stats.stores_with_prices)} do‘kon` : undefined}
        />
      </div>

      <div className="grid-main">
        <div className="card">
          <div className="card-head"><h2>Do‘konlar bo‘yicha ogohlantirishlar</h2><Link className="muted" href="/flags">Barchasi →</Link></div>
          {topStores.length === 0 ? (
            <p className="muted">Hali ogohlantirish yo‘q. Botga chek yuboring.</p>
          ) : (
            <BarChart bars={topStores.map(([name, count], i) => ({ label: name, value: count, display: n(count), highlight: i === 0 }))} />
          )}
        </div>
        <div className="card">
          <div className="card-head"><h2>Narx farqlari</h2><Link className="muted" href="/prices">Narxlar →</Link></div>
          {topGaps.length === 0 ? (
            <p className="muted">Hali narxlar yo‘q.</p>
          ) : (
            <ul className="alerts">
              {topGaps.map((g) => (
                <li key={g.name}>
                  <span>
                    <span className="t">{g.name} <span className="muted" style={{ fontWeight: 400 }}>{unitLabel(g.unit, g.size)}</span></span>
                    <span className="s">{g.min.store_name}da {money(g.min.median_unit_price)}, {g.max.store_name}da {money(g.max.median_unit_price)}</span>
                  </span>
                  <span className={`pill ${g.gap >= 30 ? "warn" : ""}`}>+{g.gap}%</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>

      <div className="card section">
        <div className="card-head"><h2>So‘nggi ogohlantirishlar</h2><span className="muted">shaxsiy ma’lumotlarsiz</span></div>
        {recent.length === 0 ? (
          <p className="muted">Hali ogohlantirish yo‘q.</p>
        ) : (
          <div className="scroll">
            <table className="list">
              <thead><tr><th>Do‘kon</th><th className="hide-sm">Sana</th><th>Turi</th></tr></thead>
              <tbody>
                {recent.map((f) => (
                  <tr key={f.id}>
                    <td>{f.store_name}</td>
                    <td className="muted hide-sm">{dateTime(f.created_at)}</td>
                    <td><span className={`pill ${FLAG_TONE[f.type] ?? ""}`}>{FLAG_LABELS[f.type] ?? f.type}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <div className="grid2 section">
        <div className="card">
          <h2>Qanday ishlaydi</h2>
          <ol className="steps">
            <li>Botga chek rasmini yuboring.</li>
            <li>Bot summalar, QQS va sanani tekshiradi.</li>
            <li>Chekni soliq.uz dagi rasmiy chek bilan mahsulotma-mahsulot solishtiradi.</li>
            <li>Narxlarni boshqa do‘konlar bilan solishtirib, arzonroq joyni ko‘rsatadi.</li>
            <li>Muammo bo‘lsa, shikoyat matnini tayyorlab beradi. Siz o‘zingiz yuborasiz.</li>
          </ol>
        </div>
        <div className="card">
          <h2>Cheklaringiz</h2>
          <p className="muted" style={{ marginTop: 0 }}>
            Shaxsiy xarajatlar va cheklar botdagi “🌐 Cheklarim (veb)” tugmasi orqali ochiladi. Faqat sizga ko‘rinadi.
          </p>
          {BOT_URL ? <a className="cta" href={BOT_URL}>Botni ochish</a> : null}
        </div>
      </div>
      <footer>Manba: foydalanuvchilar yuborgan cheklar va Markaziy bankning ochiq narxlari (narxtahlil.uz).</footer>
    </>
  );
}
