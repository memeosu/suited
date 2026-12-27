"""The LangGraph coach (``COACH_ENGINE=graph``), against the same scripted client as the plain loop.

With revisions off it must behave exactly like ``run_coach``; the parity cases below run both on
the same script. With revisions on, an answer with an ungrounded percentage is sent back once.
"""

from __future__ import annotations

import copy
import json
from dataclasses import asdict

import pytest

pytest.importorskip("langgraph")

from pokerapi.coach.agent import CANNOT_FINISH_MESSAGE, REFUSAL_MESSAGE, run_coach  # noqa: E402
from pokerapi.coach.agent_graph import run_coach_graph  # noqa: E402
from pokerapi.coach_routes import _coach_runner  # noqa: E402
from pokerapi.settings import Settings  # noqa: E402

from .conftest import make_client  # noqa: E402
from .test_coach import (  # noqa: E402
    FakeChat,
    call,
    coach_url,
    ctx_for_showdown,
    finished_game,
    reply,
)
from .test_coach_stream import StreamingChat, events  # noqa: E402

EQUITY = call("c1", "equity", json.dumps({"players": ["AsAh", "QQ+"], "board": "Td7c2h"}))
RANGE = call("c1", "parse_range", '{"range": "TT+"}')

# Each script is the replies the model gives, in order.
SCRIPTS = {
    "tool then answer": [reply(tool_calls=[RANGE]), reply("TT+ is 30 combos.")],
    "answer at once": [reply("Aces held up.")],
    "empty then answer": [reply(""), reply("Aces held up.")],
    "empty twice": [reply(""), reply(""), reply("Aces held up.")],
    "refused": [reply("", finish="content_filter")],
    "cut off": [reply("Aces held", finish="length")],
    "cut off asking for tools": [reply(tool_calls=[RANGE], finish="length"), reply("Wrapped.")],
    "round cap": [*[reply(tool_calls=[RANGE])] * 3, reply("TT+ is strong.")],
    "round cap, empty wrap-up": [*[reply(tool_calls=[RANGE])] * 3, reply("")],
    "reasoning kept": [
        reply(tool_calls=[RANGE], reasoning="think", cache_hit=7),
        reply("TT+ is 30 combos.", reasoning="more"),
    ],
}


def _run(runner, script, **kwargs):
    chat = FakeChat(*copy.deepcopy(script))
    result = runner(chat, ctx=ctx_for_showdown(), question="How did it go?", **kwargs)
    return result, chat


@pytest.mark.parametrize("name", list(SCRIPTS))
def test_without_revisions_the_graph_matches_the_plain_loop(name):
    script = SCRIPTS[name]
    loop, loop_chat = _run(run_coach, script, max_rounds=3)
    graph, graph_chat = _run(run_coach_graph, script, max_rounds=3, max_revisions=0)
    assert asdict(graph) == asdict(loop)
    assert graph_chat.requests == loop_chat.requests


def test_the_round_cap_and_refusal_messages_come_through():
    wrapped, _ = _run(run_coach_graph, SCRIPTS["round cap"], max_rounds=3)
    assert wrapped.stop_reason == "wrap_up" and wrapped.rounds == 4
    assert wrapped.answer == "TT+ is strong."
    capped, _ = _run(run_coach_graph, SCRIPTS["round cap, empty wrap-up"], max_rounds=3)
    assert capped.stop_reason == "max_rounds" and capped.rounds == 4
    assert capped.answer == CANNOT_FINISH_MESSAGE
    refused, _ = _run(run_coach_graph, SCRIPTS["refused"])
    assert refused.refused and refused.answer == REFUSAL_MESSAGE


def test_an_ungrounded_percentage_is_sent_back_once_and_the_rewrite_is_kept():
    script = [reply("You had 55% equity."), reply("You were well ahead.")]
    result, chat = _run(run_coach_graph, script)

    assert result.answer == "You were well ahead."
    assert result.unverified_numbers == []
    assert result.rounds == 2
    revise = chat.requests[1]["messages"]
    assert revise[-2] == {"role": "assistant", "content": "You had 55% equity."}
    assert revise[-1]["role"] == "user" and "55%" in revise[-1]["content"]
    # The plain loop keeps the ungrounded answer and only flags it.
    plain, _ = _run(run_coach, script[:1])
    assert plain.unverified_numbers == ["55%"]


def test_the_rewrite_may_call_tools_and_then_state_their_number():
    graph_ctx_result, _ = _run(
        run_coach_graph, [reply(tool_calls=[EQUITY]), reply("")], max_rounds=1
    )
    pct = None
    for value in graph_ctx_result.tool_calls[0].output.values():
        if isinstance(value, list) and value and isinstance(value[0], float):
            pct = round(value[0] * 100)
    if pct is None:
        pytest.skip("the equity tool's output shape changed")
    script = [
        reply("You had 99% equity."),
        reply(tool_calls=[EQUITY]),
        reply(f"You had about {pct}% equity."),
    ]
    result, _ = _run(run_coach_graph, script)
    assert result.unverified_numbers == []
    assert result.answer == f"You had about {pct}% equity."
    assert [c.name for c in result.tool_calls] == ["equity"]


