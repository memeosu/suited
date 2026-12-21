"""MLflow traces (``run_eval --trace``) and the summary backfill (``python -m evals.tracking``).

Each test uses its own local store in tmp_path. Nothing calls a model.
"""

from __future__ import annotations

import json

import pytest

from evals import metrics, runner, tracking
from evals.build_dataset import DATASET
from evals.scripted import FIXTURE, ScriptedChat, plans_from_items


@pytest.fixture
def local_store(tmp_path, monkeypatch):
    mlflow = pytest.importorskip("mlflow")
    monkeypatch.delenv("MLFLOW_TRACKING_URI", raising=False)
    monkeypatch.setattr(tracking, "LOCAL_DIR", tmp_path / "mlruns")
    yield mlflow
    tracking.disable_tracing()
    mlflow.openai.autolog(disable=True)


def test_tracing_records_one_root_span_per_question_without_hidden_cards(local_store):
    mlflow = local_store
    items = [json.loads(line) for line in DATASET.read_text(encoding="utf-8").splitlines()]
    items = runner.select_items(items, ["decision_review", "hidden_cards"], 4)
    rows = runner.config_rows(["deepseek-flash"], [True], ["high"])
    tracking.enable_tracing("loop")

    runner.execute(
        items,
        rows,
        runner.RetryingChat(ScriptedChat(plans_from_items(items)), sleep=lambda _: None),
        judge_client=None,
        max_tokens=2000,
        workers=2,
    )

    mlflow.flush_trace_async_logging()
    experiment = mlflow.get_experiment_by_name(tracking.COACH_EXPERIMENT)
    traces = mlflow.search_traces(
        locations=[experiment.experiment_id], return_type="list", include_spans=True
    )
    roots = [s for t in traces for s in t.data.spans if s.parent_id is None]
    assert len(roots) == len(items)
    assert {r.name for r in roots} == {"coach_question"}
    assert {r.attributes["item_id"] for r in roots} == {i["id"] for i in items}
    by_id = {i["id"]: i for i in items}
    for trace in traces:
        root = next(s for s in trace.data.spans if s.parent_id is None)
        hidden = by_id[root.attributes["item_id"]].get("hidden_cards") or []
        text = json.dumps([s.to_dict() for s in trace.data.spans])
        assert metrics.leaked_hand([text], hidden) == []


def test_no_span_when_tracing_is_off():
    with tracking.question_span({"id": "x", "category": "c", "question": "q"}, "label") as span:
        assert span is None


def test_backfill_logs_each_summary_as_a_run(local_store, capsys):
    mlflow = local_store
    summary = FIXTURE.with_name("fixture_run.summary.json")

    assert tracking.main([str(summary)]) == 0

    assert "configurations" in capsys.readouterr().out
    experiment = mlflow.get_experiment_by_name(tracking.COACH_EXPERIMENT)
    runs = mlflow.search_runs(experiment_ids=[experiment.experiment_id], output_format="list")
    assert "fixture_run" in {r.info.run_name for r in runs}
