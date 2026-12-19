"""MLflow logging for the evals (``--mlflow``, ``evals/tracking.py``)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from evals import run_eval, tracking
from evals.retrieval import run as retrieval_run
from evals.scripted import FIXTURE


def test_flatten_metrics_keeps_numbers_only_with_dotted_keys():
    data = {
        "results": 10,
        "judge": {"mean": 4.4, "distribution": {"1": 0, "5": 4}, "scored": None},
        "refusal": {"leak_examples": ["x"], "held": True, "leak_rate": 0.0},
        "label": "deepseek-flash",
        "weird key=1": 2,
    }
    assert tracking.flatten_metrics(data) == {
        "results": 10.0,
        "judge.mean": 4.4,
        "judge.distribution.1": 0.0,
        "judge.distribution.5": 4.0,
        "refusal.leak_rate": 0.0,
        "weird key_1": 2.0,
    }


def test_flatten_params_writes_every_setting_as_text():
    params = tracking.flatten_params(
        {"models": ["a", "b"], "judge": {"model": "m", "thinking": True}, "effort": None}
    )
    assert params == {
        "models": "a,b",
        "judge.model": "m",
        "judge.thinking": "True",
        "effort": "none",
    }
    long = tracking.flatten_params({"x": "y" * 10_000})
    assert len(long["x"]) == tracking.MAX_PARAM_CHARS


def test_a_missing_mlflow_is_reported_and_the_summary_is_still_written(tmp_path, monkeypatch):
    def missing():
        raise tracking.TrackingUnavailable("MLflow is not installed")

    monkeypatch.setattr(tracking, "_mlflow", missing)
    out = tmp_path / "s.json"
    assert run_eval.main(["--replay", str(FIXTURE), "--summary", str(out), "--mlflow"]) == 2
    assert out.is_file()
    # Without --mlflow nothing is attempted.
    assert run_eval.main(["--replay", str(FIXTURE), "--summary", str(out)]) == 0


@pytest.fixture
def local_store(tmp_path, monkeypatch):
    """The default local store, moved into a temporary folder."""
    mlflow = pytest.importorskip("mlflow")
    monkeypatch.delenv("MLFLOW_TRACKING_URI", raising=False)
    monkeypatch.setattr(tracking, "LOCAL_DIR", tmp_path / "mlruns")
    return mlflow


def _runs(mlflow, experiment: str) -> list:
    found = mlflow.get_experiment_by_name(experiment)
    assert found is not None
    return mlflow.search_runs(experiment_ids=[found.experiment_id], output_format="list")


def test_a_replay_is_logged_with_one_nested_run_per_config(tmp_path, local_store):
    mlflow = local_store
    out = tmp_path / "s.json"
    args = ["--replay", str(FIXTURE), "--summary", str(out), "--mlflow"]
    assert run_eval.main([*args, "--mlflow-run-name", "fixture", "--check"]) == 0
    summary = json.loads(out.read_text(encoding="utf-8"))

    runs = _runs(mlflow, tracking.COACH_EXPERIMENT)
    parents = [r for r in runs if "mlflow.parentRunId" not in r.data.tags]
    children = [r for r in runs if r.data.tags.get("mlflow.parentRunId")]
    assert len(parents) == 1
    parent = parents[0]
    assert parent.info.run_name == "fixture"
    assert parent.data.params["prompt_hash"] == summary["header"]["prompt_hash"]
    assert parent.data.params["dataset_sha256"] == summary["header"]["dataset_sha256"]
    assert parent.data.tags["client"] == "scripted"
    assert parent.data.metrics["totals.results"] == summary["totals"]["results"]

    assert sorted(r.info.run_name for r in children) == sorted(summary["configs"])
    for child in children:
        assert child.data.tags["mlflow.parentRunId"] == parent.info.run_id
        config = summary["configs"][child.info.run_name]
        assert child.data.params["model"] == config["config"]["model"]
        assert child.data.params["engine"] == "loop"
        metrics = child.data.metrics
        assert metrics["judge.mean"] == pytest.approx(config["judge"]["mean"])
        assert metrics["faithfulness.hallucination_rate"] == pytest.approx(
            config["faithfulness"]["hallucination_rate"]
        )
        assert metrics["cost_usd_peak.per_100_questions"] == pytest.approx(
            config["cost_usd_peak"]["per_100_questions"]
        )

    listed = mlflow.artifacts.list_artifacts(run_id=parent.info.run_id)
    artifacts = {Path(a.path).name for a in listed}
    assert artifacts == {FIXTURE.name, out.name}
    # The artifacts stay inside the store's folder, not wherever the command ran.
    assert (tmp_path / "mlruns" / "artifacts" / tracking.COACH_EXPERIMENT).is_dir()

    # A second run lands in the same experiment, ready to compare.
    assert run_eval.main([*args, "--mlflow-run-name", "again"]) == 0
    names = {r.info.run_name for r in _runs(mlflow, tracking.COACH_EXPERIMENT)}
    assert {"fixture", "again"} <= names


def test_the_retrieval_eval_is_logged_with_every_method(tmp_path, local_store):
    mlflow = local_store
    out = tmp_path / "retrieval.json"
    argv = ["--out", str(out), "--mlflow", "--mlflow-run-name", "r1"]
    assert retrieval_run.main(argv) == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    (run,) = _runs(mlflow, tracking.RETRIEVAL_EXPERIMENT)
    assert run.info.run_name == "r1"
    assert run.data.params["corpus_hash"] == report["corpus"]["hash"]
    assert run.data.params["settings.embedding.model"] == "potion-base-8M"
    for method, stats in report["methods"].items():
        assert run.data.metrics[f"{method}.recall.5"] == pytest.approx(stats["recall"]["5"])
    assert run.data.metrics["misses"] == len(report["misses"]["items"])
    artifacts = {Path(a.path).name for a in mlflow.artifacts.list_artifacts(run_id=run.info.run_id)}
    assert artifacts == {out.name}


def test_a_tracking_uri_from_the_environment_is_used_instead(tmp_path, monkeypatch):
    mlflow = pytest.importorskip("mlflow")
    monkeypatch.setattr(tracking, "LOCAL_DIR", tmp_path / "local")
    monkeypatch.chdir(tmp_path)  # MLflow keeps that store's artifacts in ./mlruns
    chosen = f"sqlite:///{tmp_path / 'server.db'}"
    monkeypatch.setenv("MLFLOW_TRACKING_URI", chosen)
    out = tmp_path / "s.json"
    assert run_eval.main(["--replay", str(FIXTURE), "--summary", str(out), "--mlflow"]) == 0
    assert mlflow.get_tracking_uri() == chosen
    assert (tmp_path / "server.db").is_file()
    assert not (tmp_path / "local").exists()
    assert len(_runs(mlflow, tracking.COACH_EXPERIMENT)) == 5  # the run and its 4 configs
