# pokerapi

FastAPI backend for `pokerengine`: equity (exact + Monte Carlo), range parsing and solvers.
Also play-money games against a computer opponent. For study only. The contract is `docs/API.md` (base path `/api/v1`).

## Run locally

```bash
cd api
python3 -m venv .venv && . .venv/bin/activate
pip install -e ../engine -e '.[dev]'      # add ,redis to the extras for the Redis cache
uvicorn pokerapi.main:app --reload         # http://127.0.0.1:8000/docs
pytest -q && ruff check .
python bench/bench_api.py                  # rewrites ../docs/BENCHMARKS_API.md
```

Example:

```bash
curl -s localhost:8000/api/v1/equity -H 'content-type: application/json' \
  -d '{"players":["AsAh","KK, AKs"],"board":"Td7c2h"}'
```

## Docker

Build from the repository root (the image needs both `engine/` and `api/`):

```bash
docker build -f api/Dockerfile -t poker-api .
docker run --rm -p 8000:8000 -e ALLOWED_ORIGINS=https://your-app.vercel.app poker-api
```

The server honours `$PORT` (default 8000), so it also works on Render/Fly.

## Configuration (environment)

| Variable | Default | Meaning |
|---|---|---|
| `ALLOWED_ORIGINS` | `http://localhost:3000` | comma separated CORS origins |
| `REDIS_URL` | unset | use Redis for the cache (needs `pip install '.[redis]'`) |
| `CACHE_MAX_ENTRIES` / `CACHE_TTL_S` | 2048 / 3600 | in-memory LRU size and entry lifetime |
| `REQUEST_TIMEOUT_S` | 60 | compute timeout; exceeded returns 503 |
| `RATE_LIMIT_PER_MIN` / `RATE_LIMIT_BURST` | 120 / 40 | per-IP token bucket; 0 disables |
| `TRUST_PROXY` | 0 | `1`: trust `X-Forwarded-For`; the client IP is the entry `PROXY_HOPS` places from the right (the one your own proxy added), never the left-most, which a caller can forge |
| `PROXY_HOPS` | 1 | how many trusted proxies sit in front of the app; must be at least 1 |
| `CLIENT_IP_HEADER` | unset | a header your proxy sets to the real client address, such as `cf-connecting-ip`; used instead of `X-Forwarded-For` when present |
| `DATABASE_URL` | `sqlite:///./poker.db` | game storage; `postgres://` URLs work. The Docker image defaults to a file in `/tmp`, which is lost on restart |
| `TELEGRAM_BOT_TOKEN` | unset | signs Telegram Mini App data; without it Telegram sign-in returns 503. A secret: set it only in the host's dashboard |
| `TABLE_TURN_SECONDS` | `30` | time to act at a private table before being checked or folded |
| `TABLE_NEXT_HAND_SECONDS` | `5` | pause before a private table deals its next hand |
| `TABLE_AWAY_SECONDS` | `90` | a player not seen at a table for this long sits out |
| `COACH_ENABLED` | `1` | kill switch for the hand coach: `0` answers 503 without calling the model |
| `COACH_MAX_CONCURRENT` | `6` | questions the coach answers at once; more get 503 and a short `Retry-After` |
| `COACH_MAX_CONCURRENT_PER_IP` | `2` | questions one client address may have running at once; more get 429 and a short `Retry-After`, so one caller cannot hold every slot; `0` disables |
| `COACH_DEADLINE_SECONDS` | `45` | wall-clock time a question may use in model calls before the coach stops with what it has |
| `COACH_MAX_PER_HAND` | `8` | questions allowed per hand, ever; `0` disables |
| `COACH_MAX_PER_GAME_DAY` | `30` | questions per game per UTC day; `0` disables |
| `COACH_MAX_PER_IP_DAY` | `60` | questions per client address per UTC day; `0` disables |
| `COACH_DAILY_BUDGET_USD` | `2.0` | estimated model spend allowed per UTC day across all players, at peak prices; `0` disables |
| `COACH_HISTORY_TURNS` | `3` | earlier exchanges about the same hand that are sent back to the model |
| `COACH_FALLBACK_API_KEY` | unset (`GEMINI_API_KEY` is read when it is unset) | key for the fallback model; without it there is no fallback. A secret: set it only in the host's dashboard |
| `COACH_FALLBACK_BASE_URL` | Google's Gemini endpoint | OpenAI-compatible base URL of the fallback model |
| `COACH_FALLBACK_MODEL` | `gemini-2.5-flash` | the model that answers when the primary cannot |
| `COACH_FALLBACK_DIALECT` | `gemini` | request options the fallback takes: `gemini` or `deepseek` |
| `COACH_FALLBACK_EFFORT` | `low` | thinking effort for the fallback: `none` turns thinking off, otherwise `low`, `medium` or `high` |
| `COACH_FALLBACK_FREE` | `1` | `1` counts the fallback's answers at zero cost in the daily budget; `0` prices them like the primary |
| `COACH_FALLBACK_COOLDOWN_SECONDS` | `600` | after a credit or key error (401, 402, 403) from the primary, the primary is skipped for this long |
| `COACH_PEAK_PREFER_FALLBACK` | `1` | 1 or 0: during DeepSeek's peak hours (01:00-04:00 and 06:00-10:00 UTC, weekdays) ask the fallback model first and use the primary only if it fails (default 1). Has no effect without a fallback key. |
| `GAMES_PER_IP_DAY` | `50` | new games per client address per UTC day; `0` disables |
| `RAG_ENABLED` | `1` | document search over the bundled knowledge corpus; `0` answers `/docs/search` with 503 and removes `search_docs` from the coach |
| `RAG_TOP_K` | `4` | passages the coach's `search_docs` tool returns, 1 to 10 |
| `RAG_RERANK` | `none` | `llm` asks the coach's model to reorder the top 10 passages before the coach sees them. Those tokens are not counted in the coach's cost ledger |

