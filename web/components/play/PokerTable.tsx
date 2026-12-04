"use client";
import { PlayingCard } from "@/components/Card";
import { Amount, Avatar } from "@/components/table/Avatar";
import TableCenter from "@/components/table/TableCenter";
import ActionBar from "@/components/play/ActionBar";
import CoachPanel from "@/components/play/CoachPanel";
import HandReviewPanel from "@/components/play/HandReviewPanel";
import { COMPUTER, YOU, describeEvent, describeResult, type ActionName, type GameView } from "@/lib/game";

interface Props {
  game: GameView;
  pending: boolean;
  error: string | null;
  onAction: (action: ActionName, to?: number) => void;
  onDeal: () => void;
  onLeave: () => void;
}

const chips = (n: number) => n.toLocaleString("en-US");

function Seat({ game, seat, cards }: { game: GameView; seat: number; cards: string[] | null }) {
  const isYou = seat === YOU;
  const name = isYou ? "You" : `Computer (${game.style})`;
  const folded = game.events.some((e) => e.seat === seat && e.action === "fold");
  const acting = !game.result && game.actor === seat;
  const won = !!game.result && (game.result.payouts[seat] ?? 0) > 0;
  const stack = game.stacks[seat] ?? 0;
  const bet = game.committed[seat] ?? 0;
  const size = isYou ? "lg" : "xs";
  const classes = ["seat", isYou ? "mine" : "", acting ? "acting" : "", won ? "won" : "", folded ? "folded" : ""];

  const cardRow = !folded && (
    <div className="cards">
      {cards ? (
        cards.map((c, i) => <PlayingCard key={c} card={c} size={size} deal={i} />)
      ) : (
        <>
          <span className={`pcard back ${size}`} role="img" aria-label="Face-down card" />
          <span className={`pcard back ${size}`} role="img" aria-label="Face-down card" />
        </>
      )}
    </div>
  );
  const who = (
    <div className="who">
      <Avatar tint={isYou ? "rose" : "sand"} label={isYou ? "Y" : "PC"} acting={acting} size={isYou ? "sm" : "md"} />
      <div>
        <span className="name">{name}</span>
        <span className="stack">
          <Amount value={stack} testId={`stack-${seat}`} />
          <span className="sr-only"> chips</span>
        </span>
      </div>
    </div>
  );

  return (
    <section aria-label={isYou ? "Your seat" : "Computer's seat"} className={classes.filter(Boolean).join(" ")}>
      {isYou ? <>{cardRow}{who}</> : <>{who}{cardRow}</>}
      <div className="tags">
        {game.button === seat && <span className="tag dealer">Dealer</span>}
        {folded && <span className="tag">Folded</span>}
      </div>
      {bet > 0 && (
        <span className="bet">
          <Amount value={bet} />
          <span className="sr-only"> bet</span>
        </span>
      )}
    </section>
  );
}

export default function PokerTable({ game, pending, error, onAction, onDeal, onLeave }: Props) {
  const lastComputerMove = [...game.events]
    .reverse()
    .find((e) => e.seat === COMPUTER && !e.action.endsWith("blind"));
  const over = game.match_winner !== null;

  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-8 lg:grid-cols-[minmax(0,1fr)_16rem]">
      <div>
        <header className="table-head">
          <h1 className="table-title">Heads-up</h1>
          <span className="table-meta">Hand {game.hand_number} &middot; Blinds {chips(game.small_blind)} / {chips(game.big_blind)}</span>
        </header>
        <div className="rail">
          <div className="well">
            <div className="seats" style={{ gridTemplateColumns: "minmax(0, 1fr)" }}>
              <Seat game={game} seat={COMPUTER} cards={game.opponent_hole} />
            </div>
            <TableCenter
              board={game.board}
              pot={game.pot}
              note={game.result ? <span className="label">Hand {game.hand_number} is over</span> : undefined}
            />
            <Seat game={game} seat={YOU} cards={game.hole} />
          </div>
        </div>

        <div className="mt-4" aria-live="polite">
          {game.result ? (
            <p className="result-card result-line" data-testid="result">{describeResult(game)}</p>
          ) : lastComputerMove ? (
            <p className="status-line text-center">{describeEvent(lastComputerMove)}.</p>
          ) : null}
        </div>

        {game.result ? (
          <div className="mt-3 flex flex-col items-center gap-3">
            {over ? (
              <>
                <p className="text-center">
                  {game.match_winner === YOU ? "You won every chip. Match over." : "The computer has every chip. Match over."}
                </p>
                <button type="button" className="btn large" onClick={onLeave}>New match</button>
              </>
            ) : (
              <button type="button" className="btn large" disabled={pending} onClick={onDeal}>
                {pending ? "Dealing" : "Deal next hand"}
              </button>
            )}
          </div>
        ) : game.legal ? (
          <ActionBar key={`${game.hand_number}-${game.sequence}`} game={game} pending={pending} onAction={onAction} />
        ) : null}

        {error && <p className="error" role="alert">{error}</p>}

        {game.result && <CoachPanel key={`coach-${game.hand_number}`} handNumber={game.hand_number} />}
        {game.result && <HandReviewPanel key={`review-${game.hand_number}`} handNumber={game.hand_number} />}
      </div>

      <aside className="log" aria-labelledby="log-title">
        <h2 id="log-title">This hand</h2>
        <ol>
          {game.events.map((e, i) => (
            <li key={i}>
              {i > 0 && game.events[i - 1]?.street !== e.street && (
                <div className="street">{e.street}</div>
              )}
              {describeEvent(e)}
            </li>
          ))}
        </ol>
        <p className="caption mt-4">Hand {game.hand_number}. Blinds {chips(game.small_blind)} / {chips(game.big_blind)}.</p>
        {!over && (
          <button type="button" className="link-btn" onClick={onLeave}>Leave this match</button>
        )}
      </aside>
    </div>
  );
}
