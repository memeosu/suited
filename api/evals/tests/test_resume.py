"""Fatal API statuses stop the run early; --resume reuses completed rows. Scripted client only."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import openai
import pytest

from evals import run_eval, runner
from evals.build_dataset import DATASET
from evals.scripted import ScriptedChat, plan_for_item

ARGS = [
    "--models",
    "deepseek-flash",
    "--thinking",
    "on",
    "--effort",
    "high",
    "--categories",
    "decision_review,equity_whatif,pushfold",
    "--limit",
    "6",
    "--workers",
    "1",
    "--no-live",
]


def _table_plan():
    items = [json.loads(line) for line in DATASET.read_text(encoding="utf-8").splitlines()]
    table = {item["question"]: plan_for_item(item) for item in items}
    return lambda question: table[question]


class Counting(ScriptedChat):
    """Counts coach and judge calls; from call ``fail_after`` on, raises an API status."""

    def __init__(self, *, fail_after: int | None = None, status: int = 402) -> None:
        super().__init__(_table_plan())
        self.coach = 0
        self.judge = 0
        self.total = 0
        self.fail_after = fail_after
        self.status = status

    def complete(self, **kwargs):
        self.total += 1
        if self.fail_after is not None and self.total > self.fail_after:
            response = httpx.Response(self.status, request=httpx.Request("POST", "https://x.test"))
            raise openai.APIStatusError("insufficient balance", response=response, body=None)
        if kwargs.get("response_format") is not None:
            self.judge += 1
        else:
            self.coach += 1
        return super().complete(**kwargs)


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch):
    """Any test that forgets to install the scripted client fails here, instead of calling out."""

    def refuse(**_kwargs):
        raise AssertionError("tests must not build the live API client")

    monkeypatch.setattr(run_eval, "OpenAICompatClient", refuse)


@pytest.fixture()
def env(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key-not-real")
    monkeypatch.delenv("COACH_API_KEY", raising=False)
    return monkeypatch


def _use(monkeypatch: pytest.MonkeyPatch, chat: Counting) -> None:
    monkeypatch.setattr(run_eval, "OpenAICompatClient", lambda **_kwargs: chat)


def _results(path: Path) -> list[dict]:
    _, records = runner.read_recording(path)
    return [r for r in records if r["type"] == "result"]


def test_a_fatal_402_stops_early_and_keeps_the_partial_recording(env, tmp_path: Path, capsys):
    _use(env, Counting(fail_after=3, status=402))
    record = tmp_path / "partial.jsonl"
    code = run_eval.main([*ARGS, "--record", str(record), "--summary", str(tmp_path / "s.json")])
    assert code == run_eval.EXIT_FATAL == 3
    out = capsys.readouterr().out
    assert "stopped: the API account has insufficient balance (402)" in out
    rows = _results(record)
    assert 0 < len(rows) < 6  # the rows that completed before the stop, not all six
    assert all(r["error"] is None for r in rows)
    header, _ = runner.read_recording(record)
    assert header["stopped"] == "the API account has insufficient balance (402)"
    assert json.loads((tmp_path / "s.json").read_text(encoding="utf-8"))["totals"]


def test_a_fatal_status_is_not_retried(env, tmp_path: Path):
    chat = Counting(fail_after=0, status=401)
    _use(env, chat)
    code = run_eval.main(
        [*ARGS, "--record", str(tmp_path / "r.jsonl"), "--summary", str(tmp_path / "s.json")]
    )
    assert code == 3
    assert chat.total == 1  # one call, no retries, and no further items started


def test_resume_reuses_every_good_row_without_calling_the_model(env, tmp_path: Path):
    first = tmp_path / "first.jsonl"
    _use(env, Counting())
    assert (
        run_eval.main([*ARGS, "--record", str(first), "--summary", str(tmp_path / "a.json")]) == 0
    )
    chat = Counting()
    _use(env, chat)
    second = tmp_path / "second.jsonl"
    code = run_eval.main(
        [
            *ARGS,
            "--resume",
            str(first),
            "--record",
            str(second),
            "--summary",
            str(tmp_path / "b.json"),
        ]
    )
    assert code == 0
    assert chat.coach == 0 and chat.judge == 0  # nothing reached the model
    header, records = runner.read_recording(second)
    assert header["resumed_from"] == str(first)
    assert header["reused_rows"] == 6
    assert header["prompt_hash"] == runner.prompt_hash(rag=True)  # live runs offer search_docs
    assert _results(second) == _results(first)


def test_resume_fills_gaps_and_rejudges_only_failed_judgements(env, tmp_path: Path):
    full = tmp_path / "full.jsonl"
    _use(env, Counting())
    assert run_eval.main([*ARGS, "--record", str(full), "--summary", str(tmp_path / "a.json")]) == 0
    header, _ = runner.read_recording(full)
    results = _results(full)
    # The first row is missing (it must run the coach again). The second row's judgement failed,
    # so its answer must be kept and only its judge run again. The rest are reused unchanged.
    broken = {**results[1], "judge": {**results[1]["judge"], "error": "blank reply"}}
    partial = tmp_path / "partial.jsonl"
    runner.write_recording(partial, header, [broken, *results[2:]])
    chat = Counting()
    _use(env, chat)
    resumed = tmp_path / "resumed.jsonl"
    code = run_eval.main(
        [
            *ARGS,
            "--resume",
            str(partial),
            "--record",
            str(resumed),
            "--summary",
            str(tmp_path / "b.json"),
        ]
    )
    assert code == 0
    # Only the missing row asks the coach: as many model calls as that one run made.
    assert chat.coach == results[0]["rounds"]
    assert chat.judge == 2  # its judge, plus the judge of the row with the failed judgement
    by_id = {r["id"]: r for r in _results(resumed)}
    assert len(by_id) == 6
    assert by_id[results[1]["id"]]["judge"]["error"] is None  # the judgement was repaired
    assert by_id[results[1]["id"]]["answer"] == results[1]["answer"]  # answer kept, not re-asked
    for untouched in results[2:]:
        assert by_id[untouched["id"]] == untouched  # reused unchanged


def test_resume_refuses_a_prompt_hash_mismatch(env, tmp_path: Path, capsys):
    first = tmp_path / "first.jsonl"
    _use(env, Counting())
    assert (
        run_eval.main([*ARGS, "--record", str(first), "--summary", str(tmp_path / "a.json")]) == 0
    )
    header, records = runner.read_recording(first)
    header["prompt_hash"] = "deadbeef"
    doctored = tmp_path / "doctored.jsonl"
    runner.write_recording(doctored, header, records)
    chat = Counting()
    _use(env, chat)
    code = run_eval.main([*ARGS, "--resume", str(doctored), "--record", str(tmp_path / "x.jsonl")])
    assert code == 2
    assert "the coach prompt changed" in capsys.readouterr().err
    assert chat.total == 0


def test_resume_refuses_a_dataset_or_judge_change(env, tmp_path: Path, capsys):
    first = tmp_path / "first.jsonl"
    _use(env, Counting())
    assert (
        run_eval.main([*ARGS, "--record", str(first), "--summary", str(tmp_path / "a.json")]) == 0
    )
    _use(env, Counting())
    code = run_eval.main(
        [*ARGS, "--judge-model", "some-other-judge", "--resume", str(first),
         "--record", str(tmp_path / "x.jsonl")]
    )  # fmt: skip
    assert code == 2
    assert "the judge model differs" in capsys.readouterr().err
