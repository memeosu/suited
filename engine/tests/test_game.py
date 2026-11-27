import json
import random

import pytest

from pokerengine.cards import FULL_DECK, parse_cards
from pokerengine.game import ActionType, Hand, IllegalAction, StaleAction, Street

BOARD = "2c7d9hJs3c"


def stacked(seat0: str, seat1: str, board: str = BOARD) -> list[int]:
    return parse_cards(seat0 + seat1 + board)


def new_hand(stacks=(1000, 1000), button=0, seat0="AsAh", seat1="KsKh", board=BOARD) -> Hand:
    return Hand(stacks, button, deck=stacked(seat0, seat1, board))


def check_down(hand: Hand) -> None:
    while not hand.is_complete:
        legal = hand.legal_actions()
        hand.act(hand.actor, "check" if legal.can_check else "call")


# ---- order of play ----


def test_blinds_and_first_actor():
    hand = new_hand()
    assert hand.stacks == [950, 900]
    assert hand.pot == 150
    assert hand.actor == 0
    legal = hand.legal_actions()
    assert (legal.call_amount, legal.aggression, legal.min_to, legal.max_to) == (
        50,
        ActionType.RAISE,
        200,
        1000,
    )


def test_button_in_seat_one():
    hand = new_hand(button=1)
    assert hand.stacks == [900, 950]
    assert hand.actor == 1


def test_big_blind_gets_option_then_acts_first_after_flop():
    hand = new_hand()
    hand.act(0, "call")
    assert hand.street is Street.PREFLOP
    assert hand.actor == 1
    assert hand.legal_actions().can_check
    hand.act(1, "check")
    assert hand.street is Street.FLOP
    assert len(hand.board) == 3
    assert hand.actor == 1
    assert hand.legal_actions().aggression is ActionType.BET


def test_check_down_to_showdown():
    hand = new_hand()
    check_down(hand)
    assert len(hand.board) == 5
    assert hand.result.showdown
    assert hand.result.winners == (0,)
    assert hand.result.hand_names == ("Pair", "Pair")
    assert hand.stacks == [1100, 900]


def test_split_pot_when_board_plays():
    hand = new_hand(seat0="2d3d", seat1="2h3h", board="AsKsQsJsTs")
    check_down(hand)
    assert hand.result.winners == (0, 1)
    assert hand.stacks == [1000, 1000]


def test_fold_awards_pot_without_showing_cards():
    hand = new_hand()
    hand.act(0, "raise", 300)
    hand.act(1, "fold")
    assert hand.stacks == [1100, 900]
    assert not hand.result.showdown
    assert hand.view(1)["opponent_hole"] is None
    assert hand.view(0)["opponent_hole"] is None


def test_button_folds_small_blind():
    hand = new_hand()
    hand.act(0, "fold")
    assert hand.stacks == [950, 1050]


# ---- bet sizing ----


def test_minimum_raise_grows_with_the_last_raise():
    hand = new_hand(stacks=(5000, 5000))
    hand.act(0, "raise", 300)  # a raise of 200
    assert hand.legal_actions().min_to == 500
    hand.act(1, "raise", 900)  # a raise of 600
    assert hand.legal_actions().min_to == 1500


def test_minimum_bet_resets_on_each_street():
    hand = new_hand(stacks=(5000, 5000))
    hand.act(0, "raise", 600)
    hand.act(1, "call")
    assert hand.legal_actions().min_to == 100


@pytest.mark.parametrize("amount", [199, 1001, 0, -200, None, 250.0, True])
def test_bad_raise_amount_leaves_hand_unchanged(amount):
    hand = new_hand()
    before = hand.view(0)
    with pytest.raises(IllegalAction):
        hand.act(0, "raise", amount)
    assert hand.view(0) == before


@pytest.mark.parametrize(
    ("seat", "action", "amount"),
    [(1, "call", None), (0, "check", None), (0, "bet", 300), (0, "call", 50), (0, "shove", None)],
)
def test_illegal_actions_are_rejected(seat, action, amount):
    hand = new_hand()
    before = hand.view(0)
    with pytest.raises(IllegalAction):
        hand.act(seat, action, amount)
    assert hand.view(0) == before


def test_no_actions_after_the_hand_ends():
    hand = new_hand()
    hand.act(0, "fold")
    with pytest.raises(IllegalAction):
        hand.act(1, "check")


def test_repeated_request_is_not_applied_twice():
    hand = new_hand()
    hand.act(0, "call", sequence=0)
    hand.act(1, "check", sequence=1)
    stacks = list(hand.stacks)
    # The big blind is first to act on the flop too, so only the sequence stops a repeat.
    with pytest.raises(StaleAction):
        hand.act(1, "check", sequence=1)
    assert hand.stacks == stacks
    assert hand.sequence == 2


