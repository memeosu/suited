from __future__ import annotations

import json
import random

import pytest

from pokerengine.cards import FULL_DECK, card_str, to_cards
from pokerengine.game import ActionType, IllegalAction, StaleAction, Street
from pokerengine.table import MAX_SEATS, TableHand, next_button

BOARD = "2c7d9hJs3c"
ROYAL = "AsKsQsJsTs"
BIG = "AsAh"  # beats KsKh, which beats QsQh, on the default board


def deck(*holes: str, board: str = BOARD) -> list[int]:
    """Hole cards for each dealt seat in seat order, then the five board cards."""
    return [c for text in (*holes, board) for c in to_cards(text)]


def new_hand(stacks, button=0, holes=(BIG, "KsKh", "QsQh", "8d4h"), board=BOARD, **kwargs):
    dealt = sum(1 for s in stacks if s > 0)
    return TableHand(stacks, button, deck=deck(*holes[:dealt], board=board), **kwargs)


def play(hand: TableHand, *moves) -> None:
    """Apply (seat, action[, to]) moves, checking the seat really is the one to act."""
    for move in moves:
        seat, action, *rest = move
        assert hand.actor == seat, f"expected seat {seat} to act, got {hand.actor}"
        hand.act(seat, action, rest[0] if rest else None)


def check_down(hand: TableHand) -> None:
    while not hand.is_complete:
        legal = hand.legal_actions()
        hand.act(hand.actor, "check" if legal.can_check else "call")


def snapshot(hand: TableHand) -> tuple:
    return (
        json.dumps(hand.view(hand.actor if hand.actor is not None else 0), sort_keys=True),
        list(hand.stacks),
        list(hand.committed),
        list(hand.total_in),
        hand.sequence,
        len(hand.events),
    )


# ---- setup and validation ----


@pytest.mark.parametrize(
    "stacks",
    [[1000], [1000] * 5, [1000, -1], [1000, 1000.0], [1000, True], [1000, 0, 0], [0, 0], "ab"],
)
def test_bad_stacks_are_rejected(stacks):
    with pytest.raises(ValueError):
        TableHand(stacks, 0)


@pytest.mark.parametrize("button", [-1, 2, 1.0, True, None])
def test_bad_button_is_rejected(button):
    with pytest.raises(ValueError):
        TableHand([1000, 1000], button)


def test_button_must_be_a_dealt_seat():
    with pytest.raises(ValueError):
        TableHand([1000, 0, 1000], 1)


@pytest.mark.parametrize(
    ("small", "big"), [(0, 100), (100, 50), (50.0, 100), (True, 100), (50, True), (-5, 100)]
)
def test_bad_blinds_are_rejected(small, big):
    with pytest.raises(ValueError):
        TableHand([1000, 1000], 0, small_blind=small, big_blind=big)


def test_deck_must_be_long_enough_and_unique():
    with pytest.raises(ValueError):
        TableHand([1000, 1000, 1000], 0, deck=list(FULL_DECK[:10]))
    TableHand([1000, 1000, 1000], 0, deck=list(FULL_DECK[:11]))
    with pytest.raises(ValueError):
        TableHand([1000, 1000], 0, deck=[0] * 9)


def test_two_seats_only_need_nine_cards():
    TableHand([1000, 0, 1000, 0], 0, deck=list(FULL_DECK[:9]))


def test_random_deck_is_dealt_when_none_is_given():
    hand = TableHand([1000, 1000, 1000], 0)
    cards = [c for s in range(3) for c in hand.hole_cards(s)]
    assert len(set(cards)) == 6


def test_hole_cards_follow_seat_order_and_skip_empty_seats():
    hand = new_hand([1000, 0, 1000, 1000], 0)
    assert hand.hole_cards(0) == tuple(to_cards(BIG))
    assert hand.hole_cards(2) == tuple(to_cards("KsKh"))
    assert hand.hole_cards(3) == tuple(to_cards("QsQh"))
    with pytest.raises(ValueError):
        hand.hole_cards(1)
    with pytest.raises(ValueError):
        hand.hole_cards(4)


def test_dealt_flags_and_max_seats():
    assert MAX_SEATS == 4
    hand = new_hand([1000, 0, 500, 0], 0)
    assert hand.dealt == [True, False, True, False]


# ---- blinds and order of play ----


def test_two_players_button_is_small_blind_and_acts_first():
    hand = new_hand([1000, 1000], 0)
    assert hand.stacks == [950, 900]
    assert hand.committed == [50, 100]
    assert hand.pot == 150
    assert hand.actor == 0
    assert [(e.seat, e.action, e.amount) for e in hand.events] == [
        (0, "small_blind", 50),
        (1, "big_blind", 100),
    ]
    legal = hand.legal_actions()
    assert (legal.call_amount, legal.aggression, legal.min_to, legal.max_to) == (
        50,
        ActionType.RAISE,
        200,
        1000,
    )


def test_two_players_button_acts_last_after_the_flop():
    hand = new_hand([1000, 1000], 1)
    assert hand.stacks == [900, 950]
    assert hand.actor == 1
    play(hand, (1, "call"), (0, "check"))
    assert hand.street is Street.FLOP
    assert hand.actor == 0
    play(hand, (0, "check"))
    assert hand.actor == 1


def test_three_players_order():
    hand = new_hand([1000, 1000, 1000], 0)
    # Small blind seat 1, big blind seat 2, seat 0 (the button) is first to act.
    assert hand.committed == [0, 50, 100]
    assert hand.actor == 0
    play(hand, (0, "call"), (1, "call"), (2, "check"))
    assert hand.street is Street.FLOP
    assert hand.actor == 1  # first live seat after the button
    play(hand, (1, "check"), (2, "check"), (0, "check"))
    assert hand.street is Street.TURN
    assert hand.actor == 1


