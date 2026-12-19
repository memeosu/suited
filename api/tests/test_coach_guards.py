"""Abuse and spend guards on the hand coach, and the game creation cap. All offline.

Every test that touches the database gets its own SQLite file, so the quotas here count only
what the test made. The fake model clients are the ones from ``test_coach``.
"""

from __future__ import annotations

import hashlib
import logging
from datetime import UTC, datetime, timedelta

import httpx
import openai
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, select
from sqlalchemy.orm import Session
from starlette.requests import Request

from pokerapi.coach.agent import CANNOT_FINISH_MESSAGE, run_coach
from pokerapi.coach.llm import OpenAICompatClient
from pokerapi.coach.pricing import PRICES, cost_usd, cost_usd_or_ceiling
from pokerapi.coach_routes import HISTORY_ANSWER_CHARS
from pokerapi.db import MIGRATIONS, CoachQuestionRow, GameRow, make_engine, upgrade
from pokerapi.ratelimit import (
    InFlight,
    client_ip,
    ip_hash,
    seconds_to_utc_midnight,
    utc_midnight,
)
from pokerapi.settings import Settings

from .conftest import make_client
from .test_coach import (
    FakeChat,
    _completion,
    call,
    coach_url,
    ctx_for_showdown,
    finished_game,
    live_game,
    new_game,
    reply,
)
from .test_coach_stream import StreamingChat

GAMES = "/api/v1/games"
TOO_MANY = "you have asked the most coach questions allowed today"
TEST_IP = "testclient"  # what the TestClient reports as the caller's address


def fresh(tmp_path, **overrides):
    """A client on its own database file, with the games cap off unless a test sets it."""
    overrides.setdefault("database_url", f"sqlite:///{tmp_path}/guards.db")
    overrides.setdefault("games_per_ip_day", 0)
    return make_client(**overrides)


def add_questions(
    client, game, *, number=1, count=1, status="answered", cost=0.0, ip=TEST_IP, created_at=None
):
    extra = {} if created_at is None else {"created_at": created_at}
    with Session(client.app.state.db) as session:
        for _ in range(count):
            session.add(
                CoachQuestionRow(
                    game_id=game["id"],
                    hand_number=number,
                    ip_hash=ip_hash(ip),
                    status=status,
                    question="an earlier question",
                    model="deepseek-flash",
                    cost_usd=cost,
                    **extra,
                )
            )
        session.commit()


def coach_rows(client):
    with Session(client.app.state.db) as session:
        return session.scalars(select(CoachQuestionRow).order_by(CoachQuestionRow.id)).all()


def ask(client, game, headers, question="q", **kwargs):
    return client.post(coach_url(game), json={"question": question}, headers=headers, **kwargs)


def retry_after_is_to_midnight(res):
    assert 1 <= int(res.headers["Retry-After"]) <= 86400


class Broken:
    def complete(self, **kwargs):
        raise openai.APIConnectionError(
            request=httpx.Request("POST", "https://api.deepseek.com/chat/completions")
        )


class RecordingChat(FakeChat):
    """Records which question statuses the database holds when the model is called."""

    def __init__(self, db, *responses):
        super().__init__(*responses)
        self.db = db
        self.statuses_seen: list[list[str]] = []

    def complete(self, **kwargs):
        with Session(self.db) as session:
            self.statuses_seen.append(
                [r.status for r in session.scalars(select(CoachQuestionRow)).all()]
            )
        return super().complete(**kwargs)


# ---------------------------------------------------------------- the caller's address


def _request(headers: dict[str, str] | None = None, host: str = "10.0.0.9") -> Request:
    raw = [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/",
            "headers": raw,
            "client": (host, 5000),
            "query_string": b"",
        }
    )


def test_a_forged_left_most_hop_does_not_change_the_address():
    real = "203.0.113.7"
    for forged in ("6.6.6.6", "1.2.3.4", "10.0.0.1"):
        req = _request({"X-Forwarded-For": f"{forged}, {real}"})
        assert client_ip(req, trust_proxy=True) == real


