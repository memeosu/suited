import { Bar, Collapse, Count, Phone, Stage, Stream, Window, type Act } from '../../kit'
import './lab.css'

// Poker Odds Lab, its three features in one picture. A device pair: the Odds
// page (the study tools) on a laptop, pinned top-left and off the bottom; the
// phone straddles its right edge over empty margin and carries the story.
//
// Beats, on the phone: a friends' table, your turn, the violet ring draining
// (context); you fold to Ben's 600 bet (action); the hand coach sheet rises
// over the table; you tap the suggested question; Thinking; the answer
// streams in with its citation, then the engine's number and the source
// (payoff, held). Deal next hand lowers the sheet over a fresh deal, the
// visible cause of the loop.
//
// The numbers are the engine's real output for this made-up hand: A♠ K♦ vs
// AQ, KQ, QJ, QQ, JJ, 99, T8 on Q♥ J♦ 4♠ 9♣ is 10.8%; calling 600 to win
// 1,800 needs 25%. The laptop shows that same hand in the Odds tool, so the
// coach's figure and the study tool's agree.
//
// Real strings: Friday game, the cards, 600, Pot 1,800, Fold / Call 600,
// Hand coach, the question, the answer, From the engine 10.8%, the source,
// and on the laptop the product name, Odds and its result.

type Suit = 's' | 'h' | 'd' | 'c'
type CardId = `${string}${Suit}`

const Q = 'Should I have called the 600 bet on the turn?'
const A1 = 'Folding was right. Calling 600 to win 1,800 needs 25% equity'
const A2 = 'Against a range of a queen or better, A♠ K♦ wins 10.8% of the time, mostly by catching a ten for a straight.'
const N1 = A1.split(' ').length
const N2 = A2.split(' ').length

const HOLE: CardId[] = ['As', 'Kd']
const BOARD: CardId[] = ['Qh', 'Jd', '4s', '9c']

type S = {
  drain: boolean
  folded: boolean
  dealt: boolean
  sheet: boolean
  sent: boolean
  phase: 'idle' | 'thinking' | 'answer'
  words: number
  engine: boolean
  sources: boolean
}

const initial: S = {
  drain: false,
  folded: false,
  dealt: true,
  sheet: false,
  sent: false,
  phase: 'idle',
  words: 0,
  engine: false,
  sources: false,
}

const poster: S = {
  ...initial,
  folded: true,
  sheet: true,
  sent: true,
  phase: 'answer',
  words: N1 + N2,
  engine: true,
  sources: true,
}

const REST = { wide: { x: 820, y: 400 }, compact: { x: 300, y: 420 } }

async function script(a: Act<S>) {
  await a.wait(300)
  a.put({ drain: true })
  await a.wait(1200)
  a.mark('fold')
  await a.click('fold')
  a.put({ folded: true, drain: false })
  await a.wait(650)
  a.mark('sheet')
  a.put({ sheet: true })
  await a.wait(1100)
  a.mark('ask')
  await a.click('ask')
  a.put({ sent: true })
  await a.wait(500)
  a.put({ phase: 'thinking' })
  await a.wait(1000)
  a.mark('stream')
  a.put({ phase: 'answer' })
  for (let i = 1; i <= N1 + N2; i++) {
    a.put({ words: i })
    await a.wait(42)
  }
  await a.wait(250)
  a.mark('engine')
  a.put({ engine: true })
  await a.wait(700)
  a.put({ sources: true })
  await a.wait(2400)
  a.mark('next')
  await a.click('next')
  // The new hand is dealt under the closing sheet: what the loop added leaves
  // with the sheet, and the table comes back as a fresh deal
  a.put({ sheet: false })
  await a.snap({ dealt: false, folded: false })
  await a.wait(250)
  a.mark('deal')
  a.put({ dealt: true })
  await a.wait(150)
  await a.snap({ sent: false, phase: 'idle', words: 0, engine: false, sources: false })
  await a.move(REST)
  await a.wait(500)
}

const RED = new Set<Suit>(['h', 'd'])

function SuitGlyph({ s, size }: { s: Suit; size: number }) {
  const d = {
    s: 'M12 2.5c-2.6 3.6-8 6.6-8 10.6 0 2.4 1.9 4.2 4.2 4.2 1.3 0 2.4-.6 3.1-1.5L10.4 21h3.2l-.9-5.2c.7.9 1.8 1.5 3.1 1.5 2.3 0 4.2-1.8 4.2-4.2 0-4-5.4-7-8-10.6Z',
    h: 'M12 20.5S3.5 15 3.5 9.2C3.5 6.5 5.6 4.5 8.1 4.5c1.7 0 3.1.9 3.9 2.2.8-1.3 2.2-2.2 3.9-2.2 2.5 0 4.6 2 4.6 4.7 0 5.8-8.5 11.3-8.5 11.3Z',
    d: 'M12 2.5 19 12l-7 9.5L5 12l7-9.5Z',
    c: 'M12 3a4 4 0 0 0-3.6 5.8A4 4 0 1 0 10.6 16L9.8 21h4.4l-.8-5a4 4 0 1 0 2.2-7.2A4 4 0 0 0 12 3Z',
  }[s]
  return (
    <svg viewBox="0 0 24 24" width={size} height={size} aria-hidden>
      <path d={d} fill="currentColor" />
    </svg>
  )
}

