"use client";
import { useState } from "react";
import { sizePresets } from "@/lib/game";
import type { TableActionName, TableHand } from "@/lib/tables";

interface Props {
  hand: TableHand;
  pending: boolean;
  onAction: (action: TableActionName, to?: number) => void;
}

const chips = (n: number) => n.toLocaleString("en-US");

/** Rendered with a new `key` for every decision, so the bet amount starts fresh. */
export default function TableActionBar({ hand, pending, onAction }: Props) {
  const legal = hand.legal!;
  const aggression = legal.actions.find((a) => a === "bet" || a === "raise");
  const min = legal.min_to ?? 0;
  const max = legal.max_to ?? 0;
  const canSize = !!aggression && legal.min_to !== null && legal.max_to !== null;
  const [amount, setAmount] = useState(String(min));
  const to = Number(amount);
  const valid = Number.isInteger(to) && to >= min && to <= max;
  const presets = canSize
    ? sizePresets({
        committed: hand.players.map((p) => p?.committed ?? 0),
        pot: hand.pot,
        legal: { call_amount: legal.call_amount, min_to: min, max_to: max },
      })
    : [];

  return (
    <div className="mt-3 flex flex-col items-center gap-4">
      <p className="m-0 font-semibold" role="status">Your turn</p>
      <div className="flex flex-wrap justify-center gap-3">
        {/* Folding when checking is free only throws the hand away, so it is not offered. */}
        {!legal.actions.includes("check") && (
          <button type="button" className="btn-secondary" disabled={pending} onClick={() => onAction("fold")}>Fold</button>
        )}
        {legal.actions.includes("check") ? (
          <button type="button" className="btn" disabled={pending} onClick={() => onAction("check")}>Check</button>
        ) : (
          <button type="button" className="btn" disabled={pending} onClick={() => onAction("call")}>
            Call {chips(legal.call_amount)}
          </button>
        )}
      </div>

      {canSize && aggression && (
        <form
          className="flex w-full max-w-md flex-col items-center gap-3"
          noValidate
          onSubmit={(e) => {
            e.preventDefault();
            if (valid && !pending) onAction(aggression, to);
          }}
        >
          <div className="flex flex-wrap justify-center gap-2" role="group" aria-label="Quick amounts">
            {presets.map((p) => (
              <button key={p.label} type="button" className="chip" aria-pressed={to === p.to} onClick={() => setAmount(String(p.to))}>
                {p.label}
              </button>
            ))}
          </div>
          <div className="flex flex-wrap items-center justify-center gap-2">
            <label htmlFor="bet-amount">{aggression === "bet" ? "Bet" : "Raise to"}</label>
            <input
              id="bet-amount"
              className="num w-32"
              type="number"
              inputMode="numeric"
              min={min}
              max={max}
              step={1}
              value={amount}
              aria-invalid={!valid}
              aria-describedby="bet-range"
              onChange={(e) => setAmount(e.target.value)}
            />
            <button type="submit" className="btn-secondary" disabled={pending || !valid}>
              {aggression === "bet" ? "Bet" : "Raise"}
            </button>
          </div>
          <span id="bet-range" className="caption">
            Enter a whole number from {chips(min)} to {chips(max)}. You can always go all-in with {chips(max)}.
          </span>
        </form>
      )}
    </div>
  );
}