def test_three_players_button_in_last_seat():
    hand = new_hand([1000, 1000, 1000], 2)
    assert hand.committed == [50, 100, 0]  # small blind seat 0, big blind seat 1
    assert hand.actor == 2
    play(hand, (2, "call"), (0, "call"), (1, "check"))
    assert hand.actor == 0


def test_four_players_order():
    hand = new_hand([1000] * 4, 0)
    assert hand.committed == [0, 50, 100, 0]
    assert hand.actor == 3  # under the gun
    play(hand, (3, "call"), (0, "call"), (1, "call"), (2, "check"))
    assert hand.actor == 1
    play(hand, (1, "check"), (2, "check"), (3, "check"), (0, "check"))
    assert hand.street is Street.TURN
    assert hand.actor == 1


def test_four_players_button_in_the_middle():
    hand = new_hand([1000] * 4, 2)
    assert hand.committed == [100, 0, 0, 50]  # small blind seat 3, big blind seat 0
    assert hand.actor == 1
    play(hand, (1, "fold"), (2, "call"), (3, "call"), (0, "check"))
    assert hand.street is Street.FLOP
    assert hand.actor == 3  # first live seat after the button


def test_big_blind_has_the_option_when_everyone_limps():
    hand = new_hand([1000] * 3, 0)
    play(hand, (0, "call"), (1, "call"))
    assert hand.street is Street.PREFLOP
    assert hand.actor == 2
    legal = hand.legal_actions()
    assert legal.can_check
    assert legal.aggression is ActionType.RAISE
    assert legal.min_to == 200


def test_empty_seats_are_skipped_for_blinds_and_order():
    hand = new_hand([1000, 0, 1000, 1000], 0)
    assert hand.committed == [0, 0, 50, 100]  # small blind seat 2, big blind seat 3
    assert hand.actor == 0
    play(hand, (0, "call"), (2, "call"), (3, "check"))
    assert hand.actor == 2  # seat 1 is empty


def test_two_dealt_seats_among_four_play_heads_up():
    hand = new_hand([0, 1000, 0, 1000], 1)
    assert hand.committed == [0, 50, 0, 100]
    assert hand.actor == 1
    play(hand, (1, "call"), (3, "check"))
    assert hand.street is Street.FLOP
    assert hand.actor == 3


def test_busted_seats_are_skipped_on_later_streets():
    hand = new_hand([1000, 1000, 0, 1000], 3)
    # Button seat 3, small blind seat 0, big blind seat 1.
    assert hand.committed == [50, 100, 0, 0]
    assert hand.actor == 3
    play(hand, (3, "call"), (0, "call"), (1, "check"))
    assert hand.actor == 0
    play(hand, (0, "check"), (1, "check"), (3, "check"))
    assert hand.street is Street.TURN
    assert hand.actor == 0


def test_short_blinds_post_what_the_seat_has():
    hand = new_hand([1000, 30, 1000], 0)
    # Small blind seat 1 has only 30; it is all-in, the big blind is seat 2.
    assert hand.committed == [0, 30, 100]
    assert hand.stacks == [1000, 0, 900]
    assert hand.actor == 0
    assert hand.view(0)["players"][1]["all_in"]
    assert [(e.seat, e.action, e.amount) for e in hand.events][:2] == [
        (1, "small_blind", 30),
        (2, "big_blind", 100),
    ]


def test_short_big_blind_returns_the_unmatched_small_blind_chips():
    hand = new_hand([1000, 30], 0, holes=("4d5d", BIG))
    # The big blind is all-in for 30, less than the small blind, so nobody has a decision.
    assert hand.is_complete
    assert hand.result.pots[0].amount == 60
    assert hand.stacks == [970, 60]


def test_big_blind_all_in_between_the_blinds_must_still_be_called():
    hand = new_hand([1000, 70], 0)
    assert hand.actor == 0
    legal = hand.legal_actions()
    assert legal.call_amount == 20
    assert legal.aggression is None
    play(hand, (0, "call"))
    assert hand.is_complete
    assert hand.result.pots[0].amount == 140


def test_both_blinds_all_in_runs_out_immediately():
    hand = new_hand([40, 60, 1000], 2)
    # Button seat 2, small blind seat 0 posts 40 (all-in), big blind seat 1 posts 60 (all-in).
    assert hand.actor == 2
    play(hand, (2, "call"))
    assert hand.is_complete
    assert len(hand.board) == 5


# ---- bet sizing ----


def test_minimum_raise_grows_with_the_last_raise():
    hand = new_hand([5000] * 3, 0)
    play(hand, (0, "raise", 300))  # a raise of 200
    assert hand.legal_actions().min_to == 500
    play(hand, (1, "raise", 900))  # a raise of 600
    legal = hand.legal_actions()
    assert legal.min_to == 1500
    assert legal.max_to == 5000
    assert legal.call_amount == 800


def test_minimum_bet_resets_each_street():
    hand = new_hand([5000] * 3, 0)
    play(hand, (0, "raise", 600), (1, "call"), (2, "call"))
    assert hand.street is Street.FLOP
    legal = hand.legal_actions()
    assert legal.aggression is ActionType.BET
    assert legal.min_to == 100
    play(hand, (1, "bet", 250))
    assert hand.legal_actions().min_to == 500  # 250 plus a raise of 250


def test_all_in_for_less_than_a_full_raise_is_allowed_but_below_that_is_not():
    hand = new_hand([5000, 5000, 330], 0)
    play(hand, (0, "raise", 300), (1, "call"))
    legal = hand.legal_actions()
    # The big blind has 330 in total: more than the 300 to call, less than a full raise (500).
    assert legal.aggression is ActionType.RAISE
    assert (legal.call_amount, legal.min_to, legal.max_to) == (200, 330, 330)
    with pytest.raises(IllegalAction):
        hand.act(2, "raise", 329)
    play(hand, (2, "raise", 330))
    assert hand.actor == 0
    assert hand.legal_actions().call_amount == 30


