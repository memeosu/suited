"""Play-money private tables for two to four people, shared by invite code.

A table stores its seats and, for the current hand only, the shuffled deck, the starting stacks
and every action in order. The hand is rebuilt by replaying them through ``pokerengine``, and
every response is built from ``TableHand.view(seat)`` for the caller's own seat, so another
player's cards (and the deck) never leave the server before a showdown.

There is no background worker. Whichever request next touches a table first applies what is due
(``_upkeep``): timeouts, finishing a completed hand and dealing the next one. Unique constraints
decide races; a request that loses a race during upkeep rolls back, reloads and carries on.

These routes are plain functions (not ``async``) so that FastAPI runs the blocking database work
in its thread pool.
"""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pokerengine.game import IllegalAction, StaleAction, shuffled_deck
from pokerengine.table import MAX_SEATS, TableHand, next_button
from pydantic import BaseModel, ConfigDict, Field, StrictInt, StringConstraints
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from .db import (
    PlayerRow,
    TableActionRow,
    TableHandRow,
    TableRow,
    TableSeatRow,
)
from .games import ActionName, Db, StreetName
from .settings import Settings
from .telegram import InvalidInitData, validate_init_data

STARTING_STACK = 10_000
SMALL_BLIND = 50
BIG_BLIND = 100
_UPKEEP_ROUNDS = 6
MISSED_TURNS_TO_SIT_OUT = 2
_TOUCH_EVERY = timedelta(seconds=5)  # how often a player's last_seen_at is written

Name24 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=24)]
Name40 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
Token = Annotated[str, Header(alias="X-Player-Token", min_length=1, max_length=128)]


def _now() -> datetime:
    """The current time. Tests replace this to move the clock without sleeping."""
    return datetime.now(UTC)


