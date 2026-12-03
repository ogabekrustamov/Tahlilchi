import Link from "next/link";
import Nav from "@/components/Nav";
import { getSupabase, type PublicStats } from "@/lib/supabase";

export const revalidate = 60;

const BOT_URL = process.env.NEXT_PUBLIC_BOT_URL;

function pct(part: number, whole: number): string {
  return whole > 0 ? `${Math.round((part / whole) * 100)}%` : "—";
}

export default async function HomePage() {
  const supabase = getSupabase();
  let stats: PublicStats | null = null;
  if (supabase) {
    const res = await supabase.from("v_public_stats").select("*").maybeSingle();
    stats = (res.data as PublicStats | null) ?? null;
  }
  const n = (v: number | undefined) => Number(v ?? 0).toLocaleString("ru-RU").replace(/ /g, " ");

  return (
    <>
      <Nav active="/" />
      <section className="hero">
        <h1>Chekingizni tekshiring</h1>
        <p className="lead">
          Tahlilchi Telegram boti do‘kon chekini o‘qiydi, hisob-kitob va QQSni tekshiradi, chekni soliq.uz dagi
          rasmiy chek bilan solishtiradi va narx boshqa do‘konlardan qimmat bo‘lsa ogohlantiradi.
        </p>
        {BOT_URL ? <a className="cta" href={BOT_URL}>Botni ochish</a> : null}
      </section>

      <h2>Hozirgacha</h2>
      {stats ? (
        <div className="tiles">
          <div className="tile"><div className="num">{n(stats.receipts_checked)}</div><div className="lbl">chek tekshirildi</div></div>
          <div className="tile warn">
            <div className="num">{n(stats.receipts_with_problems)}</div>
            <div className="lbl">chekda muammo topildi ({pct(stats.receipts_with_problems, stats.receipts_checked)})</div>
          </div>
          <div className="tile accent"><div className="num">{n(stats.fiscal_verified)}</div><div className="lbl">soliq.uz bilan mos</div></div>
          <div className="tile warn"><div className="num">{n(stats.fiscal_mismatch)}</div><div className="lbl">soliq.uz bilan farq</div></div>
          <div className="tile warn"><div className="num">{n(stats.fiscal_no_qr)}</div><div className="lbl">fiskal chek berilmagan</div></div>
          <div className="tile warn"><div className="num">{n(stats.overcharges)}</div><div className="lbl">qimmat narx</div></div>
        </div>
      ) : (
        <p className="note">Statistika hozircha mavjud emas.</p>
      )}

      <div className="grid2" style={{ marginTop: 20 }}>
        <div className="card">
          <h2 style={{ marginTop: 0 }}>Qanday ishlaydi</h2>
          <ol className="steps">
            <li>Botga chek rasmini yuboring.</li>
            <li>Bot summalar, QQS va sanani tekshiradi.</li>
            <li>Chekni soliq.uz dagi rasmiy chek bilan mahsulotma-mahsulot solishtiradi.</li>
            <li>Narxlarni boshqa do‘konlar bilan solishtirib, arzonroq joyni ko‘rsatadi.</li>
            <li>Muammo bo‘lsa, shikoyat matnini tayyorlab beradi. Siz o‘zingiz yuborasiz.</li>
          </ol>
        </div>
        <div className="card">
          <h2 style={{ marginTop: 0 }}>Bu saytda</h2>
          <ul className="steps">
            <li><Link href="/prices">Narxlar</Link>: {stats ? `${n(stats.products_with_prices)} ta mahsulot, ${n(stats.stores_with_prices)} ta do‘kon` : "mahsulotlar va do‘konlar"}, eng arzoni belgilangan.</li>
            <li><Link href="/flags">Ogohlantirishlar</Link>: qaysi do‘konlarda eng ko‘p muammo topilgan.</li>
            <li>Mening cheklarim: botdagi “🌐 Cheklarim (veb)” tugmasi orqali, faqat sizga.</li>
          </ul>
        </div>
      </div>
      <footer>Shaxsiy ma’lumotlar ko‘rsatilmaydi. Tahlilchi sizning nomingizdan hech narsa yubormaydi.</footer>
    </>
  );
}
