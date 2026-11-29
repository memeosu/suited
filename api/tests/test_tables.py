from __future__ import annotations

import hashlib
import hmac
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

import pytest
from pokerengine.cards import card_str
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pokerapi import tables
from pokerapi.db import PlayerRow, TableActionRow, TableHandRow, TableSeatRow
from pokerapi.settings import Settings
from pokerapi.telegram import InvalidInitData, validate_init_data

from .conftest import make_client

API = "/api/v1"
PLAYERS = f"{API}/players"
TABLES = f"{API}/tables"
BOT_TOKEN = "123456:FAKE-bot-token-for-tests"


class Clock:
    def __init__(self) -> None:
        self.now = datetime.now(UTC)

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


@pytest.fixture()
def clock(monkeypatch) -> Clock:
    fake = Clock()
    monkeypatch.setattr(tables, "_now", lambda: fake.now)
    return fake


# ---------------------------------------------------------------- helpers


def sign_up(client, name="Ann"):
    res = client.post(PLAYERS, json={"name": name})
    assert res.status_code == 201, res.text
    body = res.json()
    return {"X-Player-Token": body["token"]}, body["player"]


def get_table(client, table_id, headers):
    res = client.get(f"{TABLES}/{table_id}", headers=headers)
    assert res.status_code == 200, res.text
    return res.json()


def make_table(client, players=2, name=None, deal=True):
    """A table with ``players`` people (player i sits in seat i) and, by default, hand 1 dealt.

    The table only deals by itself after a pause, so the first hand is dealt here by hand.
    """
    headers = [sign_up(client, f"P{i}")[0] for i in range(players)]
    res = client.post(TABLES, json={} if name is None else {"name": name}, headers=headers[0])
    assert res.status_code == 201, res.text
    table = res.json()
    for h in headers[1:]:
        res = client.post(f"{TABLES}/join/{table['code']}", headers=h)
        assert res.status_code == 200, res.text
    if deal:
        res = client.post(
            f"{TABLES}/{table['id']}/hands", json={"hand_number": 0}, headers=headers[0]
        )
        assert res.status_code == 200, res.text
    return table["id"], table["code"], headers


def act(client, table_id, headers, hand, action, to=None):
    body = {"hand_number": hand["number"], "sequence": hand["sequence"], "action": action}
    if to is not None:
        body["to"] = to
    return client.post(f"{TABLES}/{table_id}/actions", json=body, headers=headers)


def actor_view(client, table_id, heads):
    """The table as seen by the player whose turn it is."""
    hand = get_table(client, table_id, heads[0])["hand"]
    assert hand["actor"] is not None
    return get_table(client, table_id, heads[hand["actor"]])


def fold_out(client, table_id, heads):
    """The seat to act folds, which ends a hand with two players."""
    view = actor_view(client, table_id, heads)
    seat = view["hand"]["actor"]
    res = act(client, table_id, heads[seat], view["hand"], "fold")
    assert res.status_code == 200, res.text
    return res.json()


def passive_step(client, table_id, heads):
    view = actor_view(client, table_id, heads)
    seat = view["hand"]["actor"]
    action = "check" if "check" in view["hand"]["legal"]["actions"] else "call"
    res = act(client, table_id, heads[seat], view["hand"], action)
    assert res.status_code == 200, res.text
    return res.json()


def shove_step(client, table_id, heads):
    view = actor_view(client, table_id, heads)
    seat, legal = view["hand"]["actor"], view["hand"]["legal"]
    aggressive = [a for a in legal["actions"] if a in ("bet", "raise")]
    if aggressive:
        res = act(client, table_id, heads[seat], view["hand"], aggressive[0], legal["max_to"])
    else:
        res = act(client, table_id, heads[seat], view["hand"], "call")
    assert res.status_code == 200, res.text
    return res.json()


def action_rows(client, table_id):
    with Session(client.app.state.db) as session:
        return session.scalars(
            select(TableActionRow)
            .join(TableHandRow, TableActionRow.hand_id == TableHandRow.id)
            .where(TableHandRow.table_id == table_id)
            .order_by(TableActionRow.id)
        ).all()


def deck_of(client, table_id, number):
    with Session(client.app.state.db) as session:
        return session.scalar(
            select(TableHandRow.deck).where(
                TableHandRow.table_id == table_id, TableHandRow.number == number
            )
        )


def three_handed(client, clock):
    """Three people join within the pause, so all of them are dealt into hand 1."""
    table_id, code, heads = make_table(client, 3, deal=False)
    assert get_table(client, table_id, heads[0])["hand"] is None
    clock.advance(6)
    view = get_table(client, table_id, heads[0])
    assert view["hand"]["number"] == 1
    assert [p["dealt"] for p in view["hand"]["players"][:3]] == [True, True, True]
    return table_id, code, heads


