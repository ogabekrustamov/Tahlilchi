import Link from "next/link";
import { createClient } from "@supabase/supabase-js";
import Nav from "@/components/Nav";
import { describeFlag } from "@/lib/flags";
import { FISCAL_LABELS, FLAG_LABELS, dateTime, money } from "@/lib/format";
import { portalExpired, soliqUrl } from "@/lib/soliq";
import { getSupabase, type MyItem } from "@/lib/supabase";

export const dynamic = "force-dynamic";
export const metadata = { robots: { index: false, follow: false } };

const PHOTO_TTL_S = 600;

type Detail = {
  id: number;
  purchase_id: number | null;
  receipt_kind: string | null;
  store_name: string | null;
  store_tax_id: string | null;
  purchased_at: string | null;
  created_at: string;
  total: number | null;
  vat: number | null;
  payment_method: string | null;
  fiscal_status: string | null;
  fiscal_total: number | null;
  qr_raw: string | null;
  fiscal_module: string | null;
  fiscal_receipt_number: string | null;
  fiscal_sign: string | null;
  image_path: string | null;
  items: MyItem[];
  flags: { type: string; detail: Record<string, unknown> }[];
  purchase_flags: Record<string, unknown>[];
};

const KIND: Record<string, string> = { fiscal: "Fiskal chek", cashier: "Kassa cheki", card_slip: "Terminal cheki", other: "Chek" };
const PAYMENT: Record<string, string> = { card: "karta", cash: "naqd", mixed: "aralash", other: "boshqa" };

/** Short-lived link to the private photo. Needs SUPABASE_SERVICE_KEY on the server (never sent to the browser). */
async function photoUrl(path: string | null): Promise<string | null> {
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL;
  const key = process.env.SUPABASE_SERVICE_KEY;
  if (!path || !url || !key) return null;
  const admin = createClient(url, key, { auth: { persistSession: false } });
  const { data } = await admin.storage.from(process.env.SUPABASE_BUCKET || "receipts").createSignedUrl(path, PHOTO_TTL_S);
  return data?.signedUrl ?? null;
}

function Shell({ token, children }: { token?: string; children: React.ReactNode }) {
  return (
    <>
      <Nav active="/me" />
      {token ? <p style={{ margin: "0 0 12px" }}><Link href={`/me?t=${encodeURIComponent(token)}`}>← Mening cheklarim</Link></p> : null}
      {children}
    </>
  );
}

export default async function ReceiptPage({
  params, searchParams,
}: { params: Promise<{ id: string }>; searchParams: Promise<{ t?: string }> }) {
  const { id } = await params;
  const { t: token } = await searchParams;
  const supabase = getSupabase();
  if (!supabase || !token || !/^\d+$/.test(id)) {
    return <Shell><p className="note">Bu sahifa botdagi “🌐 Cheklarim (veb)” havolasi orqali ochiladi.</p></Shell>;
  }
  const { data, error } = await supabase.rpc("dashboard_my_receipt", { p_token: token, p_receipt_id: Number(id) });
  if (error) return <Shell token={token}><p className="note">Ma’lumotni yuklab bo‘lmadi: {error.message}</p></Shell>;
  if (!data) return <Shell token={token}><p className="note">Chek topilmadi yoki havola eskirgan. Botda havolani qayta oling.</p></Shell>;

  const r = data as Detail;
  const link = soliqUrl(r);
  const expired = portalExpired(r.purchased_at);
  const photo = await photoUrl(r.image_path);
  const problems = [
    ...r.flags.map((f) => describeFlag(f.type, f.detail)),
    ...r.purchase_flags.map((d) => describeFlag("cross_check", d)),
  ];

  return (
    <Shell token={token}>
      <h1>{r.store_name ?? "Noma’lum do‘kon"}</h1>
      <p className="lead">
        {KIND[r.receipt_kind ?? "other"] ?? "Chek"} · {r.purchased_at ? dateTime(r.purchased_at) : "sana noma’lum"}
        {r.store_tax_id ? ` · STIR ${r.store_tax_id}` : ""}
      </p>

      <div className="grid2">
        <div className="card">
          <table className="items"><tbody>
            <tr><td><strong>Jami</strong></td><td><strong>{money(r.total)}</strong></td></tr>
            {r.vat ? <tr><td className="muted">shu jumladan QQS</td><td className="muted">{money(r.vat)}</td></tr> : null}
            {r.payment_method ? <tr><td className="muted">To‘lov</td><td className="muted">{PAYMENT[r.payment_method] ?? r.payment_method}</td></tr> : null}
          </tbody></table>

          <h2>soliq.uz</h2>
          <p style={{ margin: "0 0 8px" }}>
            {r.fiscal_status ? <span className={`pill ${r.fiscal_status === "verified" ? "good" : r.fiscal_status === "qr_unverified" ? "" : "bad"}`}>
              {FISCAL_LABELS[r.fiscal_status] ?? r.fiscal_status}</span> : null}
            {r.fiscal_total !== null && r.fiscal_status !== "verified" ? <span className="muted"> · soliq.uz da {money(r.fiscal_total)}</span> : null}
          </p>
          {link && !expired ? (
            <a className="cta" href={link} target="_blank" rel="noopener noreferrer">soliq.uz da ochish</a>
          ) : link && expired ? (
            <p className="note">soliq.uz chekni xariddan keyin faqat 48 soat ko‘rsatadi. Bu chek {r.purchased_at ? dateTime(r.purchased_at) : ""} da olingan, havola endi ishlamaydi.</p>
          ) : (
            <p className="note">Chekda fiskal QR kod topilmadi.</p>
          )}

          <h2>Muammolar</h2>
          {problems.some((p) => p.length) ? (
            <ul className="problems">
              {problems.flatMap((lines, i) => lines.map((line, j) => (
                <li key={`${i}-${j}`} className={line.startsWith("– ") ? "sub" : undefined}>{line}</li>
              )))}
            </ul>
          ) : <p className="muted">Muammo topilmadi.</p>}

          <h2>Mahsulotlar</h2>
          {r.items.length ? (
            <table className="items"><tbody>
              {r.items.map((it, i) => (
                <tr key={i}>
                  <td>{it.name}<span className="sub">{it.qty !== null ? `${Number(it.qty)} × ${money(it.unit_price)}` : ""}</span></td>
                  <td>{money(it.line_total)}</td>
                </tr>
              ))}
            </tbody></table>
          ) : <p className="muted">Mahsulotlar ro‘yxati yo‘q (masalan, terminal cheki).</p>}
        </div>

        <div className="card">
          <h2 style={{ marginTop: 0 }}>Chek rasmi</h2>
          {photo ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={photo} alt="Chek rasmi" style={{ width: "100%", borderRadius: 8, display: "block" }} />
          ) : (
            <p className="note">Rasm mavjud emas.</p>
          )}
        </div>
      </div>
      <footer>Yuborilgan: {dateTime(r.created_at)}. Rasm havolasi 10 daqiqa amal qiladi.</footer>
    </Shell>
  );
}
