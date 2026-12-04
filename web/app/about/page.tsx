import Link from "next/link";
import glossary from "@/content/glossary.json";

const TERMS: { term: string; slug: string; definition: string; aliases?: string[] }[] = glossary;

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
          {TERMS.map(({ term, slug, definition, aliases }) => (
            <div key={slug} id={"term-" + slug}>
              <dt>{term}</dt>
              <dd>
                {definition}
                {aliases && aliases.length > 0 && (
                  <span className="muted" style={{ display: "block", marginTop: "0.25rem", fontSize: "0.9em" }}>
                    Also called: {aliases.join(", ")}
                  </span>
                )}
              </dd>
            </div>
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
