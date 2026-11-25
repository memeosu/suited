/** Turns an equity number into a plain-English label. */

export interface Verdict {
  headline: string;
  /** Drives the text color; the headline itself always carries the meaning. */
  tone: "good" | "even" | "bad";
}

export function verdict(equity: number, players: number): Verdict {
  // Compare against a fair share so pots with 3+ players read sensibly too.
  const fair = 1 / Math.max(2, players);
  const ratio = equity / fair;
  if (ratio >= 1.6) return { headline: "Huge favorite", tone: "good" };
  if (ratio >= 1.3) return { headline: "Favorite", tone: "good" };
  if (ratio >= 1.08) return { headline: "Slight favorite", tone: "good" };
  if (ratio > 0.92) return { headline: "About a coin flip", tone: "even" };
  if (ratio > 0.7) return { headline: "Slight underdog", tone: "bad" };
  if (ratio > 0.3) return { headline: "Underdog", tone: "bad" };
  return { headline: "Long shot", tone: "bad" };
}

/** "82 out of every 100" */
export function outOf100(equity: number): string {
  return `${Math.round(equity * 100)} out of every 100`;
}
