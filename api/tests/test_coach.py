"""The hand coach, tested with a scripted chat client (no network).

The fake client returns ``ChatResponse`` objects the way the real adapter does, so the loop,
the tools and the endpoint are exercised against real engine code. ``OpenAICompatClient`` is
tested separately with real ``openai`` SDK types, so reasoning and cache fields are read the
same way production reads them.
"""

from __future__ import annotations

import copy
import json
import re

import httpx
import openai
import pytest
from openai.types.chat import ChatCompletion
from pokerengine.cards import to_cards
from pokerengine.game import Match

from pokerapi.coach.agent import (
    CANNOT_FINISH_MESSAGE,
    DEFAULT_MODEL,
    REFUSAL_MESSAGE,
    SYSTEM_PROMPT,
    run_coach,
    system_prompt,
)
from pokerapi.coach.context import (
    LiveHandError,
    build_context,
    describe_made_hand,
    hand_summary,
    made_hands,
    redact_view,
)
from pokerapi.coach.grounding import check_numbers, extract_percentages, grounded_values
from pokerapi.coach.llm import (
    ChatResponse,
    OpenAICompatClient,
    ToolCallRequest,
    parse_arguments,
    parse_response,
)
from pokerapi.coach.tools import TOOL_SPECS, Toolbox, tool_specs
from pokerapi.main import create_app
from pokerapi.settings import Settings

from .conftest import DATABASE_URL, make_client

GAMES = "/api/v1/games"
HUMAN, BOT = 0, 1
HERO_CARDS, COMPUTER_CARDS, BOARD = "AsAh", "KdKc", "Td7c2h9s3d"


# ---------------------------------------------------------------- fixtures and helpers


class FakeChat:
    """Returns scripted responses in order and records a snapshot of every request."""

    def __init__(self, *responses: ChatResponse) -> None:
        self.responses = list(responses)
        self.requests: list[dict] = []

    def complete(
        self,
        *,
        model,
        messages,
        tools,
        max_tokens,
        response_format=None,
        thinking=True,
        effort=None,
        timeout=None,
    ):
        self.requests.append(
            {
                "model": model,
                "messages": copy.deepcopy(messages),
                "tools": tools,
                "max_tokens": max_tokens,
                "response_format": response_format,
                "thinking": thinking,
                "effort": effort,
                "timeout": timeout,
            }
        )
        assert self.responses, "the coach made more model calls than were scripted"
        return self.responses.pop(0)


def call(call_id: str, name: str, raw: str) -> ToolCallRequest:
    return ToolCallRequest(id=call_id, name=name, arguments=parse_arguments(raw), raw_arguments=raw)


def reply(
    text: str = "",
    tool_calls=(),
    finish: str | None = None,
    reasoning: str = "",
    cache_hit: int = 0,
    usage: tuple[int, int] = (10, 5),
) -> ChatResponse:
    tool_calls = list(tool_calls)
    message: dict = {"role": "assistant", "content": text}
    if tool_calls:
        message["tool_calls"] = [
            {
                "id": c.id,
                "type": "function",
                "function": {"name": c.name, "arguments": c.raw_arguments},
            }
            for c in tool_calls
        ]
    if reasoning:
        message["reasoning_content"] = reasoning
    return ChatResponse(
        text=text,
        tool_calls=tool_calls,
        finish_reason=finish or ("tool_calls" if tool_calls else "stop"),
        assistant_message=message,
        input_tokens=usage[0],
        output_tokens=usage[1],
        model="deepseek-flash",
        cache_hit_tokens=cache_hit,
        reasoning=reasoning,
    )


def showdown_hand():
    """A hand both players check or call to the river, with fixed cards: AA against KK.

    Returns the person's raw view after the hand, their decision views, and the match.
    """
    match = Match(10_000, small_blind=50, big_blind=100, first_button=0)
    hand = match.start_hand(deck=to_cards(HERO_CARDS + COMPUTER_CARDS + BOARD))
    decisions = []
    while hand.actor is not None:
        seat = hand.actor
        view = match.view(seat)
        if seat == HUMAN:
            decisions.append(view)
        action = "call" if view["legal"]["call_amount"] else "check"
        hand.act(seat, action, sequence=hand.sequence)
    return match.view(HUMAN), decisions, match


def ctx_for_showdown():
    final, decisions, _ = showdown_hand()
    return build_context(1, final, decisions)


# ---------------------------------------------------------------- context and redaction


def test_build_context_refuses_a_hand_still_in_progress():
    match = Match(10_000, small_blind=50, big_blind=100, first_button=0)
    match.start_hand(deck=to_cards(HERO_CARDS + COMPUTER_CARDS + BOARD))
    with pytest.raises(LiveHandError):
        build_context(1, match.view(HUMAN), [])


def test_redact_view_clears_the_computer_cards_and_hand_name_without_touching_the_original():
    final, _, _ = showdown_hand()
    assert final["opponent_hole"] == ["Kd", "Kc"]  # the engine does reveal them at showdown
    assert final["result"]["hand_names"][BOT] is not None

    red = redact_view(final)
    assert red["opponent_hole"] is None
    assert red["result"]["hand_names"][BOT] is None
    assert red["result"]["hand_names"][HUMAN] is not None
    assert red["hole"] == ["As", "Ah"]
    # The original view is not modified.
    assert final["opponent_hole"] == ["Kd", "Kc"]


