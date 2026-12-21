"""The open-model report: rows from summaries, the loop-versus-graph table, kept findings."""

from __future__ import annotations

import copy
import json
from pathlib import Path

from evals import open_report
from evals.scripted import FIXTURE

SUMMARY = json.loads(FIXTURE.with_name("fixture_run.summary.json").read_text(encoding="utf-8"))


def _as(engine: str, hallucination: float) -> dict:
    summary = copy.deepcopy(SUMMARY)
    summary["header"].setdefault("args", {})["engine"] = engine
    summary["configs"] = dict(list(summary["configs"].items())[:1])
    for cfg in summary["configs"].values():
        cfg["faithfulness"]["hallucination_rate"] = hallucination
    return summary


def test_one_row_per_configuration_with_its_engine():
    rows = open_report.rows_from([("a", _as("loop", 0.1)), ("b", _as("graph", 0.02))])

    assert [r["engine"] for r in rows] == ["loop", "graph"]
    assert rows[0]["hallucination_rate"] == 0.1


def test_the_graph_table_compares_loop_and_graph_for_the_same_model():
    text = open_report.render([("a", _as("loop", 0.1)), ("b", _as("graph", 0.02))])

    assert "## What the LangGraph revision step changes" in text
    assert "10.0% → 2.0%" in text


def test_no_graph_table_without_both_engines():
    text = open_report.render([("a", _as("loop", 0.1))])
    assert "revision step changes" not in text


def test_regenerating_keeps_the_hand_written_findings(tmp_path: Path):
    out = tmp_path / "doc.md"
    summary_path = tmp_path / "a.summary.json"
    summary_path.write_text(json.dumps(_as("loop", 0.1)), encoding="utf-8")

    assert open_report.main([str(summary_path), "--out", str(out)]) == 0
    first = out.read_text(encoding="utf-8")
    assert open_report.DEFAULT_FINDINGS in first
    out.write_text(first.replace(open_report.DEFAULT_FINDINGS, "Hand-written."), encoding="utf-8")

    assert open_report.main([str(summary_path), "--out", str(out)]) == 0
    again = out.read_text(encoding="utf-8")
    assert "Hand-written." in again
    assert open_report.DEFAULT_FINDINGS not in again
    assert b"\r\n" not in out.read_bytes()
