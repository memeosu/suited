"""Retrieval eval: metric definitions, the labelled questions, and the run's gates and reports.

Offline. The hybrid and BM25 paths read the bundled corpus; the reranker is a fake client.
"""

from __future__ import annotations

import json
import types
from pathlib import Path

import pytest

from evals.retrieval import metrics
from evals.retrieval import run as retrieval_run
from evals.retrieval.run import QUESTIONS, load_questions

RAG_DATA = Path(__file__).resolve().parents[2] / "src" / "pokerapi" / "rag" / "data"


def _chunk_ids() -> list[str]:
    from pokerapi.rag.bundle import load_bundle

    return [c.chunk_id for c in load_bundle().chunks]


# ---------------------------------------------------------------- metric definitions


def test_a_label_matches_its_section_and_every_counter_but_not_a_longer_name():
    assert metrics.chunk_matches("docs-tables--3-web--1", ["docs-tables--3-web"])
    assert metrics.chunk_matches("docs-tables--3-web--0", ["docs-tables--3-web--0"])
    assert metrics.chunk_matches("web-content-glossary--pot--0", ["web-content-glossary--pot"])
    # "pot" must not match "pot-odds": the label is compared with "--" after it.
    assert not metrics.chunk_matches(
        "web-content-glossary--pot-odds--0", ["web-content-glossary--pot"]
    )
    assert not metrics.chunk_matches("docs-tables--3-web--0", ["docs-tables--3"])
    # A bare document slug matches every chunk of that document.
    assert metrics.chunk_matches("docs-tables--overview--0", ["docs-tables"])


def test_first_relevant_rank_is_one_based_and_respects_depth():
    ids = ["a--x--0", "b--y--0", "c--z--0", "a--w--0"]
    assert metrics.first_relevant_rank(ids, ["a--w"]) == 4
    assert metrics.first_relevant_rank(ids, ["b--y"]) == 2
    assert metrics.first_relevant_rank(ids, ["nope"]) is None
    assert metrics.first_relevant_rank(ids, ["a--w"], depth=3) is None


def test_recall_at_k_and_mrr_on_known_ranks():
    ranks = [1, 2, None, 5, 12]
    assert metrics.recall_at(ranks, 1) == pytest.approx(1 / 5)
    assert metrics.recall_at(ranks, 3) == pytest.approx(2 / 5)
    assert metrics.recall_at(ranks, 5) == pytest.approx(3 / 5)
    assert metrics.recall_at(ranks, 10) == pytest.approx(3 / 5)  # rank 12 is not in the top 10
    # MRR@10: 1, 1/2, 0 (miss), 1/5, 0 (rank 12 is beyond the depth).
    assert metrics.mean_reciprocal_rank(ranks) == pytest.approx((1 + 0.5 + 0.2) / 5)


def test_empty_inputs_have_no_rate():
    assert metrics.recall_at([], 5) is None
    assert metrics.mean_reciprocal_rank([]) is None


def test_by_category_splits_each_question_into_its_category():
    ranks = {"q1": 1, "q2": None, "q3": 3}
    categories = {"q1": "rules", "q2": "rules", "q3": "app"}
    out = metrics.by_category(ranks, categories)
    assert set(out) == {"rules", "app"}
    assert out["rules"]["n"] == 2 and out["rules"]["recall"]["1"] == 0.5
    assert out["app"]["recall"]["3"] == 1.0


# ---------------------------------------------------------------- the labelled questions


def test_questions_are_well_formed_and_every_label_names_a_chunk():
    rows = load_questions(QUESTIONS, _chunk_ids())
    assert len(rows) >= 80
    assert [r["id"] for r in rows] == [f"rq-{n:03d}" for n in range(1, len(rows) + 1)]
    assert {r["category"] for r in rows} == set(metrics.CATEGORIES)
    for row in rows:
        assert row["relevant"] and len(set(row["relevant"])) == len(row["relevant"])
        assert row["question"].endswith("?")


def test_the_owner_example_is_labelled_with_its_section():
    rows = {r["question"]: r for r in load_questions(QUESTIONS, _chunk_ids())}
    row = rows["Why does a short all-in not reopen betting?"]
    assert (
        "docs-knowledge-rules-short-all-in--why-a-short-all-in-does-not-reopen-the-betting"
        in (row["relevant"])
    )