function Card({ id, size = 'md', i = 0, className = '' }: { id: CardId; size?: 'sm' | 'md' | 'lg'; i?: number; className?: string }) {
  const rank = id[0] === 'T' ? '10' : id[0]
  const suit = id[1] as Suit
  return (
    <span className={`pl-card pl-card--${size} ${className}`} data-red={RED.has(suit) || undefined} style={{ ['--i' as string]: i }}>
      <span className="pl-card__corner">
        <span>{rank}</span>
        <SuitGlyph s={suit} size={size === 'sm' ? 9 : size === 'md' ? 12 : 15} />
      </span>
      <span className="pl-card__pip">
        <SuitGlyph s={suit} size={size === 'sm' ? 20 : size === 'md' ? 28 : 36} />
      </span>
    </span>
  )
}

function BrandMark() {
  return (
    <svg className="pl-brand__mark" width="20" height="20" viewBox="0 0 22 22" aria-hidden>
      <rect x="2.5" y="4" width="11" height="15" rx="2.6" transform="rotate(-10 8 11.5)" fill="currentColor" opacity="0.35" />
      <rect x="8" y="3" width="11" height="15" rx="2.6" transform="rotate(8 13.5 10.5)" fill="currentColor" />
    </svg>
  )
}

function CoachMark() {
  return (
    <span className="pl-coachmark" aria-hidden>
      <svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <path d="M5 5h14v10H10l-4 4v-4H5z" />
      </svg>
    </span>
  )
}

// The hand chart: pairs on the diagonal, suited above it, offsuit below.
// Ben's range is AQ, KQ, QJ, QQ, JJ, 99, T8
const RANKS = 'AKQJT98765432'
const RANGE = new Set(['AQ', 'KQ', 'QJ', 'QQ', 'JJ', '99', 'T8'])
function inRange(r: number, c: number) {
  const hi = RANKS[Math.min(r, c)]
  const lo = RANKS[Math.max(r, c)]
  return RANGE.has(hi + lo)
}

