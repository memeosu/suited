"""Play-money games against the computer.

The person is always seat 0 and the computer seat 1. Responses are built only from
``Match.view(0)``, which does not contain the computer's cards before a showdown.

These routes are plain functions (not ``async``) so that FastAPI runs the blocking database
and bot work in its thread pool.
"""

from __future__ import annotations

import hashlib
import hmac
import random
import secrets
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pokerengine.bot import STYLES, choose_action
from pokerengine.game import Match, StaleAction, shuffled_deck
from pokerengine.review import review_hand
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from .db import ActionRow, GameRow, HandRow
from .ratelimit import client_ip, ip_hash, seconds_to_utc_midnight, utc_midnight

HUMAN = 0
BOT = 1
STARTING_STACK = 10_000
SMALL_BLIND = 50
BIG_BLIND = 100

StyleName = Literal["cautious", "balanced", "aggressive"]
ActionName = Literal["fold", "check", "call", "bet", "raise"]
StreetName = Literal["preflop", "flop", "turn", "river", "complete"]


# ---------------------------------------------------------------- request / response shapes


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NewGameRequest(_Request):
    style: StyleName = "balanced"


class ActionRequest(_Request):
    hand_number: StrictInt = Field(ge=1)
    sequence: StrictInt = Field(ge=0)
    action: ActionName
    to: StrictInt | None = Field(default=None, ge=0)


class NextHandRequest(_Request):
    # The finished hand the player is looking at, so a double click deals only once.
    hand_number: StrictInt = Field(ge=1)


class LegalView(BaseModel):
    actions: list[ActionName]
    call_amount: int
    min_to: int
    max_to: int


class EventView(BaseModel):
    street: StreetName
    seat: int
    action: str
    amount: int
    to: int


class ResultView(BaseModel):
    winners: list[int]
    pot: int
    payouts: list[int]
    showdown: bool
    hand_names: list[str] | None


class GameView(BaseModel):
    id: str
    style: StyleName
    hand_number: int
    seat: int
    button: int
    small_blind: int
    big_blind: int
    street: StreetName
    board: list[str]
    hole: list[str]
    opponent_hole: list[str] | None
    stacks: list[int]
    committed: list[int]
    pot: int
    actor: int | None
    sequence: int
    legal: LegalView | None
    events: list[EventView]
    result: ResultView | None
    match_winner: int | None


class NewGameResponse(BaseModel):
    token: str
    game: GameView


class ReviewDecision(BaseModel):
    action: ActionName
    amount: int
    to: int
    call_amount: int
    price: float | None  # share of the final pot that calling pays for
    verdict: Literal["above", "below", "close", "depends"] | None


class ReviewStage(BaseModel):
    street: StreetName
    board: list[str]
    equity_any: float
    equity_strong: float
    decisions: list[ReviewDecision]


class HandReview(BaseModel):
    hand_number: int
    hole: list[str]
    strong_range: str
    strong_range_percent: float
    stages: list[ReviewStage]


# ---------------------------------------------------------------- storage <-> engine


def _session(request: Request) -> Iterator[Session]:
    with Session(request.app.state.db) as session:
        yield session


Db = Annotated[Session, Depends(_session)]
Token = Annotated[str, Header(alias="X-Player-Token", min_length=1, max_length=128)]


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _load(session: Session, game_id: str, token: str) -> GameRow:
    row = session.scalar(
        select(GameRow)
        .where(GameRow.id == game_id)
        .options(selectinload(GameRow.hands).selectinload(HandRow.actions))
    )
    # A wrong token looks the same as a missing game, so game ids cannot be probed.
    if row is None or not hmac.compare_digest(row.token_hash, _hash(token)):
        raise HTTPException(404, "game not found")
    return row


def _empty_match(row: GameRow) -> Match:
    return Match(
        row.starting_stack,
        small_blind=row.small_blind,
        big_blind=row.big_blind,
        first_button=row.first_button,
    )


def _replay(row: GameRow) -> Match:
    match = _empty_match(row)
    for hand_row in row.hands:
        hand = match.start_hand(deck=hand_row.deck)
        for a in hand_row.actions:
            hand.act(a.seat, a.action, a.amount_to, sequence=a.sequence)
    return match


def _replay_for_review(row: GameRow, number: int) -> tuple[dict, list[dict]]:
    """The person's view of a finished hand, and their view just before each of their actions."""
    match = _empty_match(row)
    for hand_row in row.hands:
        hand = match.start_hand(deck=hand_row.deck)
        decisions = []
        for a in hand_row.actions:
            if hand_row.number == number and a.seat == HUMAN:
                decisions.append(match.view(HUMAN))
            hand.act(a.seat, a.action, a.amount_to, sequence=a.sequence)
        if hand_row.number == number:
            return match.view(HUMAN), decisions
    raise HTTPException(404, "hand not found")


