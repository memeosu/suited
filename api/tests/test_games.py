from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest
from pokerengine.cards import card_str
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pokerapi.db import ActionRow, GameRow, HandRow, make_engine, normalise_url

from .conftest import make_client

GAMES = "/api/v1/games"


def new_game(client, style="balanced"):
    res = client.post(GAMES, json={"style": style})
    assert res.status_code == 201, res.text
    body = res.json()
    return body["game"], {"X-Player-Token": body["token"]}


def passive_move(game):
    action = "check" if "check" in game["legal"]["actions"] else "call"
    return {"hand_number": game["hand_number"], "sequence": game["sequence"], "action": action}


def stored_deck(client, game):
    with Session(client.app.state.db) as session:
        return session.scalar(
            select(HandRow.deck).where(
                HandRow.game_id == game["id"], HandRow.number == game["hand_number"]
            )
        )


def action_count(client, game):
    with Session(client.app.state.db) as session:
        return session.scalar(
            select(func.count(ActionRow.id)).join(HandRow).where(HandRow.game_id == game["id"])
        )


def fold_to_finish(client, game, headers):
    """Fold the current hand unless the computer already ended it."""
    if game["result"] is not None:
        return game
    body = {**passive_move(game), "action": "fold"}
    res = client.post(f"{GAMES}/{game['id']}/actions", json=body, headers=headers)
    assert res.status_code == 200, res.text
    return res.json()


def test_new_game_is_the_players_turn_or_already_over(client):
    game, _ = new_game(client)
    assert game["hand_number"] == 1
    assert game["seat"] == 0
    assert len(game["hole"]) == 2
    assert game["actor"] == 0 or game["result"] is not None


def test_computer_cards_and_deck_are_never_sent(client):
    for _ in range(10):
        game, headers = new_game(client)
        res = client.get(f"{GAMES}/{game['id']}", headers=headers)
        deck = stored_deck(client, game)
        hidden = [card_str(c) for c in deck[2:4]]
        assert res.json()["opponent_hole"] is None or res.json()["result"]["showdown"]
        if res.json()["result"] is None:
            assert not any(f'"{card}"' in res.text for card in hidden)
        assert "deck" not in res.text


def test_state_survives_a_reload(client):
    game, headers = new_game(client)
    if game["result"] is None:
        res = client.post(f"{GAMES}/{game['id']}/actions", json=passive_move(game), headers=headers)
        game = res.json()
    assert client.get(f"{GAMES}/{game['id']}", headers=headers).json() == game


def test_state_survives_a_server_restart():
    with make_client() as first:
        game, headers = new_game(first)
    with make_client() as second:
        assert second.get(f"{GAMES}/{game['id']}", headers=headers).json() == game


def test_play_many_hands_keeps_all_chips(client):
    game, headers = new_game(client, "aggressive")
    for _ in range(40):
        for _step in range(30):
            if game["result"] is not None:
                break
            res = client.post(
                f"{GAMES}/{game['id']}/actions", json=passive_move(game), headers=headers
            )
            assert res.status_code == 200, res.text
            game = res.json()
        assert sum(game["stacks"]) == 20_000
        if game["match_winner"] is not None:
            res = client.post(
                f"{GAMES}/{game['id']}/hands",
                json={"hand_number": game["hand_number"]},
                headers=headers,
            )
            assert res.status_code == 422
            break
        res = client.post(
            f"{GAMES}/{game['id']}/hands",
            json={"hand_number": game["hand_number"]},
            headers=headers,
        )
        assert res.status_code == 200, res.text
        game = res.json()
        assert client.get(f"{GAMES}/{game['id']}", headers=headers).json() == game


def game_waiting_for_player(client):
    for _ in range(50):
        game, headers = new_game(client)
        if game["result"] is None:
            return game, headers
    raise AssertionError("no game waited for the player")


def test_repeating_an_action_is_rejected_and_not_stored(client):
    game, headers = game_waiting_for_player(client)
    url = f"{GAMES}/{game['id']}/actions"
    body = passive_move(game)
    assert client.post(url, json=body, headers=headers).status_code == 200
    count = action_count(client, game)
    assert client.post(url, json=body, headers=headers).status_code == 409
    assert action_count(client, game) == count


def test_simultaneous_copies_apply_only_once(client):
    for _ in range(5):
        game, headers = game_waiting_for_player(client)
        url = f"{GAMES}/{game['id']}/actions"
        body = passive_move(game)
        with ThreadPoolExecutor(4) as pool:
            codes = list(
                pool.map(
                    lambda args: client.post(args[0], json=args[1], headers=args[2]).status_code,
                    [(url, body, headers)] * 4,
                )
            )
        assert codes.count(200) == 1, codes
        assert set(codes) <= {200, 409}, codes
        assert client.get(f"{GAMES}/{game['id']}", headers=headers).status_code == 200


def test_dealing_twice_deals_once(client):
    game, headers = new_game(client)
    game = fold_to_finish(client, game, headers)
    url = f"{GAMES}/{game['id']}/hands"
    body = {"hand_number": game["hand_number"]}
    assert client.post(url, json=body, headers=headers).status_code == 200
    assert client.post(url, json=body, headers=headers).status_code == 409


