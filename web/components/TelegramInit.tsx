"use client";

import { useEffect } from "react";

type TgWebApp = {
  ready: () => void;
  expand: () => void;
  initData: string;
  setHeaderColor?: (c: string) => void;
  setBackgroundColor?: (c: string) => void;
};

/** Inside the Telegram Mini App: tell Telegram we're ready, use the full height, match the page colours. */
export default function TelegramInit() {
  useEffect(() => {
    const tg = (window as unknown as { Telegram?: { WebApp?: TgWebApp } }).Telegram?.WebApp;
    if (!tg || !tg.initData) return; // opened in a normal browser
    document.documentElement.classList.add("in-tg");
    tg.ready();
    tg.expand();
    tg.setHeaderColor?.("#f4f4f2");
    tg.setBackgroundColor?.("#f4f4f2");
  }, []);
  return null;
}