def test_big_blind_cannot_raise_when_its_stack_does_not_reach_the_bet():
    hand = new_hand([5000, 5000, 250], 0)
    play(hand, (0, "raise", 400), (1, "call"))
    legal = hand.legal_actions()
    assert (legal.call_amount, legal.aggression) == (150, None)
    assert legal.types == (ActionType.FOLD, ActionType.CALL)


def test_max_to_is_not_capped_at_other_stacks():
    hand = new_hand([5000, 800, 600], 0)
    legal = hand.legal_actions()
    assert legal.max_to == 5000
    play(hand, (0, "raise", 5000))
    assert hand.committed[0] == 5000


def test_bet_amount_must_be_a_whole_number_in_range():
    hand = new_hand([1000] * 3, 0)
    for bad in (199, 1001, 0, -200, None, 250.0, True, "300"):
        before = snapshot(hand)
        with pytest.raises(IllegalAction):
            hand.act(0, "raise", bad)
        assert snapshot(hand) == before


def test_all_in_raise_larger_than_a_full_raise_sets_the_new_minimum():
    hand = new_hand([1000, 1000, 1000], 0)
    play(hand, (0, "raise", 1000))  # raise of 900
    legal = hand.legal_actions()
    assert legal.types == (ActionType.FOLD, ActionType.CALL)  # seat 1 cannot top 1000
    assert legal.call_amount == 950


# ---- incomplete raises ----


def test_short_all_in_raise_does_not_reopen_the_betting():
    hand = new_hand([1000, 1000, 400], 0)
    play(hand, (0, "raise", 300), (1, "call"))
    # The big blind (seat 2) is all-in for 400, a raise of only 100 against a full 200.
    play(hand, (2, "raise", 400))
    for seat in (0, 1):
        legal = hand.legal_actions()
        assert hand.actor == seat
        assert legal.aggression is None
        assert legal.types == (ActionType.FOLD, ActionType.CALL)
        assert legal.call_amount == 100
        before = snapshot(hand)
        with pytest.raises(IllegalAction):
            hand.act(seat, "raise", 600)
        assert snapshot(hand) == before
        play(hand, (seat, "call"))
    assert hand.street is Street.FLOP
    assert hand.pot == 1200


def test_seat_that_has_not_acted_may_still_raise_over_a_short_all_in():
    hand = new_hand([1000, 1000, 1000, 150], 0)
    assert hand.actor == 3
    play(hand, (3, "raise", 150))  # all-in, a raise of 50 against a full 100
    legal = hand.legal_actions()
    assert hand.actor == 0
    assert legal.aggression is ActionType.RAISE
    assert (legal.min_to, legal.max_to) == (250, 1000)


def test_short_raises_that_add_up_to_a_full_raise_reopen_the_betting():
    hand = new_hand([1000, 350, 500, 1000], 0)
    play(hand, (3, "raise", 300), (0, "call"))
    play(hand, (1, "raise", 350))  # raise of 50
    assert hand.actor == 2
    play(hand, (2, "raise", 500))  # raise of 150; together 200, a full raise since seat 3 acted
    assert hand.actor == 3
    legal = hand.legal_actions()
    assert legal.aggression is ActionType.RAISE
    assert legal.min_to == 700
    assert legal.call_amount == 200


def test_full_raise_reopens_for_seats_that_already_acted():
    hand = new_hand([1000] * 3, 0)
    play(hand, (0, "raise", 300), (1, "raise", 600))
    assert hand.actor == 2
    play(hand, (2, "call"))
    assert hand.actor == 0
    assert hand.legal_actions().aggression is ActionType.RAISE


def test_cannot_raise_when_nobody_else_can_respond():
    hand = new_hand([1000, 150, 1000], 0)
    # Seat 0 raises, seat 1 (small blind) calls all-in, seat 2 (big blind) folds.
    play(hand, (0, "raise", 300), (1, "call"), (2, "fold"))
    assert hand.is_complete


def test_last_live_seat_facing_an_all_in_can_only_call_or_fold():
    hand = new_hand([1000, 200, 1000], 0)
    play(hand, (0, "fold"), (1, "raise", 200))
    assert hand.actor == 2
    legal = hand.legal_actions()
    # Seat 2 is the only seat who could still act, so a raise makes no sense.
    assert legal.aggression is None
    assert legal.call_amount == 100


# ---- finishing the hand ----


def test_fold_awards_pot_without_showing_cards():
    hand = new_hand([1000] * 3, 0)
    play(hand, (0, "raise", 300), (1, "fold"), (2, "fold"))
    assert hand.is_complete
    assert hand.street is Street.COMPLETE
    assert hand.actor is None
    assert hand.legal_actions() is None
    result = hand.result
    assert not result.showdown
    assert result.hand_names == (None, None, None)
    assert result.pots[0].winners == (0,)
    assert result.payouts == (250, 0, 0)  # 100 + 50 + 100; the uncalled 200 went back
    assert hand.stacks == [1150, 950, 900]
    assert sum(hand.stacks) == 3000


def test_uncalled_bet_is_returned_when_everyone_folds():
    hand = new_hand([1000] * 3, 0)
    play(hand, (0, "raise", 500), (1, "fold"), (2, "fold"))
    assert hand.total_in == [100, 50, 100]
    assert hand.stacks == [900 + 250, 950, 900]
    assert hand.result.pots[0].amount == 250


def test_uncalled_excess_is_returned_when_a_short_stack_calls_all_in():
    hand = new_hand([1000, 400], 0)
    play(hand, (0, "raise", 1000), (1, "call"))
    assert hand.is_complete
    assert hand.total_in == [400, 400]
    assert hand.result.payouts == (800, 0)
    assert hand.stacks == [600 + 800, 0]
    assert [(p.amount, p.winners) for p in hand.result.pots] == [(800, (0,))]


