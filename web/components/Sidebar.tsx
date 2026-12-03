"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";

const TOKEN_KEY = "tahlilchi_t";

type Item = { href: string; label: string; short: string; icon: React.ReactNode };

const I = {
  home: <path d="M3 10.5 12 4l9 6.5V20a1 1 0 0 1-1 1h-5v-6h-6v6H4a1 1 0 0 1-1-1z" />,
  prices: <path d="M4 4h7l9 9-7 7-9-9zM8.5 8.5h.01" />,
  flags: <path d="M12 3 2 20h20zM12 10v4M12 17h.01" />,
  me: <path d="M6 3h12v18l-3-2-3 2-3-2-3 2zM9 8h6M9 12h6" />,
};

function Icon({ d }: { d: React.ReactNode }) {
  return (
    <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{d}</svg>
  );
}

function SidebarInner() {
  const path = usePathname();
  const params = useSearchParams();
  const [token, setToken] = useState<string | null>(null);

  // Remember the personal-page token for this tab, so "Mening cheklarim" stays reachable from every page.
  useEffect(() => {
    const t = params.get("t");
    try {
      if (t) sessionStorage.setItem(TOKEN_KEY, t);
      setToken(t ?? sessionStorage.getItem(TOKEN_KEY));
    } catch {
      setToken(t);
    }
  }, [params]);

  const items: Item[] = [
    { href: "/", label: "Boshqaruv paneli", short: "Panel", icon: <Icon d={I.home} /> },
    { href: "/prices", label: "Narxlar", short: "Narxlar", icon: <Icon d={I.prices} /> },
    { href: "/flags", label: "Ogohlantirishlar", short: "Xatolar", icon: <Icon d={I.flags} /> },
    {
      href: token ? `/me?t=${encodeURIComponent(token)}` : "/me",
      label: "Mening cheklarim", short: "Cheklarim", icon: <Icon d={I.me} />,
    },
  ];
  const isActive = (href: string) => {
    const base = href.split("?")[0];
    return base === "/" ? path === "/" : path.startsWith(base);
  };

  return (
    <>
      <aside className="sidebar">
        <Link href="/" className="brand"><span className="logo">T</span>Tahlilchi</Link>
        <nav className="side-nav">
          {items.map((it) => (
            <Link key={it.label} href={it.href} className={isActive(it.href) ? "active" : undefined}>
              {it.icon}<span>{it.label}</span>
            </Link>
          ))}
        </nav>
        <p className="side-foot">Shaxsiy ma’lumotlar ko‘rsatilmaydi.</p>
      </aside>
      <nav className="tabbar" aria-label="Bo‘limlar">
        {items.map((it) => (
          <Link key={it.label} href={it.href} className={isActive(it.href) ? "active" : undefined}>
            {it.icon}<span>{it.short}</span>
          </Link>
        ))}
      </nav>
    </>
  );
}

export default function Sidebar() {
  return (
    <Suspense fallback={<aside className="sidebar" />}>
      <SidebarInner />
    </Suspense>
  );
}
