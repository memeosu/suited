"use client";
import { useEffect, useState } from "react";
import { PlayingCard } from "@/components/Card";
import InvitePanel from "@/components/tables/InvitePanel";
import TableActionBar from "@/components/tables/TableActionBar";
import TableSeat from "@/components/tables/TableSeat";
import {
  describeTableEvent,
  describeTableResult,
  netResults,
  secondsUntil,
  seatOrder,
  tableStatus,
  type TableActionName,
  type TableView,
} from "@/lib/tables";

interface Props {
  view: TableView;
  pending: boolean;
  error: string | null;
  onAction: (action: TableActionName, to?: number) => void;
  onDeal: () => void;
  onRebuy: () => void;
  onLeave: () => void;
}

const chips = (n: number) => n.toLocaleString("en-US");

/** The current time, refreshed twice a second so countdowns tick. */
function useNow(): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), 500);
    return () => window.clearInterval(id);
  }, []);
  return now;
}

export default function TableRoom({ view, pending, error, onAction, onDeal, onRebuy, onLeave }: Props) {
  const now = useNow();
  const hand = view.hand;
  const { others, you } = seatOrder(view.you, view.seats.length);
  const yourSeat = you === null ? null : (view.seats[you] ?? null);
  const live = !!hand && !hand.result;
  const myTurn = live && !!hand.legal && hand.actor === view.you;
  const hasEmptySeat = view.seats.some((s) => s === null);
  const columns = others.length > 3 ? 2 : others.length;
  const secondsLeft = hand ? secondsUntil(hand.turn_deadline, now) : null;
  const lines = describeTableResult(view);
  const nets = netResults(view);
  const outOfChips = yourSeat !== null && yourSeat.stack === 0 && !view.can_rebuy;

  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-8 lg:grid-cols-[minmax(0,1fr)_16rem]">
      <div>
        <div className="row-between mb-3">
          <h1 className="table-title">{view.name}</h1>
          <span className="caption">Blinds {chips(view.small_blind)} / {chips(view.big_blind)} &middot; play chips</span>
        </div>

        <p className="text-ink-2 mb-3 mt-0" role="status" data-testid="status">{tableStatus(view, now)}</p>

        <div className="surface flex flex-col gap-4">
          <div
            className="grid gap-2"
            style={{ gridTemplateColumns: `repeat(${Math.max(columns, 1)}, minmax(0, 1fr))` }}
          >
            {others.map((seat) => (
              <TableSeat
                key={seat}
                view={view}
                seat={seat}
                isYou={false}
                secondsLeft={hand?.actor === seat ? secondsLeft : null}
              />
            ))}
          </div>

          <section aria-label="Shared cards" className="flex w-full flex-col items-center gap-3">
            <div className="flex flex-wrap justify-center gap-2" data-testid="board">
              {[0, 1, 2, 3, 4].map((i) => {
                const card = hand?.board[i];
                return card ? (
                  <PlayingCard key={card} card={card} size="sm" />
                ) : (
                  <span key={i} className="pcard sm empty" aria-hidden="true" />
                );
              })}
            </div>
            <div className="num" data-testid="hand-info">
              {hand ? (
                <>
                  Hand {hand.number} &middot; Pot <b>{chips(hand.pot)}</b>
                </>
              ) : (
                <>No hand yet</>
              )}
            </div>
          </section>

          {you !== null && (
            <TableSeat view={view} seat={you} isYou secondsLeft={hand?.actor === you ? secondsLeft : null} />
          )}
        </div>

        {hand?.result && (
          <section className="mt-5" aria-label="Hand result" data-testid="result" aria-live="polite">
            <p className="m-0 text-lg font-semibold">Hand {hand.number} is over</p>
            <ul className="mt-2 flex list-none flex-col gap-1 p-0">
              {lines.map((l) => <li key={l}>{l}</li>)}
            </ul>
            {nets.length > 0 && (
              <p className="caption mt-3">
                {nets.map((r) => `${r.name === "You" ? "You" : r.name} ${r.net >= 0 ? "+" : "−"}${chips(Math.abs(r.net))}`).join(" · ")}
              </p>
            )}
          </section>
        )}

        {myTurn && hand ? (
          <TableActionBar key={`${hand.number}-${hand.sequence}`} hand={hand} pending={pending} onAction={onAction} />
        ) : null}

        <div className="row mt-5">
          {view.can_deal && (
            <button type="button" className="btn large" disabled={pending} onClick={onDeal}>
              {hand ? "Deal next hand" : "Deal now"}
            </button>
          )}
          {view.can_rebuy && (
            <button type="button" className="btn-secondary" disabled={pending} onClick={onRebuy}>
              Rebuy {chips(view.starting_stack)} free chips
            </button>
          )}
        </div>
        {outOfChips && <p className="caption mt-2">You are out of chips. You can rebuy free chips when this hand ends.</p>}

        {error && <p className="error" role="alert">{error}</p>}

        {view.you !== null && hasEmptySeat && <InvitePanel code={view.code} />}

        <button type="button" className="link-btn mt-6" onClick={onLeave}>
          {live && view.you !== null ? "Leave table (after this hand)" : "Leave table"}
        </button>
      </div>

      <aside aria-labelledby="log-title">
        <h3 id="log-title">This hand</h3>
        {hand ? (
          <ol className="text-ink-2 mt-3 flex list-none flex-col gap-1 p-0 text-sm">
            {hand.events.map((e, i) => (
              <li key={i}>
                {i > 0 && hand.events[i - 1]?.street !== e.street && (
                  <div className="text-ink mt-2 font-semibold capitalize">{e.street}</div>
                )}
                {describeTableEvent(e, view)}
              </li>
            ))}
          </ol>
        ) : (
          <p className="caption mt-3">The log appears when the first hand is dealt.</p>
        )}
      </aside>
    </div>
  );
}
