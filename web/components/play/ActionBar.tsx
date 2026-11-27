"use client";
import { useState } from "react";
import { betPresets, type ActionName, type GameView } from "@/lib/game";

interface Props {
  game: GameView;
  pending: boolean;
  onAction: (action: ActionName, to?: number) => void;
}

const chips = (n: number) => n.toLocaleString("en-US");

/** Rendered with a new `key` for every decision, so the bet amount starts fresh. */
export default function ActionBar({ game, pending, onAction }: Props) {
  const legal = game.legal!;
  const aggression = legal.actions.find((a) => a === "bet" || a === "raise");
  const [amount, setAmount] = useState(String(legal.min_to));
  const to = Number(amount);
  const valid = Number.isInteger(to) && to >= legal.min_to && to <= legal.max_to;

  return (
    <div className="mt-3 flex flex-col items-center gap-4">
      <p className="m-0 font-semibold" role="status">{pending ? "The computer is thinking" : "Your turn"}</p>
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

      {aggression && (
        <form
          className="flex w-full max-w-md flex-col items-center gap-3"
          noValidate
          onSubmit={(e) => {
            e.preventDefault();
            if (valid && !pending) onAction(aggression, to);
          }}
        >
          <div className="flex flex-wrap justify-center gap-2" role="group" aria-label="Quick amounts">
            {betPresets(game).map((p) => (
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
              min={legal.min_to}
              max={legal.max_to}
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
            Enter a whole number from {chips(legal.min_to)} to {chips(legal.max_to)}.
          </span>
        </form>
      )}
    </div>
  );
}