def _utc(value: datetime) -> datetime:
    """SQLite returns naive datetimes; they were stored as UTC."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _settings(request: Request) -> Settings:
    return request.app.state.settings


# ---------------------------------------------------------------- request / response shapes


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NewPlayerRequest(_Request):
    name: Name24


class TelegramSignInRequest(_Request):
    init_data: str = Field(min_length=1, max_length=8192)


class NewTableRequest(_Request):
    name: Name40 | None = None


class TableActionRequest(_Request):
    hand_number: StrictInt = Field(ge=1)
    sequence: StrictInt = Field(ge=0)
    action: ActionName
    to: StrictInt | None = Field(default=None, ge=0)


class KickRequest(_Request):
    seat: StrictInt = Field(ge=0, lt=MAX_SEATS)


class DealRequest(_Request):
    # The hand the player last saw (0 before the first), so a double click deals only once.
    hand_number: StrictInt = Field(ge=0)


class PlayerInfo(BaseModel):
    id: str
    name: str


class PlayerResponse(BaseModel):
    token: str
    player: PlayerInfo


class TableSeatView(BaseModel):
    seat: int
    player_id: str
    name: str
    stack: int  # chips behind right now
    leaving: bool
    # Sitting out: gone quiet or missed turns in a row. Not dealt in; acts at once if in a hand.
    away: bool


class TableLegalView(BaseModel):
    actions: list[ActionName]
    call_amount: int
    # None when nobody could respond to a bet or raise (so only fold and check/call remain).
    min_to: int | None
    max_to: int | None


class TableEventView(BaseModel):
    street: StreetName
    seat: int
    action: str
    amount: int
    to: int


class TablePotView(BaseModel):
    amount: int
    winners: list[int]


class TableResultView(BaseModel):
    pots: list[TablePotView]
    payouts: list[int]  # chips won per seat (not net of what the seat put in)
    showdown: bool
    hand_names: list[str | None]


class TableHandPlayer(BaseModel):
    seat: int
    dealt: bool
    stack: int
    committed: int
    total_in: int
    folded: bool
    all_in: bool
    hole: list[str] | None  # your own cards; others only at a showdown
    name: str


class TableHandView(BaseModel):
    number: int
    button: int
    street: StreetName
    board: list[str]
    hole: list[str]
    pot: int
    actor: int | None
    sequence: int
    legal: TableLegalView | None
    players: list[TableHandPlayer | None]  # one per seat, null for an empty seat
    events: list[TableEventView]
    result: TableResultView | None
    turn_deadline: datetime | None


class TableView(BaseModel):
    id: str
    code: str
    name: str
    small_blind: int
    big_blind: int
    starting_stack: int
    turn_seconds: float
    you: int | None
    host: int | None  # the seat that can remove players and close the table
    closed: bool
    seats: list[TableSeatView | None]
    hand: TableHandView | None
    next_hand_at: datetime | None
    can_deal: bool
    can_rebuy: bool


class TableSummary(BaseModel):
    id: str
    code: str
    name: str
    players: int
    your_seat: int


class TablePreview(BaseModel):
    code: str
    name: str
    seats: list[str | None]


# ---------------------------------------------------------------- players

players_router = APIRouter(tags=["players"])


def _current_player(session: Db, token: Token) -> PlayerRow:
    row = session.scalar(select(PlayerRow).where(PlayerRow.token_hash == _hash(token)))
    if row is None:
        raise HTTPException(401, "unknown player token")
    return row


Me = Annotated[PlayerRow, Depends(_current_player)]


def _commit(session: Session) -> None:
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise StaleAction("the table changed while this request was running") from None


@players_router.post("/players", response_model=PlayerResponse, status_code=201)
def create_player(req: NewPlayerRequest, session: Db):
    token = secrets.token_urlsafe(32)
    row = PlayerRow(id=secrets.token_hex(16), token_hash=_hash(token), name=req.name)
    session.add(row)
    _commit(session)
    return PlayerResponse(token=token, player=PlayerInfo(id=row.id, name=row.name))


@players_router.post("/players/telegram", response_model=PlayerResponse)
def telegram_sign_in(req: TelegramSignInRequest, request: Request, session: Db):
    bot_token = _settings(request).telegram_bot_token
    if not bot_token:
        raise HTTPException(503, "Telegram sign-in is not configured")
    try:
        user = validate_init_data(req.init_data, bot_token, now=_now().timestamp())
    except InvalidInitData as exc:
        raise HTTPException(401, str(exc)) from None
    token = secrets.token_urlsafe(32)
    for _ in range(3):
        row = session.scalar(select(PlayerRow).where(PlayerRow.telegram_id == user.id))
        if row is None:
            row = PlayerRow(
                id=secrets.token_hex(16),
                token_hash=_hash(token),
                name=user.name,
                telegram_id=user.id,
            )
            session.add(row)
        else:
            row.name = user.name
            row.token_hash = _hash(token)  # a new sign-in replaces the previous token
        try:
            session.commit()
        except IntegrityError:
            session.rollback()  # two first sign-ins at once: the other one created the player
            continue
        return PlayerResponse(token=token, player=PlayerInfo(id=row.id, name=row.name))
    raise StaleAction("the player changed while this request was running")


@players_router.get("/players/me", response_model=PlayerInfo)
def get_me(me: Me):
    return PlayerInfo(id=me.id, name=me.name)


# ---------------------------------------------------------------- storage <-> engine


@dataclass
class _State:
    table: TableRow
    seats: dict[int, TableSeatRow]
    hand_row: TableHandRow | None  # the latest hand
    hand: TableHand | None  # the latest hand, replayed
    names: dict[str, str]
    now: datetime
    away_after: timedelta

    @property
    def closed(self) -> bool:
        return self.table.closed_at is not None

    def is_away(self, seat: int) -> bool:
        row = self.seats.get(seat)
        if row is None:
            return False
        if row.missed_turns >= MISSED_TURNS_TO_SIT_OUT:
            return True
        seen = _utc(row.last_seen_at or row.joined_at)
        return self.now - seen > self.away_after

    def acts_at_once(self, seat: int) -> bool:
        """The timer plays this seat's turn without waiting: it is leaving, away or closed."""
        return self.closed or self.is_leaving(seat) or self.is_away(seat)

    def host(self) -> int | None:
        """The owner's seat; if the owner has left, the lowest seat still taken."""
        for seat, row in self.seats.items():
            if row.player_id == self.table.owner_id:
                return seat
        return min(self.seats, default=None)

    @property
    def live(self) -> bool:
        return self.hand_row is not None and self.hand_row.finished_at is None

    def dealt_in_live_hand(self, seat: int) -> bool:
        row = self.seats.get(seat)
        hr = self.hand_row
        return (
            self.live
            and row is not None
            and hr is not None
            and hr.start_stacks[seat] > 0
            and hr.player_ids[seat] == row.player_id
        )

    def stack_of(self, seat: int) -> int:
        if self.dealt_in_live_hand(seat):
            assert self.hand is not None
            return self.hand.stacks[seat]
        return self.seats[seat].stack

    def is_leaving(self, seat: int) -> bool:
        row = self.seats.get(seat)
        assert self.hand_row is not None
        return row is not None and row.leaving and row.player_id == self.hand_row.player_ids[seat]

    def funded(self) -> int:
        """Seats that would be dealt into a new hand: chips, present and not leaving."""
        return sum(1 for seat in self.seats if self.deals_in(seat))

    def deals_in(self, seat: int) -> bool:
        row = self.seats[seat]
        return row.stack > 0 and not row.leaving and not self.is_away(seat)

    def deal_due(self, pause: timedelta) -> datetime:
        """When the next hand is dealt automatically.

        A pause after the last hand and after the latest arrival, so a third or fourth
        friend who joins a moment after the second is dealt into the first hand too.
        """
        times = [_utc(row.joined_at) for row in self.seats.values()]
        if self.hand_row is not None and self.hand_row.finished_at is not None:
            times.append(_utc(self.hand_row.finished_at))
        return max(times) + pause


