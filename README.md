# Poker Equity Engine + Solver

A poker analysis tool built for study: hand evaluation, equity calculation, range tools,
game-theory solvers, a heads-up push/fold Nash solver, and play-money Texas Hold'em: against
the computer, or with up to three friends at a private table that also runs as a Telegram
Mini App. It runs as a Python engine, a
FastAPI service and a Next.js front end.

**Live demo:** [poker-equity-engine.vercel.app](https://poker-equity-engine.vercel.app)
(API: [poker-equity-engine.onrender.com](https://poker-equity-engine.onrender.com/docs)).
You can [play a hand](https://poker-equity-engine.vercel.app/play) or
[open a private table](https://poker-equity-engine.vercel.app/tables) there. Games are saved in a
hosted PostgreSQL database (Neon). The API runs on a free Render instance that sleeps when idle,
so the first request after a quiet period can take up to a minute while it wakes up.

> For study only. The game uses free play chips that cannot be bought, cashed out or exchanged.
> The project takes no real-money bets and does not connect to any gambling service.

## Architecture

```mermaid
flowchart LR
  UI[Next.js + TypeScript<br/>Vercel] -->|JSON over HTTPS| API[FastAPI<br/>validation, rate limit, cache]
  API --> ENG[pokerengine<br/>evaluator, equity, ranges]
  API --> SOL[pokerengine.solver<br/>CFR, CFR+, push/fold]
  SOL --> ENG
  DATA[(equity_matrix.npz<br/>169x169 precomputed)] --> SOL
  API -.optional.-> REDIS[(Redis cache)]
  API -->|SQLAlchemy + Alembic| DB[(PostgreSQL<br/>SQLite locally)]
```

- **engine/**: Python package `pokerengine`. The evaluator is verified against every 7-card hand.
- **api/**: FastAPI app with an LRU+TTL cache (Redis if `REDIS_URL` is set), per-IP token-bucket
  rate limiting, CORS, timeouts, and a Dockerfile.
- **web/**: Next.js App Router front end for beginners, with pages for odds, hand charts,
  all-in-or-fold, poker AI and a glossary.
- **docs/**: the API contract (`API.md`), build plan, and benchmark reports.

## What it does

| Area | Feature |
|---|---|
| Evaluator | 5 to 7 card hand ranking, batched with NumPy |
| Equity | Hand vs hand and range vs range, exact or Monte Carlo, with card removal |
| Ranges | Parser for `TT+`, `A5s-A2s`, `AKo`, specific combos; 13x13 grid |
| Solvers | CFR, CFR+ and chance-sampled MCCFR on Kuhn and Leduc poker |
| Push/fold | Heads-up preflop Nash push/call charts for stacks of 1 to 100 bb |
| Play | Heads-up No-Limit Hold'em against a rule-based opponent, saved in a database |
| Hand review | After a hand: your equity on each street, and what each call needed to break even |
| Private tables | 2 to 4 friends by invite link, side pots, turn timer, host controls; in a browser or Telegram |

## How one move works

1. The page (React with TanStack Query) sends the action with the hand number and step it saw.
2. FastAPI checks the player's token, then rebuilds the game by replaying its stored actions.
3. The rules engine validates the move. The computer, which receives only its own view, replies.
4. All new actions are saved in one transaction. Unique constraints let only one of two
   simultaneous requests win; the other gets a 409.
5. The reply is built from the player's view, so hidden cards are not sent. The web app checks
   its shape with Zod; its TypeScript types are generated from the OpenAPI schema.

## Hand review

When a hand is over, the equity engine looks back over it. For each street it shows your equity
against any two cards and against a fixed set of strong starting hands. Where you faced a bet,
it compares both with the share of the final pot that calling paid for.

- It never reads the computer's cards, even after a showdown. The review code is given only
  your own views of the hand, and a test checks that changing the other cards changes nothing.
- It is refused while a hand is being played, so it cannot help with a live decision.
- The turn and river are counted exactly; preflop and flop use 20,000 seeded samples.

## Private tables and Telegram

A player creates a table and shares the invite link. Up to four people sit down, and the table
deals by itself a few seconds after the last arrival.

- **Rules engine:** `pokerengine.table` handles 2 to 4 players: blinds and action order,
  minimum raises, short all-ins that do not reopen the betting, and side pots with odd chips.
  A seeded test plays 4,000 random hands and checks that no chip is created or lost.
- **Storage:** only the current hand is replayed, because each hand stores its starting
  stacks. Unique constraints decide simultaneous requests, as in the computer game.
- **Turn timer:** a player who does not act in 30 seconds checks if that is free, otherwise
  folds. The next request to the table applies it, so no background worker is needed.
- **Sitting out:** a player whose page has been closed for 90 seconds, or who lets the timer
  play two turns in a row, is not dealt in until they come back. A table everyone has left
  stops dealing instead of running down the clock.
- **Host:** the player who created the table can remove a player, who cannot rejoin with the
  invite, and close the table, which ends the hand in play and deals no more.
- **Telegram:** inside Telegram the Mini App signs the player in with the signed init data,
  which the API checks against the bot token. Invites become `t.me` links that open the
  table. Setup is in `docs/TELEGRAM.md`.
- Each browser polls the table every 2 seconds and receives only its own cards.

## Results

All numbers come from the benchmark reports in `docs/`. The machine is a 2-vCPU VM running
CPython 3.13, single-threaded.

**Evaluator and equity** (`docs/BENCHMARKS.md`)
- Evaluator: 9.7M 7-card hands per second in batch, 1.16M per second one at a time.
- Every 7-card hand (133,784,560) is checked against the standard category counts.
- AA vs KK over all suit combinations: 81.9 to 82.0% (Monte Carlo).
- AsAh vs KsKh exact: 82.64%.

**Solvers** (`docs/BENCHMARKS_SOLVER.md`)
- Kuhn poker, CFR+: exploitability 8.7e-5 after 1,000 iterations; game value −1/18.
- Leduc hold'em, CFR+: exploitability 1.5e-5 after 5,000 iterations; game value −0.0856.
- Vanilla CFR is far less accurate at the same iteration count: 2.3e-3 on Kuhn at 10,000.

**Push/fold** (`docs/BENCHMARKS_PUSHFOLD.md`)
- Solve time: under 20 ms per stack.
- Exploitability: about 5e-6 bb at every tested stack.
- 10 bb chart: pushes 58.3% of hands and calls 37.3%.

**API** (`docs/BENCHMARKS_API.md`, measured over real HTTP)

| Request | Cache miss p50 | Cache hit p50 |
|---|---:|---:|
| Exact flop, heads-up | 1.84 ms | 1.00 ms |
| Monte Carlo, 100k, seeded | 119.7 ms | 1.25 ms |
| Kuhn CFR+, 1,000 iterations | 89.5 ms | 1.10 ms |
| Leduc CFR+, 200 iterations | 562 ms | 1.07 ms |

The cache helps most on expensive requests. For cheap exact equity, the saving is small because
HTTP overhead dominates.

## Tests

- `engine`: rules, matches, the computer opponent and the hand review, plus the evaluator, equity and solvers.
  A slow test checks every 7-card hand.
- `api`: endpoints, validation, caching, rate limiting, games and private tables (hidden
  cards, repeated and simultaneous requests, timeouts, Telegram signatures, restart). CI runs these on SQLite and again on PostgreSQL.
- `web`: Vitest unit tests, and Playwright tests that play the real app in desktop and phone
  sizes (`npm run test:e2e`, after `npx playwright install chromium`).

CI (`.github/workflows/ci.yml`) runs these on pull requests and pushes to `main`, and checks
that the exported API contract and generated types are current.

## Run locally

```bash
# engine + api
python3 -m venv .venv && . .venv/bin/activate
pip install -e ./engine -e "./api[dev]"
uvicorn pokerapi.main:app --app-dir api/src --reload    # docs at http://127.0.0.1:8000/docs

# web (in a second terminal)
cd web && npm ci
echo "NEXT_PUBLIC_API_URL=http://localhost:8000/api/v1" > .env.local
npm run dev                                             # http://localhost:3000
```

Docker (build from the repo root):

```bash
docker build -f api/Dockerfile -t poker-api .
docker run --rm -p 8000:8000 -e ALLOWED_ORIGINS=http://localhost:3000 poker-api
```

## Tradeoffs and what I'd change at scale

- **Push/fold equity is Monte Carlo.** Each of the 169×169 cells uses 200,000 samples, with
  standard error at most 0.0011. Exact preflop enumeration is too slow, so this is the
  deliberate choice. More samples or a faster evaluator would tighten it.
- **The push/fold model is simplified.** It assumes blinds of 0.5 and 1 and no ante, and the
  charts are checked against stated bands, not a published chart.
- **CFR is a tree solver.** It is fine for Kuhn and Leduc, but the state tree is built
  explicitly without merging identical states. A larger game would need abstraction and a
  smarter tree representation.
- **In-process caching.** The LRU cache works for one process. Multiple replicas need the Redis
  backend. A timed-out compute thread cannot be killed, so long jobs should move to a queue
  with separate workers.
- **Rate limiting is per process and per IP.** It needs a shared store (for example Redis) and
  the real client address behind a proxy (`TRUST_PROXY`) to hold up under load.
- **Games are replayed, not snapshotted.** Simple and consistent, but the work grows with the
  length of a match. Long matches would need snapshots.
- **No accounts.** A random token kept in the browser identifies the player. Clearing browser
  storage loses the game, and old games are never cleaned up.
- **The hand review is deliberately narrow.** The strong-hand set is fixed and does not
  narrow as the betting goes on, and breaking even ignores later bets and raising. It cannot
  say what the best move was.
- **Tables poll instead of pushing.** Polling every 2 seconds is simple and works on one
  sleeping free instance. Many busy tables would need WebSockets or server-sent events and a
  shared message bus.
- **The computer opponent is rule-based.** It estimates equity against a random hand with
  hand-tuned adjustments. Its playing strength has not been measured.
- **Free-tier hosting.** The API runs as a Docker service on Render's free plan, which sleeps
  when idle (cold start up to a minute). A paid instance or a keep-alive ping would remove it.
  The database is on Neon's free plan, which has usage limits and also sleeps when idle.
- **Checked in a browser.** The deployed site was clicked through against the live API
  (equity, ranges, push/fold, solvers), and the API was checked with an independent
  brute-force evaluator.
- **The live game is only spot-checked.** A hand was played on the deployed site, and a saved
  game survived a restart of the API. The browser tests run against a local server with SQLite.
- **Production needs `DATABASE_URL`.** Without it, the Docker image saves games to a temporary
  file that is lost when the service restarts or redeploys.

## Repository layout

```
engine/    Python package pokerengine (evaluator, equity, ranges, solvers)
api/       FastAPI service (pokerapi), tests, Dockerfile
web/       Next.js front end (Vercel): Tailwind, TanStack Query, Zod, Playwright
docs/      API contract, build plan, benchmark reports
.github/   CI workflow
```

## License

Not yet chosen.
