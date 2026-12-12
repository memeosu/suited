"""The eval harness's ``--engine`` switch: plain loop or LangGraph coach."""

from __future__ import annotations

import json

import pytest

pytest.importorskip("langgraph")

from evals.build_dataset import DATASET  # noqa: E402
from evals.coach_api import coach_runner, run_coach  # noqa: E402
from evals.runner import (  # noqa: E402
    ResumeError,
    RetryingChat,
    config_rows,
    execute,
    load_resume,
    make_header,
    prompt_hash,
    select_items,
    write_recording,
)
from evals.scripted import ScriptedChat, plans_from_items  # noqa: E402


def test_the_loop_keeps_its_prompt_hash_and_the_graph_gets_its_own():
    assert coach_runner("loop") is run_coach
    assert prompt_hash() == prompt_hash(engine="loop")
    assert prompt_hash(engine="graph") != prompt_hash()
    with pytest.raises(ValueError):
        coach_runner("crew")


def test_both_engines_give_the_same_records_on_the_scripted_client():
    items_all = [json.loads(line) for line in DATASET.read_text(encoding="utf-8").splitlines()]
    items = [i for i in select_items(items_all, None, 0) if i.get("hand")][:12]
    rows = config_rows(["deepseek-flash"], [True], ["high"])

    def run(engine):
        chat = ScriptedChat(plans_from_items(items))
        records = execute(
            items, rows, RetryingChat(chat), max_tokens=2000, workers=1, engine=engine
        )
        assert not chat.violations
        return [
            {k: v for k, v in r.items() if k not in ("latency_ms", "prompt_hash")} for r in records
        ]

    assert run("graph") == run("loop")


def test_resume_refuses_a_different_engine(tmp_path):
    path = tmp_path / "run.jsonl"
    header = make_header(
        dataset=DATASET,
        items=[],
        rows=[],
        judge_model=None,
        args={"engine": "graph"},
        engine="graph",
    )
    write_recording(path, header, [])
    load_resume(path, dataset=DATASET, judge_model=None, engine="graph")
    with pytest.raises(ResumeError, match="engine"):
        load_resume(path, dataset=DATASET, judge_model=None, engine="loop")
