/** Plain-English labels for the toy-game solver output. */
import type { ToyGame } from "./api";

const CARD: Record<string, string> = { J: "Jack", Q: "Queen", K: "King" };

const KUHN_SITUATION: Record<string, string> = {
  "": "You act first",
  p: "Opponent checked to you",
  b: "Opponent bet",
  pb: "You checked, then opponent bet",
};

export function describeInfoset(game: ToyGame, key: string): string {
  if (game === "kuhn") {
    const [card = "", hist = ""] = key.split(":");
    return `You hold a ${CARD[card] ?? card} · ${KUHN_SITUATION[hist] ?? hist}`;
  }
  // Leduc keys look like "J|-|cr" (card | board | betting history, "/" between rounds).
  const [card = "", board = "-", hist = ""] = key.split("|");
  const word = (ch: string) => ({ c: "check/call", r: "raise", f: "fold", "/": "·" }[ch] ?? ch);
  const history = hist ? [...hist].map(word).join(" → ").replace(/ → · → /g, "  ·  next round: ") : "you act first";
  return `Hold ${CARD[card] ?? card}${board === "-" ? "" : `, board ${CARD[board] ?? board}`} · ${history}`;
}

export function actionLabel(game: ToyGame, a: string): string {
  if (game === "kuhn") return a === "p" ? "Check / Fold" : a === "b" ? "Bet / Call" : a;
  return a === "c" ? "Check / Call" : a === "r" ? "Raise" : a === "f" ? "Fold" : a;
}

/** How good has the AI become? Smaller exploitability = fewer mistakes. */
export function skillLevel(exploitability: number): { label: string } {
  if (exploitability < 0.002) return { label: "Near-perfect" };
  if (exploitability < 0.02) return { label: "Very strong" };
  if (exploitability < 0.1) return { label: "Improving" };
  return { label: "Still learning" };
}