def test_forwarded_for_is_ignored_unless_a_proxy_is_trusted():
    req = _request({"X-Forwarded-For": "6.6.6.6, 203.0.113.7"})
    assert client_ip(req, trust_proxy=False) == "10.0.0.9"


def test_two_trusted_hops_pick_the_second_from_the_right():
    req = _request({"X-Forwarded-For": "a.spoof, 198.51.100.1, 203.0.113.7"})
    assert client_ip(req, trust_proxy=True, hops=2) == "198.51.100.1"


def test_fewer_entries_than_hops_uses_the_first_entry():
    req = _request({"X-Forwarded-For": "203.0.113.7"})
    assert client_ip(req, trust_proxy=True, hops=2) == "203.0.113.7"


def test_a_configured_header_wins_over_forwarded_for():
    req = _request({"CF-Connecting-IP": "198.51.100.4", "X-Forwarded-For": "6.6.6.6, 1.1.1.1"})
    assert client_ip(req, trust_proxy=True, header="cf-connecting-ip") == "198.51.100.4"


def test_a_configured_header_that_is_absent_falls_back_to_forwarded_for():
    req = _request({"X-Forwarded-For": "6.6.6.6, 203.0.113.7"})
    assert client_ip(req, trust_proxy=True, header="cf-connecting-ip") == "203.0.113.7"


def test_empty_forwarded_for_falls_back_to_the_socket_address():
    req = _request({"X-Forwarded-For": " , "})
    assert client_ip(req, trust_proxy=True) == "10.0.0.9"


def test_retry_after_counts_the_seconds_to_the_next_utc_midnight():
    late = datetime(2026, 12, 4, 23, 59, 30, tzinfo=UTC)
    assert utc_midnight(late) == datetime(2026, 12, 4, tzinfo=UTC)
    assert seconds_to_utc_midnight(late) == 30
    assert seconds_to_utc_midnight(datetime(2026, 12, 4, tzinfo=UTC)) == 86400


def test_the_stored_address_is_a_salted_hash_never_the_address():
    digest = ip_hash("203.0.113.7")
    assert digest == hashlib.sha256(b"pokerapi-ip:203.0.113.7").hexdigest()
    assert "203.0.113.7" not in digest and len(digest) == 64


def test_proxy_settings_read_from_the_environment():
    s = Settings.from_env({})
    assert s.proxy_hops == 1 and s.client_ip_header == ""
    s = Settings.from_env({"PROXY_HOPS": "2", "CLIENT_IP_HEADER": " Cf-Connecting-IP "})
    assert s.proxy_hops == 2 and s.client_ip_header == "cf-connecting-ip"
    for bad in ("0", "-1"):
        with pytest.raises(ValueError, match="PROXY_HOPS"):
            Settings.from_env({"PROXY_HOPS": bad})


def test_guard_settings_have_their_documented_defaults():
    s = Settings.from_env({})
    assert s.coach_enabled is True
    assert s.coach_max_concurrent == 6
    assert s.coach_max_concurrent_per_ip == 2
    assert s.coach_deadline_seconds == 45
    assert s.coach_max_per_hand == 8
    assert s.coach_max_per_game_day == 30
    assert s.coach_max_per_ip_day == 60
    assert s.coach_daily_budget_usd == 2.0
    assert s.coach_history_turns == 3
    assert s.games_per_ip_day == 50


def test_guard_settings_are_validated_and_name_the_variable():
    assert Settings.from_env({"COACH_ENABLED": "0"}).coach_enabled is False
    with pytest.raises(ValueError, match="COACH_ENABLED"):
        Settings.from_env({"COACH_ENABLED": "maybe"})
    for name in (
        "COACH_MAX_PER_HAND",
        "COACH_MAX_PER_GAME_DAY",
        "COACH_MAX_PER_IP_DAY",
        "COACH_HISTORY_TURNS",
        "COACH_MAX_CONCURRENT_PER_IP",
        "GAMES_PER_IP_DAY",
    ):
        with pytest.raises(ValueError, match=name):
            Settings.from_env({name: "-1"})
    with pytest.raises(ValueError, match="COACH_DAILY_BUDGET_USD"):
        Settings.from_env({"COACH_DAILY_BUDGET_USD": "-0.5"})
    with pytest.raises(ValueError, match="COACH_MAX_CONCURRENT"):
        Settings.from_env({"COACH_MAX_CONCURRENT": "0"})
    with pytest.raises(ValueError, match="COACH_DEADLINE_SECONDS"):
        Settings.from_env({"COACH_DEADLINE_SECONDS": "0"})


