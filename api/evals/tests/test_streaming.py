"""A live run writes each row as it finishes, so a run that dies can be resumed. Scripted only."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from evals import run_eval, runner

from .test_resume import ARGS, Counting, _use


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch):
    def refuse(**_kwargs):
        raise AssertionError("tests must not build the live API client")

    monkeypatch.setattr(run_eval, "OpenAICompatClient", refuse)


@pytest.fixture()
def env(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key-not-real")
    monkeypatch.delenv("COACH_API_KEY", raising=False)
    return monkeypatch


class Crashing(Counting):
    """Answers normally, then dies with an error nothing catches, as a lost GPU or Ctrl+C would."""

    def __init__(self, crash_after: int) -> None:
        super().__init__()
        self.crash_after = crash_after

    def complete(self, **kwargs):
        if self.total >= self.crash_after:
            raise KeyboardInterrupt
        return super().complete(**kwargs)


def _lines(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def test_the_writer_puts_the_header_and_each_row_on_disk_at_once(tmp_path: Path):
    path = tmp_path / "run.jsonl"
    writer = runner.RecordingWriter(path, {"type": "header", "n": 1})
    assert _lines(path) == [{"type": "header", "n": 1}]

    writer.append({"type": "result", "id": "a"})

    assert _lines(path)[-1] == {"type": "result", "id": "a"}  # readable before close
    writer.close()
    header, records = runner.read_recording(path)
    assert header["n"] == 1
    assert [r["id"] for r in records] == ["a"]
    assert b"\r\n" not in path.read_bytes()


def test_a_run_that_dies_leaves_rows_that_resume_reuses(env, tmp_path: Path):
    partial = tmp_path / "partial.jsonl"
    dying = Crashing(crash_after=4)  # no judge, so 4 model calls is at least 2 finished rows
    _use(env, dying)

    with pytest.raises(KeyboardInterrupt):
        run_eval.main([*ARGS, "--no-judge", "--record", str(partial)])

    header, saved = runner.read_recording(partial)
    assert header["type"] == "header"
    assert 0 < len(saved) < 6

    resumed = tmp_path / "resumed.jsonl"
    fresh = Counting()
    _use(env, fresh)
    code = run_eval.main([*ARGS, "--no-judge", "--resume", str(partial), "--record", str(resumed)])

    assert code == 0
    header, records = runner.read_recording(resumed)
    results = [r for r in records if r["type"] == "result"]
    assert len(results) == 6
    assert header["reused_rows"] == len(saved)
    assert header["resumed_from"] == str(partial)
    assert {r["id"] for r in saved} <= {r["id"] for r in results}


def test_resume_refuses_to_record_over_its_own_file(env, tmp_path: Path, capsys):
    same = tmp_path / "run.jsonl"
    same.write_text('{"type": "header"}\n', encoding="utf-8")

    code = run_eval.main([*ARGS, "--resume", str(same), "--record", str(same)])

    assert code == 2
    assert "--record must name a new file" in capsys.readouterr().err
    assert same.read_text(encoding="utf-8") == '{"type": "header"}\n'