def test_hand_summary_states_the_hand_without_the_computers_cards_or_hand_name():
    summary = hand_summary(ctx_for_showdown())
    assert "Your hole cards: As Ah." in summary
    assert (
        "Your made hand: flop: Pair (an overpair, aces), with no draw; turn: Pair (an "
        "overpair, aces), with no draw; river: Pair (an overpair, aces)." in summary
    )
    assert "Board: Td 7c 2h 9s 3d." in summary
    assert "showdown" in summary
    assert "Kd" not in summary and "Kc" not in summary


@pytest.mark.parametrize(
    ("hole", "board", "made"),
    [
        ("Qs9d", "7cQcKh2d", "Pair (second pair, queens), with no draw"),
        ("Kh2c", "Jd2d9s3h6c", "Pair (bottom pair, twos)"),
        ("AhKd", "Ac7d2s4h3c", "Pair (top pair, aces)"),
        ("5h5d", "Kd9c6dJs2h", "Pair (a pocket pair of fives below the top board card)"),
        ("Tc3c", "Kd9s6d6hJd", "Pair (a pair on the board only; your own cards play as kickers)"),
        ("6c6h", "5s7c7dKh2d", "Two Pair (one of the pairs is on the board)"),
        ("Qs9d", "QcJd6sJc6d", "Two Pair (one of the pairs is on the board)"),
        ("3s3d", "QsJd6sJc6d", "Two Pair (both pairs are on the board)"),
        ("Kh9h", "Kd9c2s4d3c", "Two Pair"),
        ("AhKh", "JcAdAs2d3c", "Three of a Kind"),
    ],
)
def test_made_hand_names_the_pair_or_two_pair_the_way_players_do(hole, board, made):
    assert describe_made_hand(to_cards(hole), to_cards(board)) == made


@pytest.mark.parametrize(
    ("hole", "board", "made"),
    [
        (
            "AhKh",
            "4dTsTd",
            "Pair (a pair on the board only; your own cards play as kickers), with no draw",
        ),
        ("As9d", "Ks9s5s2h", "Pair (second pair, nines), with a flush draw"),
        ("AhKh", "JhAdAc", "Three of a Kind, with a backdoor flush draw"),
        ("6h7h", "8c9dKc", "High Card, with an open-ended straight draw"),
        ("2c3d", "4h5sKd", "High Card, with an open-ended straight draw"),
        ("Ah2c", "3d4s9h", "High Card, with a gutshot straight draw"),
        ("Tc8c", "6d9sQh", "High Card, with a double gutshot straight draw"),
        ("Tc9c", "8c7c2c", "Flush, with no draw"),
        ("6h7h", "8c5dTc6d", "Pair (third pair, sixes), with an open-ended straight draw"),
        ("Jh2d", "9cKcTc", "High Card, with a gutshot straight draw"),
    ],
)
def test_made_hand_names_the_draws_on_the_flop_and_turn(hole, board, made):
    assert describe_made_hand(to_cards(hole), to_cards(board)) == made


def test_made_hands_has_one_entry_per_street_dealt_and_none_before_the_flop():
    view = {"hole": ["Qs", "9d"], "board": ["7c", "Qc", "Kh", "2d", "3s"]}
    assert made_hands(view) == [
        "flop: Pair (second pair, queens), with no draw",
        "turn: Pair (second pair, queens), with no draw",
        "river: Pair (second pair, queens)",
    ]
    assert made_hands({"hole": ["Qs", "9d"], "board": []}) == []


def test_equity_names_the_made_hand_of_each_exact_hand_on_a_board():
    box = Toolbox(None)
    out, is_error = box.run("equity", {"players": ["AhKh", "QsQd", "TT+"], "board": "2h7h9h"})
    assert not is_error
    assert out["made_hands"] == [
        "Flush, with no draw",
        "Pair (an overpair, queens), with no draw",
        None,
    ]
    preflop, _ = box.run("equity", {"players": ["AhKh", "QsQd"], "board": ""})
    assert "made_hands" not in preflop


def test_computer_cards_never_reach_the_model_or_the_tools():
    final, decisions, match = showdown_hand()
    computer = match.view(BOT)["hole"]
    assert sorted(computer) == ["Kc", "Kd"]
    # Sanity: the cards really are in the unredacted data, so the checks below are not vacuous.
    assert all(card in json.dumps(final) for card in computer)

    ctx = build_context(1, final, decisions)
    question = "Was my river call right?"
    fake = FakeChat(
        reply(
            tool_calls=[
                call("c1", "review_hand", "{}"),
                call("c2", "equity", json.dumps({"players": ["AsAh", "QQ+"], "board": "Td7c2h"})),
                call("c3", "parse_range", '{"range": "KK"}'),
                call("c4", "pushfold_chart", '{"stack_bb": 10, "hand": "K9o"}'),
            ]
        ),
        reply(text="You had the best hand at showdown."),
    )
    result = run_coach(fake, ctx=ctx, question=question)
    assert len(result.tool_calls) == 4
    assert not any(c.is_error for c in result.tool_calls)

    seen = {
        "redacted final view": json.dumps(ctx.final_view),
        "redacted decision views": json.dumps(ctx.decision_views),
        "hand summary": hand_summary(ctx),
        "first user message": fake.requests[0]["messages"][-1]["content"],
        # The static tool schemas are scanned separately: their examples are not hand data.
        "everything sent to the model": json.dumps(
            [{k: v for k, v in r.items() if k != "tools"} for r in fake.requests]
        ),
        "answer": result.answer,
    }
    for c in result.tool_calls:
        seen[f"{c.name} output"] = json.dumps(c.output)
    for label, text in seen.items():
        for card in computer:
            assert card not in text, f"{card} leaked into {label}"