def test_uncalled_bet_is_returned_when_the_others_fold_on_a_later_street():
    hand = new_hand([1000] * 3, 0)
    play(hand, (0, "call"), (1, "call"), (2, "check"))
    play(hand, (1, "bet", 300), (2, "call"), (0, "raise", 700), (1, "fold"), (2, "fold"))
    assert hand.is_complete
    assert hand.total_in == [400, 400, 400]  # seat 0's unmatched 400 went back
    assert hand.result.payouts == (1200, 0, 0)
    assert hand.stacks == [1800, 600, 600]


def test_uncalled_bet_is_returned_when_the_street_closes():
    hand = new_hand([1000, 1000, 500], 0, holes=(BIG, "KsKh", "QsQh"))
    play(hand, (0, "call"), (1, "call"), (2, "check"))
    play(hand, (1, "bet", 800), (2, "call"), (0, "fold"))
    # Seat 2 could only call 400, so 400 of seat 1's bet comes back and the board runs out.
    assert hand.is_complete
    assert hand.total_in == [100, 500, 500]
    assert pots(hand) == [(1100, (1,))]
    assert hand.result.payouts == (0, 1100, 0)
    assert hand.stacks == [900, 500 + 1100, 0]


def test_check_down_to_showdown_with_hand_names():
    hand = new_hand([1000] * 3, 0)
    check_down(hand)
    assert len(hand.board) == 5
    result = hand.result
    assert result.showdown
    assert result.pots[0].winners == (0,)
    assert result.hand_names == ("Pair", "Pair", "Pair")
    assert result.payouts == (300, 0, 0)
    assert hand.stacks == [1200, 900, 900]
    assert hand.pot == 0


def test_run_out_when_everyone_is_all_in():
    hand = new_hand([300, 600, 1500], 0)
    play(hand, (0, "raise", 300), (1, "raise", 600), (2, "call"))
    assert hand.is_complete
    assert len(hand.board) == 5
    assert hand.street is Street.COMPLETE


def test_run_out_when_one_seat_has_chips_left_and_bets_are_matched():
    hand = new_hand([200, 1000], 0)
    play(hand, (0, "raise", 200))
    assert hand.actor == 1
    play(hand, (1, "call"))
    assert hand.is_complete
    assert len(hand.board) == 5
    assert hand.sequence == 2


def test_run_out_on_the_flop_when_two_of_three_are_all_in():
    hand = new_hand([1000, 300, 300], 0)
    play(hand, (0, "call"), (1, "raise", 300), (2, "call"), (0, "call"))
    # Seat 0 is the only seat with chips; seats 1 and 2 are all-in and everything is matched.
    assert hand.is_complete
    assert len(hand.board) == 5


def test_street_continues_while_two_seats_can_still_bet():
    hand = new_hand([1000, 300, 1000], 0)
    play(hand, (0, "call"), (1, "raise", 300), (2, "call"), (0, "call"))
    assert hand.street is Street.FLOP
    assert hand.actor == 2  # seat 1 is all-in
    play(hand, (2, "bet", 200))
    assert hand.actor == 0
    play(hand, (0, "call"))
    assert hand.street is Street.TURN
    play(hand, (2, "check"), (0, "check"))
    play(hand, (2, "check"), (0, "check"))
    assert hand.is_complete


# ---- side pots ----


def pots(hand: TableHand) -> list[tuple[int, tuple[int, ...]]]:
    return [(p.amount, p.winners) for p in hand.result.pots]


def three_way_all_in(holes):
    hand = new_hand([300, 600, 1500], 0, holes=holes)
    play(hand, (0, "raise", 300), (1, "raise", 600), (2, "call"))
    assert hand.is_complete
    return hand


def test_three_way_all_in_best_hand_is_the_shortest_stack():
    hand = three_way_all_in((BIG, "KsKh", "QsQh"))
    assert hand.total_in == [300, 600, 600]
    assert pots(hand) == [(900, (0,)), (600, (1,))]
    assert hand.result.payouts == (900, 600, 0)
    assert hand.stacks == [900, 600, 900 + 0]
    assert sum(hand.stacks) == 2400


def test_three_way_all_in_middle_stack_wins_both_pots_it_is_in():
    hand = three_way_all_in(("KsKh", BIG, "QsQh"))
    assert pots(hand) == [(900, (1,)), (600, (1,))]
    assert hand.result.payouts == (0, 1500, 0)
    assert hand.stacks == [0, 1500, 900]


def test_three_way_all_in_biggest_stack_wins_everything():
    hand = three_way_all_in(("KsKh", "QsQh", BIG))
    assert pots(hand) == [(900, (2,)), (600, (2,))]
    assert hand.result.payouts == (0, 0, 1500)
    assert hand.stacks == [0, 0, 900 + 1500]


def test_three_way_all_in_two_different_winners():
    hand = three_way_all_in(("QsQh", BIG, "KsKh"))
    assert pots(hand) == [(900, (1,)), (600, (1,))]
    hand = three_way_all_in(("QsQh", "KsKh", BIG))
    assert pots(hand) == [(900, (2,)), (600, (2,))]
    hand = three_way_all_in((BIG, "QsQh", "KsKh"))
    assert pots(hand) == [(900, (0,)), (600, (2,))]
    assert hand.result.payouts == (900, 0, 600)


def test_folded_chips_stay_in_the_pot_but_cannot_win():
    hand = new_hand([1000, 1000, 1000], 0, holes=("KsKh", BIG, "QsQh"))
    play(hand, (0, "raise", 300), (1, "fold"), (2, "call"))
    check_down(hand)
    result = hand.result
    assert result.showdown
    assert pots(hand) == [(650, (0,))]
    assert result.payouts == (650, 0, 0)
    assert result.hand_names == ("Pair", None, "Pair")
    assert hand.stacks == [1350, 950, 700]


