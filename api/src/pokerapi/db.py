"""Database tables and connection helpers.

A game is stored as its settings, each hand's shuffled deck and every action in order. The
current state is rebuilt by replaying them through ``pokerengine``, so the rules live in one
place and there is no saved snapshot that could disagree with the history.

The unique constraints are what stop two requests arriving together from both being applied:
only one row can exist for a given (hand, sequence) or (game, hand number).

Private tables work the same way: a table stores its current hand's deck, starting stacks and
actions, and the hand is rebuilt by replaying them.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from alembic import command
from alembic.config import Config
from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    Engine,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    event,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from .rag.embed import DIMENSIONS

MIGRATIONS = Path(__file__).parent / "migrations"


class Base(DeclarativeBase):
    pass


class GameRow(Base):
    __tablename__ = "games"
    __table_args__ = (Index("ix_games_ip_hash_created", "ip_hash", "created_at"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    # SHA-256 of the player's secret token; the token itself is never stored.
    token_hash: Mapped[str] = mapped_column(String(64))
    style: Mapped[str] = mapped_column(String(16))
    starting_stack: Mapped[int] = mapped_column(Integer)
    small_blind: Mapped[int] = mapped_column(Integer)
    big_blind: Mapped[int] = mapped_column(Integer)
    first_button: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    # The address the game was created from, hashed. Old games have none.
    ip_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)

    hands: Mapped[list[HandRow]] = relationship(order_by="HandRow.number")


class HandRow(Base):
    __tablename__ = "hands"
    __table_args__ = (UniqueConstraint("game_id", "number", name="uq_hands_game_number"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    game_id: Mapped[str] = mapped_column(ForeignKey("games.id", ondelete="CASCADE"))
    number: Mapped[int] = mapped_column(Integer)
    # Contains both players' cards: never send this column to a client.
    deck: Mapped[list[int]] = mapped_column(JSON)

    actions: Mapped[list[ActionRow]] = relationship(order_by="ActionRow.sequence")


class ActionRow(Base):
    __tablename__ = "actions"
    __table_args__ = (UniqueConstraint("hand_id", "sequence", name="uq_actions_hand_sequence"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    hand_id: Mapped[int] = mapped_column(ForeignKey("hands.id", ondelete="CASCADE"))
    sequence: Mapped[int] = mapped_column(Integer)  # the step the action was applied to
    seat: Mapped[int] = mapped_column(Integer)
    action: Mapped[str] = mapped_column(String(8))
    amount_to: Mapped[int | None] = mapped_column(Integer, nullable=True)


class CoachQuestionRow(Base):
    """One question to the hand coach, kept for its quotas, its budget and its history.

    A row is written as "pending" before the model is called, so requests that arrive together
    count each other. Every row counts toward the quotas, whatever its status.
    """

    __tablename__ = "coach_questions"
    __table_args__ = (
        Index("ix_coach_questions_game_hand", "game_id", "hand_number"),
        Index("ix_coach_questions_created_at", "created_at"),
        Index("ix_coach_questions_ip_created", "ip_hash", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    game_id: Mapped[str] = mapped_column(ForeignKey("games.id", ondelete="CASCADE"))
    hand_number: Mapped[int] = mapped_column(Integer)
    ip_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    # "pending", "answered", "refused", "deadline" or "error"
    status: Mapped[str] = mapped_column(String(16))
    question: Mapped[str] = mapped_column(String(500))
    answer: Mapped[str | None] = mapped_column(Text, nullable=True)
    model: Mapped[str] = mapped_column(String(64))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    output_tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    cache_hit_tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Estimated at peak prices; see coach/pricing.py.
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")


class DocChunkRow(Base):
    """One retrievable passage of the knowledge corpus. Rows are rewritten when the bundle changes.

    The embedding is a pgvector column on PostgreSQL and a JSON list elsewhere.
    """

    __tablename__ = "doc_chunks"
    # An HNSW index for cosine distance on PostgreSQL; a plain index elsewhere.
    __table_args__ = (
        Index(
            "ix_doc_chunks_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    chunk_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    doc_id: Mapped[str] = mapped_column(String(255))
    doc_title: Mapped[str] = mapped_column(Text)
    section: Mapped[str] = mapped_column(Text)
    url: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(32))
    text: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(
        Vector(DIMENSIONS).with_variant(JSON(), "sqlite")
    )


class RagMetaRow(Base):
    """Key/value facts about the loaded corpus, such as the hash of the bundle it came from."""

    __tablename__ = "rag_meta"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(String(255))


class PlayerRow(Base):
    """A person who plays at private tables: a browser guest or a Telegram user."""

    __tablename__ = "players"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    # SHA-256 of the player's secret token; the token itself is never stored.
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(24))
    telegram_id: Mapped[int | None] = mapped_column(BigInteger, unique=True, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )


class TableRow(Base):
    __tablename__ = "tables"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    code: Mapped[str] = mapped_column(String(16), unique=True)  # the invite code
    name: Mapped[str] = mapped_column(String(40))
    owner_id: Mapped[str] = mapped_column(ForeignKey("players.id"))
    small_blind: Mapped[int] = mapped_column(Integer)
    big_blind: Mapped[int] = mapped_column(Integer)
    starting_stack: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    # Set when the host closes the table: no more hands, nobody new can join.
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Players the host removed; they cannot join again.
    banned_ids: Mapped[list[str]] = mapped_column(JSON, default=list)

    seats: Mapped[list[TableSeatRow]] = relationship(order_by="TableSeatRow.seat")


class TableSeatRow(Base):
    __tablename__ = "table_seats"
    __table_args__ = (
        UniqueConstraint("table_id", "seat", name="uq_table_seats_table_seat"),
        UniqueConstraint("table_id", "player_id", name="uq_table_seats_table_player"),
        Index("ix_table_seats_player_id", "player_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    table_id: Mapped[str] = mapped_column(ForeignKey("tables.id", ondelete="CASCADE"))
    seat: Mapped[int] = mapped_column(Integer)
    player_id: Mapped[str] = mapped_column(ForeignKey("players.id"))
    # Chips between hands; during a hand the live stacks come from the replayed hand.
    stack: Mapped[int] = mapped_column(Integer)
    leaving: Mapped[bool] = mapped_column(Boolean, default=False)
    joined_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    # The player's last request to the table; long silence means they have gone.
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Turns in a row the timer played for them; reset when they act or come back.
    missed_turns: Mapped[int] = mapped_column(Integer, default=0)


class TableHandRow(Base):
    __tablename__ = "table_hands"
    __table_args__ = (UniqueConstraint("table_id", "number", name="uq_table_hands_table_number"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    table_id: Mapped[str] = mapped_column(ForeignKey("tables.id", ondelete="CASCADE"))
    number: Mapped[int] = mapped_column(Integer)
    # Contains every player's cards: never send this column to a client.
    deck: Mapped[list[int]] = mapped_column(JSON)
    button: Mapped[int] = mapped_column(Integer)
    start_stacks: Mapped[list[int]] = mapped_column(JSON)  # per seat, 0 for empty
    player_ids: Mapped[list[str | None]] = mapped_column(JSON)  # per seat, null for empty
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    actions: Mapped[list[TableActionRow]] = relationship(order_by="TableActionRow.sequence")


class TableActionRow(Base):
    __tablename__ = "table_actions"
    __table_args__ = (
        UniqueConstraint("hand_id", "sequence", name="uq_table_actions_hand_sequence"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    hand_id: Mapped[int] = mapped_column(ForeignKey("table_hands.id", ondelete="CASCADE"))
    sequence: Mapped[int] = mapped_column(Integer)
    seat: Mapped[int] = mapped_column(Integer)
    action: Mapped[str] = mapped_column(String(8))
    amount_to: Mapped[int | None] = mapped_column(Integer, nullable=True)
    timed_out: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )


def normalise_url(url: str) -> str:
    """Hosts hand out ``postgres://`` URLs; SQLAlchemy needs the driver named."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


def make_engine(url: str) -> Engine:
    engine = create_engine(normalise_url(url), pool_pre_ping=True)
    if engine.dialect.name == "sqlite":

        @event.listens_for(engine, "connect")
        def _foreign_keys(connection, _record):
            connection.execute("PRAGMA foreign_keys=ON")

    return engine


# Any fixed number; rag/sync.py uses its own for the corpus.
_MIGRATE_LOCK = 724_300_002


def upgrade(engine: Engine) -> None:
    """Apply any migrations the database does not have yet.

    On PostgreSQL an advisory lock makes copies of the API that start together (several
    replicas, or a rolling update) migrate one at a time: the first applies the migrations, the
    rest wait, then find nothing left to do.
    """
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS))
    with engine.begin() as connection:
        if connection.dialect.name == "postgresql":
            connection.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _MIGRATE_LOCK})
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