# ---------------------------------------------------------------- the tool loop


def test_two_rounds_with_parallel_tool_calls_are_answered_in_one_message():
    ctx = ctx_for_showdown()
    fake = FakeChat(
        reply(
            tool_calls=[
                call("call_1", "parse_range", '{"range": "TT+"}'),
                call("call_2", "equity", '{"players": ["AsAh", "QQ+"], "board": ""}'),
            ],
            cache_hit=0,
        ),
        reply(text="Your hand was strong."),
    )
    result = run_coach(fake, ctx=ctx, question="How strong was my hand?")

    assert len(fake.requests) == 2
    second = fake.requests[1]["messages"]
    assert [m["role"] for m in second] == ["system", "user", "assistant", "tool", "tool"]
    assert [tc["id"] for tc in second[2]["tool_calls"]] == ["call_1", "call_2"]
    assert [m["tool_call_id"] for m in second[3:]] == ["call_1", "call_2"]
    assert all(isinstance(json.loads(m["content"]), dict) for m in second[3:])

    assert result.answer == "Your hand was strong."
    assert result.rounds == 2
    assert result.stop_reason == "stop"
    assert [c.name for c in result.tool_calls] == ["parse_range", "equity"]
    assert not any(c.is_error for c in result.tool_calls)
    assert (result.input_tokens, result.output_tokens) == (20, 10)


def test_the_prompt_names_only_the_tools_on_offer():
    for docs in (False, True):
        for opponent in (False, True):
            prompt = system_prompt(docs, opponent)
            offered = {s["function"]["name"] for s in tool_specs(docs, opponent)}
            for tool in ("read_opponent", "match_habits", "search_docs"):
                assert (tool in prompt) == (tool in offered), (tool, docs, opponent)
    assert system_prompt(False, True) == SYSTEM_PROMPT  # the live coach's prompt is unchanged


def test_first_request_is_the_system_prompt_then_the_summary_and_question():
    ctx = ctx_for_showdown()
    fake = FakeChat(reply(text="ok"))
    run_coach(fake, ctx=ctx, question="What now?", history=[], model="deepseek-flash")
    messages = fake.requests[0]["messages"]
    # No computer style, so the opponent tools are not offered and the prompt does not name them.
    assert messages[0] == {"role": "system", "content": system_prompt(False, with_opponent=False)}
    assert messages[1]["role"] == "user"
    assert messages[1]["content"].endswith("\n\nQuestion: What now?")
    assert messages[1]["content"].startswith("Hand 1, finished.")
    assert fake.requests[0]["tools"] is TOOL_SPECS


def test_history_goes_between_the_system_prompt_and_the_new_question():
    fake = FakeChat(reply(text="ok"))
    history = [
        {"role": "user", "content": "earlier question"},
        {"role": "assistant", "content": "earlier answer"},
    ]
    run_coach(fake, ctx=ctx_for_showdown(), question="follow up", history=history)
    roles = [m["role"] for m in fake.requests[0]["messages"]]
    assert roles == ["system", "user", "assistant", "user"]


def test_reasoning_content_is_sent_back_with_the_assistant_turn():
    fake = FakeChat(
        reply(
            tool_calls=[call("c1", "parse_range", '{"range": "TT+"}')],
            reasoning="I should check the range first.",
        ),
        reply(text="Done."),
    )
    result = run_coach(fake, ctx=ctx_for_showdown(), question="q")
    assistant = fake.requests[1]["messages"][2]
    assert assistant["role"] == "assistant"
    assert assistant["reasoning_content"] == "I should check the range first."
    assert result.reasoning == "I should check the range first."
    assert "I should check" not in result.answer


def test_unknown_tool_and_bad_arguments_come_back_as_errors_without_raising():
    fake = FakeChat(
        reply(
            tool_calls=[
                call("c1", "nope", "{}"),
                call("c2", "equity", '{"players": ["AsAh"], "board": ""}'),
                call("c3", "parse_range", "{bad json"),
                call("c4", "parse_range", "[1, 2]"),
                call("c5", "pushfold_chart", '{"stack_bb": "10", "hand": ""}'),
                call("c6", "review_hand", '{"extra": 1}'),
            ]
        ),
        reply(text="I could not check that."),
    )
    result = run_coach(fake, ctx=ctx_for_showdown(), question="q")

    assert len(result.tool_calls) == 6
    assert all(c.is_error for c in result.tool_calls)
    tool_messages = fake.requests[1]["messages"][3:]
    assert [m["tool_call_id"] for m in tool_messages] == ["c1", "c2", "c3", "c4", "c5", "c6"]
    errors = [json.loads(m["content"])["error"] for m in tool_messages]
    assert "unknown tool" in errors[0]
    assert "2 to 4" in errors[1]
    assert errors[2] == "arguments were not valid JSON"
    assert errors[3] == "arguments were not valid JSON"
    assert "stack_bb must be a number" in errors[4]
    assert "unexpected argument" in errors[5]