### Client addresses behind a proxy

Every per-address limit (the rate limits, `COACH_MAX_PER_IP_DAY`,
`COACH_MAX_CONCURRENT_PER_IP` and `GAMES_PER_IP_DAY`) needs the real client address. Behind a
proxy, with none of `TRUST_PROXY` or `CLIENT_IP_HEADER` set, every caller looks like the proxy,
so all users share one set of limits and one busy caller can lock everyone out.

- On Render, which sits behind Cloudflare, set `CLIENT_IP_HEADER=cf-connecting-ip`. Cloudflare
  replaces any value a caller sends, so it cannot be forged as long as every request reaches the
  app through Cloudflare. Leave `TRUST_PROXY` unset, so a caller's own `X-Forwarded-For` is
  never read.
- Use `TRUST_PROXY=1` with `PROXY_HOPS` only when you know how many proxies append to
  `X-Forwarded-For` in front of the app.
- Do not set uvicorn's `FORWARDED_ALLOW_IPS=*`: uvicorn would then take the client address from
  `X-Forwarded-For`, which a caller can write.

### Fallback model

When the primary model cannot answer a question (a 401, 402, 403 or 429 response, a 5xx response,
or a timeout or network error), the coach asks the fallback model instead. By default that is
`gemini-2.5-flash` through Google's OpenAI-compatible endpoint, with `GEMINI_API_KEY` or
`COACH_FALLBACK_API_KEY`. A 401, 402 or 403 also skips the primary for
`COACH_FALLBACK_COOLDOWN_SECONDS`, because a credit or key problem does not clear in seconds. A 400
is a bug on our side, so it is not passed to the fallback. During DeepSeek's peak hours the fallback
is asked first and the primary only when it fails (`COACH_PEAK_PREFER_FALLBACK=0` turns that off).
A free Gemini key has low and changing
daily limits, and Google may use free-tier prompts and answers to improve its products. Only the
hand the player chose and the question are sent, as with DeepSeek.

### Document search and the knowledge corpus

