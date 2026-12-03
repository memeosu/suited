"""The hand coach's HTTP endpoint: ask about one finished hand.

The coach only sees the person's own view of the hand, with the computer's cards removed
(see ``coach/context.py``). A hand still in progress is refused before any model call, so the
coach cannot be used for help during play.
"""

from __future__ import annotations

import logging
from typing import Literal

import openai
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from .coach.agent import run_coach
from .coach.context import LiveHandError, build_context
from .games import Db, Token, _load, _replay_for_review
from .ratelimit import client_ip

log = logging.getLogger("pokerapi")

MAX_HISTORY = 10
MAX_HISTORY_CHARS = 4000


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CoachTurn(_Request):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=MAX_HISTORY_CHARS)


class CoachRequest(_Request):
    question: str = Field(min_length=1, max_length=500)
    history: list[CoachTurn] = Field(default_factory=list, max_length=MAX_HISTORY)


class CoachToolCall(BaseModel):
    name: str
    input: dict
    output: dict
    is_error: bool


class CoachResponse(BaseModel):
    hand_number: int
    answer: str
    refused: bool
    model: str
    tool_calls: list[CoachToolCall]
    unverified_numbers: list[str]


router = APIRouter(tags=["coach"])


@router.post(
    "/games/{game_id}/hands/{number}/coach",
    response_model=CoachResponse,
    summary="Ask the hand coach about a finished hand",
    responses={
        404: {"description": "game or hand not found, or the token is wrong"},
        409: {"description": "the hand is still being played"},
        429: {"description": "too many coach questions from this address; see Retry-After"},
        502: {"description": "the model service failed"},
        503: {"description": "the coach has no model key configured"},
    },
)
def post_coach(
    game_id: str, number: int, req: CoachRequest, request: Request, token: Token, session: Db
):
    settings = request.app.state.settings
    row = _load(session, game_id, token)
    final, decisions = _replay_for_review(row, number)
    try:
        ctx = build_context(number, final, decisions)
    except LiveHandError:
        raise HTTPException(409, "the hand is not over") from None
    # The model call can take a while; give the database connection back first.
    session.rollback()

    client = request.app.state.coach_client
    if client is None:
        raise HTTPException(503, "the coach is not configured")
    limiter = request.app.state.coach_limiter
    if limiter.enabled:
        ok, retry = limiter.allow(client_ip(request, settings.trust_proxy))
        if not ok:
            raise HTTPException(
                429,
                "too many coach questions, try again shortly",
                headers={"Retry-After": str(max(1, int(retry + 0.999)))},
            )
    try:
        result = run_coach(
            client,
            ctx=ctx,
            question=req.question,
            history=[turn.model_dump() for turn in req.history],
            model=settings.coach_model,
            max_rounds=settings.coach_max_rounds,
            thinking=settings.coach_thinking,
            effort=settings.coach_effort,
        )
    except openai.APIError as exc:
        # Log the error class only: the message can echo request details.
        log.warning("coach model call failed: %s", type(exc).__name__)
        raise HTTPException(502, "the coach is unavailable, try again later") from None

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
    )
