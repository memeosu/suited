"use client";
import { useEffect, useState } from "react";
import TableCenter from "@/components/table/TableCenter";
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
  onBack: () => void;
  onKick: (seat: number) => void;
  onClose: () => void;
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

export default function TableRoom({
  view,
  pending,
  error,
  onAction,
  onDeal,
  onRebuy,
  onLeave,
  onBack,
  onKick,
  onClose,
}: Props) {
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
  const outOfChips = yourSeat !== null && yourSeat.stack === 0 && !view.can_rebuy && !view.closed;
  const isHost = view.you !== null && view.host === view.you && !view.closed;

  const remove = (seat: number) => {
    const name = view.seats[seat]?.name ?? "this player";
    const during = live && !!hand?.players[seat]?.dealt ? " They fold this hand and their seat is freed when it ends." : "";
    if (window.confirm(`Remove ${name} from the table? They cannot rejoin with the invite.${during}`)) onKick(seat);
  };
  const close = () => {
    const during = live ? " The hand in play ends now: every remaining turn is checked or folded." : "";
    if (window.confirm(`Close the table for everyone? No more hands will be dealt.${during}`)) onClose();
  };

  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-8 lg:grid-cols-[minmax(0,1fr)_16rem]">
      <div>
        <header className="table-head">
          <h1 className="table-title">{view.name}</h1>
          <span className="table-meta" data-testid="hand-info">
            {hand ? <>Hand {hand.number}</> : <>No hand yet</>} &middot; Blinds {chips(view.small_blind)} / {chips(view.big_blind)} &middot; play chips
          </span>
        </header>

        <p className="status-line" role="status" data-testid="status">{tableStatus(view, now)}</p>

        <div className="rail">
          <div className="well">
            <div className="seats" style={{ gridTemplateColumns: `repeat(${Math.max(columns, 1)}, minmax(0, 1fr))` }}>
              {others.map((seat) => (
                <TableSeat
                  key={seat}
                  view={view}
                  seat={seat}
                  isYou={false}
                  secondsLeft={hand?.actor === seat ? secondsLeft : null}
                  onRemove={isHost && view.seats[seat] ? () => remove(seat) : undefined}
                  pending={pending}
                />
              ))}
            </div>

            <TableCenter board={hand?.board ?? []} pot={hand ? hand.pot : null} note={hand ? undefined : <span className="text-ink-3">Waiting for the first deal</span>} />

            {you !== null && (
              <TableSeat view={view} seat={you} isYou secondsLeft={hand?.actor === you ? secondsLeft : null} />
            )}
          </div>
        </div>

        {myTurn && hand ? (
          <TableActionBar key={`${hand.number}-${hand.sequence}`} hand={hand} pending={pending} secondsLeft={secondsLeft} onAction={onAction} />
        ) : null}

        {hand?.result && (
          <section className="result-card" aria-label="Hand result" data-testid="result" aria-live="polite">
            <h2>Hand {hand.number} is over</h2>
            <ul>
              {lines.map((l) => <li key={l}>{l}</li>)}
            </ul>
            {nets.length > 0 && (
              <p className="mt-3 mb-0 flex flex-wrap gap-x-4 gap-y-1 text-sm">
                {nets.map((r) => (
                  <span key={r.name} className={`num font-semibold ${r.net > 0 ? "text-win" : r.net < 0 ? "text-lose" : "text-ink-2"}`}>
                    {r.name} {r.net >= 0 ? "+" : "−"}{chips(Math.abs(r.net))}
                  </span>
                ))}
              </p>
            )}
          </section>
        )}

        {view.you === null && !view.closed && (
          <p className="result-card" role="status" data-testid="not-seated">
            You are no longer seated at this table. The host may have removed you.
          </p>
        )}

        {view.closed && (
          <p className="result-card" role="status" data-testid="closed">
            The host closed this table. Chips stay as they are; nothing more will be dealt.
          </p>
        )}

        {(yourSeat?.away && !view.closed) || view.can_deal || view.can_rebuy ? (
          <div className="row mt-5">
            {yourSeat?.away && !view.closed && (
              <button type="button" className="btn large" disabled={pending} onClick={onBack}>
                I&apos;m back
              </button>
            )}
            {view.can_deal && (
              <button type="button" className="btn large" disabled={pending} onClick={onDeal}>
                {hand ? "Deal next hand" : "Deal now"}
              </button>
            )}
            {view.can_rebuy && (
              <button type="button" className="btn-secondary large" disabled={pending} onClick={onRebuy}>
                Start again with {chips(view.starting_stack)} chips
              </button>
            )}
          </div>
        ) : null}
        {outOfChips && <p className="caption mt-2">You are out of chips. You can start again with a fresh stack when this hand ends.</p>}

        {error && <p className="error" role="alert">{error}</p>}

        {yourSeat?.away && !view.closed && (
          <p className="caption mt-2">
            You are sitting out after missing turns or leaving the page. You are not dealt in until you come back.
          </p>
        )}

        {view.you !== null && hasEmptySeat && !view.closed && <InvitePanel code={view.code} />}

        <div className="row mt-6">
          <button type="button" className="link-btn" onClick={onLeave}>
            {view.closed || view.you === null ? "Back to your tables" : live && view.you !== null ? "Leave table (after this hand)" : "Leave table"}
          </button>
          {isHost && (
            <button type="button" className="link-btn" disabled={pending} onClick={close}>
              Close table
            </button>
          )}
        </div>
      </div>

      <aside className="log" aria-labelledby="log-title">
        <h2 id="log-title">This hand</h2>
        {hand ? (
          <ol>
            {hand.events.map((e, i) => (
              <li key={i}>
                {i > 0 && hand.events[i - 1]?.street !== e.street && <div className="street">{e.street}</div>}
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
