"""Pure retrieval metrics. A chunk is a hit for a question when its chunk_id equals one of the
question's labels or starts with the label followed by "--".

A label is a document slug plus a section anchor (``docs-knowledge-rules-side-pots--odd-chips``),
so it matches every chunk of that section, or a bare document slug for the whole document.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence

K_VALUES = (1, 3, 5, 10)
MRR_DEPTH = 10
CATEGORIES = ("rules", "concepts", "strategy", "solvers", "app", "glossary")


def chunk_matches(chunk_id: str, labels: Iterable[str]) -> bool:
    return any(chunk_id == label or chunk_id.startswith(label + "--") for label in labels)


def first_relevant_rank(
    chunk_ids: Sequence[str], labels: Iterable[str], depth: int = MRR_DEPTH
) -> int | None:
    """1-based rank of the first relevant chunk in the first ``depth`` ids, or None."""
    labels = list(labels)
    for rank, chunk_id in enumerate(chunk_ids[:depth], start=1):
        if chunk_matches(chunk_id, labels):
            return rank
    return None


def reciprocal_rank(rank: int | None, depth: int = MRR_DEPTH) -> float:
    """1/rank for a first relevant rank within ``depth``, else 0."""
    if rank is None or rank > depth:
        return 0.0
    return 1.0 / rank


def recall_at(ranks: Sequence[int | None], k: int) -> float | None:
    """Share of questions with a relevant chunk in the top k. None when there are no questions."""
    if not ranks:
        return None
    return sum(1 for r in ranks if r is not None and r <= k) / len(ranks)


def mean_reciprocal_rank(ranks: Sequence[int | None], depth: int = MRR_DEPTH) -> float | None:
    if not ranks:
        return None
    return sum(reciprocal_rank(r, depth) for r in ranks) / len(ranks)


def summarize(ranks: Sequence[int | None]) -> dict[str, object]:
    """Recall at each k and MRR for one list of first relevant ranks (one per question)."""
    return {
        "n": len(ranks),
        "recall": {str(k): recall_at(ranks, k) for k in K_VALUES},
        "mrr10": mean_reciprocal_rank(ranks),
    }


def by_category(
    ranks: Mapping[str, int | None], categories: Mapping[str, str]
) -> dict[str, dict[str, object]]:
    """``summarize`` for each category. ``ranks`` and ``categories`` are keyed by question id."""
    out: dict[str, dict[str, object]] = {}
    for name in CATEGORIES:
        ids = [qid for qid, cat in categories.items() if cat == name]
        if ids:
            out[name] = summarize([ranks[qid] for qid in ids])
    return out
