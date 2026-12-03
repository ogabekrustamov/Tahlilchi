import PageHead from "@/components/PageHead";
import StackedBars, { Legend } from "@/components/StackedBars";
import { FLAG_COLORS, FLAG_LABELS, dateTime } from "@/lib/format";
import { getSupabase, type RecentFlag, type StoreFlagRow } from "@/lib/supabase";

export const revalidate = 60;

const TYPES = Object.keys(FLAG_LABELS);
const TOP_STORES = 10;

export default async function FlagsPage() {
  const supabase = getSupabase();
  let byStore: StoreFlagRow[] = [];
  let recent: RecentFlag[] = [];
  let error: string | null = null;
  if (supabase) {
    const [a, b] = await Promise.all([
      supabase.from("v_flags_by_store").select("*").limit(5000),
      supabase.from("v_recent_flags").select("*"),
    ]);
    error = a.error?.message ?? b.error?.message ?? null;
    byStore = (a.data ?? []) as StoreFlagRow[];
    recent = (b.data ?? []) as RecentFlag[];
  }

  const stores = new Map<number, { name: string; counts: Record<string, number>; total: number }>();
  for (const r of byStore) {
    const s = stores.get(r.store_id) ?? { name: r.store_name, counts: {}, total: 0 };
    s.counts[r.type] = (s.counts[r.type] ?? 0) + Number(r.flag_count);
    s.total += Number(r.flag_count);
    stores.set(r.store_id, s);
  }
  const top = [...stores.values()].sort((a, b) => b.total - a.total).slice(0, TOP_STORES);

  return (
    <>
      <PageHead title="Ogohlantirishlar" lead="Qaysi do‘konlarning cheklarida eng ko‘p muammo topilgan." />
      {!supabase ? (
        <p className="note">Supabase ulanmagan: NEXT_PUBLIC_SUPABASE_URL va NEXT_PUBLIC_SUPABASE_ANON_KEY ni kiriting.</p>
      ) : error ? (
        <p className="note">Ma’lumotni yuklab bo‘lmadi: {error}</p>
      ) : (
        <>
          {top.length === 0 ? (
            <p className="note">Hali ogohlantirish yo‘q.</p>
          ) : (
            <div className="card">
              <h2>Do‘konlar bo‘yicha</h2>
              <Legend items={TYPES.map((t) => ({ label: FLAG_LABELS[t], color: FLAG_COLORS[t] }))} />
              <StackedBars
                rows={top.map((s) => ({
                  label: s.name,
                  segments: TYPES.map((t) => ({
                    key: t,
                    value: s.counts[t] ?? 0,
                    color: FLAG_COLORS[t],
                    title: `${FLAG_LABELS[t]}: ${s.counts[t] ?? 0}`,
                  })),
                }))}
              />
            </div>
          )}

          {recent.length === 0 ? (
            <p className="note section">Hali ogohlantirish yo‘q.</p>
          ) : (
            <div className="card section">
              <h2>So‘nggi ogohlantirishlar</h2>
              <ul className="alerts">
                {recent.map((f) => (
                  <li key={f.id}>
                    <span>
                      <strong>{f.store_name}</strong>{" "}
                      <span className={`pill ${f.type === "overcharge" || f.type === "cross_check" ? "warn" : "bad"}`}>{FLAG_LABELS[f.type] ?? f.type}</span>
                    </span>
                    <span className="muted">{dateTime(f.created_at)}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </>
      )}
    </>
  );
}
