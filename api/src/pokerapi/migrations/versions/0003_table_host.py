"""Let the host close a table and remove players; track who is still at the table.

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tables", sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "tables", sa.Column("banned_ids", sa.JSON, nullable=False, server_default=sa.text("'[]'"))
    )
    op.add_column(
        "table_seats", sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "table_seats",
        sa.Column("missed_turns", sa.Integer, nullable=False, server_default=sa.text("0")),
    )


def downgrade() -> None:
    with op.batch_alter_table("table_seats") as batch:
        batch.drop_column("missed_turns")
        batch.drop_column("last_seen_at")
    with op.batch_alter_table("tables") as batch:
        batch.drop_column("banned_ids")
        batch.drop_column("closed_at")