function OddsPage() {
  return (
    <div className="pl-odds">
      <nav className="pl-nav">
        <span className="pl-brand">
          <BrandMark />
          Poker Odds Lab
        </span>
        <span className="pl-links">
          <Bar w={28} h={6} tone={2} />
          <Bar w={36} h={6} tone={2} />
          <span className="pl-link-on">Odds</span>
          <Bar w={58} h={6} tone={2} />
        </span>
      </nav>
      <div className="pl-odds__body">
        <h1 className="pl-odds__title">Odds</h1>
        <div className="pl-odds__grid">
          <div className="pl-odds__inputs">
            <div className="pl-field">
              <Bar w={54} h={6} tone={3} />
              <div className="pl-cards">
                {HOLE.map((c) => (
                  <Card key={c} id={c} size="sm" />
                ))}
              </div>
            </div>
            <div className="pl-field">
              <Bar w={40} h={6} tone={3} />
              <div className="pl-cards">
                {BOARD.map((c) => (
                  <Card key={c} id={c} size="sm" />
                ))}
                <span className="pl-card pl-card--sm pl-card--empty" />
              </div>
            </div>
            <div className="pl-result">
              <span className="pl-result__label">Equity</span>
              <span className="pl-result__value">10.8%</span>
              <span className="pl-meter">
                <span style={{ width: '10.8%' }} />
              </span>
            </div>
          </div>
          <div className="pl-chart">
            <Bar w={62} h={6} tone={3} />
            <div className="pl-chart__cells">
              {Array.from({ length: 169 }, (_, k) => {
                const r = Math.floor(k / 13)
                const c = k % 13
                return <span key={k} className="pl-cell" data-on={inRange(r, c) || undefined} data-pair={r === c || undefined} />
              })}
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}

function Seat({ tint, initial, bet }: { tint: string; initial: string; bet?: boolean }) {
  return (
    <div className="pl-seat">
      <span className="pl-avatar" data-tint={tint}>
        {initial}
      </span>
      <Bar w={44} h={7} tone={3} />
      <Bar w={34} h={7} tone={2} />
      {bet ? <span className="pl-bet">600</span> : <span className="pl-bet pl-bet--none" />}
    </div>
  )
}

function Table({ s }: { s: S }) {
  return (
    <div className="pl-table" data-back={s.sheet || undefined}>
      <header className="pl-head">
        <span className="pl-head__title">Friday game</span>
        <Bar w={92} h={8} tone={2} />
      </header>
      <div className="pl-seats">
        <Seat tint="rose" initial="A" />
        <Seat tint="sky" initial="B" bet />
        <Seat tint="mint" initial="C" />
      </div>
      <section className="pl-center">
        <div className="pl-board">
          {BOARD.map((c, i) => (
            <Card key={c} id={c} i={i + 2} className="pl-deal" />
          ))}
          <span className="pl-card pl-card--md pl-card--empty" />
        </div>
        <div className="pl-pot">
          <span>Pot</span>
          <b>1,800</b>
        </div>
      </section>
      <section className="pl-you" data-dealt={s.dealt || undefined} data-folded={s.folded || undefined}>
        <span className="pl-avatar pl-avatar--you" data-tint="sand">
          <svg className="pl-ring" viewBox="0 0 56 56" aria-hidden data-drain={s.drain || undefined} data-off={s.folded || undefined}>
            <circle cx="28" cy="28" r="26" pathLength="100" />
          </svg>
          Y
        </span>
        <span className="pl-you__meta">
          <Bar w={36} h={8} tone={4} />
          <Bar w={52} h={7} tone={2} />
        </span>
        <span className="pl-you__cards">
          {HOLE.map((c, i) => (
            <Card key={c} id={c} size="lg" i={i} className="pl-deal" />
          ))}
        </span>
      </section>
      <div className="pl-moves" data-off={s.folded || undefined}>
        <span className="pl-pill pl-pill--grey" data-target="fold" data-cursor="pointer">
          Fold
        </span>
        <span className="pl-pill pl-pill--white">Call 600</span>
      </div>
    </div>
  )
}

function Coach({ s }: { s: S }) {
  const w1 = Math.min(s.words, N1)
  const w2 = Math.max(0, s.words - N1)
  return (
    <div className="pl-sheet" data-open={s.sheet || undefined}>
      <div className="pl-sheet__head">
        <CoachMark />
        <span className="pl-sheet__who">
          <b>Hand coach</b>
          <Bar w={86} h={7} tone={2} />
        </span>
        <span className="pl-pill pl-pill--white pl-pill--small" data-target="next" data-cursor="pointer">
          Deal next hand
        </span>
      </div>
      <div className="pl-recap">
        <span className="pl-cards">
          {HOLE.map((c) => (
            <Card key={c} id={c} size="sm" />
          ))}
        </span>
        <span className="pl-cards">
          {BOARD.map((c) => (
            <Card key={c} id={c} size="sm" />
          ))}
        </span>
        <span className="pl-recap__lines">
          <Bar w={48} h={7} tone={3} />
          <Bar w={32} h={7} tone={2} />
        </span>
      </div>
      <div className="pl-thread">
        <Collapse open={!s.sent}>
          <div className="pl-suggest">
            <span className="pl-chip" data-target="ask" data-cursor="pointer">
              {Q}
            </span>
            <span className="pl-chip pl-chip--bar">
              <Bar w={150} h={7} tone={3} />
            </span>
          </div>
        </Collapse>
        <Collapse open={s.sent} reveal="drop">
          <div className="pl-q">
            <p className="pl-bubble pl-bubble--me">{Q}</p>
          </div>
        </Collapse>
        <Collapse open={s.phase === 'thinking'}>
          <p className="pl-thinking">Thinking</p>
        </Collapse>
        <Collapse open={s.phase === 'answer'}>
          <div className="pl-bubble pl-bubble--coach">
            <p className="pl-answer">
              <Stream text={A1} count={w1} />
              <span className="pl-cite" data-on={w1 >= N1 || undefined}>
                1
              </span>
              <span className="pl-stop" data-on={w1 >= N1 || undefined}>.</span>{' '}
              <Stream text={A2} count={w2} />
            </p>
            <Collapse open={s.engine}>
              <div className="pl-engine">
                <span className="pl-engine__label">From the engine</span>
                <span className="pl-engine__row">
                  <Bar w={150} h={7} tone={3} />
                  <b>
                    <Count value={s.engine ? 10.8 : 0} format={(n) => `${n.toFixed(1)}%`} duration={600} />
                  </b>
                </span>
              </div>
            </Collapse>
            <div className="pl-sources" data-on={s.sources || undefined}>
              <span className="pl-sources__n">1</span>
              <span>
                <b>Equity and pot odds</b>
                <Bar w={96} h={6} tone={2} />
              </span>
            </div>
          </div>
        </Collapse>
      </div>
    </div>
  )
}

export default function PokerOddsLab() {
  return (
    <Stage<S>
      width={910}
      height={600}
      compact={{ below: 760, width: 358, height: 560 }}
      theme="dark"
      initial={initial}
      poster={poster}
      script={script}
      cursor={{ at: REST, style: 'touch' }}
      className="pl"
    >
      {(s, _rect, layout) => (
        <>
          {layout === 'wide' && (
            <Window url="poker-equity-engine.vercel.app/odds" className="pl-win">
              <OddsPage />
            </Window>
          )}
          <Phone width={layout === 'compact' ? 326 : 340} frame="pro" dark className="pl-phone">
            <div className="pl-screen">
              <Table s={s} />
              <Coach s={s} />
            </div>
          </Phone>
        </>
      )}
    </Stage>
  )
}
