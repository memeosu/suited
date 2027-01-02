"""The "open" dialect: open-weight models on Ollama, vLLM or the Hugging Face router."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from evals.run_eval import is_local_url
from pokerapi import main as main_module
from pokerapi.coach.llm import OpenAICompatClient, parse_response
from pokerapi.coach.tools import TOOL_SPECS
from pokerapi.main import create_app
from pokerapi.settings import Settings

from .test_coach import _completion

MESSAGES = [{"role": "user", "content": "hi"}]


def capture(monkeypatch, message: dict | None = None, usage: dict | None = None):
    client = OpenAICompatClient(
        api_key="local", base_url="http://localhost:11434/v1", dialect="open"
    )
    seen: list[dict] = []

    def create(**kwargs):
        seen.append(kwargs)
        return _completion(message or {"role": "assistant", "content": "ok"}, usage=usage)

    monkeypatch.setattr(client._client.chat.completions, "create", create)
    return client, seen


def test_open_sends_plain_options_and_effort_only_while_thinking(monkeypatch):
    client, seen = capture(monkeypatch)

    for thinking, effort in ((True, "low"), (True, "max"), (False, "high"), (True, None)):
        client.complete(
            model="gpt-oss:20b",
            messages=MESSAGES,
            tools=TOOL_SPECS,
            max_tokens=10,
            thinking=thinking,
            effort=effort,
        )

    low, top, off, no_effort = seen
    assert low["reasoning_effort"] == "low"
    assert top["reasoning_effort"] == "high"  # open servers have no "max"
    assert off["reasoning_effort"] == "none"  # or Qwen3 thinks by default
    assert "reasoning_effort" not in no_effort
    for kwargs in seen:
        assert "extra_body" not in kwargs  # no DeepSeek thinking switch
        assert kwargs["tools"] is TOOL_SPECS  # tool specs go unchanged, unlike Gemini's
        assert kwargs["tool_choice"] == "auto"


def test_open_records_reasoning_but_does_not_send_it_back(monkeypatch):
    client, _ = capture(
        monkeypatch,
        message={"role": "assistant", "content": "Fold.", "reasoning": "ranges first"},
    )

    resp = client.complete(model="gpt-oss:20b", messages=MESSAGES, tools=[], max_tokens=10)

    assert resp.reasoning == "ranges first"
    assert resp.assistant_message == {"role": "assistant", "content": "Fold."}


def test_deepseek_still_sends_reasoning_back():
    resp = parse_response(
        _completion({"role": "assistant", "content": "x", "reasoning_content": "why"}), "m"
    )
    assert resp.assistant_message["reasoning_content"] == "why"


def test_cache_hits_come_from_the_standard_usage_field(monkeypatch):
    client, _ = capture(
        monkeypatch,
        usage={
            "prompt_tokens": 100,
            "completion_tokens": 5,
            "total_tokens": 105,
            "prompt_tokens_details": {"cached_tokens": 64},
        },
    )

    resp = client.complete(model="m", messages=MESSAGES, tools=[], max_tokens=10)

    assert resp.cache_hit_tokens == 64


def test_a_tool_call_without_an_id_gets_one():
    call = SimpleNamespace(
        id=None,
        function=SimpleNamespace(name="equity", arguments='{"hand": "AhKh"}'),
        model_extra={},
    )
    message = SimpleNamespace(content=None, tool_calls=[call], model_extra={})
    resp = parse_response(
        SimpleNamespace(
            choices=[SimpleNamespace(message=message, finish_reason="tool_calls")],
            usage=None,
            model="llama",
        ),
        "llama",
    )

    assert resp.tool_calls[0].id == "call_0"
    assert resp.tool_calls[0].arguments == {"hand": "AhKh"}
    assert resp.assistant_message["tool_calls"][0]["id"] == "call_0"


def test_an_unknown_dialect_is_refused():
    with pytest.raises(ValueError, match="dialect"):
        OpenAICompatClient(api_key="k", dialect="llama")  # type: ignore[arg-type]


# ---------------------------------------------------------------- settings and app wiring


def test_coach_dialect_and_free_default_to_deepseek_and_paid():
    s = Settings.from_env({})
    assert s.coach_dialect == "deepseek"
    assert s.coach_free is False


def test_coach_dialect_open_is_read_and_a_typo_fails():
    s = Settings.from_env({"COACH_DIALECT": "Open", "COACH_FREE": "1"})
    assert s.coach_dialect == "open"
    assert s.coach_free is True
    with pytest.raises(ValueError, match="COACH_DIALECT"):
        Settings.from_env({"COACH_DIALECT": "olama"})
    assert Settings.from_env({"COACH_FALLBACK_DIALECT": "open"}).coach_fallback_dialect == "open"


def test_the_app_builds_the_primary_with_its_dialect_and_free_flag(tmp_path, monkeypatch):
    made: list[dict] = []

    def factory(**kwargs):
        made.append(kwargs)
        return object()

    monkeypatch.setattr(main_module, "OpenAICompatClient", factory)
    app = create_app(
        Settings(
            database_url=f"sqlite:///{tmp_path}/open.db",
            coach_api_key="local",
            coach_base_url="http://localhost:11434/v1",
            coach_model="qwen3:8b",
            coach_dialect="open",
            coach_free=True,
        )
    )

    assert made == [
        {"api_key": "local", "base_url": "http://localhost:11434/v1", "dialect": "open"}
    ]
    primary = app.state.coach_chain.primary
    assert primary.model == "qwen3:8b"
    assert primary.free is True


@pytest.mark.parametrize(
    ("url", "local"),
    [
        ("http://localhost:11434/v1", True),
        ("http://127.0.0.1:8000/v1", True),
        ("http://host.docker.internal:11434/v1", True),
        ("https://router.huggingface.co/v1", False),
        ("https://api.deepseek.com", False),
    ],
)
def test_only_a_local_server_runs_evals_without_a_key(url, local):
    assert is_local_url(url) is local


def test_open_streams_reasoning_records_it_and_does_not_send_it_back(monkeypatch):
    def chunk(**delta):
        fields = {"content": None, "tool_calls": None, **delta}
        return SimpleNamespace(
            model="qwen3:8b",
            usage=None,
            choices=[SimpleNamespace(delta=SimpleNamespace(**fields), finish_reason=None)],
        )

    stream = [chunk(reasoning="think "), chunk(reasoning="more"), chunk(content="Fold.")]
    client = OpenAICompatClient(
        api_key="local", base_url="http://localhost:11434/v1", dialect="open"
    )
    seen: list[dict] = []

    def create(**kwargs):
        seen.append(kwargs)
        return iter(stream)

    monkeypatch.setattr(client._client.chat.completions, "create", create)
    pieces: list[str] = []

    resp = client.complete(
        model="qwen3:8b", messages=MESSAGES, tools=[], max_tokens=10, on_text=pieces.append
    )

    assert seen[0]["stream"] is True
    assert pieces == ["Fold."]  # reasoning is never streamed to the user
    assert resp.reasoning == "think more"
    assert resp.assistant_message == {"role": "assistant", "content": "Fold."}
