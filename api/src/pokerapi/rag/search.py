"""Hybrid search over the chunks: BM25 on the words, cosine on the static embeddings, fused.

``Retriever.search`` ranks with one of three methods. ``hybrid`` takes the top 20 from BM25 and
from the vectors and fuses them by reciprocal rank: the score is
``w/(60 + bm25_rank) + 1/(60 + vector_rank)``, where w is ``bm25_weight`` (ties by chunk_id). An
optional reranker then reorders the top 10. A reranker that fails keeps the fused order. The
vector side is a ``PgVectorBackend`` on PostgreSQL, and a ``NumpyBackend`` (in memory, no
database) everywhere else.
"""

from __future__ import annotations

import logging
import math
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Protocol

import numpy as np
from sqlalchemy import select
from sqlalchemy.engine import Engine

from .bundle import DATA_DIR, Bundle, load_bundle
from .chunking import Chunk
from .embed import StaticEmbedder, get_embedder

log = logging.getLogger("pokerapi.rag")

METHODS = ("hybrid", "bm25", "vector")
RRF_K = 60
# The weight of the BM25 ranking in the hybrid fusion (the vector ranking has weight 1). 1 is
# plain reciprocal rank fusion. Compare other weights with ``evals.retrieval.run --bm25-weight``.
BM25_WEIGHT = 2.0
FUSION_DEPTH = 20
RERANK_POOL = 10
K1 = 1.2
B = 0.75

# Common English words that carry no meaning for a search. "not", "no" and "all" are kept on
# purpose: "does not reopen" is the whole question, and "all in" should find "all-in".
STOP_WORDS = frozenset(
    """
    a about am an and any are as at be been but by can could did do does doing done for from
    had has have how i if in into is it its just me my of on or our so some such than that the
    their them then there these they this those to too was we were what when where which while
    who why will with would you your
    """.split()
)

_TOKEN = re.compile(r"[^\W_]+(?:-[^\W_]+)*")


def tokenize(text: str) -> list[str]:
    """Lower-case runs of letters and digits. A hyphenated word such as "all-in" or "3-bet" is
    one token, and its parts are tokens too. Stop words are dropped."""
    tokens: list[str] = []
    for match in _TOKEN.finditer(text.lower()):
        word = match.group(0)
        if "-" in word:
            tokens.append(word)
            tokens.extend(part for part in word.split("-") if part not in STOP_WORDS)
        elif word not in STOP_WORDS:
            tokens.append(word)
    return tokens


@dataclass(frozen=True)
class Hit:
    chunk: Chunk
    score: float  # BM25 for "bm25", cosine for "vector", fused score for "hybrid"
    bm25_rank: int | None  # 1 is best; None when BM25 did not rank this chunk
    vector_rank: int | None


class Reranker(Protocol):
    def score(self, query: str, passages: Sequence[str]) -> list[int]: ...


class BM25Index:
    """Okapi BM25 with k1=1.2 and b=0.75, over the chunks' indexed text."""

    def __init__(self, ids: Sequence[str], texts: Sequence[str], k1: float = K1, b: float = B):
        self._k1, self._b = k1, b
        self._ids = list(ids)
        self._lengths: list[int] = []
        self._postings: dict[str, list[tuple[int, int]]] = defaultdict(list)
        for index, text in enumerate(texts):
            counts = Counter(tokenize(text))
            self._lengths.append(sum(counts.values()))
            for term, tf in counts.items():
                self._postings[term].append((index, tf))
        self._count = len(self._ids)
        self._avg = (sum(self._lengths) / self._count) if self._count else 0.0

    def search(self, query: str, k: int) -> list[tuple[str, float]]:
        scores: dict[int, float] = defaultdict(float)
        for term in set(tokenize(query)):
            postings = self._postings.get(term)
            if not postings:
                continue
            df = len(postings)
            idf = math.log(1.0 + (self._count - df + 0.5) / (df + 0.5))
            for index, tf in postings:
                norm = tf + self._k1 * (1 - self._b + self._b * self._lengths[index] / self._avg)
                scores[index] += idf * tf * (self._k1 + 1) / norm
        ranked = sorted(scores.items(), key=lambda item: (-item[1], self._ids[item[0]]))
        return [(self._ids[index], score) for index, score in ranked[:k] if score > 0]


