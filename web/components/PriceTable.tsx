"use client";

import { useMemo, useState } from "react";
import { money, unitLabel } from "@/lib/format";
import type { PriceRow } from "@/lib/supabase";

type Product = { id: number; name: string; unit: string; size: number; prices: Map<number, PriceRow> };

/** Products x stores, median unit price, cheapest store per product highlighted. */
export default function PriceTable({ rows }: { rows: PriceRow[] }) {
  const [query, setQuery] = useState("");

  const { stores, products } = useMemo(() => {
    const storeMap = new Map<number, string>();
    const productMap = new Map<number, Product>();
    for (const r of rows) {
      storeMap.set(r.store_id, r.store_name);
      let p = productMap.get(r.product_id);
      if (!p) {
        p = { id: r.product_id, name: r.canonical_name, unit: r.unit, size: r.unit_size, prices: new Map() };
        productMap.set(r.product_id, p);
      }
      p.prices.set(r.store_id, r);
    }
    // Stores with the most prices first, so the table starts dense.
    const counts = new Map<number, number>();
    for (const r of rows) counts.set(r.store_id, (counts.get(r.store_id) ?? 0) + 1);
    const stores = [...storeMap.entries()]
      .sort((a, b) => (counts.get(b[0])! - counts.get(a[0])!) || a[1].localeCompare(b[1]))
      .map(([id, name]) => ({ id, name }));
    const products = [...productMap.values()].sort((a, b) => a.name.localeCompare(b.name));
    return { stores, products };
  }, [rows]);

  const q = query.trim().toLowerCase();
  const shown = q ? products.filter((p) => p.name.toLowerCase().includes(q)) : products;

  return (
    <>
      <input
        type="search"
        placeholder="Mahsulotni qidiring, masalan: guruch"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        aria-label="Mahsulotni qidirish"
      />
      {shown.length === 0 ? (
        <p className="note">“{query}” bo‘yicha mahsulot topilmadi.</p>
      ) : (
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>Mahsulot</th>
                {stores.map((s) => <th key={s.id}>{s.name}</th>)}
                <th title="Eng qimmat do‘kon eng arzonidan qancha qimmat">Farq</th>
              </tr>
            </thead>
            <tbody>
              {shown.map((p) => {
                const all = [...p.prices.values()].map((r) => r.median_unit_price);
                const min = Math.min(...all);
                const max = Math.max(...all);
                const spread = p.prices.size > 1 && min > 0 ? Math.round(((max - min) / min) * 100) : null;
                return (
                  <tr key={p.id}>
                    <td>{p.name}<span className="sub">{unitLabel(p.unit, p.size)}</span></td>
                    {stores.map((s) => {
                      const r = p.prices.get(s.id);
                      if (!r) return <td key={s.id} className="empty">—</td>;
                      const cheapest = r.median_unit_price === min && p.prices.size > 1;
                      return (
                        <td
                          key={s.id}
                          className={cheapest ? "cheapest" : undefined}
                          title={`${r.observations} ta kuzatuv, oxirgisi ${r.last_seen.slice(0, 10)}`}
                        >
                          {money(r.median_unit_price)}
                        </td>
                      );
                    })}
                    <td className="spread">{spread === null ? "—" : `${spread}%`}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
