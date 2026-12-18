import copy
import random

import numpy as np
import pytest

from pokerengine.bot import BALANCED, STYLES, choose_action, estimate_equity
from pokerengine.cards import parse_card, parse_cards
from pokerengine.game import Match
from pokerengine.opponent import (
    COMBOS,
    NOTHING_EXTRA,
    computer_strength,
    describe_range,
    move_chances,
    read_hand,
)

HERO, COMPUTER = 0, 1


def play(seed: int, hero_style: str = "aggressive", style: str = "balanced", deck=None):
    """Play one hand bot against bot, keeping the views the coach would get."""
    rng = random.Random(seed)
    if deck is None:
        deck = list(range(52))
        rng.shuffle(deck)
    match = Match(10_000, small_blind=50, big_blind=100, first_button=seed % 2)
    hand = match.start_hand(deck=deck)
    decisions, moves = [], []
    while hand.actor is not None:
        seat = hand.actor
        view = match.view(seat)
        move = choose_action(view, STYLES[style if seat == COMPUTER else hero_style], rng=rng)
        if seat == HERO:
            decisions.append(view)
        else:
            hidden = copy.deepcopy(view)
            hidden["hole"] = None
            moves.append({"view": hidden, "action": move.action.value})
        hand.act(seat, move.action, move.to)
    return match.view(HERO), decisions, moves


def combo_index(text: str) -> int:
    a, b = sorted(parse_cards(text))
    return int(np.nonzero((COMBOS[:, 0] == a) & (COMBOS[:, 1] == b))[0][0])


@pytest.mark.parametrize(
    ("hole", "board"),
    [("AsKd", "Td7c2h9s3d"), ("7h6h", "8h9c2d5s"), ("QcQd", "Ks4h4c"), ("2c7d", "")],
)
def test_strength_matches_the_bots_own_estimate(hole, board):
    strength = computer_strength(tuple(parse_cards(board)))[combo_index(hole)]
    cards = [board[i : i + 2] for i in range(0, len(board), 2)]
    view = {"hole": [hole[:2], hole[2:]], "board": cards}
    own = estimate_equity(view, random.Random(1), iterations=20_000)
    assert strength == pytest.approx(own, abs=0.03)


def test_strength_is_nan_for_hands_using_a_board_card():
    strength = computer_strength(tuple(parse_cards("Td7c2h")))
    assert np.isnan(strength[combo_index("TdAs")])
    assert not np.isnan(strength[combo_index("AsKd")])


def test_move_chances_add_up_to_one():
    for seed in range(8):
        _, _, moves = play(seed)
        for move in moves:
            board = tuple(parse_card(c) for c in move["view"]["board"])
            strength = computer_strength(board)
            chances = move_chances(move["view"], strength, BALANCED)
            real = ~np.isnan(strength)
            total = sum(p[real] for p in chances.values())
            assert np.allclose(total, 1.0)
            assert move["action"] in chances


def test_the_computers_cards_are_never_read():
    final, decisions, moves = play(3)
    first = read_hand(final, decisions, moves, "balanced")
    shown = copy.deepcopy(final)
    shown["opponent_hole"] = ["Ac", "Ad"]
    for move in moves:
        assert move["view"]["hole"] is None
    assert read_hand(shown, decisions, moves, "balanced") == first


def test_a_raise_narrows_the_range_to_stronger_hands():
    view = {
        "street": "preflop",
        "big_blind": 100,
        "committed": [100, 50],
        "pot": 150,
        "sequence": 0,
        "board": [],
        "legal": {"actions": ["fold", "call", "raise"], "call_amount": 50},
    }
    raised = read_moves([{"view": view, "action": "raise"}])
    called = read_moves([{"view": view, "action": "call"}])
    assert raised["range_percent"] < called["range_percent"]
    strong = {c["class"] for c in raised["likely_classes"]}
    assert strong & {"AA", "KK", "QQ", "AKs", "AKo", "JJ", "TT", "99", "AQs", "AQo"}


def read_moves(moves):
    from pokerengine.opponent import _weights_after

    w = _weights_after(moves, BALANCED, None, [])
    return describe_range(w)


def test_made_hands_ignore_what_the_board_already_shows():
    board = parse_cards("JhJc3s")
    w = np.ones(len(COMBOS))
    made = {m["hand"]: m["share"] for m in describe_range(w / w.sum(), board)["made_hands"]}
    assert "Pair" not in made  # every hand has the board's pair
    assert made[NOTHING_EXTRA] > 0.5
    assert "Two Pair" in made and "Three of a Kind" in made


def test_every_decision_is_priced_with_fold_at_zero_and_the_best_option_highest():
    for seed in range(4):
        final, decisions, moves = play(seed)
        out = read_hand(final, decisions, moves, "balanced")
        assert len(out["your_decisions"]) == len(decisions)
        for d in out["your_decisions"]:
            chips = {o["option"]: o["chips"] for o in d["options"]}
            assert chips[d["best_option"]] == max(chips.values())
            if "fold" in chips:
                assert chips["fold"] == 0.0
            assert 0.0 <= d["equity_vs_likely_range"] <= 1.0


def test_a_live_hand_is_refused():
    match = Match(10_000, small_blind=50, big_blind=100, first_button=0)
    match.start_hand(deck=list(range(52)))
    with pytest.raises(ValueError):
        read_hand(match.view(HERO), [], [], "balanced")


def test_match_habits_count_the_players_own_moves():
    from pokerengine.habits import match_habits

    hands = []
    for seed in range(12):
        final, decisions, _ = play(seed)
        hands.append({"number": seed + 1, "final": final, "decisions": decisions})
    out = match_habits(hands)
    assert out["hands"] == 12 and out["small_sample"] is True
    moves = sum(len(h["decisions"]) for h in hands)
    counted = sum(
        out[k]["times"]
        for k in (
            "preflop_small_blind_first_move",
            "preflop_big_blind_after_a_limp",
            "preflop_facing_a_raise",
            "after_the_flop_facing_a_bet",
            "after_the_flop_with_no_bet",
        )
    )
    assert 0 < counted <= moves
    assert out["net_chips"] == sum(
        h["final"]["result"]["payouts"][0]
        - sum(e["amount"] for e in h["final"]["events"] if e["seat"] == 0)
        for h in hands
    )
    calls = out["calls_against_the_price"]
    assert calls["calls"] == calls["above"] + calls["close"] + calls["depends"] + calls["below"]
