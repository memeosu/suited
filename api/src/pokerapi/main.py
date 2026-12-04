"""FastAPI app: equity, range parsing and solver endpoints with caching and rate limiting."""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections.abc import Callable
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pokerengine.game import StaleAction
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from . import __version__, coach_routes, docs_routes, games, tables
from .cache import Cache, make_cache, make_key
from .coach.llm import OpenAICompatClient
from .coach.providers import Provider, ProviderChain
from .db import make_engine, upgrade
from .rag.rerank import LLMReranker
from .rag.search import PgVectorBackend, Retriever
from .rag.sync import sync_bundle
from .ratelimit import TokenBucketLimiter, client_ip
from .schemas import (
    MAX_ITER,
    CurvePoint,
    EquityRequest,
    EquityResponse,
    HealthResponse,
    PushFoldRequest,
    PushFoldResponse,
    RangeParseRequest,
    RangeParseResponse,
    ToyRequest,
    ToyResponse,
)
from .settings import Settings

log = logging.getLogger("pokerapi")

API = "/api/v1"
_UNTIMED = ("/health", "/docs", "/redoc", "/openapi.json")


class SolverUnavailable(Exception):
    pass


# ---------------------------------------------------------------- engine adapters (sync, CPU)


def _canon_player(spec: str) -> list[list[int]]:
    from pokerengine.ranges import parse_range

    return [list(c) for c in parse_range(spec)]


def equity_cache_key(req: EquityRequest) -> str:
    """Canonical key: players -> sorted combo lists, dead cards sorted, board order kept.

    Raises CardError/RangeError for malformed input (mapped to 422 before any compute).
    """
    from pokerengine.cards import to_cards

    payload = {
        "players": [_canon_player(p) for p in req.players],
        "board": to_cards(req.board),
        "dead": sorted(to_cards(req.dead)),
        "method": req.method,
        "iterations": req.iterations,
        "seed": req.seed,
    }
    return make_key("equity", payload)


def _run_equity(req: EquityRequest) -> dict:
    from pokerengine.equity import equity

    res = equity(
        req.players,
        board=req.board,
        dead=req.dead,
        method=req.method,
        iterations=req.iterations,
        seed=req.seed,
    ).as_dict()
    res["board"] = "".join(res["board"])
    return res


def _run_parse(text: str) -> dict:
    from pokerengine.ranges import (
        HAND_CLASSES,
        hand_class,
        parse_range,
        range_percent,
        range_to_grid,
    )

    combos = parse_range(text)
    present = {hand_class(a, b) for a, b in combos}
    return {
        "combos": len(combos),
        "percent": range_percent(combos),
        "classes": [c for c in HAND_CLASSES if c in present],
        "grid": range_to_grid(combos).tolist(),
    }


def _load_solve_pushfold() -> Callable[..., Any]:
    try:
        from pokerengine.solver.pushfold import solve_pushfold
    except ImportError as exc:  # engine without the push/fold module
        raise SolverUnavailable("push/fold solver is not available in this engine build") from exc
    return solve_pushfold


def _run_pushfold(stack_bb: float) -> dict:
    solve = _load_solve_pushfold()
    res = solve(stack_bb)
    d = res.as_dict() if hasattr(res, "as_dict") else dict(res)
    return {k: d[k] for k in PushFoldResponse.model_fields if k in d}


