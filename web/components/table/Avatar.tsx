"use client";
import { useEffect, useRef } from "react";

/** Each seat owns a soft tint, in seat order. */
export type SeatTint = "rose" | "sky" | "mint" | "sand";
const TINTS: readonly SeatTint[] = ["rose", "sky", "mint", "sand"];
export const seatTint = (seat: number): SeatTint => TINTS[seat % TINTS.length] ?? "rose";

/** Initials for an avatar: the first letter of one or two words. */
export function initials(name: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean);
  const letters = words.length > 1 ? words.slice(0, 2).map((w) => w.charAt(0)).join("") : (words[0] ?? "?").slice(0, 2);
  return letters.toUpperCase();
}

interface AvatarProps {
  tint: SeatTint;
  /** One or two letters in the middle. */
  label: string;
  /** Share of the turn timer left, from 1 to 0, while this seat is acting. */
  timer?: number | null;
  /** Shows the acting ring without a countdown. */
  acting?: boolean;
  size?: "sm" | "md" | "lg";
}

/** A seat's avatar. While the seat acts, a ring around it drains with the turn timer. Decoration only. */
export function Avatar({ tint, label, timer = null, acting = false, size = "md" }: AvatarProps) {
  const ring = timer !== null || acting;
  return (
    <span
      className={`avatar ${size}${ring ? " acting" : ""}`}
      data-tint={tint}
      style={timer !== null ? ({ "--p": Math.max(0, Math.min(1, timer)) } as React.CSSProperties) : undefined}
      aria-hidden="true"
    >
      {label}
    </span>
  );
}

const fmt = (n: number) => n.toLocaleString("en-US");

/**
 * A chip amount that settles into place when it changes, the way a count updates on a phone.
 * The first value shows still; later changes play a short tick (skipped with reduced motion).
 * The markup is always just the exact number.
 */
export function Amount({ value, testId, className = "" }: { value: number; testId?: string; className?: string }) {
  const ref = useRef<HTMLSpanElement>(null);
  const last = useRef(value);
  useEffect(() => {
    if (last.current === value) return;
    last.current = value;
    const el = ref.current;
    if (!el || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    el.animate(
      [{ opacity: 0.2, translate: "0 0.35em", filter: "blur(2px)" }, { opacity: 1, translate: "0 0", filter: "blur(0)" }],
      { duration: 280, easing: "cubic-bezier(0.23, 1, 0.32, 1)" },
    );
  }, [value]);
  return (
    <span ref={ref} data-testid={testId} className={`amount ${className}`.trim()}>
      {fmt(value)}
    </span>
  );
}

/** The brand mark: two cards, one face up. */
export function BrandMark() {
  return (
    <svg className="brandmark" width="22" height="22" viewBox="0 0 22 22" aria-hidden="true">
      <rect x="2.5" y="4" width="11" height="15" rx="2.6" transform="rotate(-10 8 11.5)" fill="currentColor" opacity="0.35" />
      <rect x="8" y="3" width="11" height="15" rx="2.6" transform="rotate(8 13.5 10.5)" fill="currentColor" />
      <path d="M13.9 7.6c-.9 1.4-2.6 2.2-2.6 3.6 0 .8.6 1.4 1.4 1.4.4 0 .8-.2 1-.5l-.4 1.6h1.6l-.4-1.6c.2.3.6.5 1 .5.8 0 1.4-.6 1.4-1.4 0-1.4-1.7-2.2-2.6-3.6Z" fill="var(--bg)" transform="rotate(8 13.5 10.5)" />
    </svg>
  );
}
