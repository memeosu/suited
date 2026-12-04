"use client";
import { useMemo, useRef, useState } from "react";
import { API_URL, api, friendlyError, type EquityMethod, type EquityResponse } from "@/lib/api";
import { RANGE_PRESETS, availableCards, hasDuplicates, type Card } from "@/lib/hands";
import CardPicker from "@/components/CardPicker";
import EquityResults, { type Seat } from "@/components/EquityResults";

type Mode = "hand" | "range";
interface Player { mode: Mode; cards: Card[]; text: string }
type UiMethod = "smart" | EquityMethod;

const MAX_PLAYERS = 6;
const emptyPlayer = (): Player => ({ mode: "hand", cards: [], text: "" });
const hand = (a: Card, b: Card): Player => ({ mode: "hand", cards: [a, b], text: "" });
const ANY_TWO = RANGE_PRESETS.find((p) => p.id === "any")?.text ?? "";

interface Example { title: string; blurb: string; players: Player[]; board: Card[] }
const EXAMPLES: Example[] = [
  { title: "Aces vs kings", blurb: "The strongest pre-flop matchup: pocket aces against pocket kings.", players: [hand("As", "Ah"), hand("Ks", "Kd")], board: [] },
  { title: "Ace-king vs queens", blurb: "A classic near coin flip: two high cards against a pair.", players: [hand("As", "Ks"), hand("Qh", "Qd")], board: [] },
  { title: "Ace-king vs ace-queen", blurb: "Both share an ace, but the king kicker wins most of the time.", players: [hand("Ad", "Kc"), hand("Ah", "Qs")], board: [] },
  { title: "Flush draw vs a pair", blurb: "Four hearts after the flop against a pair of queens.", players: [hand("Ah", "Kh"), hand("Qs", "Qd")], board: ["2h", "7h", "Jc"] },
  { title: "Jacks vs a random hand", blurb: "Pocket jacks against any two cards.", players: [hand("Js", "Jd"), { mode: "range", cards: [], text: ANY_TWO }], board: [] },
];

function shuffled<T>(xs: readonly T[]): T[] {
  const a = [...xs];
  for (let i = a.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [a[i], a[j]] = [a[j] as T, a[i] as T];
  }
  return a;
}

const nameOf = (i: number, n: number) => (i === 0 ? "You" : n === 2 ? "Opponent" : `Opponent ${i}`);
const whoOf = (i: number, n: number) => (i === 0 ? "you" : n === 2 ? "the opponent" : `opponent ${i}`);
const BOARD_CAPTIONS = ["Flop", "Flop", "Flop", "Turn", "River"] as const;

