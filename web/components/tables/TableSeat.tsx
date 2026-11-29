"use client";
import { PlayingCard } from "@/components/Card";
import type { TableView } from "@/lib/tables";

const chips = (n: number) => n.toLocaleString("en-US");

interface Props {
  view: TableView;
  seat: number;
  isYou: boolean;
  /** Seconds left for this seat's turn, when it is acting. */
  secondsLeft: number | null;
  /** Shown to the host on other players' seats. */
  onRemove?: () => void;
  pending?: boolean;
}

/** One seat: name, chips, bet, tags and cards (face down for other players until they are shown). */
export default function TableSeat({ view, seat, isYou, secondsLeft, onRemove, pending }: Props) {
  const hand = view.hand;
  const seated = view.seats[seat];
  const p = hand?.players[seat] ?? null;
  const name = seated?.name ?? p?.name ?? null;

  if (!name) {
    return (
      <section aria-label={`Seat ${seat + 1}, empty`} className="seat-box empty">
        <span>
          Empty seat
          <br />
          <b className="text-ink-2">Invite a friend</b>
        </span>
      </section>
    );
  }

  const size = isYou ? "md" : "xs";
  const live = !!hand && !!p?.dealt;
  const cards = !live ? null : isYou ? (hand.hole.length > 0 ? hand.hole : p.hole) : p.hole;
  const acting = !!hand && !hand.result && hand.actor === seat;
  const won = !!hand?.result && (hand.result.payouts[seat] ?? 0) > 0;
  const stack = p?.stack ?? seated?.stack ?? 0;
  const bet = p?.committed ?? 0;
  const classes = ["seat-box", acting ? "acting" : "", won ? "won" : "", live && p.folded ? "folded" : ""];

  return (
    <section
      aria-label={isYou ? "Your seat" : `${name}'s seat`}
      className={`${classes.filter(Boolean).join(" ")} flex flex-col items-center gap-2`}
    >
      <div className="flex w-full flex-wrap items-center justify-center gap-1">
        <b className="max-w-full truncate">{isYou ? `You (${name})` : name}</b>
      </div>
      <div className="flex min-h-5 flex-wrap items-center justify-center gap-1">
        {hand?.button === seat && live && <span className="tag">Dealer</span>}
        {live && p.folded && <span className="tag">Folded</span>}
        {live && p.all_in && !p.folded && <span className="tag">All-in</span>}
        {view.host === seat && <span className="tag">Host</span>}
        {seated?.leaving && <span className="tag">Leaving</span>}
        {seated?.away && !seated.leaving && <span className="tag">Sitting out</span>}
        {!live && hand && !hand.result && !seated?.away && <span className="tag">Next hand</span>}
        {acting && secondsLeft !== null && <span className="tag num">{secondsLeft}s</span>}
      </div>
      {live && !p.folded && (
        <div className="flex gap-1">
          {cards && cards.length > 0 ? (
            cards.map((c) => <PlayingCard key={c} card={c} size={size} />)
          ) : (
            <>
              <span className={`pcard back ${size}`} role="img" aria-label="Face-down card" />
              <span className={`pcard back ${size}`} role="img" aria-label="Face-down card" />
            </>
          )}
        </div>
      )}
      <div className="num text-ink-2 text-center text-sm">
        <span data-testid={`stack-${seat}`}>{chips(stack)}</span> chips
        {bet > 0 && <> &middot; {chips(bet)} bet</>}
      </div>
      {onRemove && seated && !seated.leaving && (
        <button
          type="button"
          className="link-btn text-sm"
          disabled={pending}
          onClick={onRemove}
          aria-label={`Remove ${name} from the table`}
        >
          Remove
        </button>
      )}
    </section>
  );
}
