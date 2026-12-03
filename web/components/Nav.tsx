import Link from "next/link";

const LINKS = [
  { href: "/", label: "Umumiy" },
  { href: "/prices", label: "Narxlar" },
  { href: "/flags", label: "Ogohlantirishlar" },
];

export default function Nav({ active }: { active: string }) {
  return (
    <header className="top">
      <Link href="/" className="brand">Tahlilchi</Link>
      <nav>
        {LINKS.map((l) => (
          <Link key={l.href} href={l.href} className={active === l.href ? "active" : undefined}>
            {l.label}
          </Link>
        ))}
      </nav>
    </header>
  );
}