def _replay(table: TableRow, hand_row: TableHandRow) -> TableHand:
    hand = TableHand(
        hand_row.start_stacks,
        hand_row.button,
        small_blind=table.small_blind,
        big_blind=table.big_blind,
        deck=hand_row.deck,
    )
    for a in hand_row.actions:
        hand.act(a.seat, a.action, a.amount_to, sequence=a.sequence)
    return hand


def _latest_hand(session: Session, table_id: str) -> TableHandRow | None:
    return session.scalar(
        select(TableHandRow)
        .where(TableHandRow.table_id == table_id)
        .order_by(TableHandRow.number.desc())
        .limit(1)
        .options(selectinload(TableHandRow.actions))
        .execution_options(populate_existing=True)
    )


def _names(session: Session, ids) -> dict[str, str]:
    rows = session.execute(select(PlayerRow.id, PlayerRow.name).where(PlayerRow.id.in_(ids))).all()
    return {player_id: name for player_id, name in rows}


def _load_state(session: Session, table_id: str, now: datetime, away_after: timedelta) -> _State:
    table = session.scalar(
        select(TableRow)
        .where(TableRow.id == table_id)
        .options(selectinload(TableRow.seats))
        .execution_options(populate_existing=True)
    )
    if table is None:
        raise HTTPException(404, "table not found")
    hand_row = _latest_hand(session, table_id)
    ids = {row.player_id for row in table.seats}
    if hand_row is not None:
        ids.update(p for p in hand_row.player_ids if p is not None)
    names = _names(session, ids)
    return _State(
        table=table,
        seats={row.seat: row for row in table.seats},
        hand_row=hand_row,
        hand=None if hand_row is None else _replay(table, hand_row),
        names=names,
        now=now,
        away_after=away_after,
    )


