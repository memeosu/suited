"""Create games, hands and actions.

Revision ID: 0001
Revises:
"""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "games",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("style", sa.String(16), nullable=False),
        sa.Column("starting_stack", sa.Integer, nullable=False),
        sa.Column("small_blind", sa.Integer, nullable=False),
        sa.Column("big_blind", sa.Integer, nullable=False),
        sa.Column("first_button", sa.Integer, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "hands",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "game_id", sa.String(32), sa.ForeignKey("games.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("number", sa.Integer, nullable=False),
        sa.Column("deck", sa.JSON, nullable=False),
        sa.UniqueConstraint("game_id", "number", name="uq_hands_game_number"),
    )
    op.create_table(
        "actions",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "hand_id", sa.Integer, sa.ForeignKey("hands.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("sequence", sa.Integer, nullable=False),
        sa.Column("seat", sa.Integer, nullable=False),
        sa.Column("action", sa.String(8), nullable=False),
        sa.Column("amount_to", sa.Integer, nullable=True),
        sa.UniqueConstraint("hand_id", "sequence", name="uq_actions_hand_sequence"),
    )


def downgrade() -> None:
    op.drop_table("actions")
    op.drop_table("hands")
    op.drop_table("games")