# ---------------------------------------------------------------- forged headers, end to end


def test_a_forged_forwarded_for_cannot_dodge_the_daily_address_quota(tmp_path):
    with fresh(tmp_path, trust_proxy=True, coach_max_per_ip_day=1) as client:
        client.app.state.coach_client = FakeChat(reply(text="one"), reply(text="two"))
        first, first_headers = finished_game(client)
        second, second_headers = finished_game(client)
        # Same real address behind the proxy (the last hop), a different forged first hop.
        res = client.post(
            coach_url(first),
            json={"question": "q"},
            headers={**first_headers, "X-Forwarded-For": "1.1.1.1, 198.51.100.9"},
        )
        assert res.status_code == 200, res.text
        res = client.post(
            coach_url(second),
            json={"question": "q"},
            headers={**second_headers, "X-Forwarded-For": "2.2.2.2, 198.51.100.9"},
        )
        assert res.status_code == 429
        assert res.json() == {"detail": TOO_MANY}
        assert {r.ip_hash for r in coach_rows(client)} == {ip_hash("198.51.100.9")}


# ---------------------------------------------------------------- quotas


def test_the_per_hand_quota_counts_every_status_and_has_no_retry_after(tmp_path):
    with fresh(tmp_path, coach_max_per_hand=2) as client:
        fake = FakeChat(reply(text="a"), reply(text="b"))
        client.app.state.coach_client = fake
        game, headers = finished_game(client)
        add_questions(client, game, status="error")  # an earlier failure still counts
        assert ask(client, game, headers).status_code == 200
        res = ask(client, game, headers)
        assert res.status_code == 429
        assert res.json() == {"detail": "you have asked the most questions allowed about this hand"}
        assert "Retry-After" not in res.headers
        assert len(fake.requests) == 1


def test_the_per_hand_quota_is_per_hand_not_per_game(tmp_path):
    with fresh(tmp_path, coach_max_per_hand=1) as client:
        client.app.state.coach_client = FakeChat(reply(text="a"))
        game, headers = finished_game(client)
        add_questions(client, game, number=2)  # a different hand
        assert ask(client, game, headers).status_code == 200


def test_the_per_game_day_quota_gives_429_with_retry_after_to_midnight(tmp_path):
    with fresh(tmp_path, coach_max_per_game_day=2, coach_max_per_hand=0) as client:
        client.app.state.coach_client = FakeChat(reply(text="a"))
        game, headers = finished_game(client)
        add_questions(client, game, number=1, count=2)
        res = ask(client, game, headers)
        assert res.status_code == 429
        assert res.json() == {"detail": TOO_MANY}
        retry_after_is_to_midnight(res)


def test_the_per_ip_day_quota_counts_other_games_from_the_same_address(tmp_path):
    with fresh(tmp_path, coach_max_per_ip_day=2, coach_max_per_hand=0) as client:
        client.app.state.coach_client = FakeChat(reply(text="a"))
        game, headers = finished_game(client)
        other, _ = finished_game(client)
        add_questions(client, other, count=2)
        res = ask(client, game, headers)
        assert res.status_code == 429
        assert res.json() == {"detail": TOO_MANY}
        retry_after_is_to_midnight(res)


def test_the_daily_budget_is_a_503_and_counts_cost_from_earlier_rows(tmp_path):
    with fresh(tmp_path, coach_daily_budget_usd=2.0) as client:
        client.app.state.coach_client = FakeChat(reply(text="a"))
        game, headers = finished_game(client)
        other, _ = finished_game(client)
        add_questions(client, other, cost=2.0)  # another player's spend today
        res = ask(client, game, headers)
        assert res.status_code == 503
        assert res.json() == {"detail": "the coach has reached today's limit, try again tomorrow"}
        retry_after_is_to_midnight(res)