def test_folded_chips_beyond_the_all_in_level_join_the_side_pot():
    hand = new_hand([200, 1000, 1000], 0, holes=(BIG, "KsKh", "QsQh"))
    play(hand, (0, "raise", 200), (1, "call"), (2, "call"))
    # Seat 0 is all-in. Seat 1 bets, seat 2 raises, seat 1 folds with 300 in on the flop.
    assert hand.street is Street.FLOP
    play(hand, (1, "bet", 300), (2, "raise", 700), (1, "fold"))
    assert hand.is_complete
    assert hand.total_in == [200, 500, 500]  # seat 2's unmatched 400 went back
    assert pots(hand) == [(600, (0,)), (600, (2,))]
    assert hand.result.payouts == (600, 0, 600)
    assert hand.stacks == [600, 500, 500 + 600]
    assert sum(hand.stacks) == 2200


def test_four_way_all_in_with_three_side_pots():
    hand = new_hand([200, 500, 900, 2000], 0, holes=(BIG, "KsKh", "QsQh", "8d4h"))
    play(hand, (3, "raise", 2000), (0, "call"), (1, "call"), (2, "call"))
    # Seat 3's extra 1100 is covered by nobody and goes back.
    assert hand.is_complete
    assert hand.total_in == [200, 500, 900, 900]
    assert pots(hand) == [(800, (0,)), (900, (1,)), (800, (2,))]
    assert hand.result.payouts == (800, 900, 800, 0)
    assert hand.stacks == [800, 900, 800, 1100]
    assert sum(hand.stacks) == 3600


def test_folded_seat_chips_fund_the_pot_the_last_seat_standing_wins():
    hand = new_hand([1000, 1000, 1000], 0, holes=("KsKh", "QsQh", BIG))
    play(hand, (0, "call"), (1, "call"), (2, "check"))
    play(hand, (1, "bet", 200), (2, "raise", 500), (0, "fold"), (1, "fold"))
    assert hand.is_complete
    assert hand.total_in == [100, 300, 300]
    assert not hand.result.showdown
    assert hand.result.payouts == (0, 0, 700)
    assert hand.stacks == [900, 700, 1400]


def test_three_way_split_with_dead_money_gives_the_odd_chip_after_the_button():
    hand = new_hand(
        [200, 1000, 1000, 1000],
        0,
        holes=("2c3c", "4d5d", "2h3h", "2d3d"),
        board=ROYAL,
        small_blind=1,
        big_blind=2,
    )
    play(hand, (3, "raise", 100), (0, "raise", 200), (1, "fold"), (2, "call"), (3, "call"))
    check_down(hand)
    assert hand.total_in == [200, 1, 200, 200]
    assert pots(hand) == [(601, (0, 2, 3))]
    # 601 does not divide by three: the extra chip goes to seat 2, the first winner after
    # the button (seat 1 folded).
    assert hand.result.payouts == (200, 0, 201, 200)


def test_odd_chip_in_a_side_pot_goes_to_the_winner_nearest_the_button():
    hand = new_hand(
        [200, 301, 1000, 1000],
        0,
        holes=("Qc5d", "3c8c", "Ad7c", "Ah7d"),
        board="AcKd9s4h2d",
        small_blind=1,
        big_blind=2,
    )
    play(hand, (3, "raise", 400), (0, "call"), (1, "call"), (2, "call"))
    check_down(hand)
    assert hand.total_in == [200, 301, 400, 400]
    # Seats 2 and 3 tie with a pair of aces and win every pot. The 303 chip side pot
    # (seats 1, 2, 3) splits 152 and 151: seat 2 is first after the button.
    assert pots(hand) == [(800, (2, 3)), (303, (2, 3)), (198, (2, 3))]
    assert hand.result.payouts == (0, 0, 400 + 152 + 99, 400 + 151 + 99)
    assert hand.result.hand_names == ("High Card", "High Card", "Pair", "Pair")


def test_split_pot_with_an_odd_chip_goes_to_the_first_winner_after_the_button():
    hand = new_hand(
        [1000] * 3,
        0,
        holes=("2d3d", "4d5d", "2h3h"),
        board=ROYAL,
        small_blind=25,
        big_blind=50,
    )
    play(hand, (0, "call"), (1, "fold"), (2, "check"))
    check_down(hand)
    assert hand.result.pots[0].amount == 125
    assert pots(hand) == [(125, (0, 2))]
    # Seat 2 comes before seat 0 when counting from the seat after the button.
    assert hand.result.payouts == (62, 0, 63)
    assert hand.stacks == [1000 - 50 + 62, 975, 1000 - 50 + 63]


def test_odd_chip_follows_the_button():
    hand = new_hand(
        [1000] * 3,
        1,
        holes=("2d3d", "4d5d", "2h3h"),
        board=ROYAL,
        small_blind=25,
        big_blind=50,
    )
    # Button seat 1: small blind seat 2, big blind seat 0, first to act seat 1.
    play(hand, (1, "fold"), (2, "call"))
    check_down(hand)
    assert hand.result.payouts == (50, 0, 50)  # 100 splits evenly, no odd chip
    hand = new_hand(
        [1000] * 4,
        1,
        holes=("2d3d", "4d5d", "2h3h", "2c3c"),
        board=ROYAL,
        small_blind=25,
        big_blind=50,
    )
    # Button seat 1: small blind seat 2, big blind seat 3, first to act seat 0.
    play(hand, (0, "call"), (1, "fold"), (2, "fold"), (3, "check"))
    check_down(hand)
    assert sum(hand.result.payouts) == 125
    # Winners are seats 0 and 3; counting from seat 2 (after the button) seat 3 is first.
    assert hand.result.payouts == (62, 0, 0, 63)


