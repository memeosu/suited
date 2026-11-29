"use client";
import Script from "next/script";
import { useEffect } from "react";
import { TELEGRAM_EVENT, applyTelegramTheme, telegramReady } from "@/lib/telegram";

/** Loads Telegram's Mini App script (only on the private-table pages) and tells it we are ready. */
export default function TelegramScript() {
  useEffect(() => {
    let undo = () => {};
    const apply = () => {
      undo();
      undo = applyTelegramTheme();
    };
    window.addEventListener(TELEGRAM_EVENT, apply);
    apply();
    return () => {
      window.removeEventListener(TELEGRAM_EVENT, apply);
      undo();
    };
  }, []);

  return (
    <Script
      src="https://telegram.org/js/telegram-web-app.js"
      strategy="afterInteractive"
      onLoad={() => {
        telegramReady();
        window.dispatchEvent(new Event(TELEGRAM_EVENT));
      }}
    />
  );
}
