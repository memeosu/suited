import Link from "next/link";

const TERMS: [string, string][] = [
  ["Equity", "Your share of the pot, on average, if the hand were played out many times. 82% equity means you win about 82 out of every 100 times."],
  ["Hole cards", "The two private cards each player is dealt. Only you can see yours."],
  ["Flop, turn and river", "The shared cards in the middle: three (the flop), then one more (the turn), then a last one (the river)."],
  ["Suited and offsuit", "Suited means both cards have the same suit, such as A♥ K♥, written AKs. Offsuit means different suits, written AKo."],
  ["Pocket pair", "Two hole cards of the same rank, such as 7♠ 7♦, written 77."],
  ["Range", "A group of hands. You rarely know an opponent's exact cards, so you think about everything they could hold."],
  ["Combos", "The number of exact card pairs in a hand type. A pair has 6 combos, a suited hand has 4 and an offsuit hand has 12."],
  ["Big blind (bb)", "The smallest standard bet. Stack sizes are often counted in big blinds, so 10 bb is ten of them."],
  ["Push", "Betting every chip you have, also called going all-in. Your opponent must call or fold."],
  ["Nash equilibrium", "A strategy that no counter-strategy can beat. Against it, an opponent can at best break even."],
  ["Exploitability", "How much an expert could win from a strategy's weaknesses. Zero means perfect."],
  ["CFR", "Counterfactual regret minimization: an AI method where a program plays itself again and again, regretting bad moves and shifting toward good ones."],
];

export default function AboutPage() {
  const repo = "https://github.com/memeosu/poker-equity-engine";
  return (
    <>
      <header className="page-head">
        <h1>Learn the basics</h1>
        <p className="lead">Every term you will see in this app, in plain language. Nothing here involves real money.</p>
      </header>

      <section className="section" aria-labelledby="start-title">
        <header><h2 id="start-title">Where to start</h2></header>
        <ol style={{ margin: 0, paddingInlineStart: "1.25rem", lineHeight: 1.9 }}>
          <li><Link href="/">Odds</Link>: choose cards and see each hand&rsquo;s chance of winning.</li>
          <li><Link href="/ranges">Hand charts</Link>: explore all 169 starting hands.</li>
          <li><Link href="/pushfold">All-in or fold</Link>: what to do when you are short on chips.</li>
          <li><Link href="/solvers">Poker AI</Link>: watch a computer teach itself the game.</li>
        </ol>
      </section>

      <section className="section" aria-labelledby="terms-title">
        <header><h2 id="terms-title">Poker terms</h2></header>
        <dl className="glossary">
          {TERMS.map(([t, d]) => (
            <div key={t}><dt>{t}</dt><dd>{d}</dd></div>
          ))}
        </dl>
      </section>

      <section className="section">
        <details>
          <summary>How this is built</summary>
          <ul>
            <li><strong>engine</strong>: a Python package with a 7-card hand evaluator, exact and random-simulation equity (including ranges), CFR solvers for Kuhn and Leduc poker, and a heads-up push/fold solver.</li>
            <li><strong>api</strong>: a FastAPI service with caching and input validation.</li>
            <li><strong>web</strong>: this Next.js and TypeScript app.</li>
          </ul>
          <p><a href={repo} target="_blank" rel="noopener noreferrer">View the source code on GitHub</a></p>
        </details>
      </section>
    </>
  );
}
