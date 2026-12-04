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
| `COACH_DEADLINE_SECONDS` | `45` | wall-clock time a question may use in model calls before the coach stops with what it has |
| `COACH_MAX_PER_HAND` | `8` | questions allowed per hand, ever; `0` disables |
| `COACH_MAX_PER_GAME_DAY` | `30` | questions per game per UTC day; `0` disables |
| `COACH_MAX_PER_IP_DAY` | `60` | questions per client address per UTC day; `0` disables |
| `COACH_DAILY_BUDGET_USD` | `2.0` | estimated model spend allowed per UTC day across all players, at peak prices; `0` disables |
| `COACH_HISTORY_TURNS` | `3` | earlier exchanges about the same hand that are sent back to the model |
| `GAMES_PER_IP_DAY` | `50` | new games per client address per UTC day; `0` disables |

Migrations run when the server starts. To add one: edit `db.py`, then add a file in
`src/pokerapi/migrations/versions/`. A test fails if the models and migrations differ. After
changing a request or response shape, run `python api/scripts/export_openapi.py` from the
repository root, then `npm run gen:api` in `web/`.

## Behaviour notes

- Errors are always `{"detail": "<message>"}`: 422 for schema violations and engine
  `CardError`/`RangeError`/`ValueError`, 429 (with `Retry-After`) when rate limited, 503 on
  timeout, 501 if the engine has no push/fold module.
- CPU-bound work runs in the Starlette threadpool so the event loop stays responsive. On
  timeout the caller gets 503 but the worker thread cannot be killed and finishes in the
  background; put a reverse proxy or worker limit in front for hostile traffic.
- Caching: key = canonical request (players parsed to sorted combo lists, dead cards sorted,
  board, method, iterations, seed). Only deterministic results are cached: exact equity,
  seeded Monte Carlo, and the solvers. Seedless Monte Carlo is never cached. Responses carry
  `cached` and `elapsed_ms` (`/solve/toy` also returns `cached`, an additive field).
- `/solve/pushfold` imports the engine solver lazily and caches per `stack_bb`.
- Rate limiting is per process and per IP (in-memory); use an edge limiter if you scale out.
- Tests: `pytest -m "not integration"` skips the real push/fold solve; the integration test
  skips itself if the engine module or its data is missing.
- Benchmarks: `docs/BENCHMARKS_API.md`.
