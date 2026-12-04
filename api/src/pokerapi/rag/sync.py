"""Keep the ``doc_chunks`` table equal to the bundled corpus.

At start-up the table is rewritten only when ``rag_meta.corpus_hash`` differs from the bundle's
hash. The rewrite is one transaction, so a reader never sees a half-written corpus. On
PostgreSQL an advisory lock serialises start-ups that race each other.
"""

from __future__ import annotations

from sqlalchemy import delete, insert, select, text
from sqlalchemy.engine import Engine

from ..db import DocChunkRow, RagMetaRow
from .bundle import Bundle, load_bundle
from .embed import StaticEmbedder, get_embedder

HASH_KEY = "corpus_hash"
_SYNC_LOCK = 724_300_001


def sync_corpus(engine: Engine, bundle: Bundle, embedder: StaticEmbedder) -> bool:
    """Make the database hold ``bundle``. Returns True when the rows were rewritten."""
    with engine.begin() as conn:
        if conn.dialect.name == "postgresql":
            conn.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _SYNC_LOCK})
        current = conn.execute(
            select(RagMetaRow.value).where(RagMetaRow.key == HASH_KEY)
        ).scalar_one_or_none()
        if current == bundle.hash:
            return False
        vectors = embedder.encode([c.indexed_text for c in bundle.chunks])
        conn.execute(delete(DocChunkRow.__table__))
        if bundle.chunks:
            conn.execute(
                insert(DocChunkRow.__table__),
                [
                    {
                        "chunk_id": c.chunk_id,
                        "doc_id": c.doc_id,
                        "doc_title": c.doc_title,
                        "section": c.section,
                        "url": c.url,
                        "kind": c.kind,
                        "text": c.text,
                        "embedding": vectors[i].tolist(),
                    }
                    for i, c in enumerate(bundle.chunks)
                ],
            )
        conn.execute(delete(RagMetaRow.__table__).where(RagMetaRow.key == HASH_KEY))
        conn.execute(insert(RagMetaRow.__table__).values(key=HASH_KEY, value=bundle.hash))
    return True


def sync_bundle(engine: Engine) -> bool:
    """Sync the database with the bundle that ships with the package."""
    return sync_corpus(engine, load_bundle(), get_embedder())
