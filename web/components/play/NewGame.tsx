"use client";
import { useState } from "react";
import type { StyleName } from "@/lib/game";

const STYLES: { id: StyleName; name: string; hint: string }[] = [
  { id: "cautious", name: "Cautious", hint: "Waits for strong hands and rarely bluffs." },
  { id: "balanced", name: "Balanced", hint: "A mix of patience and pressure." },
  { id: "aggressive", name: "Aggressive", hint: "Bets and bluffs often." },
];

interface Props {
  pending: boolean;
  error: string | null;
  onStart: (style: StyleName) => void;
}

export default function NewGame({ pending, error, onStart }: Props) {
  const [style, setStyle] = useState<StyleName>("balanced");
  return (
    <section aria-labelledby="new-title">
      <h2 id="new-title">Choose your opponent</h2>
      <div className="examples mt-4">
        {STYLES.map((s) => (
          <button key={s.id} type="button" className="example" aria-pressed={style === s.id} onClick={() => setStyle(s.id)}>
            <b>{s.name}</b>
            <span>{s.hint}</span>
          </button>
        ))}
      </div>
      <p className="caption mt-3">The opponent follows simple rules. It is a practice partner, not an expert.</p>
      <button type="button" className="btn large mt-4" disabled={pending} onClick={() => onStart(style)}>
        {pending && <span className="spinner" aria-hidden="true" />}
        {pending ? "Dealing" : "Start playing"}
      </button>
      {pending && <p className="caption mt-2" role="status">If the server was asleep, this can take up to a minute.</p>}
      {error && <p className="error" role="alert">{error}</p>}

      <details className="mt-8">
        <summary>How a hand works</summary>
        <ul>
          <li>You each get two private cards. Two forced bets, called blinds, start the pot.</li>
          <li>Five shared cards arrive in stages: three, then one, then one. You can bet at each stage.</li>
          <li><b>Check</b> passes without betting. <b>Call</b> matches a bet. <b>Raise</b> increases it. <b>Fold</b> gives up the hand.</li>
          <li>If nobody folds, the best five cards out of your two and the shared five win.</li>
        </ul>
      </details>
    </section>
  );
}
