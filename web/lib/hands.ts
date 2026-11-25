/** Hand-class and card helpers. Order/layout mirror docs/API.md (row/col 0 = Ace, suited above diagonal). */

export const RANKS = ["A", "K", "Q", "J", "T", "9", "8", "7", "6", "5", "4", "3", "2"] as const;
export const SUITS = ["s", "h", "d", "c"] as const;
export type Suit = (typeof SUITS)[number];

export const SUIT_SYMBOL: Record<Suit, string> = { s: "♠", h: "♥", d: "♦", c: "♣" };

/** Label for grid cell (row, col): pairs on the diagonal, suited above, offsuit below. */
export function gridLabel(row: number, col: number): string {
  const r1 = RANKS[row];
  const r2 = RANKS[col];
  if (r1 === undefined || r2 === undefined) throw new RangeError(`bad grid cell ${row},${col}`);
  if (row === col) return r1 + r2;
  return row < col ? `${r1}${r2}s` : `${r2}${r1}o`;
}

/** The 169 labels, row-major: AA=0 ... 22=168. */
export function generateHandClasses(): string[] {
  const out: string[] = [];
  for (let r = 0; r < 13; r++) for (let c = 0; c < 13; c++) out.push(gridLabel(r, c));
  return out;
}

export const HAND_CLASSES: readonly string[] = generateHandClasses();

const INDEX = new Map(HAND_CLASSES.map((l, i) => [l, i]));

export function classIndex(label: string): number {
  const i = INDEX.get(label);
  if (i === undefined) throw new RangeError(`not a hand class: ${label}`);
  return i;
}

export function labelToCell(label: string): [number, number] {
  const i = classIndex(label);
  return [Math.floor(i / 13), i % 13];
}

export function comboCount(label: string): number {
  return label.length === 2 ? 6 : label.endsWith("s") ? 4 : 12;
}

/** Convert a 13x13 matrix to / from a label-keyed record. */
export function gridToRecord(grid: number[][]): Record<string, number> {
  const rec: Record<string, number> = {};
  for (let r = 0; r < 13; r++) for (let c = 0; c < 13; c++) rec[gridLabel(r, c)] = grid[r]?.[c] ?? 0;
  return rec;
}

// ---- cards ----

export type Card = string; // e.g. "As"

export function allCards(): Card[] {
  const out: Card[] = [];
  for (const r of RANKS) for (const s of SUITS) out.push(r + s);
  return out;
}

export function isCard(s: string): boolean {
  return s.length === 2 && (RANKS as readonly string[]).includes(s[0] ?? "") && (SUITS as readonly string[]).includes(s[1] ?? "");
}

/** Split a concatenated card string ("Td7c2h") into cards; throws on malformed input. */
export function splitCards(s: string): Card[] {
  if (s.length % 2 !== 0) throw new Error(`malformed card string: ${s}`);
  const out: Card[] = [];
  for (let i = 0; i < s.length; i += 2) {
    const c = s.slice(i, i + 2);
    if (!isCard(c)) throw new Error(`malformed card: ${c}`);
    out.push(c);
  }
  return out;
}

export function findDuplicates(cards: readonly Card[]): Card[] {
  const seen = new Set<Card>();
  const dups = new Set<Card>();
  for (const c of cards) (seen.has(c) ? dups : seen).add(c);
  return [...dups];
}

export function hasDuplicates(cards: readonly Card[]): boolean {
  return findDuplicates(cards).length > 0;
}

/** Cards that may still be chosen given those already used elsewhere. */
export function availableCards(used: readonly Card[]): Card[] {
  const u = new Set(used);
  return allCards().filter((c) => !u.has(c));
}

/** Range text for a set of selected class labels, in grid order. */
export function labelsToRangeText(labels: Iterable<string>): string {
  const set = new Set(labels);
  return HAND_CLASSES.filter((l) => set.has(l)).join(", ");
}

// ---- plain-English helpers for beginners ----

const RANK_SINGULAR: Record<string, string> = {
  A: "Ace", K: "King", Q: "Queen", J: "Jack", T: "Ten", "9": "Nine", "8": "Eight",
  "7": "Seven", "6": "Six", "5": "Five", "4": "Four", "3": "Three", "2": "Two",
};
const RANK_PLURAL: Record<string, string> = {
  A: "Aces", K: "Kings", Q: "Queens", J: "Jacks", T: "Tens", "9": "Nines", "8": "Eights",
  "7": "Sevens", "6": "Sixes", "5": "Fives", "4": "Fours", "3": "Threes", "2": "Twos",
};

/** "AKs" -> "Ace-King suited", "QQ" -> "Pocket Queens". */
export function describeHand(label: string): string {
  const r1 = label[0] ?? "";
  const r2 = label[1] ?? "";
  if (label.length === 2) return `Pocket ${RANK_PLURAL[r1] ?? r1}`;
  const kind = label.endsWith("s") ? "suited" : "offsuit";
  return `${RANK_SINGULAR[r1] ?? r1}-${RANK_SINGULAR[r2] ?? r2} ${kind}`;
}

export interface RangePreset {
  id: string;
  label: string;
  text: string;
  hint: string;
}

/** One-click groups of hands for people who do not know range notation yet. */
export const RANGE_PRESETS: readonly RangePreset[] = [
  { id: "any", label: "Any two cards", text: labelsToRangeText(HAND_CLASSES), hint: "A completely random hand." },
  { id: "pairs", label: "Any pair", text: "22+", hint: "Two cards of the same rank, like 7-7." },
  { id: "premium", label: "Premium hands", text: "TT+, AQs+, AKo", hint: "The strongest starting hands." },
  { id: "broadway", label: "Big cards", text: "AK, AQ, AJ, AT, KQ, KJ, KT, QJ, QT, JT", hint: "Two cards ten or higher." },
  { id: "suitedAces", label: "Suited aces", text: "A2s+", hint: "An ace plus another card of the same suit." },
  { id: "connectors", label: "Suited connectors", text: "54s, 65s, 76s, 87s, 98s, T9s, JTs, QJs", hint: "Neighbouring ranks of the same suit, like 7-8." },
];
