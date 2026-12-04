"""The coach's fallback to a second model (Gemini by default), tested offline with fakes.

No test reaches a real API: the clients are scripted fakes, or the SDK call is replaced.
"""

from __future__ import annotations

import copy
import logging
from datetime import UTC, datetime, timedelta, timezone

import httpx
import openai
import pytest
from fastapi.testclient import TestClient
from openai.types.chat import ChatCompletion
from sqlalchemy import select
from sqlalchemy.orm import Session

from pokerapi import main as main_module
from pokerapi.coach.llm import GEMINI_OPENAI_BASE_URL, OpenAICompatClient, parse_response
from pokerapi.coach.pricing import is_peak
from pokerapi.coach.providers import Provider, ProviderChain
from pokerapi.coach.tools import TOOL_SPECS
from pokerapi.db import CoachQuestionRow
from pokerapi.main import create_app
from pokerapi.settings import Settings

from .conftest import make_client
from .test_coach import FakeChat, _completion, coach_url, finished_game, reply

SIGNATURE = {"google": {"thought_signature": "sig-abc"}}


# ---------------------------------------------------------------- helpers


class Raising:
    """A model client that fails every call with the error the factory builds. Counts calls."""

    def __init__(self, make_error) -> None:
        self.make_error = make_error
        self.calls = 0

    def complete(self, **kwargs):
        self.calls += 1
        raise self.make_error()


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def status_error(status: int) -> openai.APIStatusError:
    request = httpx.Request("POST", "https://x")
    return openai.APIStatusError(
        "error", response=httpx.Response(status, request=request), body=None
    )


def connection_error() -> openai.APIConnectionError:
    return openai.APIConnectionError(request=httpx.Request("POST", "https://x"))


def provider(name, client, model="deepseek-flash", free=False, effort="high"):
    return Provider(name, client, model, True, effort, free)


def names(providers):
    return [p.name for p in providers]


def fresh(tmp_path, **overrides):
    """A client on its own database file, with the coach's own rate limit and the games cap off."""
    overrides.setdefault("database_url", f"sqlite:///{tmp_path}/fallback.db")
    overrides.setdefault("games_per_ip_day", 0)
    overrides.setdefault("coach_rate_per_min", 0)
    return make_client(**overrides)


def use_providers(client, primary, fallback, *, clock=None, cooldown=600.0):
    """Put a primary and a fallback fake on the app, as the chain the route reads."""
    client.app.state.coach_client = primary
    kwargs = {} if clock is None else {"clock": clock}
    client.app.state.coach_chain = ProviderChain(
        provider("primary", primary),
        None
        if fallback is None
        else provider("fallback", fallback, "gemini-2.5-flash", True, "low"),
        cooldown_seconds=cooldown,
        **kwargs,
    )


def ask(client, game, headers, question="What should I have done?"):
    return client.post(coach_url(game), json={"question": question}, headers=headers)


def coach_rows(client):
    with Session(client.app.state.db) as session:
        return session.scalars(select(CoachQuestionRow).order_by(CoachQuestionRow.id)).all()


def capture_sdk_calls(monkeypatch, dialect: str):
    """A gemini or deepseek client whose SDK call is recorded instead of sent."""
    client = OpenAICompatClient(api_key="gm-test", dialect=dialect)
    seen: list[dict] = []

    def create(**kwargs):
        seen.append(kwargs)
        return _completion({"role": "assistant", "content": "ok"})

    monkeypatch.setattr(client._client.chat.completions, "create", create)
    return client, seen


MESSAGES = [{"role": "user", "content": "hi"}]


# ---------------------------------------------------------------- gemini dialect


