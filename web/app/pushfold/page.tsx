"use client";
import { useEffect, useState } from "react";
import { API_URL, api, friendlyError, type PushFoldResponse } from "@/lib/api";
import { comboCount, describeHand } from "@/lib/hands";
import RangeGrid, { GridKey } from "@/components/RangeGrid";
import SubNav, { CHART_TABS } from "@/components/SubNav";

const pc = (x: number) => `${Math.round(x * 100)}%`;
const advice = (f: number | undefined, yes: string, no: string, some: string) =>
  f === undefined ? "unknown" : f >= 0.99 ? yes : f <= 0.01 ? no : `${some} ${pc(f)} of the time`;

export default function PushFoldPage() {
  const [stack, setStack] = useState(10);
  const [data, setData] = useState<PushFoldResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [hover, setHover] = useState<string | null>(null);

  useEffect(() => {
    if (!API_URL) return;
    let cancelled = false;
    const t = setTimeout(async () => {
      setLoading(true);
      setError(null);
      try {
        const r = await api.pushfold(stack);
        if (!cancelled) setData(r);
      } catch (e) {
        if (!cancelled) setError(friendlyError(e));
      } finally {
        if (!cancelled) setLoading(false);
      }
    }, 300);
    return () => { cancelled = true; clearTimeout(t); };
  }, [stack]);

  const note = stack <= 6 ? "Very short stack: nearly any decent hand goes all-in." : stack <= 12 ? "Short stack: all-in or fold is the best plan." : stack <= 18 ? "Getting deeper: you can afford to be pickier." : "Deep for this chart: all-in gets rarer.";

  return (
    <>
      <SubNav label="Chart type" tabs={CHART_TABS} current="/pushfold" />
      <header className="page-head">
        <h1>All-in or fold</h1>
        <p className="lead">
          With only a few big blinds left in a two-player game, the best move is usually simple: put all your chips in (push) or give up the hand (fold). These charts show the strategy that cannot be beaten.
        </p>
      </header>

      <p className="callout">
        <strong>How it works.</strong> One big blind (bb) is the smallest standard bet. You are the dealer and small blind. Your opponent is the big blind. Move the slider to change how many big blinds each player has. The first chart shows which hands you push with. The second shows which hands your opponent calls with.
      </p>

      <section className="section" aria-label="Stack size">
        <label htmlFor="stack">Your stack in big blinds: <b className="num" style={{ color: "var(--text)" }}>{stack} bb</b></label>
        <input id="stack" type="range" min={2} max={25} step={0.5} value={stack} onChange={(e) => setStack(Number(e.target.value))} aria-valuetext={`${stack} big blinds`} />
        <p className="caption" style={{ margin: 0 }}>{note}{loading && " Updating…"}</p>
        {error && <div className="error" role="alert">{error}</div>}
      </section>

      {data && (
        <>
          <div className="stats">
            <div className="stat"><b>{data.push_percent.toFixed(0)}%</b><span>of hands you push</span></div>
            <div className="stat"><b>{data.call_percent.toFixed(0)}%</b><span>of hands your opponent calls</span></div>
            <div className="stat"><b>{data.exploitability_bb < 0.001 ? "None" : data.exploitability_bb.toFixed(3)}</b><span>exploitability (how beatable it is)</span></div>
          </div>

          <div className="readout" aria-live="polite">
            {hover ? (
              <>
                <b>{describeHand(hover)} <span className="mono muted">{hover}</span></b>
                <span>
                  As dealer: {advice(data.push[hover], "always push", "fold", "push")}. As big blind facing a push: {advice(data.call[hover], "always call", "fold", "call")}. {comboCount(hover)} card combinations.
                </span>
              </>
            ) : (
              <span>Point at (or tap) a square to see exactly what to do with that hand.</span>
            )}
          </div>

          <div className="two-col">
            <section aria-label="Push chart">
              <h2 style={{ marginBottom: "0.9rem" }}>You push with</h2>
              <RangeGrid label="Hands you push with" freq={data.push} onHover={setHover} hovered={hover} />
              <GridKey heat="Push all-in" />
            </section>
            <section aria-label="Call chart">
              <h2 style={{ marginBottom: "0.9rem" }}>Opponent calls with</h2>
              <RangeGrid label="Hands your opponent calls with" freq={data.call} onHover={setHover} hovered={hover} />
              <GridKey heat="Call the all-in" />
            </section>
          </div>
          <p className="caption" style={{ marginTop: "1.5rem", maxWidth: "60ch" }}>
            Some squares are only partly bright. The best strategy sometimes mixes it up, for example pushing a hand 40% of the time, so opponents cannot read you. Based on a heads-up Nash equilibrium with a 0.5 small blind, a 1 big blind and no ante.
          </p>
        </>
      )}
    </>
  );
}
