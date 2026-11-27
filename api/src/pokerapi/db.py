"""Database tables and connection helpers.

A game is stored as its settings, each hand's shuffled deck and every action in order. The
current state is rebuilt by replaying them through ``pokerengine``, so the rules live in one
place and there is no saved snapshot that could disagree with the history.

The unique constraints are what stop two requests arriving together from both being applied:
only one row can exist for a given (hand, sequence) or (game, hand number).
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import (
    JSON,
    DateTime,
    Engine,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    create_engine,
    event,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

MIGRATIONS = Path(__file__).parent / "migrations"


class Base(DeclarativeBase):
    pass


class GameRow(Base):
    __tablename__ = "games"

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


def upgrade(engine: Engine) -> None:
    """Apply any migrations the database does not have yet."""
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