def test_gemini_sends_reasoning_effort_and_never_the_thinking_switch(monkeypatch):
    client, seen = capture_sdk_calls(monkeypatch, "gemini")

    for thinking, effort in ((True, "low"), (False, "high"), (True, None)):
        client.complete(
            model="gemini-2.5-flash",
            messages=MESSAGES,
            tools=[],
            max_tokens=10,
            thinking=thinking,
            effort=effort,
        )

    on, off, no_effort = seen
    assert on["reasoning_effort"] == "low"
    assert off["reasoning_effort"] == "none"  # thinking off is "none", whatever the effort
    assert "reasoning_effort" not in no_effort
    for kwargs in seen:
        assert "extra_body" not in kwargs
        assert kwargs["model"] == "gemini-2.5-flash"


def test_gemini_sends_a_parameterless_tool_without_parameters_and_keeps_the_rest(monkeypatch):
    client, seen = capture_sdk_calls(monkeypatch, "gemini")

    client.complete(model="gemini-2.5-flash", messages=MESSAGES, tools=TOOL_SPECS, max_tokens=10)

    sent = seen[0]["tools"]
    review = sent[0]["function"]
    assert review["name"] == "review_hand"
    assert "parameters" not in review
    assert sent[1] == TOOL_SPECS[1]  # the equity tool has properties and goes unchanged
    assert seen[0]["tool_choice"] == "auto"


def test_gemini_does_not_change_the_callers_tool_list(monkeypatch):
    client, seen = capture_sdk_calls(monkeypatch, "gemini")
    tools = copy.deepcopy(TOOL_SPECS)
    snapshot = copy.deepcopy(tools)

    client.complete(model="gemini-2.5-flash", messages=MESSAGES, tools=tools, max_tokens=10)

    assert tools == snapshot
    assert "parameters" in tools[0]["function"]
    assert seen[0]["tools"] is not tools


def test_the_gemini_base_url_is_googles_openai_endpoint():
    assert GEMINI_OPENAI_BASE_URL == "https://generativelanguage.googleapis.com/v1beta/openai/"


# ---------------------------------------------------------------- extra_content round trip


def test_a_gemini_tool_call_keeps_its_thought_signature_for_the_next_turn():
    resp = ChatCompletion.model_validate(
        {
            "id": "chatcmpl-g",
            "object": "chat.completion",
            "created": 0,
            "model": "gemini-2.5-flash",
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "tool_calls",
                    "message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [
                            {
                                "id": "t1",
                                "type": "function",
                                "function": {"name": "review_hand", "arguments": "{}"},
                                "extra_content": SIGNATURE,
                            }
                        ],
                        "extra_content": {"google": {"note": "message level"}},
                    },
                }
            ],
            "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7},
        }
    )

    parsed = parse_response(resp, "gemini-2.5-flash")

    assert parsed.tool_calls[0].name == "review_hand"
    assert parsed.assistant_message["tool_calls"][0]["extra_content"] == SIGNATURE
    assert parsed.assistant_message["extra_content"] == {"google": {"note": "message level"}}


def test_a_deepseek_reply_gets_no_extra_content_added():
    resp = _completion(
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "t",
                    "type": "function",
                    "function": {"name": "review_hand", "arguments": "{}"},
                }
            ],
        },
        finish="tool_calls",
    )

    parsed = parse_response(resp, "deepseek-flash")

    assert "extra_content" not in parsed.assistant_message
    assert parsed.assistant_message["tool_calls"][0].keys() == {"id", "type", "function"}


# ---------------------------------------------------------------- the provider chain


def test_the_chain_order_with_and_without_a_fallback():
    p, f = provider("primary", FakeChat()), provider("fallback", FakeChat(), "gemini-2.5-flash")

    assert names(ProviderChain(p, f, 60).order()) == ["primary", "fallback"]
    assert names(ProviderChain(p, None, 60).order()) == ["primary"]
    assert names(ProviderChain(None, f, 60).order()) == ["fallback"]
    empty = ProviderChain(None, None, 60)
    assert empty.order() == [] and empty.has_provider() is False