def _last_activity(hand_row: TableHandRow) -> datetime:
    last = hand_row.actions[-1].created_at if hand_row.actions else hand_row.started_at
    return _utc(last)


def _deal(session: Session, state: _State, now: datetime) -> None:
    previous = state.hand_row
    dealt = [s in state.seats and state.deals_in(s) for s in range(MAX_SEATS)]
    stacks = [state.seats[s].stack if dealt[s] else 0 for s in range(MAX_SEATS)]
    session.add(
        TableHandRow(
            table_id=state.table.id,
            number=1 if previous is None else previous.number + 1,
            deck=shuffled_deck(),
            button=next_button(stacks, None if previous is None else previous.button),
            start_stacks=stacks,
            player_ids=[state.seats[s].player_id if dealt[s] else None for s in range(MAX_SEATS)],
            started_at=now,
            actions=[],
        )
    )


def _apply_due(session: Session, state: _State, settings: Settings, now: datetime) -> bool:
    """Do the next due piece of upkeep. True if anything was changed (reload and go again)."""
    hr, hand = state.hand_row, state.hand
    changed = False
    if hr is not None and hand is not None and hr.finished_at is None:
        # 1. Timeouts: a seat that is out of time (or leaving) is checked if that is free,
        #    otherwise folded. Each is stamped when it fell due, so one stale table does not
        #    hand every later seat a fresh clock.
        last = _last_activity(hr)
        while not hand.is_complete:
            seat = hand.actor
            assert seat is not None
            at_once = state.acts_at_once(seat)
            due = last + timedelta(seconds=settings.table_turn_seconds)
            if not at_once and now < due:
                break
            at = max(last, now if at_once else due)
            move = hand.default_action()
            sequence = hand.sequence
            hand.act(seat, move, sequence=sequence)
            hr.actions.append(
                TableActionRow(
                    sequence=sequence,
                    seat=seat,
                    action=move.value,
                    amount_to=None,
                    timed_out=True,
                    created_at=at,
                )
            )
            row = state.seats.get(seat)
            if row is not None and row.player_id == hr.player_ids[seat] and not at_once:
                row.missed_turns += 1  # the player let the clock run out
            last = at
            changed = True
        # 2. Finish a completed hand: whoever sets finished_at first copies the stacks.
        if hand.is_complete:
            claimed = session.execute(
                update(TableHandRow)
                .where(TableHandRow.id == hr.id, TableHandRow.finished_at.is_(None))
                .values(finished_at=now)
            )
            if claimed.rowcount != 1:
                session.rollback()  # somebody else finished it; reload
                return True
            for seat in range(MAX_SEATS):
                player_id = hr.player_ids[seat]
                if player_id is not None and hr.start_stacks[seat] > 0:
                    session.execute(
                        update(TableSeatRow)
                        .where(
                            TableSeatRow.table_id == state.table.id,
                            TableSeatRow.player_id == player_id,
                        )
                        .values(stack=hand.stacks[seat])
                    )
            session.execute(
                delete(TableSeatRow).where(
                    TableSeatRow.table_id == state.table.id, TableSeatRow.leaving.is_(True)
                )
            )
            return True
        return changed
    # 3. Deal: an open table, two players with chips who are still here, and the pause.
    if not state.closed and state.funded() >= 2:
        if now >= state.deal_due(timedelta(seconds=settings.table_next_hand_seconds)):
            _deal(session, state, now)
            return True
    return changed


def _upkeep(session: Session, table_id: str, settings: Settings, now: datetime) -> _State:
    """Apply timeouts, finish a completed hand and deal when due, then return the table."""
    away_after = timedelta(seconds=settings.table_away_seconds)
    for _ in range(_UPKEEP_ROUNDS):
        state = _load_state(session, table_id, now, away_after)
        try:
            if not _apply_due(session, state, settings, now):
                return state
            session.commit()
        except IntegrityError:
            # Another request got there first (same action, same hand number): reload.
            session.rollback()
    session.rollback()
    return _load_state(session, table_id, now, away_after)


