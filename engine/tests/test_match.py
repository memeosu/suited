import random

import pytest

from pokerengine.cards import FULL_DECK, parse_cards
from pokerengine.game import IllegalAction, Match, StaleAction

SEAT0_WINS = parse_cards("AsAhKsKh2c7d9hJs3c")


def fold_hand(match: Match) -> None:
    hand = match.hand
    match.act(hand.actor, "fold", hand_number=match.hand_number, sequence=hand.sequence)


def test_chips_carry_over_and_button_alternates():
    match = Match(1000, first_button=1)
    first = match.start_hand()
    assert (first.button, match.hand_number) == (1, 1)
    fold_hand(match)
    assert match.stacks == [1050, 950]
    second = match.start_hand()
    assert (second.button, match.hand_number) == (0, 2)
    assert second.stacks == [1000, 850]


def test_cannot_deal_during_a_hand():
    match = Match(1000)
    match.start_hand()
    with pytest.raises(IllegalAction):
        match.start_hand()


def test_match_ends_when_a_seat_has_every_chip():
    match = Match(1000)
    match.start_hand(deck=SEAT0_WINS)
    match.act(0, "raise", 1000, hand_number=1, sequence=0)
    assert match.winner is None
    match.act(1, "call", hand_number=1, sequence=1)
    assert match.winner == 0
    assert match.stacks == [2000, 0]
    assert match.view(1)["match_winner"] == 0
    with pytest.raises(IllegalAction):
        match.start_hand()


def test_late_action_from_an_earlier_hand_is_rejected():
    match = Match(1000)
    match.start_hand()
    fold_hand(match)
    match.start_hand()
    match.act(1, "call", hand_number=2, sequence=0)
    before = match.view(0)
    # Same seat to act could match a step number from hand 1; the hand number stops it.
    with pytest.raises(StaleAction):
        match.act(match.hand.actor, "check", hand_number=1, sequence=match.hand.sequence)
    assert match.view(0) == before


def test_nothing_to_view_or_act_on_before_the_first_deal():
    match = Match()
    with pytest.raises(IllegalAction):
        match.view(0)
    with pytest.raises(IllegalAction):
        match.act(0, "fold", hand_number=0, sequence=0)


@pytest.mark.parametrize(
    "kwargs",
    [{"starting_stack": 0}, {"small_blind": 0}, {"small_blind": 200}, {"first_button": 2}],
)
def test_invalid_match_settings(kwargs):
    with pytest.raises(ValueError):
        Match(**kwargs)


def test_random_matches_keep_every_chip():
    rng = random.Random(7)
    for _ in range(100):
        match = Match(rng.randint(100, 2000), first_button=rng.randrange(2))
        total = sum(match.stacks)
        for _hand in range(500):
            if match.winner is not None:
                break
            deck = list(FULL_DECK)
            rng.shuffle(deck)
            hand = match.start_hand(deck=deck)
            while not hand.is_complete:
                legal = hand.legal_actions()
                action = rng.choice(legal.types)
                amount = (
                    rng.randint(legal.min_to, legal.max_to)
                    if action.value in ("bet", "raise")
                    else None
                )
                match.act(
                    hand.actor,
                    action,
                    amount,
                    hand_number=match.hand_number,
                    sequence=hand.sequence,
                )
            assert sum(match.stacks) == total
        assert match.winner is not None