@pytest.mark.parametrize("status", [401, 402, 403])
def test_a_credit_or_key_error_on_the_primary_skips_it_until_the_cooldown_ends(status):
    clock = Clock()
    p, f = provider("primary", FakeChat()), provider("fallback", FakeChat(), "gemini-2.5-flash")
    chain = ProviderChain(p, f, cooldown_seconds=600, clock=clock)

    chain.record_failure(p, status_error(status))

    clock.now = 599
    assert names(chain.order()) == ["fallback"]
    clock.now = 601
    assert names(chain.order()) == ["primary", "fallback"]


@pytest.mark.parametrize(
    "error",
    [status_error(429), status_error(500), status_error(503), connection_error()],
    ids=["429", "500", "503", "connection"],
)
def test_rate_limits_server_and_network_errors_fall_back_without_a_cooldown(error):
    p, f = provider("primary", FakeChat()), provider("fallback", FakeChat(), "gemini-2.5-flash")
    chain = ProviderChain(p, f, cooldown_seconds=600, clock=Clock())

    assert chain.should_fall_back(error) is True
    chain.record_failure(p, error)

    assert names(chain.order()) == ["primary", "fallback"]


def test_a_timeout_counts_as_a_connection_error():
    timeout = openai.APITimeoutError(request=httpx.Request("POST", "https://x"))
    chain = ProviderChain(None, None, 60)
    assert chain.should_fall_back(timeout) is True


def test_a_bad_request_is_not_hidden_by_the_fallback():
    p, f = provider("primary", FakeChat()), provider("fallback", FakeChat(), "gemini-2.5-flash")
    chain = ProviderChain(p, f, cooldown_seconds=600, clock=Clock())

    assert chain.should_fall_back(status_error(400)) is False
    chain.record_failure(p, status_error(400))
    assert names(chain.order()) == ["primary", "fallback"]


def test_only_the_primary_has_a_cooldown_and_without_a_fallback_it_is_still_tried():
    clock = Clock()
    p, f = provider("primary", FakeChat()), provider("fallback", FakeChat(), "gemini-2.5-flash")
    chain = ProviderChain(p, f, cooldown_seconds=600, clock=clock)
    chain.record_failure(f, status_error(402))  # the fallback's credit error starts nothing
    assert names(chain.order()) == ["primary", "fallback"]

    alone = ProviderChain(p, None, cooldown_seconds=600, clock=clock)
    alone.record_failure(p, status_error(402))
    assert names(alone.order()) == ["primary"]


# ---------------------------------------------------------------- peak hours

PEAK = datetime(2026, 12, 4, 2, 30, tzinfo=UTC)  # a Friday, inside the first window
OFF_PEAK = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("when", "expected"),
    [
        ((2026, 12, 4, 2, 30), True),
        ((2026, 12, 4, 4, 0), False),  # the end hour is not peak
        ((2026, 12, 4, 5, 59), False),
        ((2026, 12, 4, 6, 0), True),
        ((2026, 12, 4, 9, 59), True),
        ((2026, 12, 4, 10, 0), False),
        ((2026, 12, 5, 2, 30), False),  # Saturday
    ],
)
def test_is_peak_follows_the_utc_windows_on_weekdays(when, expected):
    assert is_peak(datetime(*when, tzinfo=UTC)) is expected


def test_is_peak_converts_an_aware_datetime_to_utc():
    minus_five = timezone(timedelta(hours=-5))
    plus_two = timezone(timedelta(hours=2))
    # Friday 22:30 at UTC-5 is Saturday 03:30 UTC: a peak hour, but not a weekday.
    assert is_peak(datetime(2026, 12, 4, 22, 30, tzinfo=minus_five)) is False
    # Friday 03:30 at UTC+2 is Friday 01:30 UTC: inside the first window.
    assert is_peak(datetime(2026, 12, 4, 3, 30, tzinfo=plus_two)) is True
    # Friday 12:00 at UTC-5 is 17:00 UTC: off-peak.
    assert is_peak(datetime(2026, 12, 4, 12, 0, tzinfo=minus_five)) is False


