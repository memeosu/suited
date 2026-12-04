import Link from "next/link";
import CoachExample from "@/components/coach/CoachExample";
import SourceSearch from "@/components/coach/SourceSearch";
import Icon from "@/components/Icon";

const REPO = "https://github.com/memeosu/poker-equity-engine/blob/main";

const STEPS = [
  {
    title: "It reads the hand you saw",
    body: "Your cards, the board and every bet. Never the computer's cards: a question about a hand still in play is turned away before any model is asked.",
  },
  {
    title: "It runs the engine for every number",
    body: "Equity, pot odds, ranges and push-or-fold charts come from the same code that deals the cards. A number it could not check is flagged under the answer.",
  },
  {
    title: "It cites what it read",
    body: "It searches 24 articles on rules and strategy plus the glossary, and links the passage beside the claim. A citation that does not hold up is moved or removed.",
  },
];

// From docs/BENCHMARKS_LLM.md and docs/BENCHMARKS_RAG.md.
const RESULTS = [
  { value: "0 of 2,280", label: "answers revealed the computer's hand" },
  { value: "97.5%", label: "of answers to concept questions cite a source" },
  { value: "0.8%", label: "of citations judged unsupported, down from 7.4%" },
  { value: "94%", label: "of searches find the right passage in the top five" },
];

export default function CoachPage() {
  return (
    <div className="coach-page">
      <section className="feature-hero" aria-labelledby="coach-title">
        <div>
          <h1 id="coach-title">A coach that shows its&nbsp;work.</h1>
          <p className="lead">
            Finish a hand against the computer and ask what you would do differently. The coach works out the odds
            with this app&rsquo;s own engine and links the rule or article behind its advice.
          </p>
          <div className="hub-actions">
            <Link href="/play" className="btn large">Play a hand and ask</Link>
            <a href={`${REPO}/docs/BENCHMARKS_LLM.md`} className="btn-secondary large" target="_blank" rel="noopener noreferrer">
              How it is tested <Icon name="external" size={16} />
            </a>
          </div>
        </div>
        <CoachExample />
      </section>

      <section aria-labelledby="how-title">
        <h2 id="how-title">How it answers</h2>
        <ol className="steps">
          {STEPS.map((s, i) => (
            <li key={s.title}>
              <span className="step-n num" aria-hidden="true">{i + 1}</span>
              <div>
                <h3>{s.title}</h3>
                <p>{s.body}</p>
              </div>
            </li>
          ))}
        </ol>
      </section>

      <section aria-labelledby="results-title">
        <h2 id="results-title">Measured, not promised</h2>
        <p className="muted mt-1">
          240 test questions, from decision reviews to prompt injections, run against the coach. Figures from the
          recorded runs in the project&rsquo;s benchmark reports.
        </p>
        <dl className="results">
          {RESULTS.map((r) => (
            <div key={r.label}>
              <dt>{r.label}</dt>
              <dd className="num">{r.value}</dd>
            </div>
          ))}
        </dl>
        <p className="caption mt-3">
          Full results:{" "}
          <a href={`${REPO}/docs/BENCHMARKS_LLM.md`} target="_blank" rel="noopener noreferrer">coach benchmarks</a>
          {" · "}
          <a href={`${REPO}/docs/BENCHMARKS_RAG.md`} target="_blank" rel="noopener noreferrer">document search benchmarks</a>
        </p>
      </section>

      <section aria-labelledby="search-title">
        <h2 id="search-title">Search what the coach reads</h2>
        <p className="muted mt-1">
          The same search the coach uses, matching both words and meaning. Searching is free: no model is asked.
        </p>
        <SourceSearch />
      </section>

      <p className="caption">
        The coach is a language model and can be wrong; its numbers come from the engine, and anything it did not
        check is marked. It works on hands against the computer, not at tables with friends, and questions are
        limited per hand and per day.
      </p>
    </div>
  );
}