# ---------------------------------------------------------------- views


def _view_seat(hr: TableHandRow, player_id: str) -> int | None:
    """The seat to build the hand view from: the player's own, never somebody else's.

    A person who was not in the hand gets a seat that was not dealt in, so the view has no
    private cards in it at all.
    """
    if player_id in hr.player_ids:
        return hr.player_ids.index(player_id)
    return next((s for s in range(MAX_SEATS) if hr.start_stacks[s] == 0), None)


def _hand_view(state: _State, player: PlayerRow, settings: Settings) -> TableHandView | None:
    hr, hand = state.hand_row, state.hand
    if hr is None or hand is None:
        return None
    seat = _view_seat(hr, player.id)
    if seat is None:
        return None
    data = hand.view(seat)
    legal = data["legal"]
    if legal is not None and not {"bet", "raise"} & set(legal["actions"]):
        legal = {**legal, "min_to": None, "max_to": None}  # the engine reports 0 and 0 here
    players: list[TableHandPlayer | None] = []
    for entry in data["players"]:
        owner = hr.player_ids[entry["seat"]]
        players.append(
            None if owner is None else TableHandPlayer(**entry, name=state.names.get(owner, "?"))
        )
    deadline = None
    if state.live and not hand.is_complete:
        deadline = _last_activity(hr) + timedelta(seconds=settings.table_turn_seconds)
    return TableHandView(
        number=hr.number,
        button=data["button"],
        street=data["street"],
        board=data["board"],
        hole=data["hole"],
        pot=data["pot"],
        actor=data["actor"],
        sequence=data["sequence"],
        legal=legal,
        players=players,
        events=data["events"],
        result=data["result"],
        turn_deadline=deadline,
    )


def _table_view(state: _State, player: PlayerRow, settings: Settings) -> TableView:
    table = state.table
    you = next((s for s, row in state.seats.items() if row.player_id == player.id), None)
    seats: list[TableSeatView | None] = [None] * MAX_SEATS
    for s, row in state.seats.items():
        seats[s] = TableSeatView(
            seat=s,
            player_id=row.player_id,
            name=state.names.get(row.player_id, "?"),
            stack=state.stack_of(s),
            leaving=row.leaving,
            away=state.is_away(s),
        )
    idle = not state.live
    open_ = not state.closed
    can_deal = you is not None and open_ and idle and state.funded() >= 2
    can_rebuy = (
        you is not None
        and open_
        and not state.dealt_in_live_hand(you)
        and state.seats[you].stack == 0
        and not state.seats[you].leaving
    )
    next_hand_at = None
    if open_ and idle and state.funded() >= 2:
        next_hand_at = state.deal_due(timedelta(seconds=settings.table_next_hand_seconds))
    return TableView(
        id=table.id,
        code=table.code,
        name=table.name,
        small_blind=table.small_blind,
        big_blind=table.big_blind,
        starting_stack=table.starting_stack,
        turn_seconds=settings.table_turn_seconds,
        you=you,
        host=state.host(),
        closed=state.closed,
        seats=seats,
        hand=_hand_view(state, player, settings),
        next_hand_at=next_hand_at,
        can_deal=can_deal,
        can_rebuy=can_rebuy,
    )


def _respond(session: Session, request: Request, table_id: str, player: PlayerRow) -> TableView:
    """Bring the table up to date and show it to ``player``."""
    settings = _settings(request)
    state = _upkeep(session, table_id, settings, _now())
    return _table_view(state, player, settings)


# ---------------------------------------------------------------- routes

router = APIRouter(tags=["tables"])