def test_the_budget_is_checked_before_the_model_is_called(tmp_path):
    with fresh(tmp_path, coach_daily_budget_usd=5e-6) as client:
        fake = FakeChat(reply(text="a"), reply(text="b"))
        client.app.state.coach_client = fake
        game, headers = finished_game(client)
        assert ask(client, game, headers).status_code == 200  # spend is 0 so far
        assert ask(client, game, headers).status_code == 503  # 9e-6 spent is over 5e-6
        assert len(fake.requests) == 1


def test_rows_from_yesterday_do_not_count_toward_the_day(tmp_path):
    yesterday = datetime.now(UTC) - timedelta(days=1)
    with fresh(tmp_path, coach_max_per_game_day=1, coach_daily_budget_usd=1.0) as client:
        client.app.state.coach_client = FakeChat(reply(text="a"))
        game, headers = finished_game(client)
        add_questions(client, game, number=1, count=3, cost=5.0, created_at=yesterday)
        assert ask(client, game, headers).status_code == 200


ROOMY = dict(
    coach_max_per_hand=1000,
    coach_max_per_game_day=1000,
    coach_max_per_ip_day=1000,
    coach_daily_budget_usd=1000.0,
)


@pytest.mark.parametrize(
    "limit_name",
    [
        "coach_max_per_hand",
        "coach_max_per_game_day",
        "coach_max_per_ip_day",
        "coach_daily_budget_usd",
    ],
)
def test_a_limit_of_zero_is_off(tmp_path, limit_name):
    # Every other limit is roomy, so only the one under test could refuse this question.
    with fresh(tmp_path, **{**ROOMY, limit_name: 0}) as client:
        client.app.state.coach_client = FakeChat(reply(text="a"))
        game, headers = finished_game(client)
        add_questions(client, game, count=50, cost=10.0)
        assert ask(client, game, headers).status_code == 200


def test_the_recorded_cost_matches_the_price_table(tmp_path):
    with fresh(tmp_path) as client:
        client.app.state.coach_client = FakeChat(reply(text="a", usage=(10, 5)))
        game, headers = finished_game(client)
        assert ask(client, game, headers).status_code == 200
        (row,) = coach_rows(client)
        assert row.model == "deepseek-flash"
        assert row.cost_usd == pytest.approx((10 * 0.30 + 5 * 1.20) / 1_000_000)
        assert (row.input_tokens, row.output_tokens, row.cache_hit_tokens) == (10, 5, 0)


def test_an_unknown_model_is_charged_at_the_most_expensive_known_price():
    args = dict(input_tokens=1000, cache_hit_tokens=0, output_tokens=100)
    ceiling = cost_usd("deepseek-v4-pro", **args)
    assert cost_usd_or_ceiling("some-future-model", 1000, 0, 100) == pytest.approx(ceiling)
    assert cost_usd_or_ceiling("deepseek-flash", 1000, 0, 100) == pytest.approx(
        cost_usd("deepseek-flash", **args)
    )


def test_the_eval_pricing_module_still_exports_the_same_numbers():
    from evals import pricing

    assert pricing.PRICES is PRICES
    args = dict(input_tokens=1, cache_hit_tokens=0, output_tokens=0)
    assert pricing.cost_usd("deepseek-flash", **args) == cost_usd("deepseek-flash", **args)


# ---------------------------------------------------------------- concurrency


def test_a_busy_coach_is_503_with_retry_after_and_no_model_call(tmp_path):
    with fresh(tmp_path, coach_max_concurrent=1) as client:
        fake = FakeChat(reply(text="a"))
        client.app.state.coach_client = fake
        game, headers = finished_game(client)
        slots = client.app.state.coach_slots
        assert slots.acquire(blocking=False)  # another question holds the only slot
        res = ask(client, game, headers)
        assert res.status_code == 503
        assert res.json() == {"detail": "the coach is busy, try again shortly"}
        assert res.headers["Retry-After"] == "5"
        assert fake.requests == []
        assert coach_rows(client) == []  # a refused question is not recorded
        slots.release()
        assert ask(client, game, headers).status_code == 200