The coach and `GET /api/v1/docs/search` search a bundled corpus: the Markdown articles listed in
`docs/knowledge/sources.json` and the glossary in `web/content/glossary.json`. Each article is
split into sections (60 to 300 words where possible), and each glossary term is one passage.
Search combines BM25 on the words with cosine similarity on a 256-dimension static embedding
(`src/pokerapi/rag/model/potion-base-8M`, MIT licence, run with `tokenizers`, `safetensors` and
`numpy` only). Nothing is fetched at run time and no model is called for search.

- After editing anything under `docs/knowledge/` or `web/content/glossary.json`, run
  `python -m pokerapi.rag.build` from any directory. It rewrites
  `src/pokerapi/rag/data/chunks.jsonl` and `corpus.json`. CI runs it with `--check` and fails
  when the bundle is stale.
- At start-up the `doc_chunks` table is rewritten only when the bundle's hash changes. On
  PostgreSQL it uses pgvector (`CREATE EXTENSION vector`, an HNSW index), so the database image
  needs the extension (CI uses `pgvector/pgvector:pg17`). Other databases store the vectors as
  JSON. Migration `0005_doc_chunks` creates the tables.
- The reference vectors in `tests/data/potion_reference.json` come from the model2vec library;
  `tests/test_rag.py` checks the built-in embedder against them.

Migrations run when the server starts. To add one: edit `db.py`, then add a file in
`src/pokerapi/migrations/versions/`. A test fails if the models and migrations differ. After
changing a request or response shape, run `python api/scripts/export_openapi.py` from the
repository root, then `npm run gen:api` in `web/`.

## MCP server

`pokerapi-mcp` serves the coach's engine tools over the Model Context Protocol:

| Tool | What it returns |
|---|---|
| `equity` | Equity of 2 to 4 hands or ranges on an optional board, exact or simulated |
| `parse_range` | Combos, percent of all hands and the classes in a range |
| `pushfold_chart` | Heads-up push/fold Nash frequencies at 1 to 50 bb, for one class or a summary |
| `search_docs` | Matching passages from the rules and strategy library, with refs and links |

`review_hand` is left out: it needs a finished hand from a game. Every tool is read-only and
returns structured JSON. A bad input comes back as a tool error the client's model can read and
correct. Nothing calls a model or the network.

```bash
pip install -e ../engine -e '.[mcp]'
pokerapi-mcp                       # stdio, for clients that launch the server
pokerapi-mcp --http --port 8765    # Streamable HTTP at http://127.0.0.1:8765/mcp
pokerapi-mcp --no-docs             # without search_docs (skips loading the embedding model)
```

Most clients take a config like this one (use the full path to `pokerapi-mcp` from your
virtual environment):

```json
{
  "mcpServers": {
    "poker-engine": { "command": "/path/to/.venv/bin/pokerapi-mcp" }
  }
}
```

`tests/test_mcp_server.py` drives the server through a real MCP client in-process.

## Behaviour notes

- Errors are always `{"detail": "<message>"}`: 422 for schema violations and engine
  `CardError`/`RangeError`/`ValueError`, 429 (with `Retry-After`) when rate limited, 503 on
  timeout, 501 if the engine has no push/fold module.
- CPU-bound work runs in the Starlette threadpool so the event loop stays responsive. On
  timeout the caller gets 503 but the worker thread cannot be killed and finishes in the
  background; put a reverse proxy or worker limit in front for hostile traffic.
- Caching: key = canonical request (players parsed to sorted combo lists, dead cards sorted,
  board, method, iterations, seed). Only deterministic results are cached: exact equity,
  seeded Monte Carlo, and push/fold. Seedless Monte Carlo is never cached. Responses carry
  `cached` and `elapsed_ms`.
- `/solve/pushfold` imports the engine solver lazily and caches per `stack_bb`.
- Rate limiting is per process and per IP (in-memory); use an edge limiter if you scale out.
- Tests: `pytest -m "not integration"` skips the real push/fold solve; the integration test
  skips itself if the engine module or its data is missing.
- Benchmarks: `docs/BENCHMARKS_API.md`.