def test_every_corpus_document_and_the_glossary_have_a_question():
    """The questions cover every article, the glossary and docs/TABLES.md."""
    sources = json.loads((RAG_DATA / "corpus.json").read_text(encoding="utf-8"))["sources"]
    from pokerapi.rag.chunking import doc_slug

    rows = load_questions(QUESTIONS, _chunk_ids())
    labels = [label for row in rows for label in row["relevant"]]
    for source in sources:
        slug = doc_slug(source["path"])
        assert any(label == slug or label.startswith(slug + "--") for label in labels), (
            f"no question is labelled with {source['path']}"
        )


def test_load_questions_rejects_a_label_that_names_no_chunk(tmp_path: Path):
    bad = tmp_path / "q.jsonl"
    bad.write_text(
        json.dumps({"id": "x-1", "question": "?", "category": "rules", "relevant": ["nope--x"]})
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="matches no chunk"):
        load_questions(bad, _chunk_ids())


def test_load_questions_rejects_an_unknown_category(tmp_path: Path):
    bad = tmp_path / "q.jsonl"
    bad.write_text(
        json.dumps(
            {
                "id": "x-1",
                "question": "?",
                "category": "cooking",
                "relevant": ["docs-tables--overview"],
            }
        )
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="unknown category"):
        load_questions(bad, _chunk_ids())


# ---------------------------------------------------------------- the run, its gate and report


def test_check_passes_at_a_low_floor_and_fails_above_hybrid_recall(capsys):
    assert retrieval_run.main(["--check", "--min-recall5", "0.5"]) == 0
    assert "gates: hybrid recall@5" in capsys.readouterr().out
    assert retrieval_run.main(["--check", "--min-recall5", "1.0"]) == 1
    assert "below the minimum" in capsys.readouterr().err


def test_check_needs_a_floor(capsys):
    with pytest.raises(SystemExit) as exc:
        retrieval_run.main(["--check"])
    assert exc.value.code == 2
    assert "--min-recall5" in capsys.readouterr().err


def test_report_file_has_every_method_and_category(tmp_path: Path):
    out = tmp_path / "retrieval.json"
    assert retrieval_run.main(["--out", str(out)]) == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert set(report["methods"]) == {"bm25", "vector", "hybrid"}
    for name, stats in report["methods"].items():
        assert set(stats["recall"]) == {"1", "3", "5", "10"}, name
        assert set(stats["by_category"]) == set(metrics.CATEGORIES), name
    assert report["questions"]["count"] == len(load_questions(QUESTIONS, _chunk_ids()))
    assert report["misses"]["method"] == "hybrid" and report["misses"]["k"] == 5
    for item in report["misses"]["items"]:
        assert len(item["top"]) == 3


def test_rerank_needs_a_key(monkeypatch: pytest.MonkeyPatch, capsys):
    monkeypatch.delenv("COACH_API_KEY", raising=False)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    assert retrieval_run.main(["--rerank"]) == 2
    assert "COACH_API_KEY" in capsys.readouterr().err


class _FakeScores:
    """Stands in for the reranker's chat client: scores every passage the prompt lists."""

    def __init__(self, *, valid: bool) -> None:
        self.valid = valid
        self.calls = 0

    def complete(self, *, messages, **_kwargs):
        self.calls += 1
        count = messages[-1]["content"].count("Passage ")
        text = json.dumps({"scores": [3] * count}) if self.valid else "not json"
        return types.SimpleNamespace(text=text)


def test_rerank_is_counted_and_a_broken_reranker_keeps_the_fused_order(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    fake = _FakeScores(valid=True)
    monkeypatch.setattr(retrieval_run, "_rerank_client", lambda: fake)
    out = tmp_path / "r.json"
    assert retrieval_run.main(["--rerank", "--out", str(out)]) == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    n = report["questions"]["count"]
    assert report["rerank"] == {"calls": n, "failures": 0}
    assert "hybrid+rerank" in report["methods"]

    broken = _FakeScores(valid=False)
    monkeypatch.setattr(retrieval_run, "_rerank_client", lambda: broken)
    assert retrieval_run.main(["--rerank", "--out", str(out)]) == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["rerank"]["failures"] == n  # every failed call is visible in the report
