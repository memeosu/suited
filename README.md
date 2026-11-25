# Poker Equity Engine + Solver

A poker analysis tool built for study: hand evaluation, equity calculation, range tools,
game-theory solvers, and a heads-up push/fold Nash solver. It runs as a Python engine, a
FastAPI service and a Next.js front end.

> For study and analysis only. The project does not place bets and does not connect to any
> gambling service.

## Architecture

```mermaid
flowchart LR
  UI[Next.js + TypeScript<br/>Vercel] -->|JSON over HTTPS| API[FastAPI<br/>validation, rate limit, cache]
  API --> ENG[pokerengine<br/>evaluator, equity, ranges]
  API --> SOL[pokerengine.solver<br/>CFR, CFR+, push/fold]
  SOL --> ENG
  DATA[(equity_matrix.npz<br/>169x169 precomputed)] --> SOL
  API -.optional.-> REDIS[(Redis cache)]
```

- **engine/**: Python package `pokerengine`. The evaluator is verified against every 7-card hand.
- **api/**: FastAPI app with an LRU+TTL cache (Redis if `REDIS_URL` is set), per-IP token-bucket
  rate limiting, CORS, timeouts, and a Dockerfile.
- **web/**: Next.js App Router front end with pages for equity, range grid, push/fold, solvers
  and about.
- **docs/**: the API contract (`API.md`), build plan, and benchmark reports.

## What it does

| Area | Feature |
|---|---|
| Evaluator | 5 to 7 card hand ranking, batched with NumPy |
| Equity | Hand vs hand and range vs range, exact or Monte Carlo, with card removal |
| Ranges | Parser for `TT+`, `A5s-A2s`, `AKo`, specific combos; 13x13 grid |
| Solvers | CFR, CFR+ and chance-sampled MCCFR on Kuhn and Leduc poker |
| Push/fold | Heads-up preflop Nash push/call charts for stacks of 1 to 100 bb |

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

- `engine`: 99 fast tests, plus a slow exhaustive 7-card evaluator test.
- `api`: 48 tests covering endpoints, validation, caching, rate limiting, CORS and timeouts.
- `web`: 9 unit tests for the hand-grid mapping and duplicate-card logic.

CI (`.github/workflows/ci.yml`) runs lint and tests for all three parts on every push and pull request.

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
- **Not yet verified:** the Docker image has been written but not built, and the web front end
  has been checked against the live API by building it and requesting each page, not by
  clicking through it in a browser.

## Repository layout

```
engine/    Python package pokerengine (evaluator, equity, ranges, solvers)
api/       FastAPI service (pokerapi), tests, Dockerfile
web/       Next.js front end (Vercel)
docs/      API contract, build plan, benchmark reports
.github/   CI workflow
```

## License

Not yet chosen.
