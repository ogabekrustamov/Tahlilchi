import Nav from "@/components/Nav";
import PriceTable from "@/components/PriceTable";
import { getSupabase, type PriceRow } from "@/lib/supabase";

export const revalidate = 60;

export default async function PricesPage() {
  const supabase = getSupabase();
  let rows: PriceRow[] = [];
  let error: string | null = null;
  if (supabase) {
    const res = await supabase.from("v_prices_by_store").select("*").limit(5000);
    if (res.error) error = res.error.message;
    else rows = (res.data ?? []) as PriceRow[];
  }

  return (
    <>
      <Nav active="/prices" />
      <h1>Narxlar</h1>
      <p className="lead">
        Oxirgi 30 kundagi o‘rtacha (mediana) narx, 1 kg, 1 l yoki 1 dona uchun.
        Eng arzon do‘kon yashil rangda, “Farq” eng qimmati qancha qimmatligini ko‘rsatadi.
      </p>
      {!supabase ? (
        <p className="note">Supabase ulanmagan: NEXT_PUBLIC_SUPABASE_URL va NEXT_PUBLIC_SUPABASE_ANON_KEY ni kiriting.</p>
      ) : error ? (
        <p className="note">Narxlarni yuklab bo‘lmadi: {error}</p>
      ) : rows.length === 0 ? (
        <p className="note">Hali narxlar yo‘q. db/seed.sql ni ishga tushiring yoki botga chek yuboring.</p>
      ) : (
        <PriceTable rows={rows} />
      )}
      <footer>
        Manba: foydalanuvchilar yuborgan cheklar va ochiq narxlar (narxtahlil.uz). Shaxsiy ma’lumotlar ko‘rsatilmaydi.
      </footer>
    </>
  );
}