def test_only_one_revision_by_default():
    script = [reply("You had 55% equity."), reply("Still 56%.")]
    result, chat = _run(run_coach_graph, script)
    assert len(chat.requests) == 2
    assert result.answer == "Still 56%."
    assert result.unverified_numbers == ["56%"]


def test_an_empty_rewrite_keeps_the_draft():
    script = [reply("You had 55% equity."), reply(""), reply("")]
    result, _ = _run(run_coach_graph, script)
    assert result.answer == "You had 55% equity."
    assert result.unverified_numbers == ["55%"]


def test_no_revision_when_the_rounds_or_the_time_are_used_up():
    _, chat = _run(run_coach_graph, [reply("You had 55% equity.")], max_rounds=1)
    assert len(chat.requests) == 1

    times = iter([0.0, 9.5])  # the first call has time; by the check only half a second is left
    _, chat = _run(
        run_coach_graph,
        [reply("You had 55% equity.")],
        deadline=10.0,
        clock=lambda: next(times),
    )
    assert len(chat.requests) == 1


def test_a_cut_off_answer_is_not_revised():
    result, chat = _run(run_coach_graph, [reply("You had 55%", finish="length")])
    assert len(chat.requests) == 1
    assert result.stop_reason == "length"


def test_coach_engine_setting_picks_the_runner():
    assert Settings.from_env({}).coach_engine == "loop"
    assert Settings.from_env({"COACH_ENGINE": "Graph"}).coach_engine == "graph"
    with pytest.raises(ValueError, match="COACH_ENGINE"):
        Settings.from_env({"COACH_ENGINE": "crew"})
    assert _coach_runner("loop") is run_coach
    assert _coach_runner("graph") is run_coach_graph


@pytest.mark.parametrize(
    ("engine", "answer", "model_calls"),
    [("loop", "You had 55% equity.", 1), ("graph", "Aces held up.", 2)],
)
def test_the_endpoint_answers_through_the_engine_the_setting_picks(engine, answer, model_calls):
    with make_client(coach_engine=engine) as client:
        game, headers = finished_game(client)
        fake = FakeChat(reply("You had 55% equity."), reply("Aces held up."))
        client.app.state.coach_client = fake
        res = client.post(coach_url(game), json={"question": "How did I do?"}, headers=headers)
    assert res.status_code == 200, res.text
    assert res.json()["answer"] == answer
    assert len(fake.requests) == model_calls


def _stream(runner, script, **kwargs):
    seen: list[dict] = []
    chat = StreamingChat(*copy.deepcopy(script))
    result = runner(
        chat, ctx=ctx_for_showdown(), question="How did it go?", on_event=seen.append, **kwargs
    )
    assert all(r["streamed"] for r in chat.requests)
    return result, seen


def _shown(seen: list[dict]) -> str:
    """The text on the page after these events."""
    text = ""
    for event in seen:
        if event["type"] == "reset":
            text = ""
        elif event["type"] == "text":
            text += event["delta"]
    return text


STREAM_SCRIPTS = {
    **SCRIPTS,
    "text with tools": [reply("Let me look.", tool_calls=[RANGE]), reply("TT+ is 30 combos.")],
    "blank then answer": [reply("  "), reply("Aces held up.")],
}


@pytest.mark.parametrize("name", list(STREAM_SCRIPTS))
def test_without_revisions_the_graph_streams_what_the_plain_loop_streams(name):
    script = STREAM_SCRIPTS[name]
    loop, loop_seen = _stream(run_coach, script, max_rounds=3)
    graph, graph_seen = _stream(run_coach_graph, script, max_rounds=3, max_revisions=0)
    assert graph_seen == loop_seen
    assert asdict(graph) == asdict(loop)


def test_a_draft_sent_back_is_reset_before_the_rewrite_is_streamed():
    script = [reply("You had 55% equity."), reply("You were well ahead.")]
    result, seen = _stream(run_coach_graph, script)
    assert [e["type"] for e in seen] == ["text", "text", "reset", "text", "text"]
    assert _shown(seen) == result.answer == "You were well ahead."


def test_a_grounded_answer_is_not_reset():
    _, seen = _stream(run_coach_graph, [reply("Aces held up.")])
    assert [e["type"] for e in seen] == ["text", "text"]


def test_the_stream_endpoint_streams_the_graph_and_ends_with_the_rewrite():
    with make_client(coach_engine="graph") as client:
        game, headers = finished_game(client)
        client.app.state.coach_client = StreamingChat(
            reply(tool_calls=[RANGE]),
            reply("You had 55% equity."),
            reply("Aces held up."),
        )
        url = coach_url(game) + "/stream"
        res = client.post(url, json={"question": "How did I do?"}, headers=headers)
    assert res.status_code == 200, res.text
    got = events(res.text)
    kinds = [e["type"] for e in got]
    assert kinds == ["tool", "text", "text", "reset", "text", "text", "done"]
    assert _shown(got) == got[-1]["answer"]["answer"] == "Aces held up."
