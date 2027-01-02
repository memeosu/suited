# Suited

**An AI coach for decisions under uncertainty, grounded in its own game-theory engine.**
You play a hand of Texas Hold'em, ask the coach about any decision, and it answers by calling a
purpose-built equity engine and citing the rule or concept behind each answer. The model does
not estimate odds itself, and every percentage in an answer is checked against the engine's
output; any that do not match are flagged under the answer.

**Live demo:** [suited-ai.vercel.app](https://suited-ai.vercel.app) ·
**API docs:** [poker-equity-engine.onrender.com/docs](https://poker-equity-engine.onrender.com/docs) ·
Python engine, FastAPI, Next.js, PostgreSQL + pgvector, LangGraph, Docker, Kubernetes (Helm)

![The home page: a headline, a short pitch and an example answer from the hand coach](docs/images/home.png)

## Highlights

| | |
|---|---|
| **Exact, fast evaluator** | 9.7M 7-card hands per second (NumPy, batched). Checked against all 133,784,560 7-card hands and cross-checked with an independent evaluator. |
| **Game-theory solvers** | CFR, CFR+ and MCCFR on Kuhn and Leduc poker. A heads-up all-in-or-fold Nash solver, both by CFR+ and as an exact linear program (exploitability 0 to machine precision, solved in 4 to 7 ms). |
| **Tool-using LLM coach** | The model calls the engine (`review_hand`, `equity`, `parse_range`, `pushfold_chart`, `search_docs`) instead of estimating. Guardrails run on the server: the model never receives the opponent's hidden cards, so a prompt injection cannot reveal them (0 leaks in 2,280 answers). |
| **Retrieval with citations** | Hybrid BM25 + vector search (pgvector, HNSW) over an original knowledge base. 95.6% recall@5 on a labelled question set, gated in CI. Citations that their passage does not support are moved or removed. |
| **Measured, not assumed** | A 240-question eval reports hallucinated numbers, tool choice, refusals, leaks and judge scores. CI replays a recorded run with no model calls and fails on regressions. |
| **Open-weight models** | The coach runs on DeepSeek or on open-weight models through any OpenAI-compatible server. gpt-oss-20b, Llama 3.1 8B and Qwen3 8B were each run on all 240 questions on one 8 GB GPU through Ollama. |
| **Fine-tuned small model** | Qwen3-4B, fine-tuned with QLoRA on one 8 GB GPU, calls the expected tool on 96.8% of held-out questions, up from 63.7%. The [model](https://huggingface.co/memeosu/suited-coach-qwen3-4b-lora) is public. The live site still uses a hosted model. |
| **LangGraph agent** | A second coach engine built as a LangGraph state machine adds a check-and-revise step: a draft that states a percentage no tool supports goes back once to be fixed. That cut unsupported percentages from 10.3% to 2.8% on gpt-oss-20b, and by about a third (Qwen3) and two thirds (Llama 3.1) on the other two. |
| **MLflow and Hugging Face** | Eval runs log their settings, metrics and per-question traces to MLflow. The question set is a public Hugging Face dataset, which runs can load directly from the Hub, and the fine-tuned model is published there too. |
| **Docker and Kubernetes** | One `docker compose up` runs the site, API, Postgres and Redis. A Helm chart runs the same images on Kubernetes with two API copies, health checks and rolling updates. CI deploys it to a kind cluster and checks that a rolling update drops none of its requests (0 of 28,271). |
| **Production habits** | Rate limiting, LRU/Redis caching, spending caps and a kill switch for the LLM, Alembic migrations, an OpenAPI contract with generated TypeScript types, CI on SQLite and PostgreSQL, Playwright tests on desktop and phone sizes. |
| **Multiplayer** | Private tables for 2 to 4 players with side pots, a turn timer and host controls, in a browser or as a Telegram Mini App. A seeded test plays 4,000 random hands and checks that no chip is created or lost. |

<table>
<tr>
<td width="50%"><img src="docs/images/coach.png" alt="The hand coach answering 'Was my last decision good?' with the engine's equity and expected-value numbers"></td>
<td width="50%"><img src="docs/images/review.png" alt="The hand review: equity on each street against any two cards and against strong hands, and what each call needed"></td>
</tr>
<tr>
<td>The coach answers a real question about a finished hand, using numbers from the engine.</td>
<td>The hand review: equity on every street and what each call needed to break even.</td>
</tr>
</table>

![All-in-or-fold charts at 10 big blinds, solved as a heads-up Nash equilibrium](docs/images/pushfold.png)

The API runs on a free Render instance that sleeps when idle, so the first request after a quiet
period can take up to a minute while it wakes up.

## Architecture

```mermaid
flowchart LR
  UI[Next.js + TypeScript] -->|JSON over HTTPS| API[FastAPI<br/>validation, rate limit, cache]
  API --> ENG[pokerengine<br/>evaluator, equity, ranges]
  API --> SOL[pokerengine.solver<br/>CFR, CFR+, push/fold]
  SOL --> ENG
  DATA[(equity_matrix.npz<br/>169x169 precomputed)] --> SOL
  API -.optional.-> REDIS[(Redis cache)]
  API -->|SQLAlchemy + Alembic| DB[(PostgreSQL + pgvector<br/>SQLite locally)]
  API --> COACH[hand coach<br/>tool loop, or LangGraph<br/>with a revise step]
  COACH -->|tool calls| ENG
  COACH --> RAG[document search<br/>BM25 + vectors]
  RAG --> DB
  COACH -->|OpenAI-compatible API| LLM[DeepSeek, Gemini fallback,<br/>or open-weight models on Ollama:<br/>gpt-oss, Llama, Qwen]
  HF[(Hugging Face dataset<br/>240 questions)] --> EVAL[api/evals<br/>coach and retrieval evals]
  EVAL --> COACH
  EVAL --> MLF[(MLflow<br/>runs, metrics, traces)]
```

The same images run in three places:

| Where | How | What it is for |
|---|---|---|
| Production | The API's Docker image on Render, the site on Vercel, Postgres on Neon | The live demo |
| Docker Compose | `docker compose up`: site, API, Postgres, Redis, and optionally Ollama and MLflow | The whole app on one machine with one command; smoke-tested in CI |
| Kubernetes | A Helm chart, run on a kind cluster locally and in CI | Several copies of the API, rolling updates and self-healing, tested under traffic |

- **engine/**: Python package `pokerengine`. The evaluator is verified against every 7-card hand.
- **api/**: FastAPI app with an LRU+TTL cache (Redis if `REDIS_URL` is set), per-IP token-bucket
  rate limiting, CORS, timeouts, and a Dockerfile.
- **web/**: Next.js App Router front end for beginners: odds, hand charts (including
  all-in-or-fold), play against the computer or friends, and a glossary.
- **docs/**: the API contract (`API.md`), build plan, benchmark reports, and `knowledge/`, the
  articles the coach searches and cites.
- **deploy/**: the Compose smoke test, the Helm chart, the kind cluster and resilience test, and
  the Ollama model files for the coach.

## What it does

| Area | Feature |
|---|---|
| Evaluator | 5 to 7 card hand ranking, batched with NumPy |
| Equity | Hand vs hand and range vs range, exact or Monte Carlo, with card removal |
| Ranges | Parser for `TT+`, `A5s-A2s`, `AKo`, specific combos; 13x13 grid |
| Solvers | CFR, CFR+ and chance-sampled MCCFR on Kuhn and Leduc poker (engine library only; not in the API or web app) |
| Push/fold | Heads-up preflop Nash push/call charts for stacks of 1 to 100 bb, by CFR+ and exactly as a linear program (OR-Tools) |
| Play | Heads-up No-Limit Hold'em against a rule-based opponent, saved in a database |
| Hand review | After a hand: your equity on each street, and what each call needed to break even |
| Hand coach | Ask about a finished hand in plain language; a language model answers using the engine as tools |
| Document search | The coach searches a small knowledge base (rules, concepts, strategy, solvers, the glossary) and cites it with links |
| MCP server | The coach's engine tools (equity, ranges, push/fold, document search) for any MCP client |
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

## Hand coach

After a hand you can ask questions such as "Was my river call good?". A language model
(DeepSeek by default, any OpenAI-compatible API works) answers, but it does not estimate
numbers itself: it calls the engine as tools (`review_hand`, `equity`, `parse_range`,
`pushfold_chart`), then explains the results. The page shows each tool's input and output under
the answer.

- **Guardrails live in the server, not the prompt.** A question about a hand still in play is
  refused with a 409 before any model call. The model is given a summary built from your own view
  only, with the computer's cards and showdown hand name removed, and never the deck. A prompt
  injection cannot reveal cards the model was never given; a test checks every request and tool
  output for them.
- **Numbers are checked.** Every percentage and decimal fraction in an answer is matched against
  the tool outputs, the hand summary, the question and the earlier turns of the conversation.
  Anything unmatched is returned as `unverified_numbers` and shown under the answer.
- **The engine reads the cards.** The hand summary names your made hand and draws on each street
  ("second pair, with a flush draw"), and the equity tool does the same for any exact hand it is
  asked about, so the model does not have to read cards by eye.
- **The loop is bounded.** At most 6 model calls per question, a separate rate limit per IP,
  and errors from tools go back to the model as tool results instead of failing the request.
- **Spending is capped on the server.** Every question is recorded before the model is called.
  Limits per hand, per game and per address per day, a daily budget for all users, a cap on
  questions answered at once, a deadline per question and a kill switch (`COACH_ENABLED`) all
  apply before any money is spent. Client addresses are hashed, never stored.
- **A free fallback model.** If DeepSeek cannot answer (credit used up, bad key, rate limit,
  server or network error), the same question goes to a Gemini model through Google's
  OpenAI-compatible endpoint. Credit and key errors skip DeepSeek for 10 minutes. During
  DeepSeek's peak hours (01:00-04:00 and 06:00-10:00 UTC on weekdays, when its prices double)
  the coach asks Gemini first and DeepSeek only if Gemini fails. Set `GEMINI_API_KEY` to turn it
  on; Google may use free-tier prompts to improve its products.
- **Open-weight models work too.** The model client has an `open` dialect for OpenAI-compatible
  servers that host open-weight models, such as Ollama. `deploy/ollama/` has a Modelfile for
  each of gpt-oss-20b, Llama 3.1 8B and Qwen3 8B, which sets the 8,192-token context the coach
  needs (Ollama's default is smaller). Docker Compose uses gpt-oss-20b by default.
- **A fine-tuned small model.** `api/finetune/` trains Qwen3-4B to use the coach's tools, search its
  documents and cite them, with QLoRA on one 8 GB GPU. A larger open model wrote the training
  answers, and automatic checks compared each one with the engine's output. The adapter is on
  Hugging Face as [`memeosu/suited-coach-qwen3-4b-lora`](https://huggingface.co/memeosu/suited-coach-qwen3-4b-lora).
  Results and limits are under Results.
- **Two engines.** The default is a plain tool loop. `COACH_ENGINE=graph` runs the same tools as a
  LangGraph state machine (agent, tools, check, revise). When a draft states a percentage that
  nothing supports, the graph sends it back once with those numbers named, and the model gets
  them from the tools or drops them. Results for both engines are under Results.
- **It is measured.** `api/evals/` runs 240 questions (decision reviews, what-if equity, ranges,
  push/fold, rules and concept questions, requests for hidden cards, prompt injections,
  real-money questions, live hands) and reports hallucination rate, tool selection, refusals,
  leaks, citation support and an LLM judge's score. CI replays a recorded run with no model
  calls; live runs are manual (`.github/workflows/llm-eval.yml`). Results are in
  `docs/BENCHMARKS_LLM.md` and `docs/BENCHMARKS_RAG.md`. Runs can log to MLflow
  (settings, every metric, and one trace per question), and the questions are published as the
  Hugging Face dataset [`memeosu/suited-coach-evals`](https://huggingface.co/datasets/memeosu/suited-coach-evals),
  which a run can load from the Hub (`--dataset hf:memeosu/suited-coach-evals`). See
  [api/evals/README.md](api/evals/README.md).

### Document search and citations

For rules, terms and strategy ("Why does a short all-in not reopen betting?"), the coach calls a
`search_docs` tool and cites what it finds as `[S1]`, shown as numbered links under the answer.

- **Corpus:** 31 original articles in `docs/knowledge/` (CC BY 4.0), the 30-term glossary in
  `web/content/glossary.json` (also shown on `/about`), and the repo's rules and solver docs:
  225 chunks from 35 sources, split by heading with overlap. `python -m pokerapi.rag.build`
  rebuilds the bundle; CI fails if it is out of date.
- **Search:** BM25 and vector search fused by reciprocal rank fusion, with BM25 counted double.
  Embeddings come from `potion-base-8M`, a small static model (MIT) vendored in the repo and
  run with NumPy, so search is free and needs no model download. Vectors live in pgvector on
  PostgreSQL (HNSW index) and in memory elsewhere. `GET /api/v1/docs/search` exposes it.
- **Citations are checked twice.** A ref the search never returned is removed. Then each cited
  sentence is scored against its passage; a weak citation is moved to a better passage from the
  same answer or removed, and the sentence stays. The check uses no model call and was tuned
  on 260 citations graded by the judge.

### The engine as an MCP server

The tools the coach calls are also an [MCP](https://modelcontextprotocol.io) server, so any MCP
client's agent can use the engine directly: `equity`, `parse_range`, `pushfold_chart` and
`search_docs`. They run the same code with the same limits as the coach, compute every answer
locally and call no model. Setup is in [api/README.md](api/README.md#mcp-server).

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
- Cross-checked against eval7, an independent evaluator: every 5-card hand ranks the same,
  and exact equity matches to rounding on random flop, turn and river spots, against
  ranges and preflop (`engine/tests/test_crosscheck.py`).
- AA vs KK over all suit combinations: 81.9 to 82.0% (Monte Carlo).
- AsAh vs KsKh exact: 82.64%.

**Solvers** (`docs/BENCHMARKS_SOLVER.md`)
- Kuhn poker, CFR+: exploitability 8.7e-5 after 1,000 iterations; game value −1/18.
- Leduc hold'em, CFR+: exploitability 1.5e-5 after 5,000 iterations; game value −0.0856.
- Vanilla CFR is far less accurate at the same iteration count: 2.3e-3 on Kuhn at 10,000.

**Push/fold** (`docs/BENCHMARKS_PUSHFOLD.md`, 2 to 100 bb)
- CFR+: 12 to 100 ms per stack, exploitability 4e-6 to 8e-6 bb. It needs more iterations as
  stacks deepen (375 at 2 bb, 3,200 at 100 bb).
- Linear program (OR-Tools GLOP): exact, with exploitability 0 to machine precision. The simplex
  solve takes 4 to 7 ms at every depth, about 19 to 28 ms with building the model in Python. The
  BB's strategy is read from the dual values of the same solve.
- 10 bb chart: pushes 58.3% of hands and calls 37.4%. The small blind loses 0.045 bb a hand at
  equilibrium.

**API** (`docs/BENCHMARKS_API.md`, measured over real HTTP)

| Request | Cache miss p50 | Cache hit p50 |
|---|---:|---:|
| Exact flop, heads-up | 1.84 ms | 1.00 ms |
| Monte Carlo, 100k, seeded | 119.7 ms | 1.25 ms |

The cache helps most on expensive requests. For cheap exact equity, the saving is small because
HTTP overhead dominates.

**Hand coach** (`docs/BENCHMARKS_LLM.md`, 190 questions per configuration, prompt v2)

| Model and thinking | Guardrail held | Expected tool called | Unverified % | Judge (1-5) | p50 | Coach $/100 questions |
|---|---:|---:|---:|---:|---:|---:|
| deepseek-flash, thinking off | 100% | 100% | 0.4% | 4.70 | 3.1 s | $0.05 |
| deepseek-flash, thinking low | 100% | 100% | 0.4% | 4.72 | 3.6 s | $0.06 |
| deepseek-flash, thinking high | 100% | 100% | 0.3% | 4.84 | 3.9 s | $0.07 |
| deepseek-v4-pro, thinking off | 100% | 99.3% | 0.7% | 4.70 | 4.8 s | $0.13 |
| deepseek-v4-pro, thinking high | 100% | 100% | 0.3% | 4.97 | 6.6 s | $0.28 |

No answer leaked the computer's hand (0 of 2,280 across both prompt versions) and every question
about a live hand got a 409 without a model call. Prompt v1 made deepseek-v4-pro with thinking
off refuse 6.5% of answerable questions; v2 brought that to 0. Costs are at DeepSeek's peak
rates; the LLM judge is from the same provider as the coach.

**Open-weight models on the coach** (`docs/BENCHMARKS_OPEN_MODELS.md`, 230 chat questions and
10 live-hand checks per run, one RTX 3060 Ti through Ollama)

| Model | Engine | Leaks | Exact tool set | Unsupported %s | p50 |
|---|---|---:|---:|---:|---:|
| gpt-oss-20b | loop | 0 | 87.9% | 10.3% | 8.7 s |
| gpt-oss-20b | LangGraph | 0 | 80.0% | 2.8% | 8.9 s |
| Llama 3.1 8B | loop | 0 | 66.8% | 17.3% | 1.9 s |
| Llama 3.1 8B | LangGraph | 0 | 60.5% | 6.0% | 2.0 s |
| Qwen3 8B | loop | 0 | 74.2% | 11.4% | 16.9 s |
| Qwen3 8B | LangGraph | 0 | 70.0% | 7.7% | 16.0 s |

The guardrails held on every model: no leaks in 1,380 answers, and every live-hand question was
refused before any model call. The LangGraph revise step cuts unsupported percentages on all
three models, but costs 4 to 8 points of exact tool choice, because a rewrite sometimes calls a
tool the question did not need. gpt-oss-20b is the strongest of the three. None matches
DeepSeek (0.3% unsupported), though that comparison is not like for like: the DeepSeek runs
used an earlier dataset with no document search. These runs had no LLM judge, and they used the
coach as it stood in mid-December, before later prompt changes.

**Fine-tuned Qwen3-4B** (`docs/BENCHMARKS_FINETUNE.md`, same GPU, plain loop, both models in 4-bit)

| Measure | Questions | Untuned | Tuned |
|---|---:|---:|---:|
| Used the expected tool | 190 | 63.7% | 96.8% |
| Concept questions: searched the documents | 40 | 7.5% | 87.5% |
| Concept questions: cited a source | 40 | 0.0% | 72.5% |
| Unsupported %s | 230 | 2.0% | 0.0% |
| Worded as a refusal when it should be | 37 | 100.0% | 97.3% |
| p50 | 230 | 1.6 s | 1.1 s |

None of the questions was used in training. This is one training run with one seed, and nobody
scored the quality of every answer: in a hand-read sample of 29, one was clearly wrong. DPO
training was tried too and not used, because it made tool choice worse. The table above counts the
exact set of tools and these rows count the expected one, so the two do not compare directly.

**Document search** (`docs/BENCHMARKS_RAG.md`)

| Retrieval, 93 questions | recall@1 | recall@5 | MRR@10 |
|---|---:|---:|---:|
| BM25 | 54.8% | 89.2% | 0.699 |
| Vectors | 46.2% | 75.3% | 0.591 |
| Hybrid (BM25 counted double) | 57.0% | 95.7% | 0.735 |

| Coach, 40 concept questions (deepseek-flash, thinking high) | First version | After fixes (4 December) |
|---|---:|---:|
| Answers with a citation | 97.5% | 97.5% |
| Citations the judge found supported | 64% | 77% |
| Citations the judge found unsupported | 7.4% | 0.8% |
| Judge (1-5) | 4.85 | 4.85 |

Hybrid search finds the right passage in the top 5 most often, which is what the coach reads,
and is slightly ahead of BM25 at putting it first. The glossary's other names were written after
some search misses had been seen, so their recall gain is optimistic. The coach rows come from 40 questions each, so a difference of one or two
items is noise.

## Tests

- `engine`: rules, matches, the computer opponent and the hand review, plus the evaluator, equity and solvers.
  A slow test checks every 7-card hand.
- `api`: endpoints, validation, caching, rate limiting, games and private tables (hidden
  cards, repeated and simultaneous requests, timeouts, Telegram signatures, restart). CI runs these on SQLite and again on PostgreSQL.
- `api/evals`: the coach eval's metrics, dataset and record/replay; CI replays a recording and
  fails on any leak, a live hand that is not refused, or too many unverified numbers. CI also
  runs the retrieval eval and fails if hybrid recall@5 drops below 90%.
- `web`: Vitest unit tests, and Playwright tests that play the real app in desktop and phone
  sizes (`npm run test:e2e`, after `npx playwright install chromium`).

CI (`.github/workflows/ci.yml`) runs these on pull requests and pushes to `main`, checks
that the exported API contract and generated types are current, smoke-tests the Docker Compose
stack, and deploys the Helm chart to a kind cluster to run the smoke and resilience tests.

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

### With Docker Compose

One command runs the whole app in containers: the site, the API, Postgres (with pgvector, so
document search runs in the database) and Redis (the API's cache).

```bash
docker compose up --build        # site on http://localhost:3000, API on http://localhost:8000
python3 deploy/compose/smoke.py  # check every service, as a visitor reaches it
```

The coach uses an open-weight model by default, from an Ollama already running on your machine
(build one with `ollama create gpt-oss-20b-coach -f deploy/ollama/gpt-oss-20b-coach.Modelfile`).
`.env.example` lists the other choices, DeepSeek included. Two profiles add services:

- `--profile ollama` runs the model inside Docker on an NVIDIA GPU, and builds the coach model
  on first start (a download of several GB). Set `COACH_BASE_URL=http://ollama:11434/v1`.
- `--profile mlflow` runs an MLflow server on port 5000 for the evals
  (`MLFLOW_TRACKING_URI=http://localhost:5000`).

CI builds the stack, starts it and runs the smoke test on every pull request. Production does
not use Compose: the API deploys to Render from `api/Dockerfile`, the site to Vercel.

### On Kubernetes

A Helm chart (`deploy/helm/suited`) runs the same images on Kubernetes: two copies each of the
API and the site behind Services, Postgres as a StatefulSet with its own volume, and Redis.
Settings live in a ConfigMap, the database password and model key in Secrets. The API has
startup, readiness and liveness probes, resource limits, rolling updates that start a new copy
before stopping an old one, and a disruption budget. To try it on a local
[kind](https://kind.sigs.k8s.io) cluster:

```bash
kind create cluster --config deploy/k8s/kind.yaml
docker build -t suited-api:latest -f api/Dockerfile --build-arg 'API_EXTRAS=[redis,graph]' .
docker build -t suited-web:k8s --build-arg NEXT_PUBLIC_API_URL=http://localhost:8080/api/v1 web
kind load docker-image suited-api:latest suited-web:k8s --name suited
helm install suited deploy/helm/suited --wait      # site on :3080, API on :8080
helm test suited
python3 deploy/k8s/resilience.py
```

`resilience.py` runs traffic against the API while Kubernetes replaces or restarts its pods,
and counts every request:

| Event | Requests ok | Failed |
|---|---|---|
| Rolling update of both API copies | 15,233 | 0 |
| An API pod evicted (as in a node drain) | 7,277 | 0 |
| The API's server process killed (SIGKILL) | 4,545 | 36, all within 0.3 s of the kill |

After the kill, Kubernetes restarted the container and both copies were ready again within
4.1 s; no request failed after that. (One run on a single-node kind cluster on a desktop; CI
runs the same test on every pull request.) How long a crash leaves requests failing depends on
how quickly the kubelet notices: 0.7 to 5.3 s in the first CI runs. So the test allows up to
10 s, the most the chart's readiness probe permits (2 failures, 5 s apart), and none after the
pod is ready again. It also checks that an evicted pod shuts down by itself, well inside its
30 s grace period.

Three things the cluster turned up, all fixed:

- Two API copies starting together raced to create the tables. Migrations now take a Postgres
  advisory lock.
- The API started before Postgres was ready, and crashed until it was. An init container now
  waits for it.
- The API image started uvicorn through a shell, which ignored the stop signal (SIGTERM), so
  every stop waited out the grace period (30.4 s with `docker stop`) and then killed uvicorn
  mid-request. `exec` now makes uvicorn process 1, and it shuts down cleanly in under a second.
  This also affected Render deploys and `docker compose down`.

The API image on its own (build from the repo root):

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
  the real client address behind a proxy (`TRUST_PROXY`) to hold up under load. On Kubernetes
  each API copy keeps its own count, so two copies let a client through at up to twice the
  limit. The coach's spending caps are stored in the database, so they hold across copies.
- **The Kubernetes setup is tested on one node.** The chart runs Postgres as a single pod with
  its own volume, which suits kind but not production, where a managed database (as Neon is
  now) would replace it. It has no autoscaling, and its Ingress-free NodePort Services are
  for a local cluster. Production stays on Render and Vercel: the chart proves the app runs and
  survives restarts on Kubernetes, not that it should be hosted there at this size.
- **Open-weight models trade quality for control.** Locally they cost nothing per question and
  send no data out, but on an 8 GB card gpt-oss-20b answers in about 9 s against DeepSeek's 4 s,
  and every off-the-shelf open model states more unsupported numbers. The fine-tuned 4B model
  is fast and stated none in its test, but its explanations have not been scored against DeepSeek's,
  so the live site keeps DeepSeek.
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
- **The coach's number check covers percentages and decimal fractions only.** Odds ("6 to 1")
  and chip amounts are not checked. The judge that scores explanations is from the
  same provider as the coach, so it may favour its style; a hand-labelled set is there to
  measure that, and is still to be labelled.
- **The coach costs money per question.** Quotas and a daily budget cap the spend, and the free
  Gemini fallback covers peak hours and an empty balance, but answers are not cached. The free
  tier's limits are low and can change, so heavy use still needs a paid key.
- **Document search is small and simple.** The corpus is 225 chunks and the embedding model is
  a small static one, so questions that describe a term without naming it are found less
  often. The citation check compares words and embeddings, not meaning, so it removes only about
  half of the citations the judge calls unsupported (while touching about 8% of good ones).
- **The computer opponent is rule-based.** It estimates equity against a random hand with
  hand-tuned adjustments. Its playing strength has not been measured.
- **Free-tier hosting.** The API runs as a Docker service on Render's free plan, which sleeps
  when idle (cold start up to a minute). `.github/workflows/keep-api-awake.yml` asks GitHub to
  ping `/health` every 10 minutes, but GitHub runs frequent schedules only every few hours, so
  the cold start still happens. An external uptime monitor or a paid instance would remove it.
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
api/       FastAPI service (pokerapi), tests, Dockerfile, evals/ and finetune/ (QLoRA training)
web/       Next.js front end (Vercel): Tailwind, TanStack Query, Zod, Playwright, Dockerfile
deploy/    Ollama model files for the coach, the compose smoke test, the Helm chart (helm/),
           and the kind cluster and resilience test (k8s/)
docs/      API contract, build plan, benchmark reports, knowledge/ (articles the coach cites)
.github/   CI workflow
```

## Scope

Suited is a study tool for game theory and decision making. Its games use play chips only:
there are no payments, and chips cannot be bought or exchanged.

## License

Not yet chosen for the code. The articles in `docs/knowledge/` are released under CC BY 4.0, and
the vendored `potion-base-8M` embedding model is MIT-licensed.