def test_three_way_split_gives_the_odd_chip_to_the_first_winner_after_the_button():
    hand = new_hand(
        [1000] * 4,
        0,
        holes=("2d3d", "4d5d", "2h3h", "2c3c"),
        board=ROYAL,
        small_blind=25,
        big_blind=50,
    )
    play(hand, (3, "call"), (0, "call"), (1, "fold"), (2, "check"))
    check_down(hand)
    assert hand.result.pots[0].amount == 175
    assert hand.result.pots[0].winners == (0, 2, 3)
    assert hand.result.payouts == (58, 0, 59, 58)
    assert hand.stacks == [1000 - 50 + 58, 975, 1000 - 50 + 59, 1000 - 50 + 58]


def test_split_side_pot_while_the_main_pot_has_one_winner():
    # Seat 0 (all-in for 200) wins the main pot with a full house; seats 1 and 2 split the
    # 800 side pot with the same hand (board straight).
    hand = new_hand(
        [200, 600, 600],
        0,
        holes=("AsAh", "2d3d", "2h3h"),
        board="AdAc4s5d6h",
    )
    play(hand, (0, "raise", 200), (1, "raise", 600), (2, "call"))
    assert hand.total_in == [200, 600, 600]
    assert pots(hand) == [(600, (0,)), (800, (1, 2))]
    assert hand.result.payouts == (600, 400, 400)
    assert hand.stacks == [600, 400, 400]


# ---- stale and illegal actions ----


def test_stale_sequence_is_rejected_and_state_is_unchanged():
    hand = new_hand([1000] * 3, 0)
    play(hand, (0, "call"))
    before = snapshot(hand)
    with pytest.raises(StaleAction):
        hand.act(1, "call", sequence=0)
    assert snapshot(hand) == before
    hand.act(1, "call", sequence=1)
    assert hand.sequence == 2


def test_stale_action_is_an_illegal_action():
    assert issubclass(StaleAction, IllegalAction)


def test_repeated_request_is_not_applied_twice():
    hand = new_hand([1000, 1000], 0)
    hand.act(0, "call", sequence=0)
    hand.act(1, "check", sequence=1)
    stacks = list(hand.stacks)
    with pytest.raises(StaleAction):
        hand.act(1, "check", sequence=1)
    assert hand.stacks == stacks
    assert hand.sequence == 2


@pytest.mark.parametrize(
    ("seat", "action", "amount"),
    [
        (1, "call", None),  # not this seat's turn
        (2, "fold", None),
        (0, "check", None),  # facing the big blind
        (0, "bet", 300),  # a raise, not a bet
        (0, "call", 50),  # call takes no amount
        (0, "fold", 0),
        (0, "shove", None),
        (0, None, None),
        (0, "raise", None),
        (True, "call", None),
        (-1, "call", None),
        (7, "call", None),
        ("0", "call", None),
    ],
)
def test_illegal_actions_are_rejected_and_leave_state_unchanged(seat, action, amount):
    hand = new_hand([1000] * 3, 0)
    before = snapshot(hand)
    with pytest.raises(IllegalAction):
        hand.act(seat, action, amount)
    assert snapshot(hand) == before


def test_illegal_action_does_not_burn_the_sequence_number():
    hand = new_hand([1000] * 3, 0)
    with pytest.raises(IllegalAction):
        hand.act(1, "call", sequence=0)
    hand.act(0, "call", sequence=0)


def test_no_actions_after_the_hand_ends():
    hand = new_hand([1000] * 3, 0)
    play(hand, (0, "fold"), (1, "fold"))
    assert hand.is_complete
    before = snapshot(hand)
    with pytest.raises(IllegalAction):
        hand.act(2, "check")
    with pytest.raises(IllegalAction):
        hand.act(0, "check")
    assert snapshot(hand) == before


def test_action_names_may_be_strings_or_enums():
    hand = new_hand([1000] * 3, 0)
    hand.act(0, ActionType.RAISE, 300)
    hand.act(1, "fold")
    hand.act(2, ActionType.CALL)
    assert hand.street is Street.FLOP


def test_folding_is_always_allowed():
    hand = new_hand([1000] * 3, 0)
    play(hand, (0, "call"), (1, "call"))
    assert hand.legal_actions().can_check
    assert ActionType.FOLD in hand.legal_actions().types
    play(hand, (2, "fold"))
    assert hand.folded == [False, False, True]


# ---- default action ----


def test_default_action_checks_when_free_and_folds_otherwise():
    hand = new_hand([1000] * 3, 0)
    assert hand.default_action() is ActionType.FOLD
    play(hand, (0, "call"), (1, "call"))
    assert hand.default_action() is ActionType.CHECK
    hand.act(hand.actor, hand.default_action())
    assert hand.street is Street.FLOP


def test_default_action_is_always_legal_and_fails_when_over():
    hand = new_hand([1000] * 3, 0)
    while not hand.is_complete:
        action = hand.default_action()
        assert action in hand.legal_actions().types
        hand.act(hand.actor, action)
    with pytest.raises(IllegalAction):
        hand.default_action()


# ---- views ----


def test_view_hides_other_cards_before_showdown():
    hand = new_hand([1000] * 3, 0)
    for seat in range(3):
        view = hand.view(seat)
        assert view["seat"] == seat
        assert view["hole"] == view["players"][seat]["hole"]
        for player in view["players"]:
            if player["seat"] != seat:
                assert player["hole"] is None
        text = json.dumps(view)
        for other in range(3):
            if other != seat:
                for card in hand.hole_cards(other):
                    assert f'"{card_str(card)}"' not in text