def _require_member(session: Session, table_id: str, player: PlayerRow) -> None:
    """404 unless the player sits at the table or was dealt into its latest hand."""
    seated = session.scalar(
        select(TableSeatRow.id).where(
            TableSeatRow.table_id == table_id, TableSeatRow.player_id == player.id
        )
    )
    if seated is not None:
        return
    hand_row = session.scalar(
        select(TableHandRow)
        .where(TableHandRow.table_id == table_id)
        .order_by(TableHandRow.number.desc())
        .limit(1)
    )
    if hand_row is None or player.id not in hand_row.player_ids:
        # Same answer as for a table that does not exist, so table ids cannot be probed.
        raise HTTPException(404, "table not found")


def _touch(session: Session, table_id: str, player: PlayerRow) -> None:
    """Note that the player is still at the table (written at most every few seconds)."""
    now = _now()
    session.execute(
        update(TableSeatRow)
        .where(
            TableSeatRow.table_id == table_id,
            TableSeatRow.player_id == player.id,
            TableSeatRow.last_seen_at.is_(None) | (TableSeatRow.last_seen_at < now - _TOUCH_EVERY),
        )
        .values(last_seen_at=now)
        .execution_options(synchronize_session=False)
    )
    session.commit()


def _require_host(state: _State, player: PlayerRow) -> int:
    seat = _require_seat(state, player)
    if seat != state.host():
        raise HTTPException(403, "only the host can do that")
    return seat


def _require_open(state: _State) -> None:
    if state.closed:
        raise HTTPException(409, "the table is closed")


def _remove_seat(session: Session, state: _State, seat: int) -> None:
    """Free a seat now, or when the hand it is dealt into ends (its turns are played at once)."""
    row = state.seats[seat]
    if state.dealt_in_live_hand(seat):
        session.execute(update(TableSeatRow).where(TableSeatRow.id == row.id).values(leaving=True))
    else:
        session.execute(delete(TableSeatRow).where(TableSeatRow.id == row.id))


def _require_seat(state: _State, player: PlayerRow) -> int:
    for seat, row in state.seats.items():
        if row.player_id == player.id:
            return seat
    raise HTTPException(404, "table not found")


def _table_by_code(session: Session, code: str) -> TableRow:
    table = session.scalar(
        select(TableRow).where(TableRow.code == code).options(selectinload(TableRow.seats))
    )
    if table is None:
        raise HTTPException(404, "table not found")
    return table


@router.post("/tables", response_model=TableView, status_code=201)
def create_table(req: NewTableRequest, me: Me, request: Request, session: Db):
    now = _now()
    table = TableRow(
        id=secrets.token_hex(16),
        code=secrets.token_urlsafe(9),
        name=req.name or f"{me.name}'s table"[:40],
        owner_id=me.id,
        small_blind=SMALL_BLIND,
        big_blind=BIG_BLIND,
        starting_stack=STARTING_STACK,
        created_at=now,
        seats=[
            TableSeatRow(
                seat=0,
                player_id=me.id,
                stack=STARTING_STACK,
                leaving=False,
                joined_at=now,
                last_seen_at=now,
            )
        ],
    )
    session.add(table)
    _commit(session)
    return _respond(session, request, table.id, me)


@router.get("/tables", response_model=list[TableSummary])
def list_tables(me: Me, session: Db):
    mine = session.execute(
        select(TableSeatRow.table_id, TableSeatRow.seat).where(TableSeatRow.player_id == me.id)
    ).all()
    if not mine:
        return []
    ids = [table_id for table_id, _ in mine]
    seat_of = dict(mine)
    counts = dict(
        session.execute(
            select(TableSeatRow.table_id, func.count(TableSeatRow.id))
            .where(TableSeatRow.table_id.in_(ids))
            .group_by(TableSeatRow.table_id)
        ).all()
    )
    tables = session.scalars(
        select(TableRow)
        .where(TableRow.id.in_(ids), TableRow.closed_at.is_(None))
        .order_by(TableRow.created_at.desc())
    ).all()
    return [
        TableSummary(
            id=t.id, code=t.code, name=t.name, players=counts[t.id], your_seat=seat_of[t.id]
        )
        for t in tables
    ]


