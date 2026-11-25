"use client";
import { useEffect, useRef, useState } from "react";
import { RANKS, SUITS, SUIT_SYMBOL, type Card } from "@/lib/hands";
import { CardFaceContent, isRed, suitName } from "./Card";

interface Props {
  value: Card[];
  max: number;
  /** Cards already used elsewhere (other hands, shared cards). Cannot be picked. */
  used: readonly Card[];
  onChange: (cards: Card[]) => void;
  /** Captions under each slot, such as Flop / Turn / River. */
  captions?: readonly string[];
  size?: "sm" | "md" | "lg";
  /** What these cards are, used in accessible names: "your hand", "the shared cards". */
  title: string;
}

const rankName = (r: string) => (r === "T" ? "10" : r);

/** A row of card slots. An empty slot opens the deck; a filled card is removed when clicked. */
export default function CardPicker({ value, max, used, onChange, captions, size = "md", title }: Props) {
  const [open, setOpen] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const taken = new Set([...used, ...value]);
  const sz = size === "md" ? "" : size;

  // A native <dialog> traps focus, closes on Escape and gives focus back to the trigger.
  useEffect(() => {
    const d = dialog.current;
    if (!d) return;
    if (open && !d.open) d.showModal();
    if (!open && d.open) d.close();
  }, [open]);

  const add = (c: Card) => {
    const next = [...value, c];
    onChange(next);
    if (next.length >= max) setOpen(false);
  };

  return (
    <div>
      <div className="slots">
        {Array.from({ length: max }, (_, i) => {
          const c = value[i];
          return (
            <div className="slot" key={i}>
              {c ? (
                <button
                  type="button"
                  className={`pcard filled enter ${sz} ${isRed(c) ? "red" : ""}`}
                  aria-label={`Remove ${rankName(c[0] ?? "")} of ${suitName(c[1] ?? "")}`}
                  onClick={() => onChange(value.filter((x) => x !== c))}
                >
                  <CardFaceContent card={c} />
                </button>
              ) : (
                <button type="button" className={`pcard empty ${sz}`} aria-label={`Add a card to ${title}`} onClick={() => setOpen(true)}>
                  <span aria-hidden="true">+</span>
                </button>
              )}
              {captions && <span className="cap">{captions[i] ?? ""}</span>}
            </div>
          );
        })}
      </div>

      <dialog
        ref={dialog}
        className="deck"
        aria-label={`Choose cards for ${title}`}
        onClose={() => setOpen(false)}
        onClick={(e) => { if (e.target === e.currentTarget) setOpen(false); }}
      >
        <header>
          <div>
            <h2>Choose a card</h2>
            <p className="caption" style={{ margin: "0.25rem 0 0" }}>{value.length} of {max} chosen for {title}</p>
          </div>
          <button type="button" className="btn" onClick={() => setOpen(false)}>Done</button>
        </header>
        {SUITS.map((s) => (
          <div className="deckrow" key={s}>
            <span className={`suit ${s === "h" || s === "d" ? "red" : ""}`} aria-hidden="true">{SUIT_SYMBOL[s]}</span>
            {RANKS.map((r) => {
              const c = r + s;
              const unavailable = taken.has(c);
              return (
                <button
                  key={c}
                  type="button"
                  disabled={unavailable}
                  className={`pcard fluid pick ${isRed(c) ? "red" : ""} ${unavailable ? "dim" : ""}`}
                  aria-label={`${rankName(r)} of ${suitName(s)}`}
                  onClick={() => add(c)}
                >
                  <CardFaceContent card={c} />
                </button>
              );
            })}
          </div>
        ))}
        {value.length > 0 && (
          <div style={{ marginTop: "0.75rem" }}>
            <button type="button" className="link-btn" onClick={() => onChange([])}>Clear {title}</button>
          </div>
        )}
      </dialog>
    </div>
  );
}