def test_the_slot_is_released_after_a_success(tmp_path):
    with fresh(tmp_path, coach_max_concurrent=1) as client:
        client.app.state.coach_client = FakeChat(reply(text="a"))
        game, headers = finished_game(client)
        assert ask(client, game, headers).status_code == 200
        slots = client.app.state.coach_slots
        assert slots.acquire(blocking=False)
        slots.release()


def test_the_slot_is_released_after_a_model_error(tmp_path):
    with fresh(tmp_path, coach_max_concurrent=1) as client:
        client.app.state.coach_client = Broken()
        game, headers = finished_game(client)
        assert ask(client, game, headers).status_code == 502
        slots = client.app.state.coach_slots
        assert slots.acquire(blocking=False)
        slots.release()


def test_the_slot_is_released_when_the_model_raises_something_unexpected(tmp_path):
    class Crashing:
        def complete(self, **kwargs):
            raise RuntimeError("bug")

    with fresh(tmp_path, coach_max_concurrent=1) as client:
        client.app.state.coach_client = Crashing()
        game, headers = finished_game(client)
        with pytest.raises(RuntimeError):
            ask(client, game, headers)
        slots = client.app.state.coach_slots
        assert slots.acquire(blocking=False)
        slots.release()
        assert [r.status for r in coach_rows(client)] == ["error"]


def test_in_flight_counts_each_key_up_to_its_limit():
    flight = InFlight(2)
    assert flight.acquire("a") and flight.acquire("a")
    assert not flight.acquire("a")  # a third at once is refused
    assert flight.acquire("b")  # other keys are not affected
    flight.release("a")
    assert flight.running("a") == 1
    assert flight.acquire("a")
    flight.release("a")
    flight.release("a")
    flight.release("b")
    assert flight.running("a") == 0 and flight.running("b") == 0
    off = InFlight(0)
    assert all(off.acquire("a") for _ in range(50))


def test_one_address_cannot_hold_more_than_its_share_of_slots(tmp_path):
    with fresh(tmp_path, coach_max_concurrent=6, coach_max_concurrent_per_ip=1) as client:
        fake = FakeChat(reply(text="a"))
        client.app.state.coach_client = fake
        game, headers = finished_game(client)
        flight = client.app.state.coach_in_flight
        # Another question from the same address is still being answered.
        assert flight.acquire(ip_hash(TEST_IP))
        res = ask(client, game, headers)
        assert res.status_code == 429
        assert res.json() == {"detail": "wait for your other coach questions to finish first"}
        assert res.headers["Retry-After"] == "5"
        assert fake.requests == []
        assert coach_rows(client) == []  # a refused question is not recorded
        # The shared slots were not taken by the refused question.
        slots = client.app.state.coach_slots
        assert all(slots.acquire(blocking=False) for _ in range(6))
        for _ in range(6):
            slots.release()
        flight.release(ip_hash(TEST_IP))
        assert ask(client, game, headers).status_code == 200
        assert flight.running(ip_hash(TEST_IP)) == 0


def test_the_address_place_is_given_back_when_the_coach_is_busy(tmp_path):
    with fresh(tmp_path, coach_max_concurrent=1, coach_max_concurrent_per_ip=1) as client:
        client.app.state.coach_client = FakeChat(reply(text="a"))
        game, headers = finished_game(client)
        slots = client.app.state.coach_slots
        assert slots.acquire(blocking=False)  # someone else holds the only slot
        assert ask(client, game, headers).status_code == 503
        assert client.app.state.coach_in_flight.running(ip_hash(TEST_IP)) == 0
        slots.release()
        assert ask(client, game, headers).status_code == 200


def test_the_address_place_is_given_back_after_an_error_and_a_stream(tmp_path):
    with fresh(tmp_path, coach_max_concurrent_per_ip=1) as client:
        client.app.state.coach_client = Broken()
        game, headers = finished_game(client)
        assert ask(client, game, headers).status_code == 502
        flight = client.app.state.coach_in_flight
        assert flight.running(ip_hash(TEST_IP)) == 0
        client.app.state.coach_client = StreamingChat(reply(text="a"))
        res = client.post(coach_url(game) + "/stream", json={"question": "q"}, headers=headers)
        assert res.status_code == 200
        assert '"type": "done"' in res.text
        assert flight.running(ip_hash(TEST_IP)) == 0


