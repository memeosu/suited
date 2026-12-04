"use client";
import { useState } from "react";
import type { BetPreset } from "@/lib/game";

const chips = (n: number) => n.toLocaleString("en-US");

export type TrayAction = "fold" | "check" | "call" | "bet" | "raise";

interface Props {
  legal: { actions: string[]; call_amount: number; min_to: number | null; max_to: number | null };
  presets: BetPreset[];
  pending: boolean;
  /** The line above the buttons, such as "Your turn". */
  status: string;
  /** Seconds left on the turn timer, when there is one. */
  secondsLeft?: number | null;
  /** Mention that the largest amount is all-in. */
  allInHint?: boolean;
  onAction: (action: TrayAction, to?: number) => void;
}

/**
 * The moves for one decision, pinned under the thumb on a phone. Render it with a new `key`
 * for every decision so the amount starts fresh.
 */
export default function ActionTray({ legal, presets, pending, status, secondsLeft = null, allInHint = false, onAction }: Props) {
  const aggression = legal.actions.find((a): a is "bet" | "raise" => a === "bet" || a === "raise");
  const min = legal.min_to ?? 0;
  const max = legal.max_to ?? 0;
  const canSize = !!aggression && legal.min_to !== null && legal.max_to !== null;
  const [amount, setAmount] = useState(String(min));
  const to = Number(amount);
  const valid = Number.isInteger(to) && to >= min && to <= max;
  const canCheck = legal.actions.includes("check");

  return (
    <section className="tray" aria-label="Your move">
      <p className="tray-status" role="status">
        <span>{status}</span>
        {secondsLeft !== null && <span className="tag timer num" aria-label={`${secondsLeft} seconds left`}>{secondsLeft}s</span>}
      </p>
      <div className="moves">
        {/* Folding when checking is free only throws the hand away, so it is not offered. */}
        {!canCheck && (
          <button type="button" className="btn-secondary" disabled={pending} onClick={() => onAction("fold")}>Fold</button>
        )}
        {canCheck ? (
          <button type="button" className="btn" disabled={pending} onClick={() => onAction("check")}>Check</button>
        ) : (
          <button type="button" className="btn" disabled={pending} onClick={() => onAction("call")}>
            Call {chips(legal.call_amount)}
          </button>
        )}
      </div>

      {canSize && aggression && (
        <form
          className="raise"
          noValidate
          onSubmit={(e) => {
            e.preventDefault();
            if (valid && !pending) onAction(aggression, to);
          }}
        >
          <div className="presets-row" role="group" aria-label="Quick amounts">
            {presets.map((p) => (
              <button key={p.label} type="button" className="chip" aria-pressed={to === p.to} onClick={() => setAmount(String(p.to))}>
                {p.label}
              </button>
            ))}
          </div>
          <div className="raise-row">
            <label htmlFor="bet-amount">{aggression === "bet" ? "Bet" : "Raise to"}</label>
            <input
              id="bet-amount"
              className="num"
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
            A whole number from {chips(min)} to {chips(max)}.{allInHint && <> {chips(max)} is all-in.</>}
          </span>
        </form>
      )}
    </section>
  );
}
