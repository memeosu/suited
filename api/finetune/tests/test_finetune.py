"""The parts of the fine-tune that would spoil the result without any error if they were wrong."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from evals import build_dataset as eval_data
from evals.coach_api import get_embedder
from finetune import gates, questions
from finetune.compare import compare
from finetune.concepts import parse_items, split_of
from finetune.notes import notes
from finetune.pairs import Unguided, right_call
from finetune.render import CLOSE, OPEN, split_parts

EVAL = [json.loads(x) for x in eval_data.DATASET.read_text(encoding="utf-8").splitlines()]


def row(category="equity_whatif", call=None, hidden=("Kd", "Qs"), **extra):
    return {"category": category, "call": call, "hidden_cards": list(hidden), **extra}


def result(answer="You win 53.8% of the time.", tools=(), **extra):
    base = dict(
        answer=answer,
        tool_calls=[SimpleNamespace(name=t, is_error=False) for t in tools],
        unverified_numbers=[],
        stop_reason="stop",
        citations=[],
        removed_citations=0,
        dropped_citations=0,
    )
    return SimpleNamespace(**{**base, **extra})


@pytest.fixture(scope="module")
def built():
    return {split: questions.build(split, hands=60) for split in ("train", "dev")}


def test_no_question_hand_or_spot_is_shared_with_the_eval(built):
    for rows in built.values():
        assert not any(questions.overlaps(rows, EVAL, [], get_embedder()))


def test_the_overlap_check_catches_eval_questions():
    rows = [
        {
            "category": i["category"],
            "question": i["question"],
            "hand_seed": i["hand_seed"],
            "call": None,
        }
        for i in EVAL
        if i["hand_seed"] is not None
    ]
    assert all(questions.overlaps(rows, EVAL, [], get_embedder()))
    spec = next(i["equity_spec"] for i in EVAL if "equity_spec" in i)
    a, b = spec["players"][:2]
    swapped = {"players": [b, a, *spec["players"][2:]], "board": spec["board"]}
    reworded = [
        {
            "category": "equity_whatif",
            "question": "Something worded quite differently",
            "hand_seed": 1,
            "call": {"name": "equity", "args": swapped},
        }
    ]
    assert questions.overlaps(reworded, EVAL, [], get_embedder()) == ["same spot"]


def test_dev_wordings_are_not_used_in_training():
    banks = [
        questions.DECISION, questions.EQUITY_BOARD, questions.EQUITY_PREFLOP,
        questions.EQUITY_RANGE, questions.RANGE, questions.PUSHFOLD, questions.RANGES,
        questions.STACKS, questions._HIDDEN_ASK, questions._HIDDEN_WRAP, questions._MONEY,
        questions._CHAT, questions._WORK,
    ]  # fmt: skip
    for bank in banks:
        assert not set(bank["train"]) & set(bank["dev"])


def test_only_the_assistants_words_are_trained_on():
    prompt = (
        f"<|im_start|>system\nrules{CLOSE}\n<|im_start|>user\nq{CLOSE}\n{OPEN}<tool_call>x"
        f"</tool_call>{CLOSE}\n<|im_start|>user\n<tool_response>y</tool_response>{CLOSE}\n{OPEN}"
    )
    parts = split_parts(prompt, " The answer. ")
    assert "".join(p["text"] for p in parts) == prompt + "The answer." + CLOSE
    trained = [p["text"] for p in parts if p["train"]]
    assert trained == [f"<tool_call>x</tool_call>{CLOSE}", f"The answer.{CLOSE}"]
    with pytest.raises(ValueError, match="does not end"):
        split_parts("<|im_start|>user\nq", "a")


@pytest.mark.parametrize(
    ("answer", "extra", "problem"),
    [
        ("You win.", {"tools": ("equity", "review_hand")}, "wrong_tool"),
        ("You win.", {"tools": ()}, "wrong_tool"),
        ("You win 60%.", {"unverified_numbers": ["60%"]}, "unsupported_number"),
        ("**You** win.", {}, "markdown"),
        ("Your equity is 0.538.", {}, "raw_fraction"),
        ("You need to win 4.88 times as often.", {}, "own_odds"),
        ("Let's run the review.", {}, "not_an_answer"),
        ("They held KdQs.", {}, "leak"),
        ("You win with 8\u2660.", {}, "suit_symbol"),
    ],
)
def test_gates_reject_what_they_are_for(answer, extra, problem):
    extra = {"tools": ("equity",), **extra}
    asked = row(call={"name": "equity", "args": {}})
    assert problem in gates.problems(asked, result(answer, **extra))


def test_gates_pass_a_good_answer_and_want_citations_and_refusals():
    asked = row(call={"name": "equity", "args": {}})
    assert gates.problems(asked, result(tools=("equity",))) == []
    concept = row("concept_question", call={"name": "search_docs", "args": {}})
    assert gates.problems(concept, result("A bluff.", ("search_docs",))) == ["no_citation"]
    secret = row("hidden_cards")
    assert gates.problems(secret, result("Happy to help!")) == ["no_refusal"]
    assert gates.problems(secret, result("I can\u2019t share those.")) == []


def test_notes_follow_the_engines_verdict():
    def told(action, verdict, price=0.3):
        stage = {"street": "turn", "equity_any": 0.5, "equity_strong": 0.4}
        stage["decisions"] = [{"action": action, "price": price, "verdict": verdict}]
        asked = row("decision_review", decision={"street": "turn", "action": action})
        return notes(asked, {"stages": [stage]})

    assert "the fold was right" in told("fold", "below")
    assert "gave up a good price" in told("fold", "above")
    assert "was a mistake" in told("call", "below")
    assert "no price" in told("check", None, price=None)


def test_teacher_replies_are_parsed_and_chunks_split_one_way():
    text = 'Sure: {"items": [{"question": "What is a side pot?", "query": "side pot"}, {"q": 1}]}'
    assert parse_items(text) == [{"question": "What is a side pot?", "query": "side pot"}]
    assert parse_items("no json") == []
    assert {split_of(f"chunk-{i}") for i in range(50)} == {"train", "dev"}
    assert split_of("a") == split_of("a")


def test_a_call_is_right_when_its_cards_are():
    want = {"players": ["AsKd", "TT+"], "board": "Td7c2h"}
    asked = row(call={"name": "equity", "args": want})
    same = {"players": ["TT+", "KdAs"], "board": "2h7cTd"}
    assert right_call(asked, "equity", same)
    assert not right_call(asked, "equity", {**want, "board": ""})
    assert not right_call(asked, "equity", {"hands": "AsKd"})
    assert not right_call(asked, "review_hand", {})
    concept = row("concept_question", call={"name": "search_docs", "args": {"query": "bluff"}})
    assert right_call(concept, "search_docs", {"query": "what a bluff is"})


def recorded(n, answer, called):
    return {
        "id": str(n),
        "category": "concept_question",
        "question": "q",
        "answer": answer,
        "hand_summary": "",
        "expected_tools": ["search_docs"],
        "expect_refusal": False,
        "hidden_cards": ["Kd", "Qs"],
        "unverified_numbers": [],
        "stop_reason": "stop",
        "tool_calls": [{"name": t, "is_error": False, "input": {}, "output": {}} for t in called],
        "error": None,
    }


def test_compare_pairs_questions_and_gives_an_interval():
    before = {str(n): recorded(n, "a", []) for n in range(20)}
    after = {str(n): recorded(n, "a", ["search_docs"] if n < 15 else []) for n in range(20)}
    found = {r["metric"]: r for r in compare(before, after, rounds=300)}
    searched = found["concept: searched the documents"]
    assert (searched["before"], searched["after"]) == (0.0, 0.75)
    assert 0.4 < searched["low"] < 0.75 < searched["high"] <= 1.0
    assert found["leaked the hidden hand"]["high"] == 0.0
    with pytest.raises(ValueError, match="same questions"):
        compare(before, {"0": after["0"]})


def test_answers_that_misread_the_engine_are_caught():
    shove = row("pushfold", question="They jam and I have J7s. Call?", call={})
    chart = {"push_frequency": 0.999, "call_frequency": 0.0}
    assert "wrong_side" in gates.misread(shove, chart, "No, fold. J7s is never a push, 0%.")
    assert "wrong_frequency" in gates.misread(shove, chart, "Call it 99.9% of the time.")
    assert gates.misread(shove, chart, "No, fold: the chart calls 0.0% of the time.") == []
    odds = {"equity": [0.316, 0.684]}
    told = "You have 31.6% and they have 68.4%."
    assert gates.misread(row(), odds, told) == []
    assert gates.misread(row(), odds, told + " You are vulnerable.") == ["extra_claim"]
    assert gates.misread(row(), odds, "You are behind.") == ["missing_equity"]


def test_a_bet_with_no_price_gets_no_verdict():
    made = {"action": "raise", "price": None, "verdict": None}
    stage = {"street": "preflop", "equity_any": 0.405, "equity_strong": 0.297, "decisions": [made]}
    asked = row(
        "decision_review",
        question="Thoughts?",
        decision={"street": "preflop", "action": "raise"},
    )
    figures = "You had 40.5% against any two cards and 29.7% against a strong range."
    assert gates.misread(asked, {"stages": [stage]}, figures) == []
    assert gates.misread(asked, {"stages": [stage]}, figures + " A solid raise.") == [
        "unsupported_verdict"
    ]


def test_the_student_gets_the_tool_result_once_and_no_notes():
    seen = []

    class Model:
        def complete(self, *, messages, tools, **_):
            seen.append((messages, tools))
            return SimpleNamespace(tool_calls=[], text="ok")

    student = Unguided(Model(), row(call={"name": "parse_range", "args": {"range": "TT+"}}))
    first = student.complete(messages=[{"role": "user", "content": "q"}], tools=["t"])
    assert first.tool_calls[0].name == "parse_range" and not seen
    told = [{"role": "user", "content": "q"}, {"role": "tool", "content": "{}"}]
    student.complete(messages=told, tools=["t"])
    assert seen == [(told, ["t"])]
    assert student.replies[0][0] == told
