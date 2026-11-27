import random

import pytest

from pokerengine.bot import BALANCED, STYLES, choose_action
from pokerengine.cards import FULL_DECK, parse_cards
from pokerengine.game import ActionType, Hand, Match

BOARD = "2c7d9hJs3c"


def hand_with(seat0: str, seat1: str, stacks=(10_000, 10_000)) -> Hand:
    return Hand(stacks, 0, deck=parse_cards(seat0 + seat1 + BOARD))


def decide(hand: Hand, seed=1, style=BALANCED):
    return choose_action(hand.view(hand.actor), style, rng=random.Random(seed), iterations=1000)


def test_decision_does_not_depend_on_the_opponents_cards():
    for seed in range(20):
        a = decide(hand_with("Td9d", "AsAh"), seed)
        b = decide(hand_with("Td9d", "4s5h"), seed)
        assert a == b


def test_folds_a_weak_hand_to_an_all_in():
    hand = hand_with("AsAh", "7h2d")
    hand.act(0, "raise", 10_000)
    for seed in range(20):
        assert decide(hand, seed).action is ActionType.FOLD


def test_calls_an_all_in_with_aces():
    hand = hand_with("7h2d", "AsAh")
    hand.act(0, "raise", 10_000)
    for seed in range(20):
        assert decide(hand, seed).action is ActionType.CALL


def test_never_folds_when_checking_is_free():
    hand = hand_with("AsAh", "7h2d")
    hand.act(0, "call")
    for seed in range(40):
        assert decide(hand, seed).action is not ActionType.FOLD


def test_needs_its_own_turn():
    hand = hand_with("AsAh", "KsKh")
    with pytest.raises(ValueError):
        choose_action(hand.view(1))


@pytest.mark.parametrize("name", sorted(STYLES))
def test_bots_only_make_legal_moves_and_finish_matches(name):
    rng = random.Random(99)
    for _ in range(3):
        match = Match(1500)
        for _hand in range(300):
            if match.winner is not None:
                break
            deck = list(FULL_DECK)
            rng.shuffle(deck)
            hand = match.start_hand(deck=deck)
            while not hand.is_complete:
                move = choose_action(match.view(hand.actor), STYLES[name], rng=rng, iterations=200)
                # Hand.act raises IllegalAction if the move is not allowed.
                match.act(
                    hand.actor,
                    move.action,
                    move.to,
                    hand_number=match.hand_number,
                    sequence=hand.sequence,
                )
            assert sum(match.stacks) == 3000
        assert match.winner is not None