# ---------------------------------------------------------------- the usage record


def test_the_pending_row_is_committed_before_the_model_is_called(tmp_path):
    with fresh(tmp_path) as client:
        fake = RecordingChat(client.app.state.db, reply(text="a"))
        client.app.state.coach_client = fake
        game, headers = finished_game(client)
        assert ask(client, game, headers, question="What now?").status_code == 200
        assert fake.statuses_seen == [["pending"]]
        (row,) = coach_rows(client)
        assert row.status == "answered"
        assert row.question == "What now?"
        assert row.answer == "a"
        assert row.ip_hash == ip_hash(TEST_IP)


def test_a_model_error_marks_the_row_error_with_no_cost(tmp_path):
    with fresh(tmp_path) as client:
        client.app.state.coach_client = Broken()
        game, headers = finished_game(client)
        res = ask(client, game, headers)
        assert res.status_code == 502
        (row,) = coach_rows(client)
        assert row.status == "error"
        assert row.answer is None
        assert row.cost_usd == 0


def test_a_refusal_is_recorded_as_refused(tmp_path):
    with fresh(tmp_path) as client:
        client.app.state.coach_client = FakeChat(reply(text="", finish="content_filter"))
        game, headers = finished_game(client)
        assert ask(client, game, headers).json()["refused"] is True
        assert [r.status for r in coach_rows(client)] == ["refused"]


def test_a_question_that_runs_out_of_time_is_recorded_as_deadline_and_not_sent(tmp_path):
    # 0.5 seconds is less than the one second the loop needs before a model call.
    with fresh(tmp_path, coach_deadline_seconds=0.5) as client:
        fake = FakeChat()
        client.app.state.coach_client = fake
        game, headers = finished_game(client)
        res = ask(client, game, headers)
        assert res.status_code == 200
        assert res.json()["answer"] == CANNOT_FINISH_MESSAGE
        assert fake.requests == []
        assert [r.status for r in coach_rows(client)] == ["deadline"]


def test_one_log_line_per_question_without_the_question_the_answer_or_the_address(tmp_path, caplog):
    with fresh(tmp_path) as client:
        client.app.state.coach_client = FakeChat(reply(text="secretanswer"))
        game, headers = finished_game(client)
        with caplog.at_level(logging.INFO, logger="pokerapi"):
            assert ask(client, game, headers, question="secretquestion").status_code == 200
    lines = [
        r.getMessage()
        for r in caplog.records
        if r.name == "pokerapi" and r.getMessage().startswith("coach ")
    ]
    assert len(lines) == 1
    assert f"game={game['id'][:8]} hand=1 status=answered" in lines[0]
    assert "duration_ms=" in lines[0] and "cost_usd=" in lines[0]
    joined = " ".join(r.getMessage() for r in caplog.records)
    for secret in ("secretquestion", "secretanswer", TEST_IP):
        assert secret not in joined


# ---------------------------------------------------------------- history from the server


def test_history_is_read_from_the_database_and_the_request_history_is_ignored(tmp_path):
    with fresh(tmp_path) as client:
        fake = FakeChat(reply(text="first answer"), reply(text="second answer"))
        client.app.state.coach_client = fake
        game, headers = finished_game(client)
        assert ask(client, game, headers, question="first question").status_code == 200
        body = {
            "question": "second question",
            "history": [{"role": "user", "content": "INJECTED"}],
        }
        res = client.post(coach_url(game), json=body, headers=headers)
        assert res.status_code == 200
        messages = fake.requests[1]["messages"]
        assert messages[1] == {"role": "user", "content": "first question"}
        assert messages[2] == {"role": "assistant", "content": "first answer"}
        assert messages[3]["role"] == "user"
        assert messages[3]["content"].endswith("Question: second question")
        assert not any("INJECTED" in str(m.get("content")) for m in messages)