def _replay_for_coach(row: GameRow, number: int) -> dict:
    """Everything the coach may use about hand ``number``, from the person's side.

    The person's final view and their view before each of their actions; the computer's view
    before each of its actions in that hand with its cards taken out, and what it did; and the
    person's views of every hand played up to this one, for patterns across the match. The
    computer's cards are removed again by the coach's own redaction before any of it is used.
    """
    match = _empty_match(row)
    played: list[dict] = []
    for hand_row in row.hands:
        hand = match.start_hand(deck=hand_row.deck)
        decisions: list[dict] = []
        moves: list[dict] = []
        for a in hand_row.actions:
            if a.seat == HUMAN:
                decisions.append(match.view(HUMAN))
            else:
                hidden = match.view(BOT)
                hidden["hole"] = None
                moves.append({"view": hidden, "action": str(a.action)})
            hand.act(a.seat, a.action, a.amount_to, sequence=a.sequence)
        final = match.view(HUMAN)
        if final["result"] is not None:
            played.append({"number": hand_row.number, "final": final, "decisions": decisions})
        if hand_row.number == number:
            return {
                "final": final,
                "decisions": decisions,
                "computer_moves": moves,
                "style": row.style,
                "match_hands": played,
            }
    raise HTTPException(404, "hand not found")


def _record(hand_row: HandRow, sequence: int, seat: int, action: str, to: int | None) -> None:
    hand_row.actions.append(
        ActionRow(sequence=sequence, seat=seat, action=str(action), amount_to=to)
    )


def _play_bot(match: Match, hand_row: HandRow, style: str) -> None:
    """Let the computer act until it is the person's turn or the hand ends."""
    rng = random.SystemRandom()
    hand = match.hand
    assert hand is not None
    while hand.actor == BOT:
        move = choose_action(match.view(BOT), STYLES[style], rng=rng)
        sequence = hand.sequence
        hand.act(BOT, move.action, move.to, sequence=sequence)
        _record(hand_row, sequence, BOT, move.action.value, move.to)


def _deal(match: Match, row: GameRow) -> None:
    deck = shuffled_deck()
    match.start_hand(deck=deck)
    hand_row = HandRow(number=match.hand_number, deck=deck, actions=[])
    row.hands.append(hand_row)
    _play_bot(match, hand_row, row.style)


def _commit(session: Session) -> None:
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise StaleAction("the game changed while this request was running") from None


def _view(row_id: str, style: str, match: Match) -> GameView:
    return GameView(id=row_id, style=style, **match.view(HUMAN))


# ---------------------------------------------------------------- routes

router = APIRouter(tags=["games"])


@router.post(
    "/games",
    response_model=NewGameResponse,
    status_code=201,
    responses={
        429: {"description": "too many new games from this address today; see Retry-After"},
    },
)
def create_game(req: NewGameRequest, request: Request, session: Db):
    settings = request.app.state.settings
    address = ip_hash(
        client_ip(request, settings.trust_proxy, settings.proxy_hops, settings.client_ip_header)
    )
    if settings.games_per_ip_day > 0:
        now = datetime.now(UTC)
        made_today = session.scalar(
            select(func.count())
            .select_from(GameRow)
            .where(GameRow.ip_hash == address, GameRow.created_at >= utc_midnight(now))
        )
        if made_today >= settings.games_per_ip_day:
            raise HTTPException(
                429,
                "too many new games from this address today",
                headers={"Retry-After": str(seconds_to_utc_midnight(now))},
            )
    token = secrets.token_urlsafe(32)
    row = GameRow(
        id=secrets.token_hex(16),
        token_hash=_hash(token),
        ip_hash=address,
        style=req.style,
        starting_stack=STARTING_STACK,
        small_blind=SMALL_BLIND,
        big_blind=BIG_BLIND,
        first_button=secrets.randbelow(2),
        hands=[],
    )
    session.add(row)
    match = _replay(row)
    _deal(match, row)
    game = _view(row.id, row.style, match)
    _commit(session)
    return NewGameResponse(token=token, game=game)


@router.get("/games/{game_id}", response_model=GameView)
def get_game(game_id: str, token: Token, session: Db):
    row = _load(session, game_id, token)
    return _view(row.id, row.style, _replay(row))


@router.post("/games/{game_id}/actions", response_model=GameView)
def post_action(game_id: str, req: ActionRequest, token: Token, session: Db):
    row = _load(session, game_id, token)
    match = _replay(row)
    match.act(HUMAN, req.action, req.to, hand_number=req.hand_number, sequence=req.sequence)
    hand_row = row.hands[-1]
    _record(hand_row, req.sequence, HUMAN, req.action, req.to)
    _play_bot(match, hand_row, row.style)
    game = _view(row.id, row.style, match)
    _commit(session)
    return game


@router.post("/games/{game_id}/hands", response_model=GameView)
def next_hand(game_id: str, req: NextHandRequest, token: Token, session: Db):
    row = _load(session, game_id, token)
    match = _replay(row)
    if req.hand_number != match.hand_number:
        raise StaleAction("the next hand has already been dealt")
    _deal(match, row)
    game = _view(row.id, row.style, match)
    _commit(session)
    return game


@router.get("/games/{game_id}/hands/{number}/review", response_model=HandReview)
def get_review(game_id: str, number: int, token: Token, session: Db):
    final, decisions = _replay_for_review(_load(session, game_id, token), number)
    # Only after the hand: during it, these numbers would be live help with the decision.
    if final["result"] is None:
        raise HTTPException(409, "the hand is not over")
    return HandReview(hand_number=number, **review_hand(final, decisions))