class NumpyBackend:
    """Vectors held in memory. Rows are unit length, so a dot product is the cosine."""

    def __init__(self, matrix: np.ndarray, chunk_ids: Sequence[str]) -> None:
        matrix = np.asarray(matrix, dtype=np.float32)
        if matrix.ndim != 2 or matrix.shape[0] != len(chunk_ids):
            raise ValueError("the matrix needs one row per chunk id")
        self._matrix = matrix
        self._ids = list(chunk_ids)

    @classmethod
    def from_chunks(cls, chunks: Sequence[Chunk], embedder: StaticEmbedder) -> NumpyBackend:
        matrix = embedder.encode([c.indexed_text for c in chunks])
        return cls(matrix, [c.chunk_id for c in chunks])

    def search(self, vector: np.ndarray, k: int) -> list[tuple[str, float]]:
        sims = self._matrix @ vector
        order = sorted(range(len(self._ids)), key=lambda i: (-float(sims[i]), self._ids[i]))
        return [(self._ids[i], float(sims[i])) for i in order[:k]]


class PgVectorBackend:
    """The ``doc_chunks`` table on PostgreSQL, ordered by pgvector's cosine distance."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def search(self, vector: np.ndarray, k: int) -> list[tuple[str, float]]:
        from ..db import DocChunkRow

        distance = DocChunkRow.embedding.cosine_distance(vector.tolist())
        stmt = select(DocChunkRow.chunk_id, distance.label("distance")).order_by(distance).limit(k)
        with self._engine.connect() as conn:
            rows = conn.execute(stmt).all()
        return [(row.chunk_id, 1.0 - float(row.distance)) for row in rows]


_bundle_matrices: dict[str, np.ndarray] = {}


def _bundle_matrix(bundle: Bundle, embedder: StaticEmbedder) -> np.ndarray:
    """Embeddings of the bundled chunks, computed once per bundle hash and kept."""
    matrix = _bundle_matrices.get(bundle.hash)
    if matrix is None:
        matrix = embedder.encode([c.indexed_text for c in bundle.chunks])
        _bundle_matrices[bundle.hash] = matrix
    return matrix


class Retriever:
    def __init__(
        self,
        chunks: Iterable[Chunk],
        backend: NumpyBackend | PgVectorBackend,
        embedder: StaticEmbedder | None = None,
    ) -> None:
        self._chunks: dict[str, Chunk] = {}
        for chunk in chunks:
            if chunk.chunk_id in self._chunks:
                raise ValueError(f"chunk ids must be unique: {chunk.chunk_id}")
            self._chunks[chunk.chunk_id] = chunk
        ordered = sorted(self._chunks.values(), key=lambda c: c.chunk_id)
        self._bm25 = BM25Index([c.chunk_id for c in ordered], [c.indexed_text for c in ordered])
        self._backend = backend
        self._embedder = embedder or get_embedder()

    @property
    def chunks(self) -> list[Chunk]:
        return sorted(self._chunks.values(), key=lambda c: c.chunk_id)

    def chunk(self, chunk_id: str) -> Chunk | None:
        """The chunk with this id, or None when the corpus does not have it."""
        return self._chunks.get(chunk_id)

    @classmethod
    def from_chunks(
        cls, chunks: Sequence[Chunk], embedder: StaticEmbedder | None = None
    ) -> Retriever:
        """An in-memory retriever over any chunks, such as a test corpus."""
        embedder = embedder or get_embedder()
        return cls(chunks, NumpyBackend.from_chunks(chunks, embedder), embedder)

    @classmethod
    def from_bundle(
        cls,
        *,
        backend: PgVectorBackend | None = None,
        data_dir=DATA_DIR,
        embedder: StaticEmbedder | None = None,
    ) -> Retriever:
        """A retriever over the bundled corpus. Without a backend it needs no database."""
        bundle: Bundle = load_bundle(data_dir)
        embedder = embedder or get_embedder()
        if backend is None:
            matrix = _bundle_matrix(bundle, embedder)
            backend = NumpyBackend(matrix, [c.chunk_id for c in bundle.chunks])
        return cls(bundle.chunks, backend, embedder)

    def search(
        self,
        query: str,
        k: int = 5,
        method: str = "hybrid",
        reranker: Reranker | None = None,
        bm25_weight: float = BM25_WEIGHT,
    ) -> list[Hit]:
        if method not in METHODS:
            raise ValueError(f"method must be one of {', '.join(METHODS)}, got {method!r}")
        if k < 1:
            raise ValueError("k must be at least 1")
        if not 0.0 <= bm25_weight <= 10.0:
            raise ValueError("bm25_weight must be between 0 and 10")
        depth = max(k, FUSION_DEPTH)
        bm25 = self._bm25.search(query, depth) if method != "vector" else []
        vector = self._vector_search(query, depth) if method != "bm25" else []
        bm25_ranks = {cid: rank for rank, (cid, _) in enumerate(bm25, start=1)}
        vector_ranks = {cid: rank for rank, (cid, _) in enumerate(vector, start=1)}

        hits: list[Hit] = []
        if method == "hybrid":
            fused: dict[str, float] = {}
            for ranks, weight in ((bm25_ranks, bm25_weight), (vector_ranks, 1.0)):
                for cid, rank in ranks.items():
                    fused[cid] = fused.get(cid, 0.0) + weight / (RRF_K + rank)
            ordered = sorted(fused.items(), key=lambda item: (-item[1], item[0]))
            for cid, score in ordered:
                hits.append(self._hit(cid, score, bm25_ranks, vector_ranks))
        else:
            scored = bm25 if method == "bm25" else vector
            for cid, score in scored:
                hits.append(self._hit(cid, score, bm25_ranks, vector_ranks))
        hits = [h for h in hits if h is not None]

        if reranker is not None and len(hits) > 1:
            hits = self._rerank(query, hits, reranker)
        return hits[:k]

    def _hit(
        self,
        cid: str,
        score: float,
        bm25_ranks: dict[str, int],
        vector_ranks: dict[str, int],
    ) -> Hit | None:
        chunk = self._chunks.get(cid)
        if chunk is None:  # a row the bundle does not have (for example, a stale database)
            return None
        return Hit(chunk, score, bm25_ranks.get(cid), vector_ranks.get(cid))

    def _vector_search(self, query: str, depth: int) -> list[tuple[str, float]]:
        vector = self._embedder.encode([query])[0]
        if not vector.any():  # no word the model knows: nothing to compare
            return []
        return self._backend.search(vector, depth)

    def _rerank(self, query: str, hits: list[Hit], reranker: Reranker) -> list[Hit]:
        head = hits[:RERANK_POOL]
        try:
            scores = reranker.score(query, [h.chunk.indexed_text for h in head])
            if len(scores) != len(head):
                raise ValueError("the reranker returned the wrong number of scores")
        except Exception as exc:
            # Keep the fused order. Log the class only: a model error can echo the request.
            log.warning("reranker failed, keeping the fused order: %s", type(exc).__name__)
            return hits
        order = sorted(range(len(head)), key=lambda i: (-scores[i], i))
        return [head[i] for i in order] + hits[RERANK_POOL:]


SOURCE_CHARS = 2000


class ChunkSource(Protocol):
    def chunk(self, chunk_id: str) -> Chunk | None: ...


def source_text(source: ChunkSource, chunk_id: str) -> str:
    """The passage a citation points to, as the coach is shown it: the chunk's text, then the text
    of the next chunk of the same document and section when there is one, capped at 2000 chars.

    The chunking gives the n-th piece of one section the id ``<prefix>--<n>``, so the next piece
    is found by id. The search results, the citation verifier and the citation judge all read this
    text, so each of them sees what the model saw. KeyError for a chunk the source does not have.
    """
    chunk = source.chunk(chunk_id)
    if chunk is None:
        raise KeyError(chunk_id)
    text = chunk.text
    prefix, sep, number = chunk_id.rpartition("--")
    if sep and number.isdigit():
        following = source.chunk(f"{prefix}--{int(number) + 1}")
        if (
            following is not None
            and following.doc_id == chunk.doc_id
            and following.section == chunk.section
        ):
            text = f"{text}\n\n{following.text}"
    return text[:SOURCE_CHARS]