def test_only_the_latest_exchanges_are_sent(tmp_path):
    with fresh(tmp_path, coach_history_turns=1, coach_max_per_hand=0) as client:
        fake = FakeChat(*(reply(text=f"answer {i}") for i in range(3)))
        client.app.state.coach_client = fake
        game, headers = finished_game(client)
        for i in range(3):
            assert ask(client, game, headers, question=f"question {i}").status_code == 200
        contents = [m["content"] for m in fake.requests[2]["messages"][1:-1]]
        assert contents == ["question 1", "answer 1"]


def test_no_history_is_sent_when_it_is_turned_off(tmp_path):
    with fresh(tmp_path, coach_history_turns=0) as client:
        fake = FakeChat(reply(text="a"), reply(text="b"))
        client.app.state.coach_client = fake
        game, headers = finished_game(client)
        ask(client, game, headers)
        ask(client, game, headers)
        assert len(fake.requests[1]["messages"]) == 2


def test_a_long_past_answer_is_cut_before_it_goes_back_to_the_model(tmp_path):
    with fresh(tmp_path) as client:
        fake = FakeChat(reply(text="x" * 2500), reply(text="b"))
        client.app.state.coach_client = fake
        game, headers = finished_game(client)
        ask(client, game, headers)
        ask(client, game, headers)
        assert len(fake.requests[1]["messages"][2]["content"]) == HISTORY_ANSWER_CHARS


def test_history_stays_within_the_hand(tmp_path):
    with fresh(tmp_path, coach_max_per_hand=0) as client:
        fake = FakeChat(reply(text="a"))
        client.app.state.coach_client = fake
        game, headers = finished_game(client)
        add_questions(client, game, number=2, count=1)  # answered on a different hand
        ask(client, game, headers)
        assert len(fake.requests[0]["messages"]) == 2


# ---------------------------------------------------------------- deadline and timeouts


def test_the_deadline_stops_the_loop_before_the_next_round_and_keeps_the_text():
    times = iter([0.0, 99.2])  # the loop reads the clock once before each round
    fake = FakeChat(
        reply(text="Partial view.", tool_calls=[call("c1", "review_hand", "{}")]),
        reply(text="never sent"),
    )
    result = run_coach(
        fake, ctx=ctx_for_showdown(), question="q", deadline=100.0, clock=lambda: next(times)
    )
    assert len(fake.requests) == 1
    assert result.stop_reason == "deadline"
    assert result.answer == "Partial view."
    assert result.rounds == 1


def test_the_deadline_passed_before_any_round_makes_no_model_call():
    fake = FakeChat()
    result = run_coach(
        fake, ctx=ctx_for_showdown(), question="q", deadline=100.5, clock=lambda: 100.0
    )
    assert fake.requests == []
    assert result.stop_reason == "deadline"
    assert result.answer == CANNOT_FINISH_MESSAGE
    assert result.rounds == 0


def test_each_call_gets_at_most_sixty_seconds_or_what_is_left():
    fake = FakeChat(reply(text="a"), reply(text="b"))
    run_coach(fake, ctx=ctx_for_showdown(), question="q", deadline=1000.0, clock=lambda: 0.0)
    assert fake.requests[0]["timeout"] == 60.0
    fake = FakeChat(reply(text="a"))
    run_coach(fake, ctx=ctx_for_showdown(), question="q", deadline=30.0, clock=lambda: 0.0)
    assert fake.requests[0]["timeout"] == 30.0


def test_without_a_deadline_no_timeout_is_passed():
    fake = FakeChat(reply(text="a"))
    run_coach(fake, ctx=ctx_for_showdown(), question="q")
    assert fake.requests[0]["timeout"] is None


def test_the_timeout_reaches_the_sdk_call_and_retries_are_one(monkeypatch):
    client = OpenAICompatClient(api_key="sk-test")
    assert client._client.max_retries == 1
    seen: list[dict] = []

    def create(**kwargs):
        seen.append(kwargs)
        return _completion({"role": "assistant", "content": "ok"})

    monkeypatch.setattr(client._client.chat.completions, "create", create)
    messages = [{"role": "user", "content": "hi"}]
    client.complete(model="deepseek-flash", messages=messages, tools=[], max_tokens=10, timeout=7.5)
    client.complete(model="deepseek-flash", messages=messages, tools=[], max_tokens=10)
    assert seen[0]["timeout"] == 7.5
    assert "timeout" not in seen[1]