# The join routes are declared before the ones with {table_id} so "join" is never read as an id.


@router.get("/tables/join/{code}", response_model=TablePreview)
def preview_table(code: str, me: Me, session: Db):
    table = _table_by_code(session, code)
    names = _names(session, [row.player_id for row in table.seats])
    seats: list[str | None] = [None] * MAX_SEATS
    for row in table.seats:
        seats[row.seat] = names.get(row.player_id, "?")
    return TablePreview(code=table.code, name=table.name, seats=seats)


@router.post("/tables/join/{code}", response_model=TableView)
def join_table(code: str, me: Me, request: Request, session: Db):
    table = _table_by_code(session, code)
    if me.id in (table.banned_ids or []):
        raise HTTPException(403, "the host removed you from this table")
    if table.closed_at is not None:
        raise HTTPException(409, "the table is closed")
    table_id = table.id
    for _ in range(MAX_SEATS + 1):
        seats = session.scalars(
            select(TableSeatRow)
            .where(TableSeatRow.table_id == table_id)
            .execution_options(populate_existing=True)
        ).all()
        mine = next((row for row in seats if row.player_id == me.id), None)
        if mine is not None:
            if mine.leaving:  # coming back before the hand they were leaving in ended
                session.execute(
                    update(TableSeatRow).where(TableSeatRow.id == mine.id).values(leaving=False)
                )
                session.commit()
            _touch(session, table_id, me)
            break
        taken = {row.seat for row in seats}
        free = [s for s in range(MAX_SEATS) if s not in taken]
        if not free:
            raise HTTPException(409, "the table is full")
        now = _now()
        stack = session.scalar(select(TableRow.starting_stack).where(TableRow.id == table_id))
        session.add(
            TableSeatRow(
                table_id=table_id,
                seat=free[0],
                player_id=me.id,
                stack=stack,
                leaving=False,
                joined_at=now,
                last_seen_at=now,
            )
        )
        try:
            session.commit()
        except IntegrityError:
            session.rollback()  # somebody took that seat first: look again
            continue
        break
    else:
        raise HTTPException(409, "the table is full")
    return _respond(session, request, table_id, me)


@router.get("/tables/{table_id}", response_model=TableView)
def get_table(table_id: str, me: Me, request: Request, session: Db):
    _require_member(session, table_id, me)
    _touch(session, table_id, me)
    return _respond(session, request, table_id, me)


@router.post("/tables/{table_id}/actions", response_model=TableView)
def post_action(table_id: str, req: TableActionRequest, me: Me, request: Request, session: Db):
    _require_member(session, table_id, me)
    _touch(session, table_id, me)
    settings = _settings(request)
    state = _upkeep(session, table_id, settings, _now())
    hr, hand = state.hand_row, state.hand
    if hr is None or hand is None or req.hand_number != hr.number:
        raise StaleAction("that hand is not the current one")
    if not state.live:
        raise StaleAction("that hand is over")
    if me.id not in hr.player_ids:
        raise IllegalAction("you are not in this hand")
    seat = hr.player_ids.index(me.id)
    hand.act(seat, req.action, req.to, sequence=req.sequence)
    session.add(
        TableActionRow(
            hand_id=hr.id,
            sequence=req.sequence,
            seat=seat,
            action=req.action,
            amount_to=req.to,
            timed_out=False,
            created_at=_now(),
        )
    )
    session.execute(
        update(TableSeatRow)
        .where(TableSeatRow.table_id == table_id, TableSeatRow.player_id == me.id)
        .values(missed_turns=0)
    )
    _commit(session)
    return _respond(session, request, table_id, me)