def peak_chain(primary, fallback, *, now, prefer=True, clock=None):
    """A chain whose clock for the peak check is ``now``. A None client leaves that side out."""
    return ProviderChain(
        None if primary is None else provider("primary", primary),
        None
        if fallback is None
        else provider("fallback", fallback, "gemini-2.5-flash", True, "low"),
        cooldown_seconds=600,
        clock=clock or Clock(),
        prefer_fallback_at_peak=prefer,
        now=lambda: now,
    )


def test_the_order_at_peak_asks_the_fallback_first():
    chain = peak_chain(FakeChat(), FakeChat(), now=PEAK)
    assert names(chain.order()) == ["fallback", "primary"]


def test_the_order_off_peak_is_unchanged():
    chain = peak_chain(FakeChat(), FakeChat(), now=OFF_PEAK)
    assert names(chain.order()) == ["primary", "fallback"]


def test_the_order_at_peak_with_the_setting_off_is_unchanged():
    chain = peak_chain(FakeChat(), FakeChat(), now=PEAK, prefer=False)
    assert names(chain.order()) == ["primary", "fallback"]


def test_the_order_at_peak_with_no_fallback_is_the_primary_alone():
    assert names(peak_chain(FakeChat(), None, now=PEAK).order()) == ["primary"]


def test_the_order_at_peak_with_the_primary_cooling_down_is_the_fallback_alone():
    chain = peak_chain(FakeChat(), FakeChat(), now=PEAK, clock=Clock())
    chain.record_failure(chain.primary, status_error(402))
    assert names(chain.order()) == ["fallback"]


def test_the_order_at_peak_with_no_primary_is_the_fallback_alone():
    assert names(peak_chain(None, FakeChat(), now=PEAK).order()) == ["fallback"]


def use_peak_chain(client, primary, fallback, *, now=PEAK):
    """Both fakes on the app, with the chain's clock for the peak check set to ``now``."""
    client.app.state.coach_client = primary
    client.app.state.coach_chain = peak_chain(primary, fallback, now=now)
    return client.app.state.coach_chain


def test_at_peak_the_fallback_answers_and_the_primary_is_never_called(tmp_path):
    primary = FakeChat()
    fallback = FakeChat(reply(text="The fallback answered at peak."))
    with fresh(tmp_path) as client:
        use_peak_chain(client, primary, fallback)
        game, headers = finished_game(client)

        res = ask(client, game, headers)

        assert res.status_code == 200, res.text
        assert res.json()["answer"] == "The fallback answered at peak."
        assert res.json()["model"] == "gemini-2.5-flash"
        assert primary.requests == []
        [row] = coach_rows(client)
        assert row.cost_usd == 0.0


def test_at_peak_a_429_from_the_fallback_is_answered_by_the_primary_with_no_cooldown(tmp_path):
    primary = FakeChat(reply(text="The primary answered.", usage=(1_000_000, 1_000_000)))
    fallback = Raising(lambda: status_error(429))
    with fresh(tmp_path) as client:
        chain = use_peak_chain(client, primary, fallback)
        game, headers = finished_game(client)

        res = ask(client, game, headers)

        assert res.status_code == 200, res.text
        assert res.json()["answer"] == "The primary answered."
        assert fallback.calls == 1
        [row] = coach_rows(client)
        assert row.cost_usd > 0  # the primary's answer is charged
        assert names(chain.order()) == ["fallback", "primary"]  # no cooldown was started


# ---------------------------------------------------------------- the route


def test_a_402_from_the_primary_is_answered_by_the_fallback_for_free(tmp_path):
    primary = Raising(lambda: status_error(402))
    fallback = FakeChat(reply(text="The fallback answered."))
    with fresh(tmp_path) as client:
        use_providers(client, primary, fallback)
        game, headers = finished_game(client)

        res = ask(client, game, headers)

        assert res.status_code == 200, res.text
        assert res.json()["answer"] == "The fallback answered."
        assert res.json()["model"] == "gemini-2.5-flash"
        [row] = coach_rows(client)
        assert row.status == "answered"
        assert row.model == "gemini-2.5-flash"
        assert row.cost_usd == 0.0
        assert fallback.requests[0]["model"] == "gemini-2.5-flash"