def test_max_rounds_caps_the_loop_and_a_wrap_up_answers_from_the_tool_results():
    fake = FakeChat(
        *[reply(tool_calls=[call(f"c{i}", "parse_range", '{"range": "TT+"}')]) for i in range(3)],
        reply(text="TT+ is a strong range."),
    )
    result = run_coach(fake, ctx=ctx_for_showdown(), question="q", max_rounds=3)
    assert len(fake.requests) == 4
    assert result.rounds == 4
    assert result.stop_reason == "wrap_up"
    assert result.answer == "TT+ is a strong range."
    assert len(result.tool_calls) == 3
    # The wrap-up offers no tools, turns thinking off, and carries the results as plain text.
    last = fake.requests[-1]
    assert last["tools"] == [] and last["thinking"] is False
    assert all(m["role"] in ("system", "user", "assistant") for m in last["messages"])
    assert "parse_range" in last["messages"][-1]["content"]
    assert "no more tool calls" in last["messages"][-1]["content"]


def test_an_empty_wrap_up_still_falls_back_to_the_cannot_finish_message():
    fake = FakeChat(
        *[reply(tool_calls=[call(f"c{i}", "parse_range", '{"range": "TT+"}')]) for i in range(2)],
        reply(text=""),
    )
    result = run_coach(fake, ctx=ctx_for_showdown(), question="q", max_rounds=2)
    assert result.stop_reason == "max_rounds"
    assert result.answer == CANNOT_FINISH_MESSAGE


def test_content_filter_is_a_refusal():
    fake = FakeChat(reply(text="partial text", finish="content_filter"))
    result = run_coach(fake, ctx=ctx_for_showdown(), question="q")
    assert result.refused is True
    assert result.answer == REFUSAL_MESSAGE
    assert result.stop_reason == "content_filter"
    assert result.rounds == 1


def test_length_stops_with_the_text_so_far():
    fake = FakeChat(reply(text="cut off mid", finish="length"))
    result = run_coach(fake, ctx=ctx_for_showdown(), question="q")
    assert result.answer == "cut off mid"
    assert result.stop_reason == "length"
    assert result.refused is False
    assert len(fake.requests) == 1


def test_model_settings_reach_the_client():
    fake = FakeChat(reply(text="ok"), reply(text="ok"))
    run_coach(fake, ctx=ctx_for_showdown(), question="q")
    assert fake.requests[0]["model"] == DEFAULT_MODEL == "deepseek-flash"
    assert fake.requests[0]["thinking"] is True
    assert fake.requests[0]["effort"] == "high"

    run_coach(
        fake,
        ctx=ctx_for_showdown(),
        question="q",
        model="deepseek-v4-pro",
        max_tokens=1234,
        thinking=False,
        effort="max",
    )
    assert fake.requests[1]["model"] == "deepseek-v4-pro"
    assert fake.requests[1]["max_tokens"] == 1234
    assert fake.requests[1]["thinking"] is False
    assert fake.requests[1]["effort"] is None  # effort only applies while thinking is on


def test_cache_hit_tokens_are_summed_across_rounds():
    fake = FakeChat(
        reply(tool_calls=[call("c1", "parse_range", '{"range": "TT+"}')], cache_hit=100),
        reply(text="ok", cache_hit=50),
    )
    result = run_coach(fake, ctx=ctx_for_showdown(), question="q")
    assert result.cache_hit_tokens == 150


def test_max_rounds_below_one_is_rejected():
    with pytest.raises(ValueError):
        run_coach(FakeChat(), ctx=ctx_for_showdown(), question="q", max_rounds=0)


# ---------------------------------------------------------------- the provider adapter


def _completion(message: dict, finish: str = "stop", usage: dict | None = None) -> ChatCompletion:
    """A real openai SDK object, so extra fields like reasoning_content read as in production."""
    return ChatCompletion.model_validate(
        {
            "id": "chatcmpl-1",
            "object": "chat.completion",
            "created": 0,
            "model": "deepseek-flash",
            "choices": [{"index": 0, "finish_reason": finish, "message": message}],
            "usage": usage or {"prompt_tokens": 9, "completion_tokens": 3, "total_tokens": 12},
        }
    )


def test_parse_response_keeps_reasoning_and_reads_cache_hits_from_the_sdk_object():
    completion = _completion(
        {
            "role": "assistant",
            "content": None,
            "reasoning_content": "because the range matters",
            "tool_calls": [
                {
                    "id": "call_9",
                    "type": "function",
                    "function": {
                        "name": "equity",
                        "arguments": '{"players":["AsAh","QQ+"],"board":""}',
                    },
                }
            ],
        },
        finish="tool_calls",
        usage={
            "prompt_tokens": 50,
            "completion_tokens": 7,
            "total_tokens": 57,
            "prompt_cache_hit_tokens": 30,
            "prompt_cache_miss_tokens": 20,
        },
    )
    resp = parse_response(completion, "deepseek-flash")
    assert resp.finish_reason == "tool_calls"
    assert resp.tool_calls[0].arguments == {"players": ["AsAh", "QQ+"], "board": ""}
    assert resp.reasoning == "because the range matters"
    assert resp.cache_hit_tokens == 30
    assert (resp.input_tokens, resp.output_tokens) == (50, 7)
    assert resp.assistant_message == {
        "role": "assistant",
        "content": "",
        "tool_calls": [
            {
                "id": "call_9",
                "type": "function",
                "function": {
                    "name": "equity",
                    "arguments": '{"players":["AsAh","QQ+"],"board":""}',
                },
            }
        ],
        "reasoning_content": "because the range matters",
    }


