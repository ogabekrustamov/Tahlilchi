import { createClient, SupabaseClient } from "@supabase/supabase-js";

/** Anon client. It can read only the public views and call dashboard_my_receipts(). */
export function getSupabase(): SupabaseClient | null {
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL;
  const key = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY;
  if (!url || !key) return null;
  return createClient(url, key, { auth: { persistSession: false } });
}

export type PriceRow = {
  product_id: number;
  canonical_name: string;
  unit: string;
  unit_size: number;
  category: string;
  store_id: number;
  store_name: string;
  median_unit_price: number;
  observations: number;
  last_seen: string;
};

export type StoreFlagRow = { store_id: number; store_name: string; type: string; flag_count: number };

export type RecentFlag = {
  id: number;
  created_at: string;
  type: string;
  check_name: string | null;
  store_name: string;
};

export type MyReceipt = {
  id: number;
  purchase_id: number | null;
  cross_check_status: string | null;
  receipt_kind: string | null;
  is_primary: boolean;
  store_name: string | null;
  purchased_at: string;
  total: number | null;
  fiscal_status: string | null;
  flags: { type: string; detail: Record<string, unknown> }[];
};

export type MyData = {
  receipts: MyReceipt[];
  purchase_flags: { purchase_id: number; detail: Record<string, unknown> }[];
  monthly: { month: string; category: string; amount: number }[];
};