def test_the_next_question_goes_straight_to_the_fallback_during_the_cooldown(tmp_path):
    primary = Raising(lambda: status_error(402))
    fallback = FakeChat(reply(text="First."), reply(text="Second."))
    with fresh(tmp_path) as client:
        use_providers(client, primary, fallback)
        game, headers = finished_game(client)

        assert ask(client, game, headers).json()["answer"] == "First."
        assert ask(client, game, headers).json()["answer"] == "Second."

        assert primary.calls == 1  # the second question never reached the primary


def test_the_primary_is_tried_again_once_the_cooldown_has_passed(tmp_path):
    clock = Clock()
    primary = Raising(lambda: status_error(402))
    fallback = FakeChat(reply(text="One."), reply(text="Two."))
    with fresh(tmp_path) as client:
        use_providers(client, primary, fallback, clock=clock, cooldown=600)
        game, headers = finished_game(client)

        ask(client, game, headers)
        clock.now = 601
        assert ask(client, game, headers).json()["answer"] == "Two."

        assert primary.calls == 2


def test_a_429_falls_back_for_this_question_only(tmp_path):
    primary = Raising(lambda: status_error(429))
    fallback = FakeChat(reply(text="One."), reply(text="Two."))
    with fresh(tmp_path) as client:
        use_providers(client, primary, fallback)
        game, headers = finished_game(client)

        ask(client, game, headers)
        ask(client, game, headers)

        assert primary.calls == 2  # no cooldown, so the primary is asked again


def test_with_no_fallback_a_402_is_still_the_502(tmp_path):
    primary = Raising(lambda: status_error(402))
    with fresh(tmp_path) as client:
        use_providers(client, primary, None)
        game, headers = finished_game(client)

        res = ask(client, game, headers)

        assert res.status_code == 502
        assert res.json() == {"detail": "the coach is unavailable, try again later"}
        assert [r.status for r in coach_rows(client)] == ["error"]


def test_a_400_from_the_primary_is_a_502_and_the_fallback_is_not_called(tmp_path):
    primary = Raising(lambda: status_error(400))
    fallback = FakeChat()
    with fresh(tmp_path) as client:
        use_providers(client, primary, fallback)
        game, headers = finished_game(client)

        res = ask(client, game, headers)

        assert res.status_code == 502
        assert fallback.requests == []


def test_a_fallback_that_is_not_free_is_costed_like_the_primary(tmp_path):
    primary = Raising(lambda: status_error(402))
    fallback = FakeChat(reply(text="Paid.", usage=(1_000_000, 1_000_000)))
    with fresh(tmp_path) as client:
        client.app.state.coach_client = primary
        client.app.state.coach_chain = ProviderChain(
            provider("primary", primary),
            provider("fallback", fallback, "gemini-2.5-flash", free=False),
            cooldown_seconds=600,
        )
        game, headers = finished_game(client)

        assert ask(client, game, headers).status_code == 200

        [row] = coach_rows(client)
        assert row.cost_usd > 0  # priced at the most expensive known model's rate


def test_the_log_names_the_provider_and_the_error_class_only(tmp_path, caplog):
    primary = Raising(lambda: status_error(402))
    fallback = FakeChat(reply(text="Quiet answer."))
    with fresh(tmp_path) as client:
        use_providers(client, primary, fallback)
        game, headers = finished_game(client)
        with caplog.at_level(logging.INFO, logger="pokerapi"):
            res = client.post(
                coach_url(game),
                json={"question": "secretquestion"},
                headers=headers,
            )

    assert res.status_code == 200
    messages = [r.getMessage() for r in caplog.records if r.name == "pokerapi"]
    assert "coach provider=primary failed: APIStatusError 402" in messages
    assert any("provider=fallback" in m and "status=answered" in m for m in messages)
    assert "secretquestion" not in " ".join(messages)


