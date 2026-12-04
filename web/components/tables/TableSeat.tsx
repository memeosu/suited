"use client";
import { PlayingCard } from "@/components/Card";
import { Amount, Avatar, initials, seatTint } from "@/components/table/Avatar";
import type { TableView } from "@/lib/tables";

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

/** One seat: avatar, name, stack, bet, tags and cards (face down for others until shown). */
export default function TableSeat({ view, seat, isYou, secondsLeft, onRemove, pending }: Props) {
  const hand = view.hand;
  const seated = view.seats[seat];
  const p = hand?.players[seat] ?? null;
  const name = seated?.name ?? p?.name ?? null;

  if (!name) {
    return (
      <section aria-label={`Seat ${seat + 1}, empty`} className="seat empty">
        <span className="avatar md empty" aria-hidden="true" />
        <span>
          Empty seat
          <br />
          <b className="text-ink-2">Invite a friend</b>
        </span>
      </section>
    );
  }

  const live = !!hand && !!p?.dealt;
  const cards = !live ? null : isYou ? (hand.hole.length > 0 ? hand.hole : p.hole) : p.hole;
  const acting = !!hand && !hand.result && hand.actor === seat;
  const won = !!hand?.result && (hand.result.payouts[seat] ?? 0) > 0;
  const stack = p?.stack ?? seated?.stack ?? 0;
  const bet = p?.committed ?? 0;
  const timer = acting && secondsLeft !== null && view.turn_seconds > 0 ? secondsLeft / view.turn_seconds : null;
  const classes = ["seat", isYou ? "mine" : "", acting ? "acting" : "", won ? "won" : "", live && p.folded ? "folded" : ""];
  const cardSize = isYou ? "lg" : "xs";

  const tags = (
    <div className="tags">
      {hand?.button === seat && live && <span className="tag dealer">Dealer</span>}
      {live && p.folded && <span className="tag">Folded</span>}
      {live && p.all_in && !p.folded && <span className="tag">All-in</span>}
      {view.host === seat && <span className="tag">Host</span>}
      {seated?.leaving && <span className="tag">Leaving</span>}
      {seated?.away && !seated.leaving && <span className="tag">Sitting out</span>}
      {!live && hand && !hand.result && !seated?.away && <span className="tag">Next hand</span>}
      {acting && secondsLeft !== null && <span className="tag timer num">{secondsLeft}s</span>}
    </div>
  );

  const cardRow = live && !p.folded && (
    <div className="cards">
      {cards && cards.length > 0 ? (
        cards.map((c, i) => <PlayingCard key={c} card={c} size={cardSize} deal={i} />)
      ) : (
        <>
          <span className={`pcard back ${cardSize}`} role="img" aria-label="Face-down card" />
          <span className={`pcard back ${cardSize}`} role="img" aria-label="Face-down card" />
        </>
      )}
    </div>
  );

  const who = (
    <div className="who">
      <Avatar tint={seatTint(seat)} label={initials(name)} timer={timer} acting={acting} size={isYou ? "sm" : "md"} />
      <div>
        <span className="name">{isYou ? `You (${name})` : name}</span>
        <span className="stack">
          <Amount value={stack} testId={`stack-${seat}`} />
          <span className="sr-only"> chips</span>
        </span>
      </div>
    </div>
  );

  return (
    <section aria-label={isYou ? "Your seat" : `${name}'s seat`} className={classes.filter(Boolean).join(" ")}>
      {isYou ? (
        <>
          {cardRow}
          {who}
        </>
      ) : (
        <>
          {who}
          {cardRow}
        </>
      )}
      {tags}
      {bet > 0 && (
        <span className="bet">
          <Amount value={bet} />
          <span className="sr-only"> bet</span>
        </span>
      )}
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