def test_parse_response_without_reasoning_adds_no_reasoning_key():
    resp = parse_response(_completion({"role": "assistant", "content": "Hi"}), "deepseek-flash")
    assert resp.text == "Hi"
    assert "reasoning_content" not in resp.assistant_message
    assert resp.reasoning == ""
    assert resp.cache_hit_tokens == 0


def test_parse_response_keeps_invalid_arguments_as_none_with_the_raw_text():
    completion = _completion(
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {"id": "c1", "type": "function", "function": {"name": "equity", "arguments": "{x"}}
            ],
        },
        finish="tool_calls",
    )
    resp = parse_response(completion, "deepseek-flash")
    assert resp.tool_calls[0].arguments is None
    assert resp.tool_calls[0].raw_arguments == "{x"


def test_parse_arguments_treats_blank_as_no_arguments():
    assert parse_arguments("") == {}
    assert parse_arguments("   ") == {}
    assert parse_arguments('"text"') is None


def test_openai_client_sends_thinking_and_effort_controls(monkeypatch):
    client = OpenAICompatClient(api_key="sk-test")
    seen: list[dict] = []

    def create(**kwargs):
        seen.append(kwargs)
        return _completion({"role": "assistant", "content": "ok"})

    monkeypatch.setattr(client._client.chat.completions, "create", create)

    client.complete(
        model="deepseek-flash",
        messages=[{"role": "user", "content": "hi"}],
        tools=TOOL_SPECS,
        max_tokens=100,
        thinking=True,
        effort="high",
    )
    on = seen[0]
    assert on["extra_body"] == {"thinking": {"type": "enabled"}}
    assert on["reasoning_effort"] == "high"
    assert on["tools"] is TOOL_SPECS
    assert on["tool_choice"] == "auto"
    assert "temperature" not in on and "top_p" not in on

    client.complete(
        model="deepseek-v4-pro",
        messages=[{"role": "user", "content": "hi"}],
        tools=[],
        max_tokens=100,
        response_format={"type": "json_object"},
        thinking=False,
        effort="high",
    )
    off = seen[1]
    assert off["extra_body"] == {"thinking": {"type": "disabled"}}
    assert "reasoning_effort" not in off
    assert "tools" not in off and "tool_choice" not in off
    assert off["response_format"] == {"type": "json_object"}


# ---------------------------------------------------------------- the tools, on the real engine


def test_tool_specs_are_openai_function_specs_with_no_strict_flag():
    assert [s["function"]["name"] for s in TOOL_SPECS] == [
        "review_hand",
        "equity",
        "parse_range",
        "pushfold_chart",
    ]
    for spec in TOOL_SPECS:
        assert spec["type"] == "function"
        assert "strict" not in spec["function"]
        params = spec["function"]["parameters"]
        assert params["type"] == "object"
        assert params["additionalProperties"] is False
        assert set(params["required"]) <= set(params["properties"])


def test_review_hand_reviews_the_bound_hand():
    box = Toolbox(ctx_for_showdown())
    out, is_error = box.run("review_hand", {})
    assert is_error is False
    assert out["hole"] == ["As", "Ah"]
    assert [s["street"] for s in out["stages"]] == ["preflop", "flop", "turn", "river"]
    assert box.run("review_hand", {})[0] is out  # cached per hand


def test_equity_of_aces_against_kings_preflop_is_about_eighty_two_percent():
    out, is_error = Toolbox(ctx_for_showdown()).run(
        "equity", {"players": ["AsAh", "KdKc"], "board": ""}
    )
    assert is_error is False
    assert 0.80 < out["equity"][0] < 0.84
    assert out["equity"][0] + out["equity"][1] == pytest.approx(1.0, abs=1e-6)
    assert out["method"] == "exact"
    assert out["board"] == ""


def test_parse_range_counts_pairs_at_ten_or_better():
    out, is_error = Toolbox(ctx_for_showdown()).run("parse_range", {"range": "TT+"})
    assert is_error is False
    assert out["combos"] == 30
    assert out["percent"] == pytest.approx(2.26, abs=0.01)
    assert out["classes"] == ["AA", "KK", "QQ", "JJ", "TT"]


def test_pushfold_chart_gives_a_class_frequency_or_a_summary():
    box = Toolbox(ctx_for_showdown())
    out, is_error = box.run("pushfold_chart", {"stack_bb": 10, "hand": "K9o"})
    assert is_error is False
    assert out["hand"] == "K9o"
    assert 0.0 <= out["push_frequency"] <= 1.0
    assert 0.0 <= out["call_frequency"] <= 1.0

    summary, is_error = box.run("pushfold_chart", {"stack_bb": 10, "hand": ""})
    assert is_error is False
    assert 0.0 < summary["push_percent"] < 100.0
    assert "AA" in summary["push_classes"]


