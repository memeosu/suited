"""Record coach questions for quotas, the daily budget and history; note the game's address.

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "coach_questions",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column(
            "game_id", sa.String(32), sa.ForeignKey("games.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("hand_number", sa.Integer, nullable=False),
        sa.Column("ip_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("question", sa.String(500), nullable=False),
        sa.Column("answer", sa.Text, nullable=True),
        sa.Column("model", sa.String(64), nullable=False),
        sa.Column("input_tokens", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.Column("output_tokens", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.Column("cache_hit_tokens", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.Column("cost_usd", sa.Float, nullable=False, server_default=sa.text("0")),
    )
    op.create_index("ix_coach_questions_game_hand", "coach_questions", ["game_id", "hand_number"])
    op.create_index("ix_coach_questions_created_at", "coach_questions", ["created_at"])
    op.create_index("ix_coach_questions_ip_created", "coach_questions", ["ip_hash", "created_at"])

    with op.batch_alter_table("games") as batch:
        batch.add_column(sa.Column("ip_hash", sa.String(64), nullable=True))
    op.create_index("ix_games_ip_hash_created", "games", ["ip_hash", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_games_ip_hash_created", table_name="games")
    with op.batch_alter_table("games") as batch:
        batch.drop_column("ip_hash")

    op.drop_index("ix_coach_questions_ip_created", table_name="coach_questions")
    op.drop_index("ix_coach_questions_created_at", table_name="coach_questions")
    op.drop_index("ix_coach_questions_game_hand", table_name="coach_questions")
    op.drop_table("coach_questions")
