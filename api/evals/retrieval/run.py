"""Offline retrieval eval: how often the right chunk is in the top k for each search method.

From ``api/``::

    python -m evals.retrieval.run                                 # print the tables
    python -m evals.retrieval.run --out evals/results/retrieval-2026-12-04.json
    python -m evals.retrieval.run --check --min-recall5 0.90      # CI gate on hybrid recall@5
    python -m evals.retrieval.run --bm25-weight 1.5               # weight BM25 in the fusion
    python -m evals.retrieval.run --rerank                        # adds hybrid+rerank (paid)

The bm25, vector and hybrid methods need no network and no database: they read the bundled
corpus and the static embedding model. ``--rerank`` asks a chat model to reorder the top 10, so
it needs COACH_API_KEY or DEEPSEEK_API_KEY. Exit codes: 0 ok, 1 the ``--check`` gate failed,
2 a usage or data error.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from evals import coach_api
from evals.retrieval import metrics
from evals.runner import environment
from pokerapi.rag import chunking, embed, search
from pokerapi.rag.bundle import DATA_DIR, load_bundle
from pokerapi.rag.rerank import LLMReranker
from pokerapi.rag.search import Retriever

EVALS_DIR = Path(__file__).resolve().parents[1]
QUESTIONS = EVALS_DIR / "retrieval" / "questions.jsonl"
BASE_METHODS = ("bm25", "vector", "hybrid")
RERANK_METHOD = "hybrid+rerank"
SCHEMA = 1
GATE_METHOD = "hybrid"
GATE_K = 5
MISS_TOP = 3
DEFAULT_BASE_URL = "https://api.deepseek.com"


class UsageError(Exception):
    """A usage error: the message goes to stderr and the exit code is 2."""


class CountingReranker:
    """Wraps the reranker so a failed call is counted. ``Retriever`` keeps the fused order on a
    failure and does not say so, which would hide a broken reranker in the numbers."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self.calls = 0
        self.failures = 0

    def score(self, query: str, passages: Sequence[str]) -> list[int]:
        self.calls += 1
        try:
            return self._inner.score(query, passages)
        except Exception:
            self.failures += 1
            raise


def load_questions(path: Path, chunk_ids: Sequence[str]) -> list[dict[str, Any]]:
    """The questions, checked: unique ids, known categories, and labels that name real chunks."""
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        for key in ("id", "question", "category", "relevant"):
            if key not in row:
                raise ValueError(f"{row.get('id', '?')}: missing {key}")
        if row["category"] not in metrics.CATEGORIES:
            raise ValueError(f"{row['id']}: unknown category {row['category']!r}")
        if not row["relevant"]:
            raise ValueError(f"{row['id']}: no relevant labels")
        for label in row["relevant"]:
            if not any(metrics.chunk_matches(cid, [label]) for cid in chunk_ids):
                raise ValueError(f"{row['id']}: label {label!r} matches no chunk")
        rows.append(row)
    ids = [row["id"] for row in rows]
    if len(set(ids)) != len(ids):
        raise ValueError("question ids are not unique")
    return rows


def _rerank_client() -> Any:
    key = os.environ.get("COACH_API_KEY") or os.environ.get("DEEPSEEK_API_KEY")
    if not key:
        raise UsageError("set COACH_API_KEY or DEEPSEEK_API_KEY for --rerank")
    return coach_api.OpenAICompatClient(api_key=key, base_url=DEFAULT_BASE_URL, timeout=60.0)


def _weight_kwargs(bm25_weight: float | None) -> dict[str, float]:
    """The fusion weight for ``search``, or nothing to use the search module's default."""
    return {} if bm25_weight is None else {"bm25_weight": bm25_weight}


def run_method(
    retriever: Any,
    questions: Sequence[dict[str, Any]],
    method: str,
    reranker: Any | None = None,
    bm25_weight: float | None = None,
) -> dict[str, int | None]:
    """The first relevant rank (within MRR_DEPTH) for each question id, or None."""
    ranks: dict[str, int | None] = {}
    for row in questions:
        hits = retriever.search(
            row["question"],
            k=metrics.MRR_DEPTH,
            method="hybrid" if reranker is not None else method,
            reranker=reranker,
            **_weight_kwargs(bm25_weight),
        )
        ids = [h.chunk.chunk_id for h in hits]
        ranks[row["id"]] = metrics.first_relevant_rank(ids, row["relevant"])
    return ranks