def _run_toy(req: ToyRequest) -> dict:
    from pokerengine.solver import CFR, KuhnPoker, LeducPoker, compile_game
    from pokerengine.solver.best_response import exploitability, strategy_value

    if req.iterations > MAX_ITER[req.game]:
        raise ValueError(f"iterations must be <= {MAX_ITER[req.game]} for {req.game}")
    game = KuhnPoker() if req.game == "kuhn" else LeducPoker()
    tree = compile_game(game)
    solver = CFR(tree, variant=req.variant)
    curve: list[dict] = []
    every = max(1, req.iterations // 40)

    def hook(s: CFR, t: int) -> None:
        curve.append({"iteration": t, "exploitability": exploitability(tree, s.average_strategy())})

    solver.run(req.iterations, hooks=[hook], hook_every=every)
    if not curve or curve[-1]["iteration"] != req.iterations:
        hook(solver, req.iterations)
    strat = solver.average_strategy()
    return {
        "game": req.game,
        "variant": req.variant,
        "iterations": req.iterations,
        "game_value": strategy_value(tree, strat),
        "exploitability": curve[-1]["exploitability"],
        "curve": [CurvePoint(**p).model_dump() for p in curve],
        "strategy": {k: {str(a): p for a, p in v.items()} for k, v in strat.items()},
    }


# ---------------------------------------------------------------- app factory


def build_retriever(settings: Settings, engine) -> Retriever | None:
    """The document search over the bundled corpus, or None when it is turned off or broken.

    A broken corpus turns document search off and logs why; the rest of the API still starts.
    """
    if not settings.rag_enabled:
        return None
    backend = PgVectorBackend(engine) if engine.dialect.name == "postgresql" else None
    try:
        return Retriever.from_bundle(backend=backend)
    except Exception:
        log.exception("document search is off: the bundled corpus could not be loaded")
        return None


def create_app(settings: Settings | None = None, cache: Cache | None = None) -> FastAPI:
    settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # Creates or updates the tables before the first request is served.
        await run_in_threadpool(upgrade, app.state.db)
        if app.state.retriever is not None:
            try:
                await run_in_threadpool(sync_bundle, app.state.db)
            except Exception:
                log.exception("could not write the document corpus to the database")
        yield
        app.state.db.dispose()

    app = FastAPI(
        title="Poker Equity Engine API",
        version=__version__,
        description="Equity, range, solver and play-money game endpoints. For study only.",
        lifespan=lifespan,
    )
    app.state.db = make_engine(settings.database_url)
    app.state.settings = settings
    app.state.cache = cache if cache is not None else make_cache(settings)
    app.state.limiter = TokenBucketLimiter(settings.rate_limit_per_min, settings.rate_limit_burst)
    # The coach needs a model key. Without one the endpoint answers 503 instead of failing later.
    # Every coach question costs money, so it has its own, much smaller allowance per IP.
    app.state.coach_limiter = TokenBucketLimiter(
        settings.coach_rate_per_min, settings.coach_rate_burst
    )
    app.state.coach_client = (
        OpenAICompatClient(api_key=settings.coach_api_key, base_url=settings.coach_base_url)
        if settings.coach_api_key
        else None
    )
    # The coach answers with the primary model, or with the fallback when the primary cannot.
    fallback_client = (
        OpenAICompatClient(
            api_key=settings.coach_fallback_api_key,
            base_url=settings.coach_fallback_base_url,
            dialect=settings.coach_fallback_dialect,
        )
        if settings.coach_fallback_api_key
        else None
    )
    app.state.coach_chain = ProviderChain(
        primary=(
            Provider(
                "primary",
                app.state.coach_client,
                settings.coach_model,
                settings.coach_thinking,
                settings.coach_effort,
                False,
            )
            if app.state.coach_client is not None
            else None
        ),
        fallback=(
            Provider(
                "fallback",
                fallback_client,
                settings.coach_fallback_model,
                settings.coach_fallback_effort != "none",
                None
                if settings.coach_fallback_effort == "none"
                else settings.coach_fallback_effort,
                settings.coach_fallback_free,
            )
            if fallback_client is not None
            else None
        ),
        cooldown_seconds=settings.coach_fallback_cooldown_seconds,
        prefer_fallback_at_peak=settings.coach_peak_prefer_fallback,
    )
    # Questions answered at the same time. A question over the cap gets 503, not a queue.
    app.state.coach_slots = threading.BoundedSemaphore(settings.coach_max_concurrent)
    app.state.retriever = build_retriever(settings, app.state.db)
    app.state.reranker = (
        LLMReranker(app.state.coach_client)
        if settings.rag_rerank == "llm" and app.state.coach_client is not None
        else None
    )

    # --- errors: always {"detail": "<message>"}
    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        parts = []
        for e in exc.errors():
            loc = ".".join(str(x) for x in e["loc"] if x != "body")
            parts.append(f"{loc}: {e['msg']}" if loc else e["msg"])
        return JSONResponse({"detail": "; ".join(parts)}, status_code=422)

    @app.exception_handler(ValueError)
    async def _engine_value_error(_: Request, exc: ValueError) -> JSONResponse:
        # pokerengine CardError / RangeError subclass ValueError
        return JSONResponse({"detail": str(exc)}, status_code=422)

    @app.exception_handler(StaleAction)
    async def _stale(_: Request, exc: StaleAction) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=409)

    @app.exception_handler(SQLAlchemyError)
    async def _database(_: Request, exc: SQLAlchemyError) -> JSONResponse:
        log.error("database error", exc_info=exc)
        return JSONResponse({"detail": "the game database is unavailable"}, status_code=503)

    @app.exception_handler(SolverUnavailable)
    async def _unavailable(_: Request, exc: SolverUnavailable) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=501)

    # --- rate limit (registered before CORS so CORS wraps it and 429s carry CORS headers)
    @app.middleware("http")
    async def _rate_limit(request: Request, call_next):
        lim: TokenBucketLimiter = request.app.state.limiter
        if lim.enabled and request.method != "OPTIONS" and request.url.path not in _UNTIMED:
            ok, retry = lim.allow(
                client_ip(
                    request,
                    settings.trust_proxy,
                    settings.proxy_hops,
                    settings.client_ip_header,
                )
            )
            if not ok:
                return JSONResponse(
                    {"detail": "rate limit exceeded"},
                    status_code=429,
                    headers={"Retry-After": str(max(1, int(retry + 0.999)))},
                )
        return await call_next(request)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
        max_age=600,
    )

    # --- helpers
    async def compute(fn: Callable[..., dict], *args: Any) -> dict:
        try:
            return await asyncio.wait_for(
                run_in_threadpool(fn, *args), timeout=settings.request_timeout_s
            )
        except TimeoutError:
            # The worker thread cannot be killed; it finishes in the background.
            return JSONResponse(  # type: ignore[return-value]
                {"detail": f"computation exceeded {settings.request_timeout_s:g}s timeout"},
                status_code=503,
            )

    async def cached_compute(
        key: str,
        fn: Callable[..., dict],
        *args: Any,
        store: Callable[[dict], bool] = lambda r: True,
    ) -> tuple[dict | JSONResponse, bool]:
        c: Cache = app.state.cache
        hit = await c.get(key)
        if hit is not None:
            return hit, True
        res = await compute(fn, *args)
        if isinstance(res, JSONResponse):
            return res, False
        if store(res):
            await c.set(key, res)
        return res, False

    def ms(t0: float) -> float:
        return round((time.perf_counter() - t0) * 1000, 3)

    # --- routes
    @app.get("/health", response_model=HealthResponse, tags=["meta"])
    async def health() -> HealthResponse:
        return HealthResponse(status="ok", version=__version__)

    @app.post(f"{API}/equity", response_model=EquityResponse, tags=["equity"])
    async def post_equity(req: EquityRequest):
        t0 = time.perf_counter()
        key = equity_cache_key(req)  # validates cards/ranges -> 422
        # Exact results are deterministic; Monte Carlo only when seeded.
        res, hit = await cached_compute(
            key, _run_equity, req, store=lambda r: r["method"] == "exact" or req.seed is not None
        )
        if isinstance(res, JSONResponse):
            return res
        return EquityResponse(**res, cached=hit, elapsed_ms=ms(t0))

    @app.post(f"{API}/ranges/parse", response_model=RangeParseResponse, tags=["ranges"])
    async def post_parse(req: RangeParseRequest):
        res = await compute(_run_parse, req.range)
        if isinstance(res, JSONResponse):
            return res
        return RangeParseResponse(**res)

    @app.post(f"{API}/solve/pushfold", response_model=PushFoldResponse, tags=["solvers"])
    async def post_pushfold(req: PushFoldRequest):
        t0 = time.perf_counter()
        key = make_key("pushfold", {"stack_bb": req.stack_bb})
        res, hit = await cached_compute(key, _run_pushfold, req.stack_bb)
        if isinstance(res, JSONResponse):
            return res
        return PushFoldResponse(**res, cached=hit, elapsed_ms=ms(t0))

    @app.post(f"{API}/solve/toy", response_model=ToyResponse, tags=["solvers"])
    async def post_toy(req: ToyRequest):
        t0 = time.perf_counter()
        if req.iterations > MAX_ITER[req.game]:
            raise ValueError(f"iterations must be <= {MAX_ITER[req.game]} for {req.game}")
        key = make_key("toy", req.model_dump())
        res, hit = await cached_compute(key, _run_toy, req)
        if isinstance(res, JSONResponse):
            return res
        return ToyResponse(**res, cached=hit, elapsed_ms=ms(t0))

    app.include_router(games.router, prefix=API)
    app.include_router(coach_routes.router, prefix=API)
    app.include_router(docs_routes.router, prefix=API)
    app.include_router(tables.players_router, prefix=API)
    app.include_router(tables.router, prefix=API)

    return app


app = create_app()
