"use client";
import type { EquityResponse } from "@/lib/api";
import { splitCards } from "@/lib/hands";
import { outOf100, verdict } from "@/lib/verdict";
import { PlayingCard } from "./Card";

export interface Seat {
  name: string;
  /** Known hole cards, or null when this seat is a range. */
  cards: string[] | null;
  rangeText: string;
}

const pct1 = (x: number) => `${(x * 100).toFixed(1)}%`;

function safeCards(s: string): string[] {
  try { return splitCards(s); } catch { return []; }
}

function Hole({ seat }: { seat: Seat }) {
  if (seat.cards && seat.cards.length === 2) {
    return (
      <div className="slots">
        {seat.cards.map((c) => <PlayingCard key={c} card={c} />)}
      </div>
    );
  }
  return <span className="tag">Range of hands</span>;
}

export default function EquityResults({ result, seats }: { result: EquityResponse; seats: Seat[] }) {
  const n = result.equity.length;
  const exact = result.method === "exact";
  const margin = (2 * Math.max(...result.stderr) * 100).toFixed(1);
  const boardCards = result.board ? safeCards(result.board) : [];
  const name = (i: number) => seats[i]?.name ?? `Player ${i + 1}`;

  return (
    <section className="section" id="results" aria-labelledby="results-title" tabIndex={-1}>
      <div className="result-head">
        <h2 id="results-title">Result</h2>
        <p className="caption" style={{ margin: 0 }}>
          {exact
            ? `Checked all ${result.samples.toLocaleString()} possible deals. This is exact.`
            : `Based on ${result.samples.toLocaleString()} random deals, accurate to about ±${margin}%.`}
        </p>
      </div>

      {boardCards.length > 0 && (
        <div className="board-line">
          <span>Shared cards</span>
          <div className="slots">{boardCards.map((c) => <PlayingCard key={c} card={c} size="sm" />)}</div>
        </div>
      )}

      {n === 2 ? <HeadsUp result={result} seats={seats} /> : (
        <div className="multi">
          {result.equity.map((eq, i) => {
            const v = verdict(eq, n);
            return (
              <div className="line" key={i}>
                <div>
                  <div style={{ fontWeight: 600 }}>{name(i)}</div>
                  <div className={`caption`}>{v.headline}</div>
                </div>
                <div className="track" role="img" aria-label={`${name(i)} ${pct1(eq)}`}><div style={{ width: `${eq * 100}%` }} /></div>
                <div className="pct">{pct1(eq)}</div>
              </div>
            );
          })}
        </div>
      )}

      <p className="caption" style={{ marginTop: "2rem", maxWidth: "60ch" }}>
        These percentages are each player&rsquo;s equity: their average share of the pot if this exact situation were played out many times. A split pot counts as half a win.
      </p>

      <details>
        <summary>Show detailed numbers</summary>
        <div className="scroll-box">
          <table>
            <thead>
              <tr><th>Player</th><th>Hand or range</th><th className="num">Equity</th><th className="num">Win</th><th className="num">Split</th><th className="num">Margin</th></tr>
            </thead>
            <tbody>
              {result.equity.map((eq, i) => (
                <tr key={i}>
                  <td>{name(i)}</td>
                  <td className="mono">{result.players[i]}</td>
                  <td className="num">{(eq * 100).toFixed(2)}%</td>
                  <td className="num">{((result.win[i] ?? 0) * 100).toFixed(2)}%</td>
                  <td className="num">{((result.tie[i] ?? 0) * 100).toFixed(2)}%</td>
                  <td className="num">±{((result.stderr[i] ?? 0) * 100).toFixed(2)}%</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="caption" style={{ marginTop: "0.5rem" }}>
          Method: {exact ? "exact count" : "random simulation"}. Took {result.elapsed_ms.toFixed(0)} ms{result.cached ? " (remembered from an earlier run)" : ""}.
        </p>
      </details>
    </section>
  );
}

function HeadsUp({ result, seats }: { result: EquityResponse; seats: Seat[] }) {
  const [a = 0, b = 0] = result.equity;
  const [winA = 0, winB = 0] = result.win;
  const split = result.tie[0] ?? 0;
  const first = seats[0]?.name ?? "Player 1";
  const second = seats[1]?.name ?? "Player 2";

  return (
    <>
      <div className="versus">
        {[0, 1].map((i) => {
          const eq = i === 0 ? a : b;
          const v = verdict(eq, 2);
          const seat = seats[i] ?? { name: `Player ${i + 1}`, cards: null, rangeText: "" };
          return (
            <div className="contender" key={i}>
              <div className="who">{seat.name}</div>
              <Hole seat={seat} />
              <div className="big">{(eq * 100).toFixed(1)}<small>%</small></div>
              <div className={`verdict ${v.tone}`}>{v.headline}</div>
              <div className="caption">Wins about {outOf100(eq)} hands</div>
            </div>
          );
        })}
      </div>

      <div className="outcome">
        <div className="bar" role="img" aria-label={`${first} wins ${pct1(winA)}, split ${pct1(split)}, ${second} wins ${pct1(winB)}`}>
          <div className="win" style={{ width: `${winA * 100}%` }} />
          <div className="split" style={{ width: `${split * 100}%` }} />
          <div className="lose" style={{ width: `${winB * 100}%` }} />
        </div>
        <div className="labels">
          <span><i className="win" />{first} wins <b>{pct1(winA)}</b></span>
          <span><i className="split" />Split pot <b>{pct1(split)}</b></span>
          <span><i className="lose" />{second} wins <b>{pct1(winB)}</b></span>
        </div>
      </div>
    </>
  );
}