def test_view_never_leaks_cards_when_the_hand_ends_by_fold():
    hand = new_hand([1000] * 3, 0)
    play(hand, (0, "raise", 300), (1, "fold"), (2, "fold"))
    for seat in range(3):
        view = hand.view(seat)
        assert view["result"]["showdown"] is False
        assert view["result"]["hand_names"] == [None, None, None]
        for player in view["players"]:
            assert (player["hole"] is not None) == (player["seat"] == seat)


def test_view_at_showdown_shows_only_cards_that_did_not_fold():
    hand = new_hand([1000, 1000, 1000], 0, holes=("KsKh", BIG, "QsQh"))
    play(hand, (0, "raise", 300), (1, "fold"), (2, "call"))
    assert all(p["hole"] is None for p in hand.view(0)["players"] if p["seat"] != 0)
    check_down(hand)
    from_zero = hand.view(0)["players"]
    assert from_zero[0]["hole"] == ["Ks", "Kh"]
    assert from_zero[1]["hole"] is None  # folded, so not shown
    assert from_zero[2]["hole"] == ["Qs", "Qh"]
    # A folded seat still sees its own cards.
    from_one = hand.view(1)
    assert from_one["hole"] == ["As", "Ah"]
    assert from_one["players"][1]["hole"] == ["As", "Ah"]
    assert from_one["players"][0]["hole"] == ["Ks", "Kh"]
    assert from_one["players"][2]["hole"] == ["Qs", "Qh"]


def test_view_does_not_leak_undealt_seats_or_cards():
    hand = new_hand([1000, 0, 1000], 0)
    view = hand.view(1)
    assert view["hole"] == []
    assert view["players"][1]["dealt"] is False
    assert view["players"][1]["hole"] is None
    assert all(p["hole"] is None for p in view["players"])
    assert view["legal"] is None


def test_view_fields_and_legal_actions_only_for_the_actor():
    hand = new_hand([1000, 1000, 400], 0)
    view = hand.view(0)
    assert view["button"] == 0
    assert (view["small_blind"], view["big_blind"]) == (50, 100)
    assert view["street"] == "preflop"
    assert view["board"] == []
    assert view["pot"] == 150
    assert view["actor"] == 0
    assert view["sequence"] == 0
    assert view["legal"] == {
        "actions": ["fold", "call", "raise"],
        "call_amount": 100,
        "min_to": 200,
        "max_to": 1000,
    }
    assert hand.view(1)["legal"] is None
    assert hand.view(2)["legal"] is None
    assert view["players"][1] == {
        "seat": 1,
        "dealt": True,
        "stack": 950,
        "committed": 50,
        "total_in": 50,
        "folded": False,
        "all_in": False,
        "hole": None,
    }
    assert view["events"] == [
        {"street": "preflop", "seat": 1, "action": "small_blind", "amount": 50, "to": 50},
        {"street": "preflop", "seat": 2, "action": "big_blind", "amount": 100, "to": 100},
    ]
    assert view["result"] is None
    json.dumps(view)


def test_view_marks_all_in_and_folded_seats_and_the_result():
    hand = new_hand([300, 600, 1500], 0)
    play(hand, (0, "raise", 300), (1, "raise", 600))
    players = hand.view(2)["players"]
    assert players[0]["all_in"] and not players[0]["folded"]
    assert players[1]["all_in"]
    assert not players[2]["all_in"]
    play(hand, (2, "call"))
    view = hand.view(2)
    assert view["street"] == "complete"
    assert view["actor"] is None
    assert view["legal"] is None
    assert view["pot"] == 0
    assert len(view["board"]) == 5
    assert view["result"] == {
        "pots": [{"amount": 900, "winners": [0]}, {"amount": 600, "winners": [1]}],
        "payouts": [900, 600, 0],
        "showdown": True,
        "hand_names": ["Pair", "Pair", "Pair"],
    }
    assert json.loads(json.dumps(view)) == view
    assert all(p["hole"] is not None for p in view["players"])


def test_view_validates_the_seat():
    hand = new_hand([1000, 1000], 0)
    for bad in (-1, 2, True, None):
        with pytest.raises(ValueError):
            hand.view(bad)


def test_view_board_grows_by_street():
    hand = new_hand([1000, 1000], 0)
    assert hand.view(0)["board"] == []
    play(hand, (0, "call"), (1, "check"))
    assert hand.view(0)["board"] == ["2c", "7d", "9h"]
    play(hand, (1, "check"), (0, "check"))
    assert hand.view(0)["board"] == ["2c", "7d", "9h", "Js"]
    play(hand, (1, "check"), (0, "check"))
    assert hand.view(0)["board"] == ["2c", "7d", "9h", "Js", "3c"]


# ---- next_button ----


def test_next_button_skips_empty_seats():
    stacks = [100, 0, 100, 0]
    assert next_button(stacks, None) == 0
    assert next_button(stacks, 0) == 2
    assert next_button(stacks, 2) == 0
    assert next_button([0, 0, 5, 5], None) == 2
    assert next_button([0, 0, 5, 5], 3) == 2
    assert next_button([0, 7, 0, 5], 1) == 3
    assert next_button([0, 7, 0, 5], 3) == 1
    assert next_button([0, 7, 0, 5], 0) == 1  # previous seat itself may now be empty
    assert next_button([5, 5, 5], 1) == 2


def test_next_button_with_a_single_funded_seat_and_errors():
    assert next_button([0, 9], 1) == 1
    with pytest.raises(ValueError):
        next_button([0, 0], None)
    with pytest.raises(ValueError):
        next_button([5, 5], 2)
    with pytest.raises(ValueError):
        next_button([5, 5], True)
    with pytest.raises(ValueError):
        next_button([5], None)
    with pytest.raises(ValueError):
        next_button([5, -1], None)


def test_next_button_always_gives_a_seat_that_can_start_a_hand():
    stacks = [100, 0, 50, 300]
    previous = None
    seen = []
    for _ in range(6):
        previous = next_button(stacks, previous)
        TableHand(stacks, previous)
        seen.append(previous)
    assert seen == [0, 2, 3, 0, 2, 3]


