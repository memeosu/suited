"""The streamed coach endpoint, and joining a streamed model reply."""

from __future__ import annotations

import json
from types import SimpleNamespace

from pokerapi.coach.llm import _collect, parse_response

from .test_coach import (
    FakeChat,
    call,
    coach_url,
    finished_game,
    live_game,
    reply,
)


class StreamingChat(FakeChat):
    """A scripted client that streams each reply's text in two pieces when asked to."""

    def complete(self, *, on_text=None, **kwargs):
        response = super().complete(**kwargs)
        self.requests[-1]["streamed"] = on_text is not None
        if on_text is not None and response.text:
            half = len(response.text) // 2
            on_text(response.text[:half])
            on_text(response.text[half:])
        return response


def events(text: str) -> list[dict]:
    out = []
    for block in text.split("\n\n"):
        data = [line[6:] for line in block.splitlines() if line.startswith("data: ")]
        if data:
            out.append(json.loads(data[0]))
    return out


def test_the_stream_sends_tools_text_and_the_checked_answer(client):
    game, headers = finished_game(client)
    fake = StreamingChat(
        reply(text="Let me look.", tool_calls=[call("c1", "review_hand", "{}")]),
        reply(text="You played it well."),
    )
    client.app.state.coach_client = fake
    url = coach_url(game) + "/stream"
    res = client.post(url, json={"question": "How did it go?"}, headers=headers)
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/event-stream")
    got = events(res.text)
    kinds = [e["type"] for e in got]
    # The preamble that came with a tool call is taken back before the tool runs.
    assert kinds == ["text", "text", "reset", "tool", "text", "text", "done"]
    assert got[3]["name"] == "review_hand"
    assert "".join(e["delta"] for e in got[4:6]) == "You played it well."
    done = got[-1]["answer"]
    assert done["answer"] == "You played it well."
    assert [t["name"] for t in done["tool_calls"]] == ["review_hand"]
    assert all(r["streamed"] for r in fake.requests)


def test_refusals_before_the_model_are_plain_http_errors(client):
    game, headers = live_game(client)
    client.app.state.coach_client = StreamingChat()
    res = client.post(coach_url(game) + "/stream", json={"question": "q"}, headers=headers)
    assert res.status_code == 409
    res = client.post(
        coach_url(game) + "/stream", json={"question": "q"}, headers={"X-Player-Token": "x"}
    )
    assert res.status_code == 404


def test_a_model_failure_arrives_as_an_error_event(client):
    import httpx
    import openai

    class Broken(StreamingChat):
        def complete(self, **kwargs):
            raise openai.BadRequestError(
                "bad",
                response=httpx.Response(400, request=httpx.Request("POST", "http://x")),
                body=None,
            )

    game, headers = finished_game(client)
    client.app.state.coach_client = Broken()
    res = client.post(coach_url(game) + "/stream", json={"question": "q"}, headers=headers)
    assert res.status_code == 200
    last = events(res.text)[-1]
    assert last == {
        "type": "error",
        "status": 502,
        "detail": "the coach is unavailable, try again later",
    }
    # The slot is given back: a normal question still gets an answer.
    client.app.state.coach_client = FakeChat(reply(text="Fine."))
    assert client.post(coach_url(game), json={"question": "q"}, headers=headers).status_code == 200


def _chunk(content=None, tool=None, finish=None, reasoning=None, usage=None):
    delta = SimpleNamespace(content=content, tool_calls=tool, reasoning_content=reasoning)
    choices = [SimpleNamespace(delta=delta, finish_reason=finish)] if usage is None else []
    return SimpleNamespace(model="m", usage=usage, choices=choices)


def _part(index, id=None, name=None, args=None):
    return SimpleNamespace(index=index, id=id, function=SimpleNamespace(name=name, arguments=args))


def test_collect_joins_text_tool_calls_reasoning_and_usage():
    usage = SimpleNamespace(prompt_tokens=11, completion_tokens=7, prompt_cache_hit_tokens=3)
    stream = [
        _chunk(reasoning="think "),
        _chunk(reasoning="more"),
        _chunk(content="Hel"),
        _chunk(content="lo"),
        _chunk(tool=[_part(0, id="a", name="equity", args='{"pla')]),
        _chunk(tool=[_part(0, args='yers": []}'), _part(1, id="b", name="parse_range")]),
        _chunk(tool=[_part(1, args='{"range": "TT+"}')], finish="tool_calls"),
        _chunk(usage=usage),
    ]
    pieces: list[str] = []
    resp = parse_response(_collect(stream, pieces.append), "m")
    assert pieces == ["Hel", "lo"]
    assert resp.text == "Hello" and resp.reasoning == "think more"
    assert [(c.id, c.name, c.arguments) for c in resp.tool_calls] == [
        ("a", "equity", {"players": []}),
        ("b", "parse_range", {"range": "TT+"}),
    ]
    assert resp.finish_reason == "tool_calls"
    assert (resp.input_tokens, resp.output_tokens, resp.cache_hit_tokens) == (11, 7, 3)
    assert resp.assistant_message["reasoning_content"] == "think more"


def test_collect_keeps_whole_calls_apart_when_they_share_an_index():
    # Gemini sends each whole call at index 0, or with no index, each with its own id.
    stream = [
        _chunk(tool=[_part(0, id="a", name="review_hand", args="{}")]),
        _chunk(tool=[_part(0, id="b", name="read_opponent", args="{}")]),
        _chunk(tool=[_part(None, id="c", name="match_habits", args="{}")], finish="tool_calls"),
    ]
    resp = parse_response(_collect(stream, lambda _: None), "m")
    assert [(c.id, c.name) for c in resp.tool_calls] == [
        ("a", "review_hand"),
        ("b", "read_opponent"),
        ("c", "match_habits"),
    ]


def test_collect_splits_whole_calls_that_come_without_ids():
    stream = [
        _chunk(tool=[_part(0, name="review_hand", args="{}")]),
        _chunk(tool=[_part(0, name="read_opponent", args="{}")], finish="tool_calls"),
    ]
    resp = parse_response(_collect(stream, lambda _: None), "m")
    assert [c.name for c in resp.tool_calls] == ["review_hand", "read_opponent"]
