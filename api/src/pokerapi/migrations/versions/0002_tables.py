"""Create players and private tables.

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "players",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("name", sa.String(24), nullable=False),
        sa.Column("telegram_id", sa.BigInteger, nullable=True, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "tables",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("code", sa.String(16), nullable=False, unique=True),
        sa.Column("name", sa.String(40), nullable=False),
        sa.Column("owner_id", sa.String(32), sa.ForeignKey("players.id"), nullable=False),
        sa.Column("small_blind", sa.Integer, nullable=False),
        sa.Column("big_blind", sa.Integer, nullable=False),
        sa.Column("starting_stack", sa.Integer, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "table_seats",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "table_id",
            sa.String(32),
            sa.ForeignKey("tables.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("seat", sa.Integer, nullable=False),
        sa.Column("player_id", sa.String(32), sa.ForeignKey("players.id"), nullable=False),
        sa.Column("stack", sa.Integer, nullable=False),
        sa.Column("leaving", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("table_id", "seat", name="uq_table_seats_table_seat"),
        sa.UniqueConstraint("table_id", "player_id", name="uq_table_seats_table_player"),
    )
    op.create_index("ix_table_seats_player_id", "table_seats", ["player_id"])
    op.create_table(
        "table_hands",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "table_id",
            sa.String(32),
            sa.ForeignKey("tables.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("number", sa.Integer, nullable=False),
        sa.Column("deck", sa.JSON, nullable=False),
        sa.Column("button", sa.Integer, nullable=False),
        sa.Column("start_stacks", sa.JSON, nullable=False),
        sa.Column("player_ids", sa.JSON, nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("table_id", "number", name="uq_table_hands_table_number"),
    )
    op.create_table(
        "table_actions",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "hand_id",
            sa.Integer,
            sa.ForeignKey("table_hands.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("sequence", sa.Integer, nullable=False),
        sa.Column("seat", sa.Integer, nullable=False),
        sa.Column("action", sa.String(8), nullable=False),
        sa.Column("amount_to", sa.Integer, nullable=True),
        sa.Column("timed_out", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("hand_id", "sequence", name="uq_table_actions_hand_sequence"),
    )


def downgrade() -> None:
    op.drop_table("table_actions")
    op.drop_table("table_hands")
    op.drop_index("ix_table_seats_player_id", table_name="table_seats")
    op.drop_table("table_seats")
    op.drop_table("tables")
    op.drop_table("players")
