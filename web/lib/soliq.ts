/** soliq.uz link for a receipt, and the portal's 48-hour limit (same rules as core/qr.py, core/fiscal.py). */

export const PORTAL_RETENTION_MS = 48 * 60 * 60 * 1000;

export function portalExpired(purchasedAt: string | null | undefined, now = Date.now()): boolean {
  if (!purchasedAt) return false;
  const t = Date.parse(purchasedAt);
  return Number.isFinite(t) && now - t > PORTAL_RETENTION_MS;
}

function tashkentStamp(iso: string): string {
  // YYYYMMDDhhmmss in Asia/Tashkent (UTC+5, no DST)
  const d = new Date(Date.parse(iso) + 5 * 60 * 60 * 1000);
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getUTCFullYear()}${p(d.getUTCMonth() + 1)}${p(d.getUTCDate())}${p(d.getUTCHours())}${p(d.getUTCMinutes())}${p(d.getUTCSeconds())}`;
}

export function soliqUrl(r: {
  qr_raw?: string | null;
  fiscal_module?: string | null;
  fiscal_receipt_number?: string | null;
  fiscal_sign?: string | null;
  purchased_at?: string | null;
}): string | null {
  if (r.qr_raw && /^https:\/\/([a-z0-9-]+\.)*soliq\.uz\//i.test(r.qr_raw)) return r.qr_raw;
  if (r.fiscal_module && r.fiscal_receipt_number && r.fiscal_sign && r.purchased_at) {
    const fm = r.fiscal_module.replace(/\s+/g, "").toUpperCase();
    const num = String(Number(r.fiscal_receipt_number.replace(/\D/g, "") || "0"));
    const sign = r.fiscal_sign.replace(/\D/g, "");
    if (fm && num !== "0" && sign) {
      return `https://ofd.soliq.uz/check?t=${fm}&r=${num}&c=${tashkentStamp(r.purchased_at)}&s=${sign}`;
    }
  }
  return null;
}