@router.post("/tables/{table_id}/hands", response_model=TableView)
def deal_hand(table_id: str, req: DealRequest, me: Me, request: Request, session: Db):
    _require_member(session, table_id, me)
    _touch(session, table_id, me)
    state = _upkeep(session, table_id, _settings(request), _now())
    _require_seat(state, me)
    _require_open(state)
    latest = 0 if state.hand_row is None else state.hand_row.number
    if req.hand_number != latest:
        raise StaleAction("the next hand has already been dealt")
    if state.live:
        raise HTTPException(409, "the hand is still being played")
    if state.funded() < 2:
        raise HTTPException(409, "at least two players who are here need chips to deal")
    _deal(session, state, _now())
    _commit(session)
    return _respond(session, request, table_id, me)


@router.post("/tables/{table_id}/rebuy", response_model=TableView)
def rebuy(table_id: str, me: Me, request: Request, session: Db):
    _require_member(session, table_id, me)
    _touch(session, table_id, me)
    state = _upkeep(session, table_id, _settings(request), _now())
    seat = _require_seat(state, me)
    _require_open(state)
    row = state.seats[seat]
    if state.dealt_in_live_hand(seat):
        raise HTTPException(409, "wait until the hand is over")
    if row.stack != 0:
        raise HTTPException(409, "you still have chips")
    done = session.execute(
        update(TableSeatRow)
        .where(TableSeatRow.id == row.id, TableSeatRow.stack == 0)
        .values(stack=state.table.starting_stack)
    )
    session.commit()
    if done.rowcount != 1:
        raise StaleAction("your chips changed while this request was running")
    return _respond(session, request, table_id, me)


@router.post("/tables/{table_id}/leave", status_code=204, response_class=Response)
def leave_table(table_id: str, me: Me, request: Request, session: Db):
    _require_member(session, table_id, me)
    settings = _settings(request)
    state = _upkeep(session, table_id, settings, _now())
    seat = _require_seat(state, me)
    _remove_seat(session, state, seat)
    session.commit()
    _upkeep(session, table_id, settings, _now())
    return Response(status_code=204)


@router.post("/tables/{table_id}/back", response_model=TableView)
def come_back(table_id: str, me: Me, request: Request, session: Db):
    """Stop sitting out after missed turns: be dealt into the next hand again."""
    _require_member(session, table_id, me)
    _touch(session, table_id, me)
    state = _upkeep(session, table_id, _settings(request), _now())
    seat = _require_seat(state, me)
    session.execute(
        update(TableSeatRow).where(TableSeatRow.id == state.seats[seat].id).values(missed_turns=0)
    )
    session.commit()
    return _respond(session, request, table_id, me)


@router.post("/tables/{table_id}/kick", response_model=TableView)
def kick_player(table_id: str, req: KickRequest, me: Me, request: Request, session: Db):
    """The host removes a player. They cannot join again with the invite."""
    _require_member(session, table_id, me)
    _touch(session, table_id, me)
    state = _upkeep(session, table_id, _settings(request), _now())
    host = _require_host(state, me)
    if req.seat == host:
        raise HTTPException(409, "the host cannot remove themselves; leave the table instead")
    if req.seat not in state.seats:
        raise HTTPException(404, "nobody sits there")
    target = state.seats[req.seat].player_id
    banned = list(state.table.banned_ids or [])
    if target not in banned:
        state.table.banned_ids = [*banned, target]
    _remove_seat(session, state, req.seat)
    session.commit()
    return _respond(session, request, table_id, me)


@router.post("/tables/{table_id}/close", response_model=TableView)
def close_table(table_id: str, me: Me, request: Request, session: Db):
    """The host ends the game: the hand in play is finished at once and no more are dealt."""
    _require_member(session, table_id, me)
    state = _upkeep(session, table_id, _settings(request), _now())
    _require_host(state, me)
    if not state.closed:
        session.execute(
            update(TableRow)
            .where(TableRow.id == table_id, TableRow.closed_at.is_(None))
            .values(closed_at=_now())
        )
        session.commit()
    return _respond(session, request, table_id, me)