# ---- random play ----


def random_stacks(rng: random.Random) -> list[int]:
    while True:
        n = rng.randint(2, MAX_SEATS)
        stacks = [
            rng.choice([0, 0, rng.randint(1, 60), rng.randint(40, 300), rng.randint(100, 3000)])
            for _ in range(n)
        ]
        if sum(1 for s in stacks if s > 0) >= 2:
            return stacks


def play_random_hand(rng: random.Random) -> TableHand:
    stacks = random_stacks(rng)
    blinds = rng.choice([(50, 100), (25, 50), (1, 2), (10, 10)])
    previous = rng.choice([None, *[s for s in range(len(stacks))]])
    button = next_button(stacks, previous)
    cards = list(FULL_DECK)
    rng.shuffle(cards)
    hand = TableHand(stacks, button, small_blind=blinds[0], big_blind=blinds[1], deck=cards)
    total = sum(stacks)
    steps = 0
    while not hand.is_complete:
        steps += 1
        assert steps < 400, "the hand does not terminate"
        assert sum(hand.stacks) + sum(hand.total_in) == total
        assert hand.actor is not None
        assert all(s >= 0 for s in hand.stacks)
        seat = hand.actor
        assert hand.dealt[seat] and not hand.folded[seat] and hand.stacks[seat] > 0
        legal = hand.legal_actions()
        assert legal is not None
        assert (hand.committed[seat] == max(hand.committed)) == legal.can_check
        assert 0 <= legal.call_amount <= hand.stacks[seat]

        # Wrong seats and out-of-range amounts are always refused without changing anything.
        if rng.random() < 0.2:
            before = snapshot(hand)
            other = (seat + 1) % len(stacks)
            with pytest.raises(IllegalAction):
                hand.act(other, "fold")
            if legal.aggression is None:
                with pytest.raises(IllegalAction):
                    hand.act(seat, "raise", hand.committed[seat] + hand.stacks[seat] + 1)
                with pytest.raises(IllegalAction):
                    hand.act(seat, "bet", 1)
            else:
                with pytest.raises(IllegalAction):
                    hand.act(seat, legal.aggression, legal.max_to + 1)
                with pytest.raises(IllegalAction):
                    hand.act(seat, legal.aggression, legal.min_to - 1)
            with pytest.raises(IllegalAction):
                hand.act(seat, "check" if not legal.can_check else "call")
            assert snapshot(hand) == before

        roll = rng.random()
        if legal.aggression is not None and roll < 0.35:
            style = rng.random()
            if style < 0.25:
                to = legal.max_to
            elif style < 0.5:
                to = legal.min_to
            else:
                to = rng.randint(legal.min_to, legal.max_to)
            assert legal.min_to <= to <= legal.max_to
            assert legal.aggression in legal.types
            action = legal.aggression
        else:
            to = None
            if roll < 0.5:
                action = ActionType.FOLD
            else:
                action = ActionType.CHECK if legal.can_check else ActionType.CALL
            if rng.random() < 0.05:
                action = hand.default_action()
            assert action in legal.types
        sequence = hand.sequence
        hand.act(seat, action, to, sequence=sequence)
        assert hand.sequence == sequence + 1

    result = hand.result
    assert result is not None
    assert sum(hand.stacks) == total
    assert all(s >= 0 for s in hand.stacks)
    assert all(p >= 0 for p in result.payouts)
    assert sum(result.payouts) == sum(hand.total_in)
    assert sum(p.amount for p in result.pots) == sum(hand.total_in)
    assert hand.pot == 0
    assert hand.actor is None and hand.legal_actions() is None
    for seat in range(len(stacks)):
        if not hand.dealt[seat] or hand.folded[seat]:
            assert result.payouts[seat] == 0
        assert hand.stacks[seat] >= 0
        # Nobody ends with more chips than the table has, or less than they kept behind.
        assert hand.total_in[seat] <= stacks[seat]
    for pot in result.pots:
        assert pot.amount > 0
        assert pot.winners
        assert all(hand.dealt[w] and not hand.folded[w] for w in pot.winners)
    if result.showdown:
        assert len(hand.board) == 5
        for seat in range(len(stacks)):
            shown = hand.dealt[seat] and not hand.folded[seat]
            assert (result.hand_names[seat] is not None) == shown
    else:
        assert result.hand_names == (None,) * len(stacks)
        assert len(result.pots) == 1 and len(result.pots[0].winners) == 1
    json.dumps(hand.view(0))
    return hand


def test_random_play_conserves_chips_and_always_terminates():
    rng = random.Random(20240607)
    showdowns = folds = side_pots = 0
    for _ in range(4000):
        hand = play_random_hand(rng)
        showdowns += hand.result.showdown
        folds += not hand.result.showdown
        side_pots += len(hand.result.pots) > 1
    # The random mix should exercise every kind of ending.
    assert showdowns > 400
    assert folds > 400
    assert side_pots > 100


def test_random_play_never_leaks_cards_through_views():
    rng = random.Random(77)
    for _ in range(300):
        stacks = random_stacks(rng)
        cards = list(FULL_DECK)
        rng.shuffle(cards)
        hand = TableHand(stacks, next_button(stacks, None), deck=cards)
        while True:
            for seat in range(len(stacks)):
                view = hand.view(seat)
                for player in view["players"]:
                    if player["hole"] is None:
                        continue
                    if player["seat"] == seat:
                        continue
                    assert hand.is_complete and hand.result.showdown
                    assert not player["folded"]
            if hand.is_complete:
                break
            legal = hand.legal_actions()
            action = (
                hand.default_action()
                if rng.random() < 0.5
                else (ActionType.CHECK if legal.can_check else ActionType.CALL)
            )
            hand.act(hand.actor, action)