# ---- all-ins ----


def test_all_in_and_call_runs_out_the_board():
    hand = new_hand()
    hand.act(0, "raise", 1000)
    legal = hand.legal_actions()
    assert legal.types == (ActionType.FOLD, ActionType.CALL)
    hand.act(1, "call")
    assert hand.is_complete
    assert len(hand.board) == 5
    assert hand.stacks == [2000, 0]


def test_bets_are_capped_at_the_effective_stack():
    hand = new_hand(stacks=(5000, 800))
    assert hand.legal_actions().max_to == 800
    with pytest.raises(IllegalAction):
        hand.act(0, "raise", 801)


def test_all_in_for_less_than_a_full_raise_is_allowed():
    hand = new_hand(stacks=(1000, 450))
    hand.act(0, "raise", 300)
    legal = hand.legal_actions()
    assert (legal.min_to, legal.max_to) == (450, 450)
    hand.act(1, "raise", 450)
    assert hand.legal_actions().types == (ActionType.FOLD, ActionType.CALL)
    assert hand.legal_actions().call_amount == 150


def test_short_big_blind_returns_the_unmatched_chips():
    hand = new_hand(stacks=(1000, 30), seat0="4d5d", seat1="AsAh")
    # The big blind is all-in for 30, less than the small blind: nobody has a decision.
    assert hand.is_complete
    assert hand.result.pot == 60
    assert hand.stacks == [970, 60]


def test_big_blind_all_in_between_the_blinds_must_still_be_called():
    hand = new_hand(stacks=(1000, 70))
    assert hand.actor == 0
    assert hand.legal_actions().call_amount == 20
    assert hand.legal_actions().aggression is None
    hand.act(0, "call")
    assert hand.is_complete
    assert hand.result.pot == 140


def test_short_small_blind_all_in():
    hand = new_hand(stacks=(30, 1000), seat0="AsAh", seat1="4d5d")
    assert hand.is_complete
    assert hand.result.pot == 60
    assert hand.stacks == [60, 970]


# ---- privacy ----


def test_view_hides_opponent_cards_and_future_board():
    hand = new_hand()
    for seat, own, hidden in ((0, ["As", "Ah"], ["Ks", "Kh"]), (1, ["Ks", "Kh"], ["As", "Ah"])):
        view = hand.view(seat)
        assert view["hole"] == own
        assert view["opponent_hole"] is None
        assert view["board"] == []
        text = json.dumps(view)
        assert not any(f'"{card}"' in text for card in hidden)


def test_only_the_actor_receives_legal_actions():
    hand = new_hand()
    assert hand.view(0)["legal"] is not None
    assert hand.view(1)["legal"] is None


def test_showdown_reveals_both_hands():
    hand = new_hand()
    check_down(hand)
    assert hand.view(0)["opponent_hole"] == ["Ks", "Kh"]
    assert hand.view(1)["opponent_hole"] == ["As", "Ah"]


# ---- setup ----


@pytest.mark.parametrize("stacks", [(0, 100), (100,), (100, -1), (100, 1.5)])
def test_invalid_stacks(stacks):
    with pytest.raises(ValueError):
        Hand(stacks, 0)


def test_duplicate_deck_is_rejected():
    with pytest.raises(ValueError):
        Hand((1000, 1000), 0, deck=[0] * 9)


def test_default_deck_deals_distinct_cards():
    hand = Hand((1000, 1000), 0)
    check_down(hand)
    cards = [*hand.hole_cards(0), *hand.hole_cards(1), *hand.board]
    assert len(set(cards)) == 9


# ---- random play ----


def test_random_hands_keep_every_chip_and_always_finish():
    rng = random.Random(1234)
    for _ in range(3000):
        stacks = (rng.randint(1, 3000), rng.randint(1, 3000))
        deck = list(FULL_DECK)
        rng.shuffle(deck)
        hand = Hand(stacks, rng.randrange(2), deck=deck)
        for _step in range(200):
            assert sum(hand.stacks) + hand.pot == sum(stacks)
            assert min(hand.stacks) >= 0
            if hand.is_complete:
                break
            legal = hand.legal_actions()
            action = rng.choice(legal.types)
            amount = None
            if action in (ActionType.BET, ActionType.RAISE):
                assert hand.committed[hand.actor] < legal.min_to <= legal.max_to
                amount = rng.choice(
                    [legal.min_to, legal.max_to, rng.randint(legal.min_to, legal.max_to)]
                )
            hand.act(hand.actor, action, amount)
        assert hand.is_complete
        assert sum(hand.stacks) == sum(stacks)
        assert sum(hand.result.payouts) == hand.result.pot