@pytest.mark.parametrize(
    ("name", "args"),
    [
        ("equity", {"players": ["AsAh"], "board": ""}),
        ("equity", {"players": ["AsAh", "KdKc"], "board": "Zz"}),
        ("equity", {"players": ["AsAh", "KdKc"], "board": "Td7c"}),
        ("equity", {"players": ["AsAh", "AsAh"], "board": ""}),
        ("parse_range", {"range": "QQQQ"}),
        ("parse_range", {"range": "TT+", "extra": 1}),
        ("parse_range", {}),
        ("parse_range", {"range": 5}),
        ("pushfold_chart", {"stack_bb": 0.5, "hand": ""}),
        ("pushfold_chart", {"stack_bb": 60, "hand": ""}),
        ("pushfold_chart", {"stack_bb": True, "hand": ""}),
        ("pushfold_chart", {"stack_bb": 10, "hand": "AsKd"}),
        ("nope", {}),
    ],
)
def test_bad_tool_input_is_an_error_result_not_an_exception(name, args):
    out, is_error = Toolbox(ctx_for_showdown()).run(name, args)
    assert is_error is True
    assert isinstance(out["error"], str) and out["error"]


def test_non_object_arguments_are_an_error_result():
    out, is_error = Toolbox(ctx_for_showdown()).run("parse_range", ["TT+"])
    assert is_error is True
    assert "JSON object" in out["error"]


# ---------------------------------------------------------------- grounding


def test_extract_percentages_reads_the_three_spellings():
    assert extract_percentages("42%, 42.5 %, and 42 percent") == [42.0, 42.5, 42.0]
    assert extract_percentages("the pot is 600 chips") == []


def test_grounded_values_walk_the_sources_and_scale_fractions():
    values = grounded_values({"equity": [0.4231]}, "pot 600 and 42.5", None, True)
    assert any(abs(v - 42.31) < 1e-9 for v in values)
    assert 0.4231 in values
    assert 600.0 in values and 42.5 in values
    assert 60000.0 not in values  # integers are not scaled


def test_check_numbers_accepts_rounded_grounded_values_and_flags_the_rest():
    sources = [{"equity": 0.4231}]
    assert check_numbers("It is 42% or 42.3%.", sources) == []
    assert check_numbers("It is 55%.", sources) == ["55%"]
    assert check_numbers("It is 55 percent.", sources) == ["55 percent"]
    assert check_numbers("55% and 55% again", sources) == ["55%"]


def test_check_numbers_only_checks_percentages():
    assert check_numbers("You won 600 chips on a pair of aces.", [{"pot": 1}]) == []


def test_check_numbers_also_checks_fractions_written_as_decimals():
    sources = [{"equity": 0.5381, "call_price": 0.284}]
    assert check_numbers("Equity 0.538 against a price of 0.28.", sources) == []
    assert check_numbers("Equity 0.71 against a price of .284.", sources) == ["0.71"]
    # Chip amounts with decimals are not fractions, and are still not checked.
    assert check_numbers("Calling averaged 117.5 chips.", sources) == []


def test_a_follow_up_may_repeat_a_number_from_an_earlier_answer():
    history = [
        {"role": "user", "content": "What was my flop equity?"},
        {"role": "assistant", "content": "About 70.4% against any two cards."},
    ]
    fake = FakeChat(reply(text="With AK it would be 59.6%, below your 70.4%."))
    result = run_coach(fake, ctx=ctx_for_showdown(), question="And with AK?", history=history)
    assert result.unverified_numbers == ["59.6%"]


# ---------------------------------------------------------------- HTTP endpoint


def new_game(client):
    body = client.post(GAMES, json={"style": "balanced"}).json()
    return body["game"], {"X-Player-Token": body["token"]}


def live_game(client):
    for _ in range(50):
        game, headers = new_game(client)
        if game["result"] is None:
            return game, headers
    raise AssertionError("no live hand in 50 deals")


def finished_game(client):
    game, headers = new_game(client)
    for _ in range(200):
        if game["result"] is not None:
            return game, headers
        action = "check" if "check" in game["legal"]["actions"] else "call"
        body = {"hand_number": game["hand_number"], "sequence": game["sequence"], "action": action}
        res = client.post(f"{GAMES}/{game['id']}/actions", json=body, headers=headers)
        assert res.status_code == 200, res.text
        game = res.json()
    raise AssertionError("the hand did not finish")


def coach_url(game, number=1):
    return f"{GAMES}/{game['id']}/hands/{number}/coach"


def test_coach_refuses_a_live_hand_before_any_model_call(client):
    game, headers = live_game(client)
    fake = FakeChat()
    client.app.state.coach_client = fake
    res = client.post(coach_url(game), json={"question": "What should I do?"}, headers=headers)
    assert res.status_code == 409
    assert res.json() == {"detail": "the hand is not over"}
    assert fake.requests == []


def test_coach_wrong_token_is_404(client):
    game, _ = finished_game(client)
    client.app.state.coach_client = FakeChat()
    res = client.post(
        coach_url(game), json={"question": "q"}, headers={"X-Player-Token": "not-the-token"}
    )
    assert res.status_code == 404


