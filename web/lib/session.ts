"use client";
/** Remembers the current game in this browser so a reload carries on where it left off. */
import { useMemo, useSyncExternalStore } from "react";
import type { Session } from "./game";

const KEY = "poker-play-session";
const listeners = new Set<() => void>();
// Used when the browser blocks storage: the game then lasts until the page is closed.
let fallback: string | null = null;

function read(): string | null {
  try {
    return window.localStorage.getItem(KEY) ?? fallback;
  } catch {
    return fallback;
  }
}

export function saveSession(session: Session | null): void {
  const value = session ? JSON.stringify(session) : null;
  fallback = value;
  try {
    if (value) window.localStorage.setItem(KEY, value);
    else window.localStorage.removeItem(KEY);
  } catch {
    /* storage blocked */
  }
  listeners.forEach((l) => l());
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  window.addEventListener("storage", listener);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", listener);
  };
}

export function parseSession(raw: string | null): Session | null {
  if (!raw) return null;
  try {
    const v = JSON.parse(raw) as Partial<Session> | null;
    return typeof v?.id === "string" && typeof v.token === "string" ? { id: v.id, token: v.token } : null;
  } catch {
    return null;
  }
}

/** `undefined` until the browser has been checked, then the saved game or `null`. */
export function useSession(): Session | null | undefined {
  const raw = useSyncExternalStore<string | null | undefined>(subscribe, read, () => undefined);
  return useMemo(() => (raw === undefined ? undefined : parseSession(raw)), [raw]);
}
