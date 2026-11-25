"use client";
import { useState } from "react";
import { API_URL, api, friendlyError, type ToyGame, type ToyResponse, type ToyVariant } from "@/lib/api";
import { actionLabel, describeInfoset, skillLevel } from "@/lib/solverText";
import ExploitChart from "@/components/ExploitChart";

const MAX_ITERS: Record<ToyGame, number> = { kuhn: 20000, leduc: 2000 };
const GAMES: { id: ToyGame; title: string; blurb: string }[] = [
  { id: "kuhn", title: "Kuhn poker", blurb: "Three cards (jack, queen, king) and one bet. Tiny, but it shows real ideas like bluffing." },
  { id: "leduc", title: "Leduc poker", blurb: "Six cards and two betting rounds with a shared card. A step closer to real poker." },
];

export default function SolversPage() {
  const [game, setGame] = useState<ToyGame>("kuhn");
  const [variant, setVariant] = useState<ToyVariant>("cfr+");
  const [iterations, setIterations] = useState(1000);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [res, setRes] = useState<ToyResponse | null>(null);
  const [shownGame, setShownGame] = useState<ToyGame>("kuhn");

  const max = MAX_ITERS[game];

  const run = async () => {
    setLoading(true);
    setError(null);
    try {
      const r = await api.toy({ game, variant, iterations: Math.min(iterations, max) });
      setShownGame(game);
      setRes(r);
    } catch (e) {
      setRes(null);
      setError(friendlyError(e));
    } finally {
      setLoading(false);
    }
  };

  const infosets = res ? Object.keys(res.strategy).sort() : [];
  const actions = res ? [...new Set(infosets.flatMap((k) => Object.keys(res.strategy[k] ?? {})))] : [];
  const skill = res ? skillLevel(res.exploitability) : null;

  return (
    <>
      <header className="page-head">
        <h1>Poker AI</h1>
        <p className="lead">
          Watch a computer teach itself poker. It plays against itself thousands of times and learns from its mistakes until it plays almost perfectly. The method is called CFR, and it is how the strongest poker AIs learn.
        </p>
      </header>

      <section className="section" aria-labelledby="game-title">
        <header><h2 id="game-title">Choose a game</h2></header>
        <div className="examples">
          {GAMES.map((g) => (
            <button key={g.id} type="button" className="example" aria-pressed={game === g.id}
              onClick={() => { setGame(g.id); setIterations((i) => Math.min(i, MAX_ITERS[g.id])); }}>
              <b>{g.title}</b>
              <span>{g.blurb}</span>
            </button>
          ))}
        </div>
      </section>

      <section className="section" aria-labelledby="train-title">
        <header>
          <h2 id="train-title">Set up the training</h2>
          <p>Try 10 practice games first, then 5,000, and watch the AI go from clueless to nearly perfect.</p>
        </header>
        <div className="row" style={{ marginBottom: "1.5rem" }}>
          <div className="seg" role="group" aria-label="Learning method">
            <button type="button" aria-pressed={variant === "cfr"} onClick={() => setVariant("cfr")}>Standard</button>
            <button type="button" aria-pressed={variant === "cfr+"} onClick={() => setVariant("cfr+")}>Faster (CFR+)</button>
          </div>
          <label htmlFor="it">Practice games (up to {max.toLocaleString()})</label>
          <input id="it" type="number" min={1} max={max} value={iterations} onChange={(e) => setIterations(Math.min(max, Math.max(1, Number(e.target.value) || 1)))} style={{ width: "7.5rem" }} />
        </div>
        <button type="button" className="btn large" onClick={run} disabled={loading || !API_URL}>
          {loading ? <><span className="spinner" aria-hidden="true" />Training</> : "Train the AI"}
        </button>
        {error && <div className="error" role="alert">{error}</div>}
      </section>

      {res && skill && (
        <>
          <section className="section" aria-label="Summary">
            <div className="stats">
              <div className="stat"><b>{skill.label}</b><span>after {res.iterations.toLocaleString()} practice games</span></div>
              <div className="stat"><b>{res.exploitability < 0.0001 ? "Almost none" : res.exploitability.toFixed(4)}</b><span>mistakes an expert could exploit (0 is perfect)</span></div>
              <div className="stat"><b>{res.game_value >= 0 ? "+" : "−"}{Math.abs(res.game_value).toFixed(3)}</b><span>chips the first player wins per hand, on average</span></div>
            </div>
          </section>

          <section className="section" aria-labelledby="curve-title">
            <header>
              <h2 id="curve-title">How the AI improved</h2>
              <p>Each point is a check-up during training. A line heading down means fewer mistakes.</p>
            </header>
            <ExploitChart curve={res.curve} />
          </section>

          <section className="section" aria-labelledby="learned-title">
            <header>
              <h2 id="learned-title">What the AI learned</h2>
              <p>For each situation, this is how often the AI picks each move. A mix such as 70% and 30% is deliberate: it keeps opponents guessing, which is how bluffing works.</p>
            </header>
            <div className="scroll-box">
              <table>
                <thead>
                  <tr>
                    <th>Situation</th>
                    {actions.map((a) => <th key={a}>{actionLabel(shownGame, a)}</th>)}
                  </tr>
                </thead>
                <tbody>
                  {infosets.map((k) => (
                    <tr key={k}>
                      <td>{describeInfoset(shownGame, k)}</td>
                      {actions.map((a) => {
                        const p = res.strategy[k]?.[a];
                        return (
                          <td key={a} style={{ minWidth: "9rem" }}>
                            {p === undefined ? null : (
                              <div className="meter">
                                <div className="track"><div style={{ width: `${p * 100}%` }} /></div>
                                <span className="num">{Math.round(p * 100)}%</span>
                              </div>
                            )}
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}
    </>
  );
}
