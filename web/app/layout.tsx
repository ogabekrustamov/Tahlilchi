import type { Metadata, Viewport } from "next";
import Script from "next/script";
import Sidebar from "@/components/Sidebar";
import TelegramInit from "@/components/TelegramInit";
import "./globals.css";

export const metadata: Metadata = {
  title: "Tahlilchi",
  description: "Do'konlardagi narxlar va cheklardagi xatolar: Tahlilchi Telegram boti ma'lumotlari.",
};

export const viewport: Viewport = { width: "device-width", initialScale: 1, themeColor: "#f4f4f2" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="uz">
      <head>
        {/* Telegram Mini App API; harmless in a normal browser. */}
        <Script src="https://telegram.org/js/telegram-web-app.js" strategy="beforeInteractive" />
      </head>
      <body>
        <TelegramInit />
        <div className="app">
          <Sidebar />
          <main className="main">{children}</main>
        </div>
      </body>
    </html>
  );
}