def telegram_init_data(user, token=BOT_TOKEN, auth_date=None, tamper=None, sign_it=True):
    fields = {
        "auth_date": str(int(time.time()) if auth_date is None else auth_date),
        "query_id": "AAHdF6IQAAAAAN0XohDhrOrc",
        "user": json.dumps(user, separators=(",", ":")),
    }
    check = "\n".join(f"{k}={fields[k]}" for k in sorted(fields))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    if sign_it:
        fields["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if tamper:
        fields.update(tamper)
    return urlencode(fields)


@pytest.fixture()
def tg_client():
    with make_client(telegram_bot_token=BOT_TOKEN) as c:
        yield c


# ---------------------------------------------------------------- players


def test_guest_sign_up_and_me(client):
    headers, player = sign_up(client, "  Ann  ")
    assert player["name"] == "Ann"
    me = client.get(f"{PLAYERS}/me", headers=headers)
    assert me.status_code == 200
    assert me.json() == player


def test_only_the_hash_of_the_token_is_stored(client):
    res = client.post(PLAYERS, json={"name": "Ann"}).json()
    with Session(client.app.state.db) as session:
        row = session.get(PlayerRow, res["player"]["id"])
        assert row.token_hash == hashlib.sha256(res["token"].encode()).hexdigest()
        assert res["token"] not in row.token_hash


@pytest.mark.parametrize(
    "body", [{}, {"name": ""}, {"name": "   "}, {"name": "x" * 25}, {"name": "Ann", "x": 1}]
)
def test_bad_guest_names_are_rejected(client, body):
    assert client.post(PLAYERS, json=body).status_code == 422


def test_unknown_missing_and_wrong_tokens(client):
    assert client.get(f"{PLAYERS}/me", headers={"X-Player-Token": "nope"}).status_code == 401
    assert client.get(f"{PLAYERS}/me").status_code == 422
    assert client.get(TABLES, headers={"X-Player-Token": "nope"}).status_code == 401


def test_telegram_sign_in_with_a_correct_signature(tg_client):
    user = {"id": 777_000_111_222, "first_name": "Zoë", "username": "zoe"}
    res = tg_client.post(PLAYERS + "/telegram", json={"init_data": telegram_init_data(user)})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["player"]["name"] == "Zoë"
    assert BOT_TOKEN not in res.text
    me = tg_client.get(f"{PLAYERS}/me", headers={"X-Player-Token": body["token"]})
    assert me.json() == body["player"]


def test_telegram_sign_in_again_keeps_the_player_and_replaces_the_token(tg_client):
    user = {"id": 5_000_000_001, "first_name": "Zoë"}
    first = tg_client.post(PLAYERS + "/telegram", json={"init_data": telegram_init_data(user)})
    user["first_name"] = "Zoe " + "x" * 40
    second = tg_client.post(PLAYERS + "/telegram", json={"init_data": telegram_init_data(user)})
    assert second.json()["player"]["id"] == first.json()["player"]["id"]
    assert second.json()["token"] != first.json()["token"]
    assert len(second.json()["player"]["name"]) <= 24
    old = tg_client.get(f"{PLAYERS}/me", headers={"X-Player-Token": first.json()["token"]})
    assert old.status_code == 401


def test_telegram_rejects_tampered_expired_future_and_unsigned_data(tg_client):
    user = {"id": 42, "first_name": "Mallory"}

    def sign_in(init_data):
        return tg_client.post(PLAYERS + "/telegram", json={"init_data": init_data})

    tampered = telegram_init_data(user, tamper={"user": json.dumps({"id": 43, "first_name": "M"})})
    wrong_key = telegram_init_data(user, token="1:another-bot")
    expired = telegram_init_data(user, auth_date=int(time.time()) - 24 * 3600 - 5)
    future = telegram_init_data(user, auth_date=int(time.time()) + 3600)
    unsigned = telegram_init_data(user, sign_it=False)
    for bad in (tampered, wrong_key, expired, future, unsigned, "garbage", "a=1&a=2"):
        res = sign_in(bad)
        assert res.status_code == 401, (bad, res.text)
        assert BOT_TOKEN not in res.text
    # Just inside the limits is fine.
    assert (
        sign_in(telegram_init_data(user, auth_date=int(time.time()) - 23 * 3600)).status_code == 200
    )
    assert sign_in(telegram_init_data(user, auth_date=int(time.time()) + 30)).status_code == 200


def test_telegram_sign_in_needs_a_bot_token(client):
    res = client.post(PLAYERS + "/telegram", json={"init_data": telegram_init_data({"id": 1})})
    assert res.status_code == 503


def test_validate_init_data_checks_the_documented_signature():
    user = {"id": 9, "first_name": "Ann"}
    now = time.time()
    assert validate_init_data(telegram_init_data(user), BOT_TOKEN, now=now).id == 9
    with pytest.raises(InvalidInitData):
        validate_init_data(telegram_init_data(user, token="x"), BOT_TOKEN, now=now)
    no_user = telegram_init_data({"first_name": "x"})
    with pytest.raises(InvalidInitData):
        validate_init_data(no_user, BOT_TOKEN, now=now)


def test_the_bot_token_is_not_shown_in_settings():
    assert BOT_TOKEN not in repr(Settings(telegram_bot_token=BOT_TOKEN))
    env = {
        "TELEGRAM_BOT_TOKEN": BOT_TOKEN,
        "TABLE_TURN_SECONDS": "12",
        "TABLE_NEXT_HAND_SECONDS": "2",
    }
    settings = Settings.from_env(env)
    assert settings.telegram_bot_token == BOT_TOKEN
    assert (settings.table_turn_seconds, settings.table_next_hand_seconds) == (12.0, 2.0)
    assert Settings.from_env({}).table_turn_seconds == 30.0


# ---------------------------------------------------------------- tables, joining


def test_create_table_seats_the_creator(client):
    headers, player = sign_up(client, "Ann")
    res = client.post(TABLES, json={}, headers=headers)
    assert res.status_code == 201
    table = res.json()
    assert table["name"] == "Ann's table"
    assert table["you"] == 0
    assert table["seats"][0]["name"] == "Ann"
    assert table["seats"][0]["stack"] == table["starting_stack"] == 10_000
    assert table["seats"][1:] == [None, None, None]
    assert table["hand"] is None and table["can_deal"] is False and table["can_rebuy"] is False
    assert table["turn_seconds"] == 30
    named = client.post(TABLES, json={"name": " Friday "}, headers=headers).json()
    assert named["name"] == "Friday"
    assert client.post(TABLES, json={"name": ""}, headers=headers).status_code == 422
    assert client.post(TABLES, json={"x": 1}, headers=headers).status_code == 422
    assert client.post(TABLES, json={}).status_code == 422


def test_preview_and_join_by_code(client):
    ann, _ = sign_up(client, "Ann")
    bob, _ = sign_up(client, "Bob")
    table = client.post(TABLES, json={"name": "Fun"}, headers=ann).json()
    preview = client.get(f"{TABLES}/join/{table['code']}", headers=bob)
    assert preview.json() == {
        "code": table["code"],
        "name": "Fun",
        "seats": ["Ann", None, None, None],
    }
    joined = client.post(f"{TABLES}/join/{table['code']}", headers=bob).json()
    assert joined["you"] == 1
    assert joined["seats"][1]["stack"] == 10_000 and joined["hand"] is None
    again = client.post(f"{TABLES}/join/{table['code']}", headers=bob).json()
    assert again["you"] == 1 and again["seats"][2] is None
    assert client.get(f"{TABLES}/join/nope", headers=bob).status_code == 404
    assert client.post(f"{TABLES}/join/nope", headers=bob).status_code == 404


def test_a_table_holds_four_players(client):
    table_id, code, heads = make_table(client, 4)
    view = get_table(client, table_id, heads[3])
    assert [s["seat"] for s in view["seats"]] == [0, 1, 2, 3]
    late, _ = sign_up(client, "Late")
    res = client.post(f"{TABLES}/join/{code}", headers=late)
    assert res.status_code == 409
    assert "full" in res.json()["detail"]
    assert client.get(f"{TABLES}/{table_id}", headers=late).status_code == 404


def test_my_tables(client):
    ann, _ = sign_up(client, "Ann")
    bob, _ = sign_up(client, "Bob")
    assert client.get(TABLES, headers=ann).json() == []
    first = client.post(TABLES, json={"name": "One"}, headers=ann).json()
    second = client.post(TABLES, json={"name": "Two"}, headers=bob).json()
    client.post(f"{TABLES}/join/{second['code']}", headers=ann)
    listing = client.get(TABLES, headers=ann).json()
    assert {t["id"]: (t["players"], t["your_seat"]) for t in listing} == {
        first["id"]: (1, 0),
        second["id"]: (2, 1),
    }
    assert set(listing[0]) == {"id", "code", "name", "players", "your_seat"}


def test_non_members_cannot_tell_a_table_exists(client):
    table_id, _, _ = make_table(client, 2)
    outsider, _ = sign_up(client, "Eve")
    missing = "0" * 32
    body = {"hand_number": 1, "sequence": 0, "action": "fold"}
    calls = [
        lambda t: client.get(f"{TABLES}/{t}", headers=outsider),
        lambda t: client.post(f"{TABLES}/{t}/actions", json=body, headers=outsider),
        lambda t: client.post(f"{TABLES}/{t}/hands", json={"hand_number": 1}, headers=outsider),
        lambda t: client.post(f"{TABLES}/{t}/rebuy", headers=outsider),
        lambda t: client.post(f"{TABLES}/{t}/leave", headers=outsider),
    ]
    for call in calls:
        real, unknown = call(table_id), call(missing)
        assert real.status_code == unknown.status_code == 404
        assert real.json() == unknown.json()


# ---------------------------------------------------------------- playing


def test_first_hand_waits_for_the_pause_after_the_latest_arrival(client, clock):
    table_id, code, heads = make_table(client, 2, deal=False)
    view = get_table(client, table_id, heads[1])
    assert view["hand"] is None and view["can_deal"] is True
    due = datetime.fromisoformat(view["next_hand_at"])
    assert abs((due - clock.now).total_seconds() - 5) < 1
    clock.advance(4)
    late, _ = sign_up(client, "Late")
    joined = client.post(f"{TABLES}/join/{code}", headers=late).json()
    assert joined["hand"] is None
    # The pause starts again from the newcomer, so 4 more seconds is still too early.
    clock.advance(4)
    assert get_table(client, table_id, heads[0])["hand"] is None
    clock.advance(2)
    hand = get_table(client, table_id, heads[0])["hand"]
    assert hand["number"] == 1 and hand["players"][2]["dealt"] is True
    assert hand["players"][3] is None
    assert [e["action"] for e in hand["events"]][:2] == ["small_blind", "big_blind"]


def test_the_first_hand_can_be_dealt_at_once(client):
    table_id, _, heads = make_table(client, 2)
    view = get_table(client, table_id, heads[1])
    hand = view["hand"]
    assert hand["number"] == 1 and hand["street"] == "preflop"
    assert hand["players"][2] is None and hand["players"][3] is None
    assert hand["actor"] in (0, 1) and hand["turn_deadline"] is not None
    assert len(hand["hole"]) == 2
    assert [e["action"] for e in hand["events"]] == ["small_blind", "big_blind"]
    assert view["can_deal"] is False and view["next_hand_at"] is None
    # Stacks in `seats` are live: the blinds are already in.
    assert sum(s["stack"] for s in view["seats"] if s) == 20_000 - hand["pot"]


def test_three_handed_hand_played_through_the_api_hides_cards(client, clock):
    table_id, _, heads = three_handed(client, clock)
    deck = deck_of(client, table_id, 1)
    holes = [[card_str(c) for c in deck[2 * s : 2 * s + 2]] for s in range(3)]
    assert "deck" not in client.get(f"{TABLES}/{table_id}", headers=heads[0]).text

    for _ in range(40):
        texts = [client.get(f"{TABLES}/{table_id}", headers=h) for h in heads]
        views = [t.json() for t in texts]
        if views[0]["hand"]["result"] is not None:
            break
        for seat, view in enumerate(views):
            assert view["hand"]["hole"] == holes[seat]
            for other in range(3):
                if other != seat:
                    assert view["hand"]["players"][other]["hole"] is None
                    for card in holes[other]:
                        assert f'"{card}"' not in texts[seat].text
        passive_step(client, table_id, heads)
    else:
        raise AssertionError("the hand did not finish")

    for h in heads:
        view = get_table(client, table_id, h)
        result = view["hand"]["result"]
        assert result["showdown"] is True
        assert sum(result["payouts"]) == sum(p["total_in"] for p in view["hand"]["players"][:3])
        # Nobody folded, so all three hands are shown.
        assert [p["hole"] for p in view["hand"]["players"][:3]] == holes
        assert sum(s["stack"] for s in view["seats"] if s) == 30_000
        assert view["hand"]["turn_deadline"] is None and view["hand"]["legal"] is None


def test_folded_cards_stay_hidden_after_the_hand(client, clock):
    table_id, _, heads = make_table(client, 2)
    view = fold_out(client, table_id, heads)
    assert view["hand"]["result"]["showdown"] is False
    deck = deck_of(client, table_id, 1)
    for seat, h in enumerate(heads):
        text = client.get(f"{TABLES}/{table_id}", headers=h).text
        other = 1 - seat
        for card in deck[2 * other : 2 * other + 2]:
            assert f'"{card}"' not in text


def test_a_player_outside_the_hand_sees_no_private_cards(client, clock):
    table_id, code, heads = make_table(client, 2)
    late, _ = sign_up(client, "Late")
    res = client.post(f"{TABLES}/join/{code}", headers=late)
    view = res.json()
    assert view["you"] == 2
    assert view["hand"]["hole"] == []
    assert all(p is None or p["hole"] is None for p in view["hand"]["players"])
    deck = deck_of(client, table_id, 1)
    for card in deck[:4]:
        assert f'"{card}"' not in res.text


def test_stale_and_illegal_actions(client):
    table_id, _, heads = make_table(client, 2)
    view = actor_view(client, table_id, heads)
    hand, seat = view["hand"], view["hand"]["actor"]
    other = heads[1 - seat]
    url = f"{TABLES}/{table_id}/actions"

    stale = act(client, table_id, heads[seat], {**hand, "sequence": hand["sequence"] + 1}, "call")
    assert stale.status_code == 409
    old_hand = act(client, table_id, heads[seat], {**hand, "number": 7}, "call")
    assert old_hand.status_code == 409
    wrong_turn = act(client, table_id, other, hand, "call")
    assert wrong_turn.status_code == 422
    assert "turn" in wrong_turn.json()["detail"]
    assert act(client, table_id, heads[seat], hand, "raise").status_code == 422  # no amount
    assert act(client, table_id, heads[seat], hand, "raise", 1).status_code == 422  # too small
    assert act(client, table_id, heads[seat], hand, "check").status_code == 422  # facing the blind
    junk = {"hand_number": 1, "sequence": 0, "action": "dance"}
    assert client.post(url, json=junk, headers=heads[seat]).status_code == 422
    extra = {**junk, "action": "call", "seat": 1}
    assert client.post(url, json=extra, headers=heads[seat]).status_code == 422
    assert get_table(client, table_id, heads[seat])["hand"]["sequence"] == hand["sequence"]

    assert act(client, table_id, heads[seat], hand, "call").status_code == 200
    repeat = act(client, table_id, heads[seat], hand, "call")
    assert repeat.status_code == 409
    assert len(action_rows(client, table_id)) == 1


def test_acting_after_the_hand_is_over(client):
    table_id, _, heads = make_table(client, 2)
    before = actor_view(client, table_id, heads)["hand"]
    seat = before["actor"]
    fold_out(client, table_id, heads)
    res = act(client, table_id, heads[seat], before, "fold")
    assert res.status_code == 409


def test_legal_actions_and_raise_amounts(client):
    table_id, _, heads = make_table(client, 2)
    view = actor_view(client, table_id, heads)
    legal = view["hand"]["legal"]
    assert set(legal["actions"]) == {"fold", "call", "raise"}
    assert legal["min_to"] == 200 and legal["max_to"] == 10_000
    seat = view["hand"]["actor"]
    other = get_table(client, table_id, heads[1 - seat])["hand"]
    assert other["legal"] is None
    res = act(client, table_id, heads[seat], view["hand"], "raise", 300)
    assert res.status_code == 200
    me = res.json()["hand"]["players"][seat]
    assert me["committed"] == 300


def test_all_in_hands_keep_all_chips(client, clock):
    table_id, _, heads = make_table(client, 3)
    view = None
    for _ in range(12):
        view = get_table(client, table_id, heads[0])
        if view["hand"]["result"] is None:
            for _step in range(12):
                view = shove_step(client, table_id, heads)
                if view["hand"]["result"] is not None:
                    break
        assert sum(s["stack"] for s in view["seats"] if s) == 30_000
        if sum(1 for s in view["seats"] if s and s["stack"] > 0) < 2:
            break
        clock.advance(6)
    assert view is not None


# ---------------------------------------------------------------- timeouts and the next hand


def test_a_timeout_folds_when_there_is_a_bet_to_call(client, clock):
    table_id, _, heads = make_table(client, 2)
    view = get_table(client, table_id, heads[0])
    seat = view["hand"]["actor"]
    before = view["hand"]["turn_deadline"]
    assert before is not None
    clock.advance(10)
    assert get_table(client, table_id, heads[0])["hand"]["result"] is None
    clock.advance(21)
    view = get_table(client, table_id, heads[1 - seat])
    hand = view["hand"]
    assert hand["result"] is not None and hand["result"]["showdown"] is False
    last = hand["events"][-1]
    assert (last["street"], last["seat"], last["action"], last["amount"]) == (
        "preflop",
        seat,
        "fold",
        0,
    )
    assert hand["players"][seat]["folded"] is True
    stacks = {s["seat"]: s["stack"] for s in view["seats"] if s}
    assert sorted(stacks.values()) == [9_950, 10_050]
    assert stacks[seat] == 9_950
    rows = action_rows(client, table_id)
    assert [(r.seat, r.action, r.timed_out) for r in rows] == [(seat, "fold", True)]


def test_a_timeout_checks_when_checking_is_free(client, clock):
    table_id, _, heads = make_table(client, 2)
    view = actor_view(client, table_id, heads)
    small, big = view["hand"]["actor"], 1 - view["hand"]["actor"]
    assert act(client, table_id, heads[small], view["hand"], "call").status_code == 200
    clock.advance(31)
    hand = get_table(client, table_id, heads[small])["hand"]
    assert hand["result"] is None
    assert hand["events"][-1]["action"] == "check" and hand["events"][-1]["seat"] == big
    assert hand["street"] == "flop" and len(hand["board"]) == 3
    assert hand["actor"] == big
    # The new clock started when the check fell due, not when somebody looked.
    assert get_table(client, table_id, heads[big])["hand"]["sequence"] == hand["sequence"]


def test_many_timeouts_at_once_play_out_the_hand(client, clock):
    table_id, _, heads = three_handed(client, clock)
    clock.advance(10_000)
    view = get_table(client, table_id, heads[0])
    assert view["hand"]["result"] is not None
    assert sum(s["stack"] for s in view["seats"] if s) == 30_000
    # Every seat that was behind folded, so the last one standing took the pot.
    assert view["hand"]["result"]["showdown"] is False


def test_requests_arriving_together_apply_a_timeout_once(client, clock):
    table_id, _, heads = make_table(client, 2)
    clock.advance(31)

    def read(h):
        return client.get(f"{TABLES}/{table_id}", headers=h).status_code

    with ThreadPoolExecutor(max_workers=6) as pool:
        codes = list(pool.map(read, heads * 4))
    assert set(codes) == {200}, codes
    with Session(client.app.state.db) as session:
        hands = session.scalar(
            select(func.count(TableHandRow.id)).where(TableHandRow.table_id == table_id)
        )
    assert len(action_rows(client, table_id)) == 1 and hands == 1


def test_next_hand_waits_then_deals_and_moves_the_button(client, clock):
    table_id, _, heads = make_table(client, 2)
    first = get_table(client, table_id, heads[0])["hand"]["button"]
    view = fold_out(client, table_id, heads)
    assert view["hand"]["result"] is not None
    assert view["can_deal"] is True
    due = datetime.fromisoformat(view["next_hand_at"])
    assert abs((due - clock.now).total_seconds() - 5) < 1
    clock.advance(4)
    assert get_table(client, table_id, heads[0])["hand"]["number"] == 1
    clock.advance(2)
    view = get_table(client, table_id, heads[1])
    assert view["hand"]["number"] == 2 and view["hand"]["result"] is None
    assert view["hand"]["button"] == 1 - first
    assert view["next_hand_at"] is None and view["can_deal"] is False
    # One more: the button comes back.
    fold_out(client, table_id, heads)
    clock.advance(6)
    assert get_table(client, table_id, heads[0])["hand"]["button"] == first


def test_deal_now(client, clock):
    table_id, _, heads = make_table(client, 2)
    url = f"{TABLES}/{table_id}/hands"
    live = client.post(url, json={"hand_number": 1}, headers=heads[0])
    assert live.status_code == 409
    fold_out(client, table_id, heads)
    assert client.post(url, json={"hand_number": 0}, headers=heads[0]).status_code == 409
    res = client.post(url, json={"hand_number": 1}, headers=heads[0])
    assert res.status_code == 200 and res.json()["hand"]["number"] == 2
    again = client.post(url, json={"hand_number": 1}, headers=heads[1])
    assert again.status_code == 409
    assert client.post(url, json={"hand_number": -1}, headers=heads[0]).status_code == 422


def test_deal_needs_two_players_with_chips(client):
    ann, _ = sign_up(client, "Ann")
    table = client.post(TABLES, json={}, headers=ann).json()
    res = client.post(f"{TABLES}/{table['id']}/hands", json={"hand_number": 0}, headers=ann)
    assert res.status_code == 409
    assert get_table(client, table["id"], ann)["hand"] is None


# ---------------------------------------------------------------- leaving and rebuying


def test_leave_before_a_hand_frees_the_seat(client):
    ann, _ = sign_up(client, "Ann")
    table = client.post(TABLES, json={}, headers=ann).json()
    assert client.post(f"{TABLES}/{table['id']}/leave", headers=ann).status_code == 204
    assert client.get(f"{TABLES}/{table['id']}", headers=ann).status_code == 404
    assert client.get(TABLES, headers=ann).json() == []
    bob, _ = sign_up(client, "Bob")
    assert client.post(f"{TABLES}/join/{table['code']}", headers=bob).json()["you"] == 0


def test_leaving_during_a_hand_folds_and_frees_the_seat_at_the_end(client, clock):
    table_id, code, heads = three_handed(client, clock)
    view = get_table(client, table_id, heads[0])
    seat = view["hand"]["actor"]
    res = client.post(f"{TABLES}/{table_id}/leave", headers=heads[seat])
    assert res.status_code == 204
    # It was their turn: they were folded at once, and the others carry on.
    view = get_table(client, table_id, heads[(seat + 1) % 3])
    assert view["hand"]["players"][seat]["folded"] is True
    assert view["seats"][seat] is None or view["seats"][seat]["leaving"]
    if view["hand"]["result"] is None:
        assert view["hand"]["actor"] != seat
        while view["hand"]["result"] is None:
            view = passive_step(client, table_id, heads)
    view = get_table(client, table_id, heads[(seat + 1) % 3])
    assert view["seats"][seat] is None
    assert view["you"] == (seat + 1) % 3
    # The player who left can still look at the hand they were in, but is no longer seated.
    left = get_table(client, table_id, heads[seat])
    assert left["you"] is None and left["can_deal"] is False and left["can_rebuy"] is False
    assert client.post(f"{TABLES}/{table_id}/leave", headers=heads[seat]).status_code == 404


def test_a_leaving_seat_that_is_not_to_act_is_folded_when_its_turn_comes(client, clock):
    table_id, _, heads = three_handed(client, clock)
    view = get_table(client, table_id, heads[0])
    actor = view["hand"]["actor"]
    waiting = (actor + 1) % 3
    assert client.post(f"{TABLES}/{table_id}/leave", headers=heads[waiting]).status_code == 204
    view = get_table(client, table_id, heads[actor])
    assert view["seats"][waiting]["leaving"] is True
    assert view["hand"]["players"][waiting]["folded"] is False
    res = act(client, table_id, heads[actor], view["hand"], "call")
    assert res.status_code == 200
    after = res.json()["hand"]
    assert after["players"][waiting]["folded"] is True
    assert after["events"][-1]["seat"] == waiting or after["result"] is not None
    # Leaving twice is harmless.
    assert client.post(f"{TABLES}/{table_id}/leave", headers=heads[waiting]).status_code == 204


def test_rejoining_before_the_hand_ends_cancels_leaving(client, clock):
    table_id, code, heads = three_handed(client, clock)
    view = get_table(client, table_id, heads[0])
    waiting = (view["hand"]["actor"] + 1) % 3
    client.post(f"{TABLES}/{table_id}/leave", headers=heads[waiting])
    assert get_table(client, table_id, heads[waiting])["seats"][waiting]["leaving"] is True
    res = client.post(f"{TABLES}/join/{code}", headers=heads[waiting])
    assert res.json()["seats"][waiting]["leaving"] is False


def test_rebuy_rules(client, clock):
    table_id, _, heads = make_table(client, 2)
    url = f"{TABLES}/{table_id}/rebuy"
    assert client.post(url, headers=heads[0]).status_code == 409  # has chips

    for _ in range(40):
        view = get_table(client, table_id, heads[0])
        if view["hand"]["result"] is None:
            for _step in range(12):
                view = shove_step(client, table_id, heads)
                if view["hand"]["result"] is not None:
                    break
        if any(s["stack"] == 0 for s in view["seats"] if s):
            break
        clock.advance(6)
    broke = next(s["seat"] for s in view["seats"] if s and s["stack"] == 0)
    rich = 1 - broke
    assert view["seats"][rich]["stack"] == 20_000
    assert sum(1 for s in view["seats"] if s and s["stack"] > 0) == 1

    # One player with chips: nothing is dealt, and the table says so.
    clock.advance(60)
    view = get_table(client, table_id, heads[broke])
    assert view["can_rebuy"] is True and view["can_deal"] is False and view["next_hand_at"] is None
    assert get_table(client, table_id, heads[rich])["can_rebuy"] is False
    assert client.post(url, headers=heads[rich]).status_code == 409

    res = client.post(url, headers=heads[broke])
    assert res.status_code == 200, res.text
    after = res.json()
    # The pause since the last hand is long over, so the table deals straight away.
    assert after["hand"]["number"] == view["hand"]["number"] + 1
    me = after["hand"]["players"][broke]
    assert after["seats"][broke]["stack"] + me["committed"] == 10_000
    assert after["can_rebuy"] is False
    assert client.post(url, headers=heads[broke]).status_code == 409
    # With two funded players the table deals again.
    assert get_table(client, table_id, heads[rich])["hand"]["result"] is None


def test_rebuy_is_refused_during_a_hand(client, clock):
    table_id, _, heads = make_table(client, 2)
    assert client.post(f"{TABLES}/{table_id}/rebuy", headers=heads[0]).status_code == 409


# ---------------------------------------------------------------- misc


def test_polling_every_two_seconds_fits_the_default_rate_limit():
    with make_client(rate_limit_per_min=120, rate_limit_burst=40) as client:
        table_id, _, heads = make_table(client, 2)
        codes = [
            client.get(f"{TABLES}/{table_id}", headers=heads[0]).status_code for _ in range(30)
        ]
        assert set(codes) == {200}


def test_table_state_survives_a_server_restart():
    with make_client() as first:
        table_id, _, heads = make_table(first, 2)
        view = get_table(first, table_id, heads[0])
    with make_client() as second:
        assert get_table(second, table_id, heads[0])["hand"]["events"] == view["hand"]["events"]


# ------------------------------------------------ the host, and players who go quiet


def poll_all(client, table_id, heads):
    """Every player looks at the table, as their open pages do; returns the last view."""
    view = None
    for h in heads:
        view = get_table(client, table_id, h)
    return view


def kick(client, table_id, headers, seat):
    return client.post(f"{TABLES}/{table_id}/kick", json={"seat": seat}, headers=headers)


def missed_turns(client, table_id, seat):
    with Session(client.app.state.db) as session:
        return session.scalar(
            select(TableSeatRow.missed_turns).where(
                TableSeatRow.table_id == table_id, TableSeatRow.seat == seat
            )
        )


def test_the_creator_is_the_host_and_the_host_passes_on(client):
    table_id, _, heads = make_table(client, 3, deal=False)
    assert get_table(client, table_id, heads[2])["host"] == 0
    assert client.post(f"{TABLES}/{table_id}/leave", headers=heads[0]).status_code == 204
    assert get_table(client, table_id, heads[2])["host"] == 1


def test_the_host_removes_a_player_who_cannot_come_back(client):
    table_id, code, heads = make_table(client, 3, deal=False)
    assert kick(client, table_id, heads[1], 2).status_code == 403  # only the host
    assert kick(client, table_id, heads[0], 0).status_code == 409  # not themselves
    assert kick(client, table_id, heads[0], 3).status_code == 404  # an empty seat
    assert kick(client, table_id, heads[0], 4).status_code == 422
    res = kick(client, table_id, heads[0], 2)
    assert res.status_code == 200 and res.json()["seats"][2] is None
    assert client.get(f"{TABLES}/{table_id}", headers=heads[2]).status_code == 404
    assert client.post(f"{TABLES}/join/{code}", headers=heads[2]).status_code == 403
    # Somebody else can take the seat.
    newcomer, _ = sign_up(client, "New")
    assert client.post(f"{TABLES}/join/{code}", headers=newcomer).json()["you"] == 2


def test_a_player_removed_during_a_hand_is_folded_and_freed_at_the_end(client, clock):
    table_id, code, heads = three_handed(client, clock)
    view = get_table(client, table_id, heads[0])
    host = view["host"]
    target = view["hand"]["actor"]
    if target == host:  # remove somebody else, whose turn comes later
        target = (host + 1) % 3
    assert kick(client, table_id, heads[host], target).status_code == 200
    view = get_table(client, table_id, heads[host])
    assert view["seats"][target]["leaving"] is True
    while view["hand"]["result"] is None:
        view = passive_step(client, table_id, heads)
    assert view["hand"]["players"][target]["folded"] is True
    assert get_table(client, table_id, heads[host])["seats"][target] is None
    assert client.post(f"{TABLES}/join/{code}", headers=heads[target]).status_code == 403


def test_closing_finishes_the_hand_and_deals_no_more(client, clock):
    table_id, code, heads = three_handed(client, clock)
    url = f"{TABLES}/{table_id}"
    assert client.post(f"{url}/close", headers=heads[1]).status_code == 403
    res = client.post(f"{url}/close", headers=heads[0])
    assert res.status_code == 200
    view = res.json()
    assert view["closed"] is True
    assert view["hand"]["result"] is not None  # every turn left was played at once
    total = sum(s["stack"] for s in view["seats"] if s is not None)
    assert total == 3 * tables.STARTING_STACK
    clock.advance(60)
    view = poll_all(client, table_id, heads)
    assert view["hand"]["number"] == 1
    assert view["can_deal"] is False and view["next_hand_at"] is None
    assert view["can_rebuy"] is False
    deal = client.post(f"{url}/hands", json={"hand_number": 1}, headers=heads[0])
    assert deal.status_code == 409
    newcomer, _ = sign_up(client, "Late")
    assert client.post(f"{TABLES}/join/{code}", headers=newcomer).status_code == 409
    assert client.get(TABLES, headers=heads[0]).json() == []
    assert client.post(f"{url}/close", headers=heads[0]).status_code == 200  # closing again


def test_a_player_who_goes_quiet_sits_out(client, clock):
    table_id, _, heads = make_table(client, 3, deal=False)
    clock.advance(100)  # nobody has looked for a while
    view = poll_all(client, table_id, heads[:2])  # two of them come back
    assert [s["away"] for s in view["seats"][:3]] == [False, False, True]
    clock.advance(6)
    view = poll_all(client, table_id, heads[:2])
    assert view["hand"]["number"] == 1
    dealt = [p is not None and p["dealt"] for p in view["hand"]["players"][:3]]
    assert dealt == [True, True, False]
    # The quiet player opens the page again and is dealt into the next hand.
    assert get_table(client, table_id, heads[2])["seats"][2]["away"] is False


def test_a_table_where_everyone_has_gone_stops_dealing(client, clock):
    table_id, _, heads = make_table(client, 2)
    clock.advance(10_000)
    view = get_table(client, table_id, heads[0])
    assert view["hand"]["number"] == 1 and view["hand"]["result"] is not None
    assert view["seats"][1]["away"] is True
    clock.advance(10)
    view = get_table(client, table_id, heads[0])
    assert view["hand"]["number"] == 1  # one player is not enough
    assert view["next_hand_at"] is None and view["can_deal"] is False


def test_two_missed_turns_sit_a_player_out_until_they_come_back(client, clock):
    table_id, _, heads = three_handed(client, clock)
    sleeper = 2
    for _ in range(200):
        view = poll_all(client, table_id, heads)
        if view["seats"][sleeper]["away"]:
            break
        hand = view["hand"]
        if hand["result"] is not None:
            clock.advance(6)
        elif hand["actor"] == sleeper:
            clock.advance(31)  # the page is open, but nobody presses anything
        else:
            passive_step(client, table_id, heads)
    else:
        pytest.fail("the player never sat out")
    assert missed_turns(client, table_id, sleeper) == 2
    # Finish the hand; the next one is dealt without the sleeper.
    view = poll_all(client, table_id, heads)
    while view["hand"]["result"] is None:
        view = passive_step(client, table_id, heads)
    clock.advance(6)
    view = poll_all(client, table_id, heads)
    assert view["hand"]["result"] is None
    assert view["hand"]["players"][sleeper] is None
    # "I'm back": dealt in again from the next hand.
    res = client.post(f"{TABLES}/{table_id}/back", headers=heads[sleeper])
    assert res.status_code == 200 and res.json()["seats"][sleeper]["away"] is False
    assert missed_turns(client, table_id, sleeper) == 0


def test_acting_resets_missed_turns(client, clock):
    table_id, _, heads = three_handed(client, clock)
    first = poll_all(client, table_id, heads)["hand"]["actor"]
    clock.advance(31)
    view = poll_all(client, table_id, heads)  # their turn timed out once
    assert missed_turns(client, table_id, first) == 1
    for _ in range(50):
        hand = view["hand"]
        if hand["result"] is not None:
            clock.advance(6)
            view = poll_all(client, table_id, heads)
        elif hand["actor"] == first:
            break
        else:
            view = passive_step(client, table_id, heads)
    mine = get_table(client, table_id, heads[first])["hand"]
    action = "check" if "check" in mine["legal"]["actions"] else "call"
    assert act(client, table_id, heads[first], mine, action).status_code == 200
    assert missed_turns(client, table_id, first) == 0
