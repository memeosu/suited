"""Store the knowledge corpus for retrieval: chunks with their embeddings, and corpus metadata.

PostgreSQL gets the pgvector extension, a vector(256) column and an HNSW index for cosine
distance. Other databases keep the embedding as a JSON list with a plain index on it, so the
schema has the same shape everywhere. Downgrading drops the two tables and leaves the extension
installed, because other tables may use it.

Revision ID: 0005
Revises: 0004
"""

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

DIMENSIONS = 256


def upgrade() -> None:
    is_postgres = op.get_bind().dialect.name == "postgresql"
    if is_postgres:
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    embedding = Vector(DIMENSIONS) if is_postgres else sa.JSON()

    op.create_table(
        "doc_chunks",
        sa.Column("chunk_id", sa.String(255), primary_key=True),
        sa.Column("doc_id", sa.String(255), nullable=False),
        sa.Column("doc_title", sa.Text, nullable=False),
        sa.Column("section", sa.Text, nullable=False),
        sa.Column("url", sa.Text, nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("embedding", embedding, nullable=False),
    )
    if is_postgres:
        op.execute(
            "CREATE INDEX ix_doc_chunks_embedding ON doc_chunks "
            "USING hnsw (embedding vector_cosine_ops)"
        )
    else:
        op.create_index("ix_doc_chunks_embedding", "doc_chunks", ["embedding"])

    op.create_table(
        "rag_meta",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("value", sa.String(255), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("rag_meta")
    op.drop_table("doc_chunks")
