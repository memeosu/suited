"""The hand coach's HTTP endpoint: ask about one finished hand.

The coach only sees the person's own view of the hand, with the computer's cards removed
(see ``coach/context.py``). A hand still in progress is refused before any model call, so the
coach cannot be used for help during play.

Every question is recorded in ``coach_questions`` before the model is called. Those rows give
the per-hand, per-game, per-address and daily-budget quotas, and the history sent to the model.
The checks run in the order the route documents below; nothing is spent before the last one.
"""

from __future__ import annotations

import json
import logging
import queue
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Annotated, Literal

import openai
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .coach.agent import CoachResult, run_coach
from .coach.context import LiveHandError, build_context
from .coach.pricing import cost_usd_or_ceiling
from .coach.providers import Provider, ProviderChain
from .coach.routing import is_hard_question
from .db import CoachQuestionRow
from .games import Db, Token, _load, _replay_for_coach
from .ratelimit import InFlight, client_ip, ip_hash, seconds_to_utc_midnight, utc_midnight

if TYPE_CHECKING:
    from .rag.search import Reranker, Retriever

log = logging.getLogger("pokerapi")

MAX_HISTORY = 10
MAX_HISTORY_CHARS = 4000
# Earlier answers sent back to the model are cut to this length.
HISTORY_ANSWER_CHARS = 2000
# Answers the model gave; only these count as history.
_ANSWERED = ("answered", "refused")
BUSY_RETRY_SECONDS = 5
# A comment line is sent this often while the coach works, so proxies keep the stream open.
STREAM_KEEPALIVE_SECONDS = 10.0


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CoachTurn(_Request):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=MAX_HISTORY_CHARS)


class CoachRequest(_Request):
    # Spaces around the question are dropped first, so a blank question is refused (422)
    # instead of costing a model call.
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    history: list[CoachTurn] = Field(
        default_factory=list,
        max_length=MAX_HISTORY,
        description=(
            "Deprecated and ignored. The server keeps the conversation and sends the latest "
            "exchanges about this hand itself. Still accepted, so an older web build works."
        ),
    )


class CoachToolCall(BaseModel):
    name: str
    input: dict
    output: dict
    is_error: bool


class CoachCitation(BaseModel):
    """A passage the answer cites with a [S<n>] marker, in order of first use."""

    ref: str
    title: str
    section: str
    url: str
    snippet: str


class CoachResponse(BaseModel):
    hand_number: int
    answer: str
    refused: bool
    model: str
    tool_calls: list[CoachToolCall]
    unverified_numbers: list[str]
    citations: list[CoachCitation]


router = APIRouter(tags=["coach"])

_TOO_MANY = "you have asked the most coach questions allowed today"
_IN_FLIGHT = "wait for your other coach questions to finish first"


def _release(state, address: str) -> None:
    """Free what ``_prepare`` took: the coach slot and the address's in-flight place."""
    state.coach_slots.release()
    state.coach_in_flight.release(address)


@router.post(
    "/games/{game_id}/hands/{number}/coach",
    response_model=CoachResponse,
    summary="Ask the hand coach about a finished hand",
    responses={
        404: {"description": "game or hand not found, or the token is wrong"},
        409: {"description": "the hand is still being played"},
        429: {
            "description": (
                "too many coach questions. The reply says which limit: this hand (no "
                "Retry-After, it never resets), this game for the day, this address for the "
                "day (Retry-After says when to ask again), or too many questions from this "
                "address still being answered (Retry-After 5)"
            )
        },
        502: {"description": "the model service failed"},
        503: {
            "description": (
                "the coach is turned off, has no model key, is busy (Retry-After 5), or has "
                "reached today's budget for all users (Retry-After to midnight UTC)"
            )
        },
    },
)
def post_coach(
    game_id: str, number: int, req: CoachRequest, request: Request, token: Token, session: Db
):
    job = _prepare(game_id, number, req, request, token, session)
    try:
        return _answer(session, **job)
    finally:
        _release(request.app.state, job["address"])


