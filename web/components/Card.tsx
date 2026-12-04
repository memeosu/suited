import { SUIT_SYMBOL, type Suit } from "@/lib/hands";

const RANK_LABEL: Record<string, string> = { T: "10" };

export function isRed(card: string): boolean {
  return card[1] === "h" || card[1] === "d";
}

export function suitName(s: string): string {
  return { s: "spades", h: "hearts", d: "diamonds", c: "clubs" }[s] ?? s;
}

/** Corner rank and suit plus a large centre pip. Rendered inside a `.pcard` element. */
export function CardFaceContent({ card }: { card: string }) {
  const rank = RANK_LABEL[card[0] ?? ""] ?? card[0];
  const sym = SUIT_SYMBOL[card[1] as Suit] ?? card[1];
  return (
    <>
      <span className="corner" aria-hidden="true">
        <span>{rank}</span>
        <span className="s">{sym}</span>
      </span>
      <span className="mid" aria-hidden="true">{sym}</span>
    </>
  );
}

/**
 * A playing card face. Pass `deal` with the card's position in its group to play the short
 * deal-in animation when the card first appears.
 */
export function PlayingCard({ card, size = "md", deal }: { card: string; size?: "xs" | "sm" | "md" | "lg"; deal?: number }) {
  return (
    <span
      className={`pcard ${size === "md" ? "" : size} ${isRed(card) ? "red" : ""} ${deal !== undefined ? "deal" : ""}`}
      style={deal !== undefined ? ({ "--i": deal } as React.CSSProperties) : undefined}
      role="img"
      aria-label={`${RANK_LABEL[card[0] ?? ""] ?? card[0]} of ${suitName(card[1] ?? "")}`}
    >
      <CardFaceContent card={card} />
    </span>
  );
}
