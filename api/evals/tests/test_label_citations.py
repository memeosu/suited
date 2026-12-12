"""Citation labelling: the verdict stays hidden, sessions resume, the estimate is weighted."""

from __future__ import annotations

import json
from pathlib import Path

from evals import label_citations as lc


def _items() -> list[dict]:
    return [
        {"id": f"q{i}", "ref": "S1", "run": "r", "claim": "c", "passage": "p", "judge": verdict}
        for i, verdict in enumerate(["supported"] * 6 + ["partial"] * 2)
    ]


def test_sample_covers_each_verdict():
    chosen = lc.sample(_items(), 2, seed=1)
    assert sorted(c["judge"] for c in chosen) == ["partial"] * 2 + ["supported"] * 2


def test_session_hides_the_verdict_and_resumes(tmp_path: Path):
    path, shown = tmp_path / "labels.jsonl", []
    items = _items()[:2]
    replies = iter(["x", "p", "q"])
    assert lc.run_session(items, path, input_fn=lambda _: next(replies), print_fn=shown.append) == 1
    assert "supported" not in "".join(shown)
    assert lc.run_session(items, path, input_fn=lambda _: "s", print_fn=shown.append) == 1
    assert len(path.read_text().splitlines()) == 2


def test_report_weights_by_verdict_share():
    items = _items()
    labels = {(c["id"], c["ref"]): "supported" for c in items if c["judge"] == "supported"}
    labels[("q6", "S1")] = "supported"
    text = lc.report(items, labels)
    assert "judge: 75.0%" in text
    assert "from your labels: 100.0%" in text


def test_load_reads_passages_from_the_recording(tmp_path: Path):
    hit = {"ref": "S1", "title": "T", "section": "Sec", "text": "body"}
    record = {
        "type": "result",
        "id": "q1",
        "answer": "A claim [S1].",
        "tool_calls": [{"name": "search_docs", "is_error": False, "output": {"results": [hit]}}],
        "citation_judgements": [{"ref": "S1", "verdict": "partial"}],
    }
    path = tmp_path / "run.jsonl"
    path.write_text(json.dumps(record) + "\n")
    [item] = lc.load_citations(path)
    assert (item["claim"], item["passage"]) == ("A claim.", "T > Sec\nbody")
