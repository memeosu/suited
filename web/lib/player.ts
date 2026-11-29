"use client";
/** Remembers who you are at private tables in this browser. */
import { useMemo, useSyncExternalStore } from "react";
import type { Player } from "./tables";

const KEY = "poker-player";
const listeners = new Set<() => void>();
// Used when the browser blocks storage: you stay signed in until the page is closed.
let fallback: string | null = null;

function read(): string | null {
  try {
    return window.localStorage.getItem(KEY) ?? fallback;
  } catch {
    return fallback;
  }
}

export function savePlayer(player: Player | null): void {
  const value = player ? JSON.stringify(player) : null;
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

export function parsePlayer(raw: string | null): Player | null {
  if (!raw) return null;
  try {
    const v = JSON.parse(raw) as Partial<Player> | null;
    return typeof v?.id === "string" && typeof v.token === "string" && typeof v.name === "string"
      ? { id: v.id, token: v.token, name: v.name }
      : null;
  } catch {
    return null;
  }
}

/** `undefined` until the browser has been checked, then the saved player or `null`. */
export function usePlayer(): Player | null | undefined {
  const raw = useSyncExternalStore<string | null | undefined>(subscribe, read, () => undefined);
  return useMemo(() => (raw === undefined ? undefined : parsePlayer(raw)), [raw]);
}
