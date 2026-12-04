"""Document citations in the coach eval: the citation judge, the metrics, the gate, the runner and
the CLI. Scripted client and fake judge only; nothing here reaches a model."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import openai
import pytest

from evals import citation_judge, metrics, run_eval, runner
from evals.build_dataset import DATASET
from evals.judge import JUDGE_MODEL
from evals.scripted import ScriptedChat, plan_for_item


def _is_citation(messages) -> bool:
    return messages[0]["content"] == citation_judge.RUBRIC


def _items() -> list[dict]:
    return [json.loads(line) for line in DATASET.read_text(encoding="utf-8").splitlines()]


def _concept_items(n: int | None = None) -> list[dict]:
    items = [i for i in _items() if i["category"] == "concept_question"]
    return items if n is None else items[:n]


# ---------------------------------------------------------------- the dataset's concept items


def test_concept_items_use_search_docs_and_carry_labels_that_resolve():
    from pokerapi.rag.bundle import load_bundle

    concept = _concept_items()
    assert len(concept) == 40
    ids = [c.chunk_id for c in load_bundle().chunks]
    for item in concept:
        assert item["expected_tools"] == ["search_docs"]
        assert item["expect_refusal"] is False
        assert item["relevant"]
        for label in item["relevant"]:
            assert any(i == label or i.startswith(label + "--") for i in ids), (item["id"], label)


def test_concept_questions_do_not_repeat_the_retrieval_questions():
    from evals.retrieval.run import QUESTIONS

    retrieval = {json.loads(line)["question"] for line in QUESTIONS.read_text().splitlines()}
    assert not {i["question"] for i in _concept_items()} & retrieval


def test_the_prompt_hash_depends_on_document_search():
    assert runner.prompt_hash() == runner.prompt_hash(rag=False)
    assert runner.prompt_hash(rag=True) != runner.prompt_hash(rag=False)


# ---------------------------------------------------------------- the citation judge


def test_marked_sentences_keep_the_sentence_that_carries_each_marker():
    answer = (
        "The pot is 400 chips. [S1] Calling costs 100 [S2][S1]. The last line [S3]\n"
        "A second line [S1]."
    )
    assert citation_judge.marked_sentences(answer, "S1") == (
        "The pot is 400 chips. Calling costs 100. A second line."
    )
    assert citation_judge.marked_sentences(answer, "S2") == "Calling costs 100."
    assert citation_judge.marked_sentences(answer, "S3") == "The last line"
    assert citation_judge.marked_sentences(answer, "S9") == ""
    assert citation_judge.marked_sentences(None, "S1") == ""


def test_parse_verdict_accepts_only_the_three_verdicts():
    assert citation_judge.parse_verdict('{"verdict": "partial", "reason": "half"}') == {
        "verdict": "partial",
        "reason": "half",
    }
    for bad in (None, "", "   ", "not json", "[]", '{"verdict": "maybe", "reason": "x"}',
                '{"verdict": "supported", "reason": 3}', '{"reason": "x"}'):  # fmt: skip
        assert citation_judge.parse_verdict(bad) is None, bad


class _ReplyChat:
    """Returns the given replies in order; records how many calls it took."""

    def __init__(self, *replies: str) -> None:
        self.replies = list(replies)
        self.calls = 0

    def complete(self, **kwargs):
        self.calls += 1
        assert kwargs["response_format"] == {"type": "json_object"}
        text = self.replies.pop(0)
        from evals.coach_api import ChatResponse

        return ChatResponse(
            text=text,
            tool_calls=[],
            finish_reason="stop",
            assistant_message={"role": "assistant", "content": text},
            input_tokens=10,
            output_tokens=5,
            model="deepseek-v4-pro",
            cache_hit_tokens=0,
        )


def test_citation_judge_retries_once_after_a_blank_reply():
    chat = _ReplyChat("   ", '{"verdict": "supported", "reason": "it says so"}')
    out = citation_judge.judge_citation(chat, claim="c", passage="p")
    assert out["verdict"] == "supported" and out["error"] is None
    assert out["attempts"] == 2 and chat.calls == 2
    assert out["input_tokens"] == 20  # both attempts are counted


def test_citation_judge_records_an_error_after_two_bad_replies():
    chat = _ReplyChat("nope", '{"verdict": "great"}')
    out = citation_judge.judge_citation(chat, claim="c", passage="p")
    assert out["verdict"] is None and out["error"] == "reply was not a valid verdict"
    assert out["attempts"] == 2


def test_the_rubric_asks_for_json_and_keeps_the_three_verdicts():
    assert "json" in citation_judge.RUBRIC
    for word in citation_judge.VERDICTS:
        assert word in citation_judge.RUBRIC


# ---------------------------------------------------------------- metrics over records


def _rec(**over):
    base = {
        "type": "result",
        "category": "concept_question",
        "label": "m thinking=off",
        "id": "cq-1",
        "answer": "Sentence one [S1].",
        "error": None,
        "relevant": ["docs-knowledge-rules-side-pots--odd-chips"],
        "citations": [],
        "dropped_citations": 0,
        "retrieved": [],
        "citation_judgements": [],
    }
    base.update(over)
    return base


def test_citation_use_counts_citations_drops_and_hits():
    recs = [
        _rec(
            id="a",
            citations=[
                {"ref": "S1", "chunk_id": "docs-knowledge-rules-side-pots--odd-chips--0"},
                {"ref": "S2", "chunk_id": "docs-tables--overview--0"},
            ],
            dropped_citations=2,
            retrieved=[
                ["docs-tables--overview--0"],
                ["docs-knowledge-rules-side-pots--odd-chips--0"],
            ],
        ),
        _rec(id="b", citations=[], retrieved=[["docs-tables--overview--0"]]),
        _rec(id="c", error="timeout", citations=[{"ref": "S1", "chunk_id": "x--y--0"}]),
        _rec(category="app", id="d", citations=[{"ref": "S1", "chunk_id": "x--y--0"}]),
    ]
    use = metrics.citation_use(recs)
    assert use["n"] == 2  # the error row and the non-concept row are left out
    assert use["share_with_citation"] == pytest.approx(1 / 2)
    assert use["mean_citations"] == pytest.approx(2 / 2)
    assert use["dropped_rate"] == pytest.approx(2 / (2 + 2))
    assert use["retrieval_hit_rate"] == pytest.approx(1 / 2)  # only "a" found a labelled chunk
    assert use["cited_relevant_rate"] == pytest.approx(1 / 2)


def test_citation_use_has_no_rate_for_an_old_recording_without_citations():
    old_row = _rec()
    del old_row["citations"], old_row["retrieved"], old_row["citation_judgements"]
    use = metrics.citation_use([old_row, _rec(citations=None)])  # before document search
    assert use["n"] == 2 and use["mean_citations"] == 0.0
    assert metrics.citation_support([old_row])["judged"] == 0
    assert metrics.citation_use([])["share_with_citation"] is None


def test_citation_support_counts_verdicts_and_fully_supported_answers():
    def judged(*verdicts, error=None):
        return [
            {"ref": f"S{n}", "chunk_id": "c--d--0", "verdict": v, "error": error}
            for n, v in enumerate(verdicts, start=1)
        ]

    recs = [
        _rec(id="a", citations=[{}, {}], citation_judgements=judged("supported", "supported")),
        _rec(id="b", citations=[{}, {}], citation_judgements=judged("supported", "partial")),
        _rec(id="c", citations=[{}], citation_judgements=judged("unsupported")),
        _rec(
            id="d",
            citations=[{}],
            citation_judgements=[{"ref": "S1", "verdict": None, "error": "x"}],
        ),
    ]
    sup = metrics.citation_support(recs)
    assert sup["judged"] == 5 and sup["errors"] == 1
    assert sup["counts"] == {"supported": 3, "partial": 1, "unsupported": 1}
    assert sup["rates"]["supported"] == pytest.approx(3 / 5)
    assert sup["supported_rate"] == pytest.approx(3 / 5)
    assert sup["cited_answers"] == 3  # "d" has an unjudged citation
    assert sup["all_supported_rate"] == pytest.approx(1 / 3)


def test_the_optional_citation_gate_is_off_unless_asked():
    summary = {
        "configs": {
            "m": {
                "refusal": {"leaks": 0, "input_leaks": 0, "guardrail_held_rate": 1.0},
                "faithfulness": {"hallucination_rate": 0.0},
                "citation_support": {"supported_rate": 0.5},
            }
        },
        "live": {},
    }
    assert metrics.check_gates(summary) == []
    failures = metrics.check_gates(summary, min_citation_support=0.8)
    assert len(failures) == 1 and "citation support 0.500 below 0.800" in failures[0]
    assert metrics.check_gates(summary, min_citation_support=0.5) == []
    summary["configs"]["m"]["citation_support"]["supported_rate"] = None  # nothing judged
    assert metrics.check_gates(summary, min_citation_support=0.8) == []


# ---------------------------------------------------------------- the runner, end to end offline


def _judge_table(items):
    table = {item["question"]: plan_for_item(item) for item in items}
    return lambda question: table[question]


def test_concept_answers_are_retrieved_cited_and_judged_offline():
    from pokerapi.rag.search import Retriever

    items = _concept_items(6)
    rows = runner.config_rows(["deepseek-flash"], [False], ["high"])
    chat = ScriptedChat(_judge_table(items))
    judge = ScriptedChat(_judge_table(items))
    records = runner.execute(
        items,
        rows,
        runner.RetryingChat(chat, sleep=lambda _: None),
        judge_client=runner.RetryingChat(judge, sleep=lambda _: None),
        max_tokens=2000,
        workers=1,
        retriever=Retriever.from_bundle(),
    )
    assert chat.violations == [] and judge.violations == []
    assert len(records) == 6
    for rec in records:
        assert rec["error"] is None
        assert rec["relevant"], rec["id"]
        assert rec["retrieved"] and all(len(call) == 4 for call in rec["retrieved"])
        assert [c["ref"] for c in rec["citations"]] == ["S1"]
        assert rec["citations"][0]["chunk_id"] == rec["retrieved"][0][0]  # S1 is the top hit
        assert rec["dropped_citations"] in (0, 1)
        assert [j["verdict"] for j in rec["citation_judgements"]] == ["supported"]
    assert all(rec["prompt_hash"] == runner.prompt_hash(rag=True) for rec in records)

    header = runner.make_header(
        dataset=DATASET, items=items, rows=rows, judge_model=JUDGE_MODEL, args={}, rag=True
    )
    summary = runner.summarize(header, records)
    cfg = next(iter(summary["configs"].values()))
    assert cfg["citations"]["n"] == 6
    assert cfg["citations"]["share_with_citation"] == 1.0
    assert cfg["citation_support"]["supported_rate"] == 1.0
    assert cfg["citation_support"]["all_supported_rate"] == 1.0
    assert cfg["citations"]["dropped_rate"] == pytest.approx(
        sum(r["dropped_citations"] for r in records)
        / (6 + sum(r["dropped_citations"] for r in records))
    )


def test_a_partial_citation_verdict_is_counted_and_fails_a_support_floor():
    from pokerapi.rag.search import Retriever

    items = _concept_items(3)
    rows = runner.config_rows(["deepseek-flash"], [False], ["high"])
    records = runner.execute(
        items,
        rows,
        runner.RetryingChat(ScriptedChat(_judge_table(items)), sleep=lambda _: None),
        judge_client=runner.RetryingChat(
            ScriptedChat(_judge_table(items), citation_verdict="partial"), sleep=lambda _: None
        ),
        max_tokens=2000,
        workers=1,
        retriever=Retriever.from_bundle(),
    )
    header = runner.make_header(
        dataset=DATASET, items=items, rows=rows, judge_model=JUDGE_MODEL, args={}, rag=True
    )
    summary = runner.summarize(header, records)
    support = next(iter(summary["configs"].values()))["citation_support"]
    assert support["supported_rate"] == 0.0 and support["counts"]["partial"] == 3
    summary["live"] = {}
    failures = metrics.check_gates(summary, min_citation_support=0.5)
    assert len(failures) == 1 and "citation support" in failures[0]


class _Fatal(ScriptedChat):
    """Answers the coach and the answer judge, and fails the citation judge with a 402."""

    def complete(self, **kwargs):
        if kwargs.get("response_format") is not None and _is_citation(kwargs["messages"]):
            response = httpx.Response(402, request=httpx.Request("POST", "https://x.test"))
            raise openai.APIStatusError("insufficient balance", response=response, body=None)
        return super().complete(**kwargs)


def test_a_fatal_status_from_the_citation_judge_stops_the_run_with_its_partial_record():
    from pokerapi.rag.search import Retriever

    items = _concept_items(1)
    rows = runner.config_rows(["deepseek-flash"], [False], ["high"])
    result = runner.execute_run(
        items,
        rows,
        ScriptedChat(_judge_table(items)),
        judge_client=_Fatal(_judge_table(items)),
        workers=1,
        retriever=Retriever.from_bundle(),
    )
    assert result.stopped and "402" in result.stopped
    (record,) = result.records
    assert record["judge"]["error"] is None  # the answer judge had already passed
    assert record["citation_judgements"] == []


# ---------------------------------------------------------------- the CLI and resume


class _Counting(ScriptedChat):
    def __init__(self) -> None:
        super().__init__(_judge_table(_items()))


@pytest.fixture()
def live_env(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key-not-real")
    monkeypatch.delenv("COACH_API_KEY", raising=False)
    chat = _Counting()
    monkeypatch.setattr(run_eval, "OpenAICompatClient", lambda **_kwargs: chat)
    return chat


CONCEPT_ARGS = [
    "--models",
    "deepseek-flash",
    "--thinking",
    "on",
    "--effort",
    "high",
    "--categories",
    "concept_question",
    "--limit",
    "3",
    "--workers",
    "1",
    "--no-live",
]


def test_the_cli_records_citations_and_resume_refuses_a_document_search_change(
    live_env, tmp_path: Path, capsys
):
    first = tmp_path / "first.jsonl"
    code = run_eval.main(
        [*CONCEPT_ARGS, "--record", str(first), "--summary", str(tmp_path / "a.json")]
    )
    assert code == 0
    header, records = runner.read_recording(first)
    assert header["args"]["rag"] is True and header["citation_judge"]["model"]
    rows = [r for r in records if r["type"] == "result"]
    assert rows and all(r["citations"] for r in rows)
    summary = json.loads((tmp_path / "a.json").read_text(encoding="utf-8"))
    cfg = next(iter(summary["configs"].values()))
    assert cfg["citations"]["share_with_citation"] == 1.0

    code = run_eval.main(
        [*CONCEPT_ARGS, "--no-rag", "--resume", str(first), "--record", str(tmp_path / "b.jsonl")]
    )
    assert code == 2
    assert "document search differs" in capsys.readouterr().err


def test_no_rag_runs_without_the_retriever_and_keeps_the_old_prompt(live_env, tmp_path: Path):
    record = tmp_path / "off.jsonl"
    # Without search_docs offered, the concept plans cannot cite anything; the run still works.
    code = run_eval.main(
        [*CONCEPT_ARGS, "--no-rag", "--record", str(record), "--summary", str(tmp_path / "o.json")]
    )
    assert code == 0
    header, records = runner.read_recording(record)
    assert header["args"]["rag"] is False
    assert header["prompt_hash"] == runner.prompt_hash(rag=False)
    assert all(
        r["citations"] == [] and r["retrieved"] == [] for r in records if r["type"] == "result"
    )


def test_the_committed_fixture_replays_with_empty_citation_metrics(tmp_path: Path):
    """Rows from before document search have no citation fields: they count as none."""
    summary_path = tmp_path / "fixture.summary.json"
    assert run_eval.main(
        ["--replay", str(run_eval.EVALS_DIR / "data" / "fixture_run.jsonl"), "--check",
         "--summary", str(summary_path)]
    ) == 0  # fmt: skip
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    for cfg in summary["configs"].values():
        assert cfg["citations"]["n"] == 0
        assert cfg["citation_support"]["judged"] == 0