def top_chunks(
    retriever: Any,
    question: str,
    method: str,
    reranker: Any | None,
    n: int,
    bm25_weight: float | None = None,
) -> list[str]:
    hits = retriever.search(
        question, k=n, method=method, reranker=reranker, **_weight_kwargs(bm25_weight)
    )
    return [h.chunk.chunk_id for h in hits]


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


def print_tables(report: dict[str, Any]) -> None:
    methods = report["methods"]
    header = ["method", "recall@1", "recall@3", "recall@5", "recall@10", "MRR@10"]
    rows = [
        [name]
        + [_pct(m["recall"][str(k)]) for k in metrics.K_VALUES]
        + [f"{m['mrr10']:.3f}" if m["mrr10"] is not None else "n/a"]
        for name, m in methods.items()
    ]
    _print_grid(header, rows)
    print()
    print("recall@5 by category (n = questions in the category)")
    cats = list(next(iter(methods.values()))["by_category"])
    header = ["category", "n"] + [f"{name} r@5" for name in methods]
    rows = [
        [cat, str(next(iter(methods.values()))["by_category"][cat]["n"])]
        + [_pct(m["by_category"][cat]["recall"]["5"]) for m in methods.values()]
        for cat in cats
    ]
    _print_grid(header, rows)
    misses = report["misses"]
    print()
    print(f"{misses['method']} misses at k={misses['k']}: {len(misses['items'])}")
    for item in misses["items"]:
        print(f"  {item['id']} [{item['category']}] {item['question']}")
        for rank, cid in enumerate(item["top"], start=1):
            print(f"      {rank}. {cid}")
    if "rerank" in report:
        rr = report["rerank"]
        print(
            f"rerank: {rr['calls']} calls, {rr['failures']} failed "
            "(a failed call keeps the fused order)"
        )


def _print_grid(header: list[str], rows: list[list[str]]) -> None:
    widths = [max(len(str(x)) for x in col) for col in zip(header, *rows, strict=True)]
    fmt = "  ".join(f"{{:<{w}}}" for w in widths)
    print(fmt.format(*header))
    for row in rows:
        print(fmt.format(*row))


def _source_counts(bundle: Any) -> list[dict[str, Any]]:
    """Each manifest source with the number of chunks it produced, in manifest order."""
    manifest = json.loads((DATA_DIR / "corpus.json").read_text(encoding="utf-8"))["sources"]
    per_doc: dict[str, int] = {}
    for chunk in bundle.chunks:
        per_doc[chunk.doc_id] = per_doc.get(chunk.doc_id, 0) + 1
    return [
        {"path": src["path"], "kind": src["kind"], "chunks": per_doc.get(src["path"], 0)}
        for src in manifest
    ]


def build_report(
    *,
    questions: Sequence[dict[str, Any]],
    retriever: Any,
    methods: Sequence[str],
    rerank: bool,
    questions_path: Path,
    args: dict[str, Any],
    bm25_weight: float | None = None,
) -> dict[str, Any]:
    bundle = load_bundle()
    categories = {row["id"]: row["category"] for row in questions}
    by_method: dict[str, dict[str, int | None]] = {}
    for method in methods:
        by_method[method] = run_method(retriever, questions, method, bm25_weight=bm25_weight)
    counter = None
    if rerank:
        counter = CountingReranker(LLMReranker(_rerank_client()))
        by_method[RERANK_METHOD] = run_method(
            retriever, questions, "hybrid", reranker=counter, bm25_weight=bm25_weight
        )

    method_stats = {
        name: {
            **metrics.summarize(list(ranks.values())),
            "by_category": metrics.by_category(ranks, categories),
        }
        for name, ranks in by_method.items()
    }
    misses = []
    for row in questions:
        rank = by_method[GATE_METHOD][row["id"]]
        if rank is None or rank > GATE_K:
            top = top_chunks(retriever, row["question"], GATE_METHOD, None, MISS_TOP, bm25_weight)
            misses.append(
                {
                    "id": row["id"],
                    "category": row["category"],
                    "question": row["question"],
                    "top": top,
                }
            )
    report: dict[str, Any] = {
        "schema": SCHEMA,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "questions": {
            "path": questions_path.name,
            "sha256": hashlib.sha256(questions_path.read_bytes()).hexdigest(),
            "count": len(questions),
            "by_category": {
                c: sum(1 for r in questions if r["category"] == c) for c in metrics.CATEGORIES
            },
        },
        "corpus": {
            "hash": bundle.hash,
            "chunks": len(bundle.chunks),
            "sources": _source_counts(bundle),
        },
        "settings": {
            "min_words": chunking.MIN_WORDS,
            "max_words": chunking.MAX_WORDS,
            "overlap_words": chunking.OVERLAP_WORDS,
            "rrf_k": search.RRF_K,
            "bm25_weight": search.BM25_WEIGHT if bm25_weight is None else bm25_weight,
            "fusion_depth": search.FUSION_DEPTH,
            "bm25": {"k1": search.K1, "b": search.B},
            "embedding": {"model": "potion-base-8M", "dimensions": embed.DIMENSIONS},
        },
        "embedding": "potion-base-8M",
        "k": list(metrics.K_VALUES),
        "mrr_depth": metrics.MRR_DEPTH,
        "methods": method_stats,
        "misses": {"method": GATE_METHOD, "k": GATE_K, "items": misses},
        "environment": environment(),
        "args": args,
    }
    if counter is not None:
        report["rerank"] = {"calls": counter.calls, "failures": counter.failures}
    return report


