import { money } from "@/lib/format";

type Detail = Record<string, any>;

const qty = (v: unknown) => (typeof v === "number" ? String(v) : String(v ?? "?"));

const DIFF_LABELS: Record<string, (d: Detail) => string> = {
  total: (d) => `jami: chekda ${money(d.receipt)}, soliq.uz da ${money(d.portal)}`,
  vat: (d) => `QQS: chekda ${money(d.receipt)}, soliq.uz da ${money(d.portal)}`,
  tax_id: (d) => `STIR: chekda ${d.receipt}, soliq.uz da ${d.portal}`,
  receipt_number: (d) => `chek raqami: chekda ${d.receipt}, soliq.uz da ${d.portal}`,
  datetime: (d) => `vaqt: chekda ${d.receipt}, soliq.uz da ${d.portal}`,
  item_qty: (d) => `${d.name}: miqdor chekda ${qty(d.receipt)}, soliq.uz da ${qty(d.portal)}`,
  item_total: (d) => `${d.name}: summa chekda ${money(d.receipt)}, soliq.uz da ${money(d.portal)}`,
  item_missing: (d) => `${d.name} (${money(d.receipt)}) soliq.uz da yo‘q: fiskallashtirilmagan`,
  item_extra: (d) => `soliq.uz da ortiqcha: ${d.name} (${money(d.portal)})`,
};

const CROSS_CHECK: Record<string, (d: Detail) => string> = {
  missing_item: (d) => `${d.name} (${money(d.line_total)}) bitta chekda bor, boshqasida yo‘q`,
  extra_item: (d) => `${d.name} (${money(d.line_total)}) bitta chekda bor, boshqasida yo‘q`,
  qty_diff: (d) => `${d.name}: miqdori ${qty(d.qty_a)} va ${qty(d.qty_b)}`,
  price_diff: (d) => `${d.name}: ${money(d.price_a)} va ${money(d.price_b)}`,
  total_diff: (d) => `Jami summalar farq qiladi: ${money(d.total_a)} va ${money(d.total_b)}`,
  store_diff: () => "Cheklarda STIR har xil",
  time_diff: (d) => `Cheklar orasida ${d.minutes} daqiqa farq`,
};

/** One or more plain Uzbek lines for a flag (same wording as the bot card). */
export function describeFlag(type: string, d: Detail): string[] {
  try {
    if (type === "math" && d.check === "sum")
      return [`Mahsulotlar yig‘indisi ${money(d.items_sum)}, lekin jami ${money(d.total)}`];
    if (type === "math" && d.check === "line")
      return [`${d.name}: ${qty(d.qty)} × ${money(d.unit_price)} = ${money(d.expected)} bo‘lishi kerak, chekda ${money(d.line_total)}`];
    if (type === "vat") return [`QQS ${money(d.vat)} 12% ga mos emas (taxminan ${money(d.expected)})`];
    if (type === "fiscal" && d.reason === "no_qr") return ["Fiskal QR kod yo‘q: fiskal chek berilmagan"];
    if (type === "fiscal" && Array.isArray(d.differences))
      return ["soliq.uz dagi rasmiy chek bilan farq:",
        ...d.differences.map((x: Detail) => "– " + (DIFF_LABELS[x.field]?.(x) ?? x.field))];
    if (type === "fiscal" && d.user_reported) return [`soliq.uz dagi summa chekdagi ${money(d.receipt_total)} dan farq qiladi (siz bildirdingiz)`];
    if (type === "fiscal") return [`soliq.uz da ${money(d.fiscal_total)}, chekda ${money(d.receipt_total)}`];
    if (type === "overcharge")
      return [`${d.name}: ${money(d.price)}, odatdagidan ${d.percent_above}% qimmat (${money(d.median)})`];
    if (type === "cross_check" && d.check && CROSS_CHECK[d.check]) return [CROSS_CHECK[d.check](d)];
  } catch {
    /* fall through */
  }
  return [];
}