def test_cannot_deal_during_a_hand(client):
    game, headers = game_waiting_for_player(client)
    res = client.post(f"{GAMES}/{game['id']}/hands", json={"hand_number": 1}, headers=headers)
    assert res.status_code == 422


@pytest.mark.parametrize(
    "change",
    [
        {"action": "shove"},
        {"action": "raise"},
        {"action": "raise", "to": 10**9},
        {"action": "raise", "to": "500"},
        {"to": 500},
        {"seat": 1},
    ],
)
def test_illegal_requests_change_nothing(client, change):
    game, headers = game_waiting_for_player(client)
    res = client.post(
        f"{GAMES}/{game['id']}/actions", json={**passive_move(game), **change}, headers=headers
    )
    assert res.status_code == 422, res.text
    assert client.get(f"{GAMES}/{game['id']}", headers=headers).json() == game


def test_another_players_token_cannot_see_or_act(client):
    game, _ = game_waiting_for_player(client)
    _, other = new_game(client)
    url = f"{GAMES}/{game['id']}"
    assert client.get(url, headers=other).status_code == 404
    assert client.post(f"{url}/actions", json=passive_move(game), headers=other).status_code == 404
    assert client.post(f"{url}/hands", json={"hand_number": 1}, headers=other).status_code == 404
    assert client.get(url).status_code == 422
    assert client.get(f"{GAMES}/missing", headers=other).status_code == 404


def test_token_is_stored_only_as_a_hash(client):
    game, headers = new_game(client)
    with Session(client.app.state.db) as session:
        stored = session.get(GameRow, game["id"]).token_hash
    assert headers["X-Player-Token"] not in stored
    assert len(stored) == 64


def test_unknown_style_is_rejected(client):
    assert client.post(GAMES, json={"style": "cheater"}).status_code == 422


def test_migrations_match_the_models(client):
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    from pokerapi.db import Base

    with client.app.state.db.connect() as connection:
        assert compare_metadata(MigrationContext.configure(connection), Base.metadata) == []


def test_postgres_urls_get_the_driver_name():
    for url in ("postgres://u:p@h/db", "postgresql://u:p@h/db"):
        assert normalise_url(url) == "postgresql+psycopg://u:p@h/db"
    assert make_engine("sqlite://").dialect.name == "sqlite"


# ---------------------------------------------------------------- hand review


def review(client, game, headers, number=None):
    number = number or game["hand_number"]
    return client.get(f"{GAMES}/{game['id']}/hands/{number}/review", headers=headers)


def play_passively(client, game, headers):
    """Check or call to the end of the hand. Returns the game and how many actions we took."""
    taken = 0
    while game["result"] is None:
        res = client.post(f"{GAMES}/{game['id']}/actions", json=passive_move(game), headers=headers)
        assert res.status_code == 200, res.text
        game = res.json()
        taken += 1
    return game, taken


def test_review_lists_each_of_the_players_decisions(client):
    game, headers = new_game(client)
    game, taken = play_passively(client, game, headers)
    res = review(client, game, headers)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["hand_number"] == 1
    assert body["hole"] == game["hole"]
    assert sum(len(s["decisions"]) for s in body["stages"]) == taken
    assert body["stages"][-1]["board"] == game["board"][: len(body["stages"][-1]["board"])]
    for stage in body["stages"]:
        assert 0 <= stage["equity_any"] <= 1 and 0 <= stage["equity_strong"] <= 1
        for decision in stage["decisions"]:
            assert (decision["price"] is None) == (decision["call_amount"] == 0)


def test_review_is_refused_while_the_hand_is_being_played(client):
    for _ in range(20):
        game, headers = new_game(client)
        if game["result"] is None:
            res = review(client, game, headers)
            assert res.status_code == 409
            assert "not over" in res.json()["detail"]
            return
    raise AssertionError("no hand waited for the player")


def test_an_earlier_hand_can_still_be_reviewed(client):
    game, headers = new_game(client)
    game, _ = play_passively(client, game, headers)
    first = review(client, game, headers).json()
    if game["match_winner"] is not None:
        pytest.skip("the match ended in one hand")
    game = client.post(
        f"{GAMES}/{game['id']}/hands", json={"hand_number": 1}, headers=headers
    ).json()
    assert review(client, game, headers, number=1).json() == first


def test_review_needs_the_right_token_and_an_existing_hand(client):
    game, headers = new_game(client)
    game = fold_to_finish(client, game, headers)
    assert review(client, game, {"X-Player-Token": "wrong"}).status_code == 404
    assert review(client, game, headers, number=99).status_code == 404
    assert review(client, game, headers).status_code == 200


def test_review_changes_nothing(client):
    game, headers = new_game(client)
    game = fold_to_finish(client, game, headers)
    before = action_count(client, game)
    review(client, game, headers)
    assert action_count(client, game) == before
    assert client.get(f"{GAMES}/{game['id']}", headers=headers).json() == game
