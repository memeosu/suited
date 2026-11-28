from __future__ import annotations

import time

import pytest

from pokerengine.cards import to_cards
from pokerengine.game import Hand
from pokerengine.review import STRONG_RANGE_PERCENT, call_price, judge, review_hand


def deck(hero: str, villain: str, board: str) -> list[int]:
    return to_cards(hero) + to_cards(villain) + to_cards(board)


def play(hand: Hand, moves) -> tuple[dict, list[dict]]:
    """Apply (seat, action, to) moves and collect seat 0's view before each of its own."""
    before = []
    for seat, action, to in moves:
        if seat == 0:
            before.append(hand.view(0))
        hand.act(seat, action, to)
    return hand.view(0), before


CHECKED_DOWN = [
    (0, "call", None),
    (1, "check", None),
    *[(1, "check", None), (0, "check", None)] * 3,
]


def new_hand(hero="AsAh", villain="KsKh", board="2c7d9hJs3c", stacks=(10_000, 10_000)) -> Hand:
    return Hand(stacks, 0, deck=deck(hero, villain, board))


def test_reviews_every_stage_and_every_decision():
    review = review_hand(*play(new_hand(), CHECKED_DOWN))
    assert [s["street"] for s in review["stages"]] == ["preflop", "flop", "turn", "river"]
    assert [len(s["board"]) for s in review["stages"]] == [0, 3, 4, 5]
    assert [len(s["decisions"]) for s in review["stages"]] == [1, 1, 1, 1]
    preflop = review["stages"][0]
    assert preflop["equity_any"] == pytest.approx(0.852, abs=0.01)  # aces against any hand
    assert preflop["equity_strong"] < preflop["equity_any"]
    first = preflop["decisions"][0]
    # The small blind pays 50 to play for a pot of 200.
    assert (first["action"], first["call_amount"], first["price"]) == ("call", 50, 0.25)
    assert first["verdict"] == "above"
    check = review["stages"][1]["decisions"][0]
    assert (check["call_amount"], check["price"], check["verdict"]) == (0, None, None)


def test_the_opponents_cards_do_not_change_the_review():
    """The hand reaches a showdown, so the other cards are visible, but must not be used."""
    first = review_hand(*play(new_hand(villain="KsKh"), CHECKED_DOWN))
    second = review_hand(*play(new_hand(villain="4d5d"), CHECKED_DOWN))
    assert first == second


def test_a_preflop_fold_reviews_only_the_cards_seen():
    review = review_hand(*play(new_hand(hero="7c2d"), [(0, "fold", None)]))
    assert [s["street"] for s in review["stages"]] == ["preflop"]
    decision = review["stages"][0]["decisions"][0]
    assert (decision["action"], decision["price"]) == ("fold", 0.25)


def test_streets_dealt_after_an_all_in_have_equity_but_no_decisions():
    review = review_hand(*play(new_hand(), [(0, "raise", 10_000), (1, "call", None)]))
    assert [len(s["decisions"]) for s in review["stages"]] == [1, 0, 0, 0]


def test_price_of_a_pot_sized_bet_is_a_third():
    hand = new_hand()
    final = play(hand, [(0, "call", None), (1, "check", None), (1, "bet", 200)])[0]
    assert final["actor"] == 0
    assert call_price(final) == (200, pytest.approx(1 / 3))


def test_chips_that_cannot_be_matched_are_not_part_of_the_price():
    # Seat 0 has 80 chips: it posts 50 and can add only 30 against the big blind of 100.
    hand = new_hand(stacks=(80, 10_000))
    assert call_price(hand.view(0)) == (30, pytest.approx(30 / 160))


@pytest.mark.parametrize(
    ("equities", "expected"),
    [
        ((0.60, 0.40), "above"),
        ((0.20, 0.10), "below"),
        ((0.34, 0.325), "close"),
        ((0.50, 0.20), "depends"),
        ((0.50, 0.335), "depends"),
    ],
)
def test_judge(equities, expected):
    assert judge(equities, 1 / 3) == expected


def test_same_hand_gives_the_same_numbers():
    final, before = play(new_hand(), CHECKED_DOWN)
    assert review_hand(final, before) == review_hand(final, before)


def test_unfinished_or_mismatched_input_is_rejected():
    with pytest.raises(ValueError, match="finished"):
        review_hand(new_hand().view(0), [])
    final, before = play(new_hand(), CHECKED_DOWN)
    with pytest.raises(ValueError, match="one decision view"):
        review_hand(final, before[:-1])


def test_a_full_review_is_quick():
    final, before = play(new_hand(), CHECKED_DOWN)
    started = time.perf_counter()
    review_hand(final, before)
    assert time.perf_counter() - started < 10  # generous; guards against a runaway method


def test_strong_range_is_a_minority_of_hands():
    assert 5 < STRONG_RANGE_PERCENT < 25