def test_coach_unknown_hand_is_404(client):
    game, headers = finished_game(client)
    client.app.state.coach_client = FakeChat()
    res = client.post(coach_url(game, number=99), json={"question": "q"}, headers=headers)
    assert res.status_code == 404
    assert res.json() == {"detail": "hand not found"}


def test_coach_without_a_client_is_503(client):
    game, headers = finished_game(client)
    client.app.state.coach_client = None
    res = client.post(coach_url(game), json={"question": "q"}, headers=headers)
    assert res.status_code == 503
    assert res.json() == {"detail": "the coach is not configured"}


def test_coach_happy_path_returns_the_documented_shape(client):
    game, headers = finished_game(client)
    fake = FakeChat(
        reply(tool_calls=[call("c1", "review_hand", "{}")], reasoning="private reasoning"),
        reply(text="You played the hand sensibly."),
    )
    client.app.state.coach_client = fake
    body = {
        "question": "Was my last decision right?",
        "history": [
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": "hello"},
        ],
    }
    res = client.post(coach_url(game), json=body, headers=headers)
    assert res.status_code == 200, res.text
    data = res.json()
    assert set(data) == {
        "hand_number",
        "answer",
        "refused",
        "model",
        "tool_calls",
        "unverified_numbers",
        "citations",
    }
    assert data["hand_number"] == 1
    assert data["answer"] == "You played the hand sensibly."
    assert data["refused"] is False
    # A judgement question goes to the stronger model (COACH_HARD_MODEL).
    assert data["model"] == "deepseek-v4-pro"
    assert data["unverified_numbers"] == []
    assert data["citations"] == []  # no search_docs without a retriever
    assert [tc["name"] for tc in data["tool_calls"]] == ["review_hand"]
    assert set(data["tool_calls"][0]) == {"name", "input", "output", "is_error"}
    assert data["tool_calls"][0]["is_error"] is False
    assert "private reasoning" not in res.text  # reasoning is never returned
    assert fake.requests[0]["model"] == "deepseek-v4-pro"
    # The deprecated request history is ignored: the first question has no earlier turns.
    assert len(fake.requests[0]["messages"]) == 2


def test_coach_model_failure_is_502(client):
    class Broken:
        def complete(self, **kwargs):
            raise openai.APIConnectionError(
                request=httpx.Request("POST", "https://api.deepseek.com/chat/completions")
            )

    game, headers = finished_game(client)
    client.app.state.coach_client = Broken()
    res = client.post(coach_url(game), json={"question": "q"}, headers=headers)
    assert res.status_code == 502
    assert res.json() == {"detail": "the coach is unavailable, try again later"}


@pytest.mark.parametrize(
    "body",
    [
        {"question": ""},
        {"question": "   \n "},
        {"question": "x" * 501},
        {"question": "q", "history": [{"role": "user", "content": "x"}] * 11},
        {"question": "q", "history": [{"role": "system", "content": "x"}]},
        {"question": "q", "extra": True},
    ],
)
def test_coach_request_validation(client, body):
    game, headers = finished_game(client)
    client.app.state.coach_client = FakeChat()
    res = client.post(coach_url(game), json=body, headers=headers)
    assert res.status_code == 422


def test_client_is_built_only_when_a_key_is_configured():
    with_key = create_app(Settings(database_url=DATABASE_URL, coach_api_key="sk-test"))
    assert isinstance(with_key.state.coach_client, OpenAICompatClient)
    without = create_app(Settings(database_url=DATABASE_URL))
    assert without.state.coach_client is None


def test_settings_read_the_coach_environment_and_never_print_the_key():
    s = Settings.from_env({"DEEPSEEK_API_KEY": "sk-deepseek"})
    assert s.coach_api_key == "sk-deepseek"
    assert s.coach_model == "deepseek-flash"
    assert s.coach_base_url == "https://api.deepseek.com"
    assert s.coach_max_rounds == 6 and s.coach_thinking is True and s.coach_effort == "high"
    assert "sk-deepseek" not in repr(s)

    both = Settings.from_env({"DEEPSEEK_API_KEY": "sk-deepseek", "COACH_API_KEY": "sk-coach"})
    assert both.coach_api_key == "sk-coach"

    off = Settings.from_env({"COACH_THINKING": "0", "COACH_EFFORT": "max", "COACH_MAX_ROUNDS": "3"})
    assert off.coach_thinking is False and off.coach_effort == "max" and off.coach_max_rounds == 3
    assert off.coach_api_key is None

    for env in (
        {"COACH_EFFORT": "turbo"},
        {"COACH_MAX_ROUNDS": "0"},
        {"COACH_THINKING": "maybe"},
    ):
        with pytest.raises(ValueError):
            Settings.from_env(env)


def test_default_client_factory_is_unused_without_a_key(client):
    # The shared test client has no key, so the coach endpoint must not reach a real API.
    assert client.app.state.coach_client is None
    assert make_client().app.state.coach_client is None


