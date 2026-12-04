import CoachMark from "@/components/coach/CoachMark";

const SOURCE =
  "https://github.com/memeosu/poker-equity-engine/blob/main/docs/knowledge/concepts/equity-and-pot-odds.md#comparing-the-two";

/**
 * One coach exchange, laid out like the real panel. The hand is made up; the numbers are the
 * engine's own: A♠K♦ against AQ, KQ, QJ, QQ, JJ, 99, T8 on Q♥J♦4♠9♣ is 10.8% (exact), and
 * calling 600 to win 1,800 needs 600 / 2,400 = 25%.
 */
export default function CoachExample() {
  return (
    <figure className="coach-example">
      <div className="chat-head">
        <CoachMark />
        <span>
          <b>Hand coach</b>
          <span className="caption">Hand 7, after the river</span>
        </span>
        <span className="tag">Example</span>
      </div>
      <div className="chat">
        <p className="bubble me">Should I have called the 600 bet on the turn?</p>
        <div className="bubble coach">
          <p>
            Folding was right. Calling 600 to win 1,800 needs 25% equity
            <sup className="cite">
              <a className="cite-link" href={SOURCE} target="_blank" rel="noopener noreferrer" aria-label="Source 1: Equity and pot odds, Comparing the two">1</a>
            </sup>
            . Against a range of a queen or better, A&#9824; K&#9830; wins 10.8% of the time, mostly by catching a ten
            for a straight.
          </p>
          <div className="engine-call">
            <span className="caption">From the engine</span>
            <span className="engine-row">
              <span>Equity, A&#9824; K&#9830; vs AQ, KQ, QJ, QQ, JJ, 99, T8 on Q&#9829; J&#9830; 4&#9824; 9&#9827;</span>
              <b className="num">10.8%</b>
            </span>
          </div>
          <ol className="sources">
            <li>
              <a href={SOURCE} target="_blank" rel="noopener noreferrer">Equity and pot odds</a>
              <span className="caption">Comparing the two</span>
            </li>
          </ol>
        </div>
      </div>
      <figcaption className="caption">
        An example answer. The hand is made up; the 10.8% is the engine&rsquo;s exact result for it.
      </figcaption>
    </figure>
  );
}