def gate(report: dict[str, Any], min_recall5: float) -> list[str]:
    failures = []
    value = report["methods"][GATE_METHOD]["recall"]["5"]
    if value is None or value < min_recall5 - 1e-9:
        failures.append(
            f"{GATE_METHOD} recall@5 {_pct(value)} is below the minimum {min_recall5 * 100:.1f}%"
        )
    return failures


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Offline retrieval eval for the knowledge corpus.")
    p.add_argument("--questions", type=Path, default=QUESTIONS)
    p.add_argument("--out", type=Path, default=None, help="write the report as JSON")
    p.add_argument("--rerank", action="store_true", help="add hybrid+rerank (needs a key)")
    p.add_argument(
        "--check", action="store_true", help="exit 1 if hybrid recall@5 is below --min-recall5"
    )
    p.add_argument("--min-recall5", type=float, default=None, help="hybrid recall@5 floor, 0 to 1")
    p.add_argument(
        "--bm25-weight",
        type=float,
        default=None,
        help="weight of BM25 in the hybrid fusion (default: the search module's BM25_WEIGHT)",
    )
    p.add_argument(
        "--mlflow",
        action="store_true",
        help="also log the report to MLflow (needs the [mlflow] extra; see evals/tracking.py)",
    )
    p.add_argument("--mlflow-run-name", default=None, help="MLflow run name")
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.check and args.min_recall5 is None:
        parser.error("--check needs --min-recall5")
    if args.min_recall5 is not None and not 0.0 <= args.min_recall5 <= 1.0:
        parser.error("--min-recall5 must be between 0 and 1")
    if args.bm25_weight is not None and not 0.0 <= args.bm25_weight <= 10.0:
        parser.error("--bm25-weight must be between 0 and 10")
    try:
        chunk_ids = [c.chunk_id for c in load_bundle().chunks]
        questions = load_questions(args.questions, chunk_ids)
        retriever = Retriever.from_bundle()
        report = build_report(
            questions=questions,
            retriever=retriever,
            methods=BASE_METHODS,
            rerank=args.rerank,
            questions_path=args.questions,
            args={
                "methods": list(BASE_METHODS) + ([RERANK_METHOD] if args.rerank else []),
                "rerank": args.rerank,
                "min_recall5": args.min_recall5,
                "bm25_weight": args.bm25_weight,
            },
            bm25_weight=args.bm25_weight,
        )
    except UsageError as exc:
        print(exc, file=sys.stderr)
        return 2
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    print_tables(report)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"wrote {args.out}")
    logged = 0
    if args.mlflow:
        from .. import tracking

        try:
            files = [args.out] if args.out is not None else []
            run_id = tracking.log_retrieval_eval(report, files, run_name=args.mlflow_run_name)
            print(f"mlflow: logged run {run_id}")
        except Exception as exc:  # a tracking problem must not hide the results printed above
            print(f"mlflow: not logged: {exc}", file=sys.stderr)
            logged = 2
    if args.check:
        failures = gate(report, args.min_recall5)
        if failures:
            print("gates: FAILED", file=sys.stderr)
            for failure in failures:
                print(f"  - {failure}", file=sys.stderr)
            return 1
        print(f"gates: {GATE_METHOD} recall@5 meets the minimum {args.min_recall5 * 100:.1f}%")
    return logged


if __name__ == "__main__":
    raise SystemExit(main())