# ---------------------------------------------------------------- kill switch and order


def test_the_kill_switch_answers_503_before_any_model_call(tmp_path):
    with fresh(tmp_path, coach_enabled=False) as client:
        fake = FakeChat()
        client.app.state.coach_client = fake
        game, headers = finished_game(client)
        res = ask(client, game, headers)
        assert res.status_code == 503
        assert res.json() == {"detail": "the coach is turned off"}
        assert fake.requests == []
        assert coach_rows(client) == []


def test_the_kill_switch_comes_after_the_hand_checks(tmp_path):
    with fresh(tmp_path, coach_enabled=False) as client:
        client.app.state.coach_client = FakeChat()
        game, headers = live_game(client)
        assert ask(client, game, headers).status_code == 409
        game, headers = finished_game(client)
        assert ask(client, game, {"X-Player-Token": "wrong"}).status_code == 404


def test_the_route_documents_its_errors(client):
    spec = client.app.openapi()["paths"]["/api/v1/games/{game_id}/hands/{number}/coach"]["post"]
    assert {"429", "502", "503"} <= set(spec["responses"])


# ---------------------------------------------------------------- game creation cap


def test_the_game_cap_is_429_with_retry_after_once_the_day_is_used(tmp_path):
    with fresh(tmp_path, games_per_ip_day=2) as client:
        for _ in range(2):
            assert client.post(GAMES, json={"style": "balanced"}).status_code == 201
        res = client.post(GAMES, json={"style": "balanced"})
        assert res.status_code == 429
        assert res.json() == {"detail": "too many new games from this address today"}
        retry_after_is_to_midnight(res)


def test_the_game_cap_is_per_address(tmp_path):
    with fresh(tmp_path, games_per_ip_day=1, trust_proxy=True) as client:
        headers = {"X-Forwarded-For": "spoof, 10.0.0.1"}
        assert client.post(GAMES, json={"style": "balanced"}, headers=headers).status_code == 201
        spoofed = {"X-Forwarded-For": "other, 10.0.0.1"}
        assert client.post(GAMES, json={"style": "balanced"}, headers=spoofed).status_code == 429
        other = {"X-Forwarded-For": "spoof, 10.0.0.2"}
        assert client.post(GAMES, json={"style": "balanced"}, headers=other).status_code == 201


def test_zero_turns_the_game_cap_off(tmp_path):
    with fresh(tmp_path, games_per_ip_day=0) as client:
        for _ in range(3):
            assert client.post(GAMES, json={"style": "balanced"}).status_code == 201


def test_a_game_stores_the_hashed_address_and_never_the_address(tmp_path):
    with fresh(tmp_path) as client:
        game, _ = new_game(client)
        with Session(client.app.state.db) as session:
            stored = session.get(GameRow, game["id"]).ip_hash
        assert stored == ip_hash(TEST_IP)
        assert TEST_IP not in stored


# ---------------------------------------------------------------- migration 0004


def _alembic(engine, action, target=None):
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        if action == "upgrade":
            command.upgrade(config, "head")
        else:
            command.downgrade(config, target)


def test_migration_0004_upgrades_and_downgrades_on_sqlite(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path}/migrate.db")
    upgrade(engine)
    tables = inspect(engine)
    assert "coach_questions" in tables.get_table_names()
    assert "ip_hash" in {c["name"] for c in tables.get_columns("games")}

    _alembic(engine, "downgrade", "0003")
    tables = inspect(engine)
    assert "coach_questions" not in tables.get_table_names()
    assert "ip_hash" not in {c["name"] for c in tables.get_columns("games")}

    _alembic(engine, "upgrade")
    tables = inspect(engine)
    assert "coach_questions" in tables.get_table_names()
    engine.dispose()


def test_the_coach_questions_table_is_the_one_the_models_describe(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path}/shape.db")
    upgrade(engine)
    columns = {c["name"] for c in inspect(engine).get_columns("coach_questions")}
    assert columns == {c.name for c in CoachQuestionRow.__table__.columns}
    engine.dispose()
