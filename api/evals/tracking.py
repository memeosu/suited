"""Log eval results to MLflow, so runs can be compared side by side in the MLflow UI.

Optional: it needs the ``[mlflow]`` extra (``pip install -e '.[mlflow]'``, the light
``mlflow-skinny`` client), and the evals only call it when asked with ``--mlflow``. Nothing here
runs in the API.

Where runs go: ``MLFLOW_TRACKING_URI`` when it is set (a tracking server, or any URI MLflow
accepts); otherwise a SQLite file, ``evals/mlruns/mlflow.db``, with artifacts beside it in
``evals/mlruns/artifacts``. Both are git-ignored. To browse them, install the full ``mlflow``
package and run ``mlflow ui --backend-store-uri sqlite:///evals/mlruns/mlflow.db`` from ``api/``.

What is logged:

- coach eval (``run_eval``): one run per invocation, with the coach version, prompt hash, dataset
  hash and run settings as parameters, the totals as metrics, and the recording and summary files
  as artifacts. Under it, one nested run per model configuration, with that configuration's
  settings as parameters and every number in its summary as a metric
  (``faithfulness.hallucination_rate``, ``judge.mean``, ``cost_usd_peak.per_100_questions``...).
- retrieval eval (``evals.retrieval.run``): one run, with the corpus hash and search settings as
  parameters and every method's numbers as metrics (``hybrid.recall.5``, ``bm25.mrr10``...).
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

EVALS_DIR = Path(__file__).resolve().parent
LOCAL_DIR = EVALS_DIR / "mlruns"
COACH_EXPERIMENT = "coach-eval"
RETRIEVAL_EXPERIMENT = "retrieval-eval"
# MLflow refuses longer parameter values.
MAX_PARAM_CHARS = 6000
_BAD_KEY_CHARS = re.compile(r"[^A-Za-z0-9_\-. /]")


class TrackingUnavailable(RuntimeError):
    """MLflow is not installed."""


def _key(text: str) -> str:
    return _BAD_KEY_CHARS.sub("_", text)


def flatten_metrics(data: Mapping[str, Any], prefix: str = "") -> dict[str, float]:
    """Every number in a nested summary, keyed by its dotted path. True and False, None, text
    and lists are left out: MLflow metrics are numbers."""
    out: dict[str, float] = {}
    for name, value in data.items():
        key = _key(f"{prefix}{name}")
        if isinstance(value, Mapping):
            out.update(flatten_metrics(value, key + "."))
        elif isinstance(value, int | float) and not isinstance(value, bool):
            out[key] = float(value)
    return out


def flatten_params(data: Mapping[str, Any], prefix: str = "") -> dict[str, str]:
    """Settings as MLflow parameters: nested keys dotted, lists joined with commas, None as
    "none", values cut to the length MLflow accepts."""
    out: dict[str, str] = {}
    for name, value in data.items():
        key = _key(f"{prefix}{name}")
        if isinstance(value, Mapping):
            out.update(flatten_params(value, key + "."))
            continue
        if isinstance(value, list | tuple):
            text = ",".join(str(v) for v in value)
        elif value is None:
            text = "none"
        else:
            text = str(value)
        out[key] = text[:MAX_PARAM_CHARS]
    return out


def _mlflow():
    try:
        import mlflow
    except ImportError:
        raise TrackingUnavailable(
            "MLflow is not installed: pip install -e '.[mlflow]' (from api/)"
        ) from None
    return mlflow


def _experiment(mlflow, name: str) -> str:
    """The experiment's id, created on first use. With the local default, its artifacts are
    stored under ``evals/mlruns/artifacts`` rather than wherever the command was started."""
    local_uri = f"sqlite:///{LOCAL_DIR / 'mlflow.db'}"
    # MLflow copies the URI it is given into MLFLOW_TRACKING_URI, so the local store's own URI
    # there is not a choice the user made.
    chosen = os.environ.get("MLFLOW_TRACKING_URI")
    local = not chosen or chosen == local_uri
    if local:
        LOCAL_DIR.mkdir(parents=True, exist_ok=True)
    mlflow.set_tracking_uri(local_uri if local else chosen)
    found = mlflow.get_experiment_by_name(name)
    if found is not None:
        return found.experiment_id
    location = (LOCAL_DIR / "artifacts" / name).as_uri() if local else None
    return mlflow.create_experiment(name, artifact_location=location)


def _log_files(mlflow, files: Iterable[Path]) -> None:
    for path in files:
        if path.is_file():
            mlflow.log_artifact(str(path))


def log_coach_eval(
    summary: Mapping[str, Any],
    files: Iterable[Path] = (),
    *,
    run_name: str | None = None,
    experiment: str = COACH_EXPERIMENT,
) -> str:
    """Log a coach eval summary (the ``run_eval`` summary file's contents). Returns the run id."""
    mlflow = _mlflow()
    experiment_id = _experiment(mlflow, experiment)
    header = summary["header"]
    version = header.get("coach_version", {})
    params = flatten_params(
        {
            "prompt_hash": header.get("prompt_hash"),
            "git_head": version.get("git_head"),
            "coach_dirty": version.get("coach_dirty"),
            "dataset_sha256": header.get("dataset_sha256"),
            "dataset_items": header.get("dataset_items"),
            "judge": header.get("judge"),
            "args": header.get("args", {}),
        }
    )
    tags = {"eval": "coach", "client": str(header.get("args", {}).get("client", "live"))}
    with mlflow.start_run(experiment_id=experiment_id, run_name=run_name, tags=tags) as parent:
        mlflow.log_params(params)
        mlflow.log_metrics(flatten_metrics(summary.get("totals", {}), "totals."))
        mlflow.log_metrics(flatten_metrics(summary.get("live", {}), "live."))
        _log_files(mlflow, files)
        for label, config in summary.get("configs", {}).items():
            numbers = {k: v for k, v in config.items() if k != "config"}
            with mlflow.start_run(
                experiment_id=experiment_id, run_name=label, nested=True, tags=tags
            ):
                mlflow.log_params(
                    flatten_params(
                        {
                            **config.get("config", {}),
                            "prompt_hash": header.get("prompt_hash"),
                            "git_head": version.get("git_head"),
                            "engine": header.get("args", {}).get("engine", "loop"),
                        }
                    )
                )
                mlflow.log_metrics(flatten_metrics(numbers))
        return parent.info.run_id


def log_retrieval_eval(
    report: Mapping[str, Any],
    files: Iterable[Path] = (),
    *,
    run_name: str | None = None,
    experiment: str = RETRIEVAL_EXPERIMENT,
) -> str:
    """Log a retrieval eval report (``evals.retrieval.run``'s report). Returns the run id."""
    mlflow = _mlflow()
    experiment_id = _experiment(mlflow, experiment)
    params = flatten_params(
        {
            "questions_sha256": report["questions"]["sha256"],
            "questions": report["questions"]["count"],
            "corpus_hash": report["corpus"]["hash"],
            "chunks": report["corpus"]["chunks"],
            "settings": report["settings"],
            "methods": list(report["methods"]),
        }
    )
    with mlflow.start_run(
        experiment_id=experiment_id, run_name=run_name, tags={"eval": "retrieval"}
    ) as run:
        mlflow.log_params(params)
        mlflow.log_metrics(flatten_metrics(report["methods"]))
        mlflow.log_metric("misses", float(len(report["misses"]["items"])))
        _log_files(mlflow, files)
        return run.info.run_id
