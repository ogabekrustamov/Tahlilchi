const TZ = "Asia/Tashkent";

/** 12345 -> "12 345 so'm". Money is integer so'm everywhere. */
export function money(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return `${Math.round(value).toLocaleString("ru-RU").replace(/ /g, " ")} so'm`;
}

export function dateTime(iso: string): string {
  return new Date(iso).toLocaleString("ru-RU", {
    timeZone: TZ, day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit",
  });
}

export function unitLabel(unit: string, size: number): string {
  const names: Record<string, string> = { kg: "kg", l: "l", pcs: "dona" };
  const n = names[unit] ?? unit;
  return Number(size) === 1 ? `1 ${n}` : `${size} ${n}`;
}

export const FLAG_LABELS: Record<string, string> = {
  math: "Hisob xatosi",
  vat: "QQS xatosi",
  fiscal: "Fiskal chek",
  overcharge: "Qimmat narx",
  cross_check: "Cheklar mos emas",
};

export const FLAG_COLORS: Record<string, string> = {
  math: "var(--c1)",
  vat: "var(--c2)",
  fiscal: "var(--c3)",
  overcharge: "var(--c4)",
  cross_check: "var(--c5)",
};

export const CATEGORY_LABELS: Record<string, string> = {
  food: "Oziq-ovqat",
  pharmacy: "Dorixona",
  household: "Uy-ro'zg'or",
  transport: "Transport",
  other: "Boshqa",
};

export const CATEGORY_COLORS: Record<string, string> = {
  food: "var(--c1)",
  pharmacy: "var(--c2)",
  household: "var(--c3)",
  transport: "var(--c4)",
  other: "var(--c5)",
};

export const FISCAL_LABELS: Record<string, string> = {
  verified: "Tasdiqlangan",
  mismatch: "Mos emas",
  qr_unverified: "Tekshirilmagan",
  no_qr: "QR yo'q",
};