export default function EquityPage() {
  const [players, setPlayers] = useState<Player[]>([emptyPlayer(), emptyPlayer()]);
  const [board, setBoard] = useState<Card[]>([]);
  const [method, setMethod] = useState<UiMethod>("smart");
  const [iterations, setIterations] = useState(100000);
  const [loading, setLoading] = useState(false);
  const [slow, setSlow] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<EquityResponse | null>(null);
  const [seats, setSeats] = useState<Seat[]>([]);
  const runId = useRef(0);

  const update = (i: number, patch: Partial<Player>) =>
    setPlayers((ps) => ps.map((p, j) => (j === i ? { ...p, ...patch } : p)));

  const holeUsed = (skip: number) => players.flatMap((p, j) => (j === skip || p.mode !== "hand" ? [] : p.cards));
  const allUsed = useMemo(() => [...players.flatMap((p) => (p.mode === "hand" ? p.cards : [])), ...board], [players, board]);

  const check = (ps: Player[], bd: Card[]): string | null => {
    for (const [i, p] of ps.entries()) {
      const who = whoOf(i, ps.length);
      if (p.mode === "hand" && p.cards.length !== 2) return `Choose 2 cards for ${who}.`;
      if (p.mode === "range" && !p.text.trim()) return `Choose a type of hand for ${who}, or switch to exact cards.`;
    }
    if (bd.length === 1 || bd.length === 2) return "Shared cards come in a set of 3 or more. Add the rest of the flop, or clear them.";
    if (hasDuplicates([...ps.flatMap((p) => (p.mode === "hand" ? p.cards : [])), ...bd])) return "A card is used more than once. Remove the duplicate.";
    return null;
  };
  const problem = check(players, board);

  const compute = async (ps: Player[], bd: Card[]) => {
    const id = ++runId.current;
    setLoading(true);
    setSlow(false);
    setError(null);
    const slowTimer = setTimeout(() => { if (id === runId.current) setSlow(true); }, 5000);
    // Automatic: a quick simulation before the flop, an exact count once the board is known.
    const apiMethod: EquityMethod = method === "smart" ? (bd.length === 0 ? "montecarlo" : "auto") : method;
    try {
      const res = await api.equity({
        players: ps.map((p) => (p.mode === "hand" ? p.cards.join("") : p.text.trim())),
        board: bd.join(""),
        method: apiMethod,
        ...(apiMethod !== "exact" ? { iterations } : {}),
      });
      if (id !== runId.current) return;
      setSeats(ps.map((p, i) => ({ name: nameOf(i, ps.length), cards: p.mode === "hand" ? p.cards : null, rangeText: p.text })));
      setResult(res);
      setTimeout(() => {
        const el = document.getElementById("results");
        const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        el?.scrollIntoView({ behavior: calm ? "auto" : "smooth", block: "start" });
        el?.focus({ preventScroll: true });
      }, 60);
    } catch (e) {
      if (id !== runId.current) return;
      setResult(null);
      setError(friendlyError(e));
    } finally {
      clearTimeout(slowTimer);
      if (id === runId.current) { setLoading(false); setSlow(false); }
    }
  };

  const loadExample = (ex: Example) => {
    setPlayers(ex.players);
    setBoard(ex.board);
    void compute(ex.players, ex.board);
  };

  const dealRandom = () => {
    const deck = shuffled(availableCards([]));
    let k = 0;
    const next = players.map((p) => (p.mode === "hand" ? { ...p, cards: [deck[k++] as Card, deck[k++] as Card] } : p));
    setPlayers(next);
    setBoard([]);
    void compute(next, []);
  };

  const dealNextStreet = () => {
    const need = board.length === 0 ? 3 : board.length === 3 || board.length === 4 ? 1 : 0;
    if (!need) return;
    const deck = shuffled(availableCards(allUsed));
    setBoard([...board, ...deck.slice(0, need)]);
  };

  const stage = board.length === 0 ? "No shared cards yet, so this is the pre-flop matchup." : board.length < 3 ? "Add the rest of the flop." : board.length === 3 ? "The flop is set." : board.length === 4 ? "The turn is set." : "The river is set.";
  const nextLabel = board.length === 0 ? "Deal the flop" : board.length === 3 ? "Deal the turn" : board.length === 4 ? "Deal the river" : null;
  const idle = loading || !API_URL;

  return (
    <>
      <header className="page-head">
        <h1>What are your chances?</h1>
        <p className="lead">
          Choose two cards for yourself and two for an opponent. You will see how often each hand wins, ties and loses. No poker experience needed.
        </p>
      </header>

      <section className="section" aria-labelledby="examples-title">
        <header>
          <h2 id="examples-title">Start with an example</h2>
          <p>Each one fills in the cards and shows the result.</p>
        </header>
        <div className="examples">
          {EXAMPLES.map((ex) => (
            <button key={ex.title} type="button" className="example" onClick={() => loadExample(ex)} disabled={idle}>
              <b>{ex.title}</b>
              <span>{ex.blurb}</span>
            </button>
          ))}
        </div>
        <div style={{ marginTop: "1rem" }}>
          <button type="button" className="btn-secondary" onClick={dealRandom} disabled={idle}>Deal random hands</button>
        </div>
      </section>

      <section className="section" aria-labelledby="hands-title">
        <header>
          <h2 id="hands-title">The hands</h2>
          <p>Select an empty slot to choose a card. Select a card to take it back.</p>
        </header>
        <div className="hands">
          {players.map((p, i) => {
            const label = nameOf(i, players.length);
            return (
              <div key={i}>
                <div className="hand-head">
                  <h3>{label}</h3>
                  <div className="seg" role="group" aria-label={`${label}: how to enter the hand`}>
                    <button type="button" aria-pressed={p.mode === "hand"} onClick={() => update(i, { mode: "hand" })}>Exact cards</button>
                    <button type="button" aria-pressed={p.mode === "range"} onClick={() => update(i, { mode: "range" })}>Range of hands</button>
                  </div>
                </div>
                {p.mode === "hand" ? (
                  <CardPicker title={i === 0 ? "your hand" : `${whoOf(i, players.length)}’s hand`} size="lg" value={p.cards} max={2} used={[...holeUsed(i), ...board]} onChange={(cards) => update(i, { cards })} />
                ) : (
                  <div>
                    <p className="caption" style={{ marginBottom: 0 }}>
                      Don&rsquo;t know the exact cards? Choose the kind of hand. The result averages over every hand of that kind.
                    </p>
                    <div className="presets">
                      {RANGE_PRESETS.map((r) => (
                        <button key={r.id} type="button" className="chip" aria-pressed={p.text === r.text} title={r.hint} onClick={() => update(i, { text: r.text })}>
                          {r.label}
                        </button>
                      ))}
                    </div>
                    <details>
                      <summary>Type your own range</summary>
                      <label htmlFor={`range-${i}`} className="sr-only">Range for {label}</label>
                      <input id={`range-${i}`} type="text" placeholder="TT+, AKs, A5s-A2s, KQo" value={RANGE_PRESETS.some((r) => r.text === p.text) ? "" : p.text} onChange={(e) => update(i, { text: e.target.value })} />
                      <p className="caption" style={{ marginTop: "0.5rem" }}>
                        <code>TT+</code> means tens or better pairs. <code>AKs</code> is ace-king of the same suit. <code>AKo</code> is ace-king of different suits.
                      </p>
                    </details>
                  </div>
                )}
                {players.length > 2 && i > 0 && (
                  <div style={{ marginTop: "0.75rem" }}>
                    <button type="button" className="link-btn" onClick={() => setPlayers((ps) => ps.filter((_, j) => j !== i))}>Remove {label.toLowerCase()}</button>
                  </div>
                )}
              </div>
            );
          })}
        </div>
        {players.length < MAX_PLAYERS && (
          <div style={{ marginTop: "1.5rem" }}>
            <button type="button" className="btn-secondary" onClick={() => setPlayers((ps) => [...ps, emptyPlayer()])}>Add an opponent</button>
          </div>
        )}
      </section>

      <section className="section" aria-labelledby="board-title">
        <header>
          <h2 id="board-title">Shared cards <span className="muted" style={{ fontWeight: 400 }}>(optional)</span></h2>
          <p>The cards in the middle that every player uses. Leave them empty to see the odds before any are dealt.</p>
        </header>
        <CardPicker title="the shared cards" size="md" value={board} max={5} captions={BOARD_CAPTIONS} used={allUsed.filter((c) => !board.includes(c))} onChange={setBoard} />
        <p className="caption" style={{ marginTop: "0.9rem" }}>{stage}</p>
        <div className="row">
          {nextLabel && <button type="button" className="btn-secondary" onClick={dealNextStreet}>{nextLabel}</button>}
          {board.length > 0 && <button type="button" className="link-btn" onClick={() => setBoard([])}>Clear shared cards</button>}
        </div>
      </section>

      <section className="section" aria-label="Calculate">
        <div className="row-between">
          <p className="muted" style={{ margin: 0 }} role="status">{problem ?? "Ready to calculate."}</p>
          <button type="button" className="btn large" onClick={() => void compute(players, board)} disabled={idle || !!problem}>
            {loading ? <><span className="spinner" aria-hidden="true" />Calculating</> : "Calculate odds"}
          </button>
        </div>
        {slow && <p className="caption" style={{ marginTop: "0.9rem", marginBottom: 0 }} role="status">Still working. The free server can take up to a minute to wake up the first time.</p>}
        {error && <div className="error" role="alert">{error}</div>}
        <details style={{ marginTop: "1.25rem" }}>
          <summary>Accuracy and speed</summary>
          <div className="row" style={{ marginBottom: "0.75rem" }}>
            <div className="seg" role="group" aria-label="Calculation method">
              {([["smart", "Automatic"], ["exact", "Exact"], ["montecarlo", "Simulation"]] as const).map(([m, label]) => (
                <button key={m} type="button" aria-pressed={method === m} onClick={() => setMethod(m)}>{label}</button>
              ))}
            </div>
            {(method === "smart" || method === "montecarlo") && (
              <>
                <label htmlFor="iters">Random deals to simulate</label>
                <input id="iters" type="number" min={1000} max={2000000} step={1000} value={iterations} onChange={(e) => setIterations(Math.min(2000000, Math.max(1, Number(e.target.value) || 1)))} style={{ width: "8.5rem" }} />
              </>
            )}
          </div>
          <p className="caption" style={{ maxWidth: "60ch" }}>
            Exact checks every possible deal. It is perfect, but it can take around 10 seconds before the flop. Simulation plays many random deals, which is much faster and usually within a fraction of a percent. Automatic chooses for you.
          </p>
        </details>
      </section>

      {result && <EquityResults result={result} seats={seats} />}
    </>
  );
}
