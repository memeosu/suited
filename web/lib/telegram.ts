"use client";
/** A small typed wrapper over Telegram's Mini App script. Every function is safe without it. */
import { useSyncExternalStore } from "react";

interface TelegramBackButton {
  show(): void;
  hide(): void;
  onClick(cb: () => void): void;
  offClick(cb: () => void): void;
}

interface TelegramWebApp {
  initData: string;
  initDataUnsafe?: { start_param?: string };
  colorScheme?: "light" | "dark";
  themeParams?: Record<string, string | undefined>;
  ready(): void;
  expand(): void;
  openTelegramLink?(url: string): void;
  BackButton?: TelegramBackButton;
  HapticFeedback?: { notificationOccurred(type: "error" | "success" | "warning"): void };
}

declare global {
  interface Window {
    Telegram?: { WebApp?: TelegramWebApp };
  }
}

function webApp(): TelegramWebApp | null {
  if (typeof window === "undefined") return null;
  return window.Telegram?.WebApp ?? null;
}

/** The signed init data Telegram gives a Mini App; empty in a normal browser. */
export function telegramInitData(): string {
  return webApp()?.initData ?? "";
}

export function inTelegram(): boolean {
  return telegramInitData() !== "";
}

/** The invite code from a `?startapp=CODE` link, if this was opened that way. */
export function telegramStartParam(): string | null {
  const p = webApp()?.initDataUnsafe?.start_param;
  return p ? p : null;
}

/** Tells Telegram the page is ready and uses the full height. */
export function telegramReady(): void {
  const app = webApp();
  if (!app) return;
  try {
    app.ready();
    app.expand();
  } catch {
    /* older clients */
  }
}

/** Shows Telegram's back button while `onBack` is set. Returns a function that removes it. */
export function showTelegramBack(onBack: () => void): () => void {
  const button = webApp()?.BackButton;
  if (!button) return () => {};
  try {
    button.onClick(onBack);
    button.show();
  } catch {
    return () => {};
  }
  return () => {
    try {
      button.offClick(onBack);
      button.hide();
    } catch {
      /* ignore */
    }
  };
}

/** Opens Telegram's own share sheet. Returns false when not inside Telegram. */
export function openTelegramLink(url: string): boolean {
  const app = webApp();
  if (!app?.openTelegramLink) return false;
  try {
    app.openTelegramLink(url);
    return true;
  } catch {
    return false;
  }
}

export function telegramHaptic(type: "error" | "success" | "warning"): void {
  try {
    webApp()?.HapticFeedback?.notificationOccurred(type);
  } catch {
    /* ignore */
  }
}

const THEME_VARS: Record<string, string[]> = {
  bg_color: ["--bg"],
  secondary_bg_color: ["--surface"],
};

/**
 * Applies Telegram's background colours when they exist. The site is dark, so a light Telegram
 * theme keeps the site's own colours. Returns a function that puts the site's back.
 */
export function applyTelegramTheme(): () => void {
  const app = webApp();
  const params = app?.themeParams;
  if (app?.colorScheme !== "dark" || !params || typeof document === "undefined") return () => {};
  const root = document.documentElement;
  const set: string[] = [];
  for (const [key, vars] of Object.entries(THEME_VARS)) {
    const value = params[key];
    if (!value || !/^#[0-9a-f]{3,8}$/i.test(value)) continue;
    for (const v of vars) {
      root.style.setProperty(v, value);
      set.push(v);
    }
  }
  return () => set.forEach((v) => root.style.removeProperty(v));
}

// ---- React bindings ----
// The Telegram script loads after the page, so these re-read it when it announces itself.

export const TELEGRAM_EVENT = "telegram-ready";

function subscribeTelegram(listener: () => void) {
  window.addEventListener(TELEGRAM_EVENT, listener);
  return () => window.removeEventListener(TELEGRAM_EVENT, listener);
}

/** True once the script has loaded and Telegram supplied signed init data. */
export function useInTelegram(): boolean {
  return useSyncExternalStore(subscribeTelegram, inTelegram, () => false);
}

/** The invite code from the Mini App link, once known. */
export function useTelegramStartParam(): string | null {
  return useSyncExternalStore(subscribeTelegram, telegramStartParam, () => null);
}

/** Telegram puts its launch data in the address hash, so this is known before its script loads. */
function waitingForTelegram(): boolean {
  return typeof window !== "undefined" && window.location.hash.includes("tgWebAppData") && !window.Telegram?.WebApp;
}

/** True while the page was opened from Telegram but its script has not loaded yet. */
export function useWaitingForTelegram(): boolean {
  return useSyncExternalStore(subscribeTelegram, waitingForTelegram, () => false);
}