@router.post(
    "/games/{game_id}/hands/{number}/coach/stream",
    summary="Ask the hand coach, with the answer streamed as it is written",
    response_class=StreamingResponse,
    responses={
        200: {
            "description": (
                "Server-sent events. `tool` names an engine tool as it runs; `text` carries a "
                "piece of the answer as the model writes it; `reset` means the text so far is "
                "not the answer after all; `done` carries the checked answer in the same shape "
                "as the coach endpoint; `error` carries a status and detail. Comments keep the "
                "connection open while the model thinks."
            ),
            "content": {"text/event-stream": {}},
        },
        404: {"description": "game or hand not found, or the token is wrong"},
        409: {"description": "the hand is still being played"},
        429: {"description": "too many coach questions (see the coach endpoint)"},
        503: {"description": "the coach is off, not configured, busy or over today's budget"},
    },
)
def post_coach_stream(
    game_id: str, number: int, req: CoachRequest, request: Request, token: Token, session: Db
):
    # Every refusal that can be known before the model is called is a plain HTTP error.
    job = _prepare(game_id, number, req, request, token, session)
    events: queue.Queue[dict | None] = queue.Queue()
    db = request.app.state.db
    state = request.app.state

    def work() -> None:
        try:
            # A session of its own: the request's session ends when the route returns.
            with Session(db) as own:
                reply = _answer(own, **job, on_event=events.put)
            events.put({"type": "done", "answer": reply.model_dump(mode="json")})
        except HTTPException as exc:
            events.put({"type": "error", "status": exc.status_code, "detail": exc.detail})
        except Exception:
            log.exception("coach stream failed")
            events.put({"type": "error", "status": 500, "detail": "the coach failed"})
        finally:
            _release(state, job["address"])
            events.put(None)

    threading.Thread(target=work, name="coach-stream", daemon=True).start()

    def body() -> Iterator[str]:
        while True:
            try:
                item = events.get(timeout=STREAM_KEEPALIVE_SECONDS)
            except queue.Empty:
                yield ": still working\n\n"
                continue
            if item is None:
                return
            yield f"event: {item['type']}\ndata: {json.dumps(item)}\n\n"

    return StreamingResponse(
        body(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _prepare(
    game_id: str, number: int, req: CoachRequest, request: Request, token: str, session: Session
) -> dict:
    """Every check before a model call, in order. On success a coach slot and one of the
    address's in-flight places are held, and the caller must free both with ``_release``; the
    result is the keyword arguments for ``_answer``."""
    settings = request.app.state.settings
    row = _load(session, game_id, token)
    played = _replay_for_coach(row, number)
    try:
        ctx = build_context(
            number,
            played["final"],
            played["decisions"],
            computer_moves=played["computer_moves"],
            computer_style=played["style"],
            match_hands=played["match_hands"],
        )
    except LiveHandError:
        raise HTTPException(409, "the hand is not over") from None
    # Nothing below may hold a database transaction open across the model call.
    session.rollback()

    if not settings.coach_enabled:
        raise HTTPException(503, "the coach is turned off")
    chain = _chain(request.app.state, settings)
    if not chain.has_provider():
        raise HTTPException(503, "the coach is not configured")

    ip = client_ip(request, settings.trust_proxy, settings.proxy_hops, settings.client_ip_header)
    limiter = request.app.state.coach_limiter
    if limiter.enabled:
        ok, retry = limiter.allow(ip)
        if not ok:
            raise HTTPException(
                429,
                "too many coach questions, try again shortly",
                headers={"Retry-After": str(max(1, int(retry + 0.999)))},
            )

    address = ip_hash(ip)
    now = datetime.now(UTC)
    _check_quotas(session, settings, game_id, number, address, now)

    # One address may have only a few questions running at once, so a single caller cannot
    # hold every slot and leave the coach busy for everyone else.
    in_flight: InFlight = request.app.state.coach_in_flight
    if not in_flight.acquire(address):
        raise HTTPException(
            429,
            _IN_FLIGHT,
            headers={"Retry-After": str(BUSY_RETRY_SECONDS)},
        )
    slots: threading.BoundedSemaphore = request.app.state.coach_slots
    if not slots.acquire(blocking=False):
        in_flight.release(address)
        raise HTTPException(
            503,
            "the coach is busy, try again shortly",
            headers={"Retry-After": str(BUSY_RETRY_SECONDS)},
        )
    return {
        "settings": settings,
        "chain": chain,
        "ctx": ctx,
        "game_id": game_id,
        "number": number,
        "question": req.question,
        "address": address,
        "retriever": request.app.state.retriever,
        "reranker": request.app.state.reranker,
    }


def _chain(state, settings) -> ProviderChain:
    """The providers for this question. ``app.state.coach_client``, when set, is the primary: the
    app and the tests put the primary client there, so a client set after start-up is used."""
    chain: ProviderChain = state.coach_chain
    client = state.coach_client
    if client is not None and (chain.primary is None or chain.primary.client is not client):
        chain.set_primary(
            Provider(
                "primary",
                client,
                settings.coach_model,
                settings.coach_thinking,
                settings.coach_effort,
                False,
            )
        )
    return chain


def _coach_runner(engine: str) -> Callable[..., CoachResult]:
    """The coach loop for ``COACH_ENGINE``. The graph needs LangGraph, an optional extra: without
    it the plain loop answers and a warning says so, rather than every question failing."""
    if engine != "graph":
        return run_coach
    try:
        from .coach.agent_graph import run_coach_graph
    except ImportError:
        log.warning("COACH_ENGINE=graph but langgraph is not installed; using the plain loop")
        return run_coach
    return run_coach_graph


def _failure(exc: openai.APIError) -> str:
    """The error class and, for an HTTP error, its status code. Never the message."""
    status = getattr(exc, "status_code", None)
    name = type(exc).__name__
    return f"{name} {status}" if status else name


def _count(session: Session, *where) -> int:
    return session.scalar(select(func.count()).select_from(CoachQuestionRow).where(*where))


def _check_quotas(
    session: Session, settings, game_id: str, number: int, address: str, now: datetime
) -> None:
    """Refuse before any model call when a quota is used up. A limit of 0 is off."""
    if settings.coach_max_per_hand and (
        _count(session, CoachQuestionRow.game_id == game_id, CoachQuestionRow.hand_number == number)
        >= settings.coach_max_per_hand
    ):
        raise HTTPException(429, "you have asked the most questions allowed about this hand")

    midnight = utc_midnight(now)
    retry = {"Retry-After": str(seconds_to_utc_midnight(now))}
    if settings.coach_max_per_game_day and (
        _count(
            session,
            CoachQuestionRow.game_id == game_id,
            CoachQuestionRow.created_at >= midnight,
        )
        >= settings.coach_max_per_game_day
    ):
        raise HTTPException(429, _TOO_MANY, headers=retry)

    if settings.coach_max_per_ip_day and (
        _count(
            session,
            CoachQuestionRow.ip_hash == address,
            CoachQuestionRow.created_at >= midnight,
        )
        >= settings.coach_max_per_ip_day
    ):
        raise HTTPException(429, _TOO_MANY, headers=retry)

    if settings.coach_daily_budget_usd:
        spent = session.scalar(
            select(func.coalesce(func.sum(CoachQuestionRow.cost_usd), 0.0)).where(
                CoachQuestionRow.created_at >= midnight
            )
        )
        if spent >= settings.coach_daily_budget_usd:
            raise HTTPException(
                503,
                "the coach has reached today's limit, try again tomorrow",
                headers=retry,
            )


def _history(session: Session, game_id: str, number: int, turns: int) -> list[dict]:
    """The latest answered exchanges about this hand, oldest first, as chat turns."""
    if turns <= 0:
        return []
    rows = session.scalars(
        select(CoachQuestionRow)
        .where(
            CoachQuestionRow.game_id == game_id,
            CoachQuestionRow.hand_number == number,
            CoachQuestionRow.status.in_(_ANSWERED),
        )
        .order_by(CoachQuestionRow.id.desc())
        .limit(turns)
    ).all()
    history: list[dict] = []
    for past in reversed(rows):
        history.append({"role": "user", "content": past.question})
        history.append({"role": "assistant", "content": (past.answer or "")[:HISTORY_ANSWER_CHARS]})
    return history


def _answer(
    session: Session,
    settings,
    chain: ProviderChain,
    *,
    ctx,
    game_id: str,
    number: int,
    question: str,
    address: str,
    retriever: Retriever | None,
    reranker: Reranker | None,
    on_event: Callable[[dict], None] | None = None,
) -> CoachResponse:
    started = time.perf_counter()
    history = _history(session, game_id, number, settings.coach_history_turns)
    # Written and committed first, so a request that arrives meanwhile counts this one.
    record = CoachQuestionRow(
        game_id=game_id,
        hand_number=number,
        ip_hash=address,
        status="pending",
        question=question,
        model=settings.coach_model,
    )
    session.add(record)
    session.commit()

    candidates = chain.order()
    hard = bool(settings.coach_hard_model) and is_hard_question(question)
    runner = _coach_runner(settings.coach_engine)
    # Only the plain loop streams; the graph prototype answers in one piece.
    streaming = {"on_event": on_event} if on_event is not None and runner is run_coach else {}
    for position, base in enumerate(candidates):
        provider = base
        if position and on_event is not None:
            on_event({"type": "reset"})  # a fallback starts the answer again
        if hard and base is chain.primary:
            # A judgement question goes to the stronger model on the primary's own API.
            provider = replace(
                base,
                model=settings.coach_hard_model,
                thinking=True,
                effort=settings.coach_hard_effort,
            )
        last = position == len(candidates) - 1
        try:
            result = runner(
                provider.client,
                ctx=ctx,
                question=question,
                history=history,
                model=provider.model,
                max_rounds=settings.coach_max_rounds,
                thinking=provider.thinking,
                effort=provider.effort or "high",
                # Each provider gets its own deadline: a fallback is not starved by the primary.
                deadline=time.monotonic() + settings.coach_deadline_seconds,
                retriever=retriever,
                top_k=settings.rag_top_k,
                reranker=reranker,
                **streaming,
            )
        except openai.APIError as exc:
            if not last and chain.should_fall_back(exc):
                chain.record_failure(base, exc)
                log.warning("coach provider=%s failed: %s", provider.name, _failure(exc))
                continue
            # Log the error class only: the message can echo request details.
            log.warning("coach model call failed: %s", type(exc).__name__)
            record.status = "error"
            session.commit()
            _log_outcome(game_id, number, "error", 0, 0, 0, 0, 0.0, started, provider.name)
            raise HTTPException(502, "the coach is unavailable, try again later") from None
        except Exception:
            record.status = "error"
            session.commit()
            raise
        break

    if result.refused:
        status = "refused"
    elif result.stop_reason == "deadline":
        status = "deadline"
    else:
        status = "answered"
    cost = (
        0.0
        if provider.free
        else cost_usd_or_ceiling(
            result.model, result.input_tokens, result.cache_hit_tokens, result.output_tokens
        )
    )
    record.status = status
    record.answer = result.answer
    record.model = result.model
    record.input_tokens = result.input_tokens
    record.output_tokens = result.output_tokens
    record.cache_hit_tokens = result.cache_hit_tokens
    record.cost_usd = cost
    session.commit()
    _log_outcome(
        game_id,
        number,
        status,
        result.rounds,
        result.input_tokens,
        result.output_tokens,
        result.cache_hit_tokens,
        cost,
        started,
        provider.name,
    )

    return CoachResponse(
        hand_number=number,
        answer=result.answer,
        refused=result.refused,
        model=result.model,
        tool_calls=[
            CoachToolCall(name=c.name, input=c.input, output=c.output, is_error=c.is_error)
            for c in result.tool_calls
        ],
        unverified_numbers=result.unverified_numbers,
        citations=[
            CoachCitation(ref=c.ref, title=c.title, section=c.section, url=c.url, snippet=c.snippet)
            for c in result.citations
        ],
    )


def _log_outcome(
    game_id: str,
    number: int,
    status: str,
    rounds: int,
    input_tokens: int,
    output_tokens: int,
    cache_hit_tokens: int,
    cost: float,
    started: float,
    provider: str,
) -> None:
    # One line per question. Never the question, the answer or the address.
    log.info(
        "coach game=%s hand=%d status=%s provider=%s rounds=%d input_tokens=%d output_tokens=%d "
        "cache_hit_tokens=%d cost_usd=%.6f duration_ms=%d",
        game_id[:8],
        number,
        status,
        provider,
        rounds,
        input_tokens,
        output_tokens,
        cache_hit_tokens,
        cost,
        round((time.perf_counter() - started) * 1000),
    )