def test_a_fallback_key_alone_makes_the_coach_work(tmp_path, monkeypatch):
    fake = FakeChat(reply(text="Only the fallback is set."))
    made: list[dict] = []

    def factory(**kwargs):
        made.append(kwargs)
        return fake

    monkeypatch.setattr(main_module, "OpenAICompatClient", factory)
    settings = Settings(
        database_url=f"sqlite:///{tmp_path}/only.db",
        games_per_ip_day=0,
        rate_limit_per_min=0,
        coach_rate_per_min=0,
        coach_fallback_api_key="gm-test",
    )
    app = create_app(settings)

    assert app.state.coach_client is None  # the reranker and the tests read this; it is the primary
    assert made == [{"api_key": "gm-test", "base_url": GEMINI_OPENAI_BASE_URL, "dialect": "gemini"}]
    with TestClient(app) as client:
        game, headers = finished_game(client)
        res = ask(client, game, headers)

    assert res.status_code == 200, res.text
    assert res.json()["answer"] == "Only the fallback is set."
    assert res.json()["model"] == "gemini-2.5-flash"


def test_with_no_key_at_all_the_coach_is_not_configured(tmp_path):
    with fresh(tmp_path) as client:
        game, headers = finished_game(client)
        res = ask(client, game, headers)
    assert res.status_code == 503
    assert res.json() == {"detail": "the coach is not configured"}


# ---------------------------------------------------------------- settings


def test_fallback_settings_have_the_documented_defaults():
    s = Settings.from_env({})
    assert s.coach_fallback_api_key is None
    assert s.coach_fallback_base_url == GEMINI_OPENAI_BASE_URL
    assert s.coach_fallback_model == "gemini-2.5-flash"
    assert s.coach_fallback_dialect == "gemini"
    assert s.coach_fallback_effort == "low"
    assert s.coach_fallback_free is True
    assert s.coach_fallback_cooldown_seconds == 600


def test_the_fallback_key_falls_back_to_gemini_api_key_and_is_never_printed():
    assert Settings.from_env({"GEMINI_API_KEY": "gm-one"}).coach_fallback_api_key == "gm-one"
    both = Settings.from_env({"GEMINI_API_KEY": "gm-one", "COACH_FALLBACK_API_KEY": "gm-two"})
    assert both.coach_fallback_api_key == "gm-two"
    assert "gm-two" not in repr(both) and "gm-one" not in repr(both)


def test_fallback_settings_are_validated_and_name_the_variable():
    s = Settings.from_env({"COACH_FALLBACK_EFFORT": "none", "COACH_FALLBACK_FREE": "0"})
    assert s.coach_fallback_effort == "none" and s.coach_fallback_free is False
    bad = {
        "COACH_FALLBACK_DIALECT": "openai",
        "COACH_FALLBACK_EFFORT": "max",
        "COACH_FALLBACK_FREE": "maybe",
        "COACH_FALLBACK_COOLDOWN_SECONDS": "-1",
    }
    for name, value in bad.items():
        with pytest.raises(ValueError, match=name):
            Settings.from_env({name: value})


def test_the_peak_preference_parses_and_defaults_to_on():
    assert Settings.from_env({}).coach_peak_prefer_fallback is True
    off = Settings.from_env({"COACH_PEAK_PREFER_FALLBACK": "0"})
    assert off.coach_peak_prefer_fallback is False
    assert Settings.from_env({"COACH_PEAK_PREFER_FALLBACK": "1"}).coach_peak_prefer_fallback is True
    with pytest.raises(ValueError, match="COACH_PEAK_PREFER_FALLBACK"):
        Settings.from_env({"COACH_PEAK_PREFER_FALLBACK": "yes"})
