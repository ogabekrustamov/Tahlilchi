import type { Metadata, Viewport } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Tahlilchi narxlari",
  description: "Do'konlardagi narxlar va cheklardagi xatolar: Tahlilchi Telegram boti ma'lumotlari.",
};

export const viewport: Viewport = { width: "device-width", initialScale: 1 };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="uz">
      <body>
        <div className="wrap">{children}</div>
      </body>
    </html>
  );
}
