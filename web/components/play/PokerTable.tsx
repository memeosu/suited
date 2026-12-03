"use client";
import { PlayingCard } from "@/components/Card";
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
  const name = seat === YOU ? "You" : `Computer (${game.style})`;
  const folded = game.events.some((e) => e.seat === seat && e.action === "fold");
  return (
    <section aria-label={seat === YOU ? "Your seat" : "Computer's seat"} className="flex flex-col items-center gap-2">
      <div className="flex flex-wrap items-center justify-center gap-2">
        <b>{name}</b>
        {game.button === seat && <span className="tag">Dealer</span>}
        {folded && <span className="tag">Folded</span>}
      </div>
      <div className="flex gap-2">
        {cards ? (
          cards.map((c) => <PlayingCard key={c} card={c} />)
        ) : (
          <>
            <span className="pcard back" role="img" aria-label="Face-down card" />
            <span className="pcard back" role="img" aria-label="Face-down card" />
          </>
        )}
      </div>
      <div className="num text-ink-2 text-sm">
        <span data-testid={`stack-${seat}`}>{chips(game.stacks[seat] ?? 0)}</span> chips
        {(game.committed[seat] ?? 0) > 0 && <> &middot; {chips(game.committed[seat] ?? 0)} bet</>}
      </div>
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
        <div className="surface flex flex-col items-center gap-4">
          <Seat game={game} seat={COMPUTER} cards={game.opponent_hole} />

          <section aria-label="Shared cards" className="flex w-full flex-col items-center gap-3">
            <div className="flex flex-wrap justify-center gap-2" data-testid="board">
              {[0, 1, 2, 3, 4].map((i) => {
                const card = game.board[i];
                return card ? (
                  <PlayingCard key={card} card={card} size="sm" />
                ) : (
                  <span key={i} className="pcard sm empty" aria-hidden="true" />
                );
              })}
            </div>
            <div className="num">
              {game.result ? <>Hand {game.hand_number} is over</> : <>Pot <b>{chips(game.pot)}</b></>}
            </div>
          </section>

          <Seat game={game} seat={YOU} cards={game.hole} />
        </div>

        <div className="mt-5" aria-live="polite">
          {game.result ? (
            <p className="text-center text-lg font-semibold" data-testid="result">{describeResult(game)}</p>
          ) : lastComputerMove ? (
            <p className="text-ink-2 text-center">{describeEvent(lastComputerMove)}.</p>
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

        {game.result && <HandReviewPanel key={`review-${game.hand_number}`} handNumber={game.hand_number} />}
        {game.result && <CoachPanel key={`coach-${game.hand_number}`} handNumber={game.hand_number} />}
      </div>

      <aside aria-labelledby="log-title">
        <h3 id="log-title">This hand</h3>
        <ol className="text-ink-2 mt-3 flex list-none flex-col gap-1 p-0 text-sm">
          {game.events.map((e, i) => (
            <li key={i}>
              {i > 0 && game.events[i - 1]?.street !== e.street && (
                <div className="text-ink mt-2 font-semibold capitalize">{e.street}</div>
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