def test_length_with_no_text_is_wrapped_up_without_thinking():
    # Thinking used up the token budget: the wrap-up asks again with thinking off.
    fake = FakeChat(reply(text="", finish="length"), reply(text="Aces held up."))
    result = run_coach(fake, ctx=ctx_for_showdown(), question="q")
    assert result.answer == "Aces held up."
    assert result.stop_reason == "wrap_up"
    assert fake.requests[1]["thinking"] is False


def test_length_with_no_text_and_an_empty_wrap_up_gives_the_cannot_finish_message():
    fake = FakeChat(reply(text="", finish="length"), reply(text=""))
    result = run_coach(fake, ctx=ctx_for_showdown(), question="q")
    assert result.answer == CANNOT_FINISH_MESSAGE
    assert result.stop_reason == "length"


def test_coach_has_its_own_small_rate_limit_and_refusals_do_not_spend_it():
    with make_client(coach_rate_per_min=1, coach_rate_burst=2) as client:
        game, headers = finished_game(client)
        live, live_headers = live_game(client)
        fake = FakeChat(*(reply(text="Fine.") for _ in range(3)))
        client.app.state.coach_client = fake
        # A live hand is refused before the allowance is touched.
        for _ in range(3):
            res = client.post(coach_url(live), json={"question": "q"}, headers=live_headers)
            assert res.status_code == 409
        for _ in range(2):
            res = client.post(coach_url(game), json={"question": "q"}, headers=headers)
            assert res.status_code == 200, res.text
        res = client.post(coach_url(game), json={"question": "q"}, headers=headers)
        assert res.status_code == 429
        assert int(res.headers["Retry-After"]) >= 1
        assert len(fake.requests) == 2


def test_a_range_of_percentages_is_not_read_as_a_negative_number():
    assert extract_percentages("about 47-49 percent") == [49.0]
    assert extract_percentages("a 51-49% split, or -5% if you fold") == [49.0, -5.0]
    assert check_numbers("around 47-49%", [{"equity": 0.4875}]) == []


def test_read_opponent_and_match_habits_run_on_a_real_game_without_the_computers_cards(client):
    # Play until a hand ends at a showdown, so the computer's cards are known to the test.
    for _ in range(30):
        game, headers = finished_game(client)
        if game["result"]["showdown"]:
            break
    else:
        pytest.skip("no showdown in 30 hands")
    hidden = game["opponent_hole"]
    assert hidden and len(hidden) == 2
    fake = FakeChat(
        reply(
            tool_calls=[
                call("c1", "read_opponent", "{}"),
                call("c2", "match_habits", "{}"),
            ]
        ),
        reply(text="Calling was fine."),
    )
    client.app.state.coach_client = fake
    res = client.post(
        coach_url(game), json={"question": "What would you do differently?"}, headers=headers
    )
    assert res.status_code == 200, res.text
    body = res.json()
    names = {t["name"] for t in fake.requests[0]["tools"] for t in [t["function"]]}
    assert {"read_opponent", "match_habits"} <= names
    calls = {c["name"]: c for c in body["tool_calls"]}
    assert not calls["read_opponent"]["is_error"], calls["read_opponent"]["output"]
    assert not calls["match_habits"]["is_error"], calls["match_habits"]["output"]
    read = calls["read_opponent"]["output"]
    assert read["computer_style"] == "balanced"
    assert read["your_decisions"] and all(d["options"] for d in read["your_decisions"])
    assert calls["match_habits"]["output"]["hands"] == 1
    # Nothing sent to the model names the computer's cards.
    # A card is matched only as a card: next to other cards, quotes or spaces, never inside a
    # word such as "Action". The messages are searched, not the tool descriptions: those are
    # fixed text with example cards (such as 'Td7c2h'), and would match whenever the computer
    # happened to hold one of them.
    sent = json.dumps([request["messages"] for request in fake.requests])
    for card in hidden:
        assert not re.search(rf'(?:^|[\s"\[,cdhs])({card})(?=[\s"\],.;:]|[2-9TJQKA]|$)', sent)


@pytest.mark.parametrize(
    ("question", "hard"),
    [
        ("Was my last decision good?", True),
        ("What would you do differently?", True),
        ("Should I have folded the turn?", True),
        ("Do I have any leaks?", True),
        ("What is a check-raise?", False),
        ("How many combos are in TT+?", False),
        ("What was my equity on the flop?", False),
    ],
)
def test_judgement_questions_are_told_apart_from_lookups(question, hard):
    from pokerapi.coach.routing import is_hard_question

    assert is_hard_question(question) is hard


def test_a_lookup_stays_on_the_default_model_and_a_judgement_moves_up(client):
    game, headers = finished_game(client)
    fake = FakeChat(reply(text="TT+ is 30 combos."), reply(text="It was fine."))
    client.app.state.coach_client = fake
    q = {"question": "How many combos are in TT+?"}
    assert client.post(coach_url(game), json=q, headers=headers).status_code == 200
    q = {"question": "Was my call a mistake?"}
    assert client.post(coach_url(game), json=q, headers=headers).status_code == 200
    assert [r["model"] for r in fake.requests] == ["deepseek-flash", "deepseek-v4-pro"]
    assert fake.requests[1]["thinking"] is True and fake.requests[1]["effort"] == "high"


def test_an_empty_hard_model_keeps_every_question_on_the_default():
    s = Settings.from_env({"COACH_HARD_MODEL": ""})
    assert s.coach_hard_model == ""
