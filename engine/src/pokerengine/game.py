"""Heads-up No-Limit Texas Hold'em rules (play money only).

This module is pure game state: no network, storage or user interface. A server owns a
:class:`Hand`, applies player actions to it and sends each player ``hand.view(seat)``, which
never includes cards that player is not allowed to see.

Chips are whole numbers. Bet and raise amounts are "to" amounts: the total a player has put
in on the current street after the action, so "raise to 300" is unambiguous.

Two-player rules used here:

* The button posts the small blind, acts first before the flop and last after it.
* A bet or raise must add at least as much as the previous full bet or raise (at least one
  big blind), unless it is an all-in for less.
* Bets are capped at the effective stack (the most the opponent can match). So once a player
  is all-in the other can only call or fold, and the short all-in "does it reopen the
  betting?" question, which matters with three or more players, cannot arise here.
* Chips the opponent cannot match are returned. With two players that means no side pots,
  and a split pot always divides evenly.
"""

from __future__ import annotations

import secrets
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from .cards import FULL_DECK, card_str, check_no_duplicates
from .evaluator import evaluate, hand_category

SEATS = (0, 1)


class IllegalAction(ValueError):
    """The action is not allowed now. The hand is left unchanged."""


class StaleAction(IllegalAction):
    """The action was chosen for an earlier state, such as a double tap or a retried request."""


class Street(StrEnum):
    PREFLOP = "preflop"
    FLOP = "flop"
    TURN = "turn"
    RIVER = "river"
    COMPLETE = "complete"


class ActionType(StrEnum):
    FOLD = "fold"
    CHECK = "check"
    CALL = "call"
    BET = "bet"
    RAISE = "raise"


_BOARD_SIZE = {Street.PREFLOP: 0, Street.FLOP: 3, Street.TURN: 4, Street.RIVER: 5}
_NEXT_STREET = {Street.PREFLOP: Street.FLOP, Street.FLOP: Street.TURN, Street.TURN: Street.RIVER}


@dataclass(frozen=True)
class LegalActions:
    """What the player to act may do. ``min_to``/``max_to`` apply to ``aggression``."""

    can_check: bool
    call_amount: int  # extra chips needed to call; 0 when there is nothing to call
    aggression: ActionType | None  # BET, RAISE or None
    min_to: int = 0
    max_to: int = 0

    @property
    def types(self) -> tuple[ActionType, ...]:
        out = [ActionType.FOLD, ActionType.CHECK if self.can_check else ActionType.CALL]
        if self.aggression is not None:
            out.append(self.aggression)
        return tuple(out)


@dataclass(frozen=True)
class Event:
    street: Street
    seat: int
    action: str  # an ActionType value, or "small_blind" / "big_blind"
    amount: int  # chips added to the pot by this event
    to: int  # the seat's total for the street afterwards


@dataclass(frozen=True)
class Result:
    winners: tuple[int, ...]  # two seats means a split pot
    pot: int
    payouts: tuple[int, int]
    showdown: bool
    hand_names: tuple[str, str] | None  # only set at showdown


def shuffled_deck() -> list[int]:
    """A deck shuffled with the operating system's secure random generator."""
    cards = list(FULL_DECK)
    secrets.SystemRandom().shuffle(cards)
    return cards


class Hand:
    """One hand of heads-up No-Limit Hold'em.

    ``deck`` fixes the card order for tests and replays: the first two cards go to seat 0,
    the next two to seat 1, then five board cards (no burn cards). Never accept it from a
    player.
    """

    def __init__(
        self,
        stacks: Sequence[int],
        button: int,
        *,
        small_blind: int = 50,
        big_blind: int = 100,
        deck: Sequence[int] | None = None,
    ) -> None:
        if len(stacks) != 2 or any(not _is_chips(s) or s <= 0 for s in stacks):
            raise ValueError("stacks must be two positive whole numbers")
        if button not in SEATS:
            raise ValueError("button must be seat 0 or 1")
        if not (_is_chips(small_blind) and _is_chips(big_blind) and 0 < small_blind <= big_blind):
            raise ValueError("blinds must be whole numbers with 0 < small_blind <= big_blind")
        cards = shuffled_deck() if deck is None else list(deck)
        if len(cards) < 9:
            raise ValueError("deck needs at least 9 cards")
        check_no_duplicates(cards)

        self.button = button
        self.small_blind = small_blind
        self.big_blind = big_blind
        self.stacks = list(stacks)
        self._deck = cards
        self._holes = (tuple(cards[0:2]), tuple(cards[2:4]))
        self.board: list[int] = []
        self.street = Street.PREFLOP
        self.committed = [0, 0]  # chips put in on this street
        self.total_in = [0, 0]  # chips put in during the whole hand
        self.actor: int | None = None
        self.result: Result | None = None
        self.events: list[Event] = []
        self.sequence = 0  # number of player actions applied so far
        self._acted = [False, False]
        self._last_raise = big_blind

        self._post(button, small_blind, "small_blind")
        self._post(1 - button, big_blind, "big_blind")
        self._advance(first=button)

    # ---- queries ----

    @property
    def pot(self) -> int:
        return 0 if self.result else sum(self.total_in)

    @property
    def is_complete(self) -> bool:
        return self.result is not None

    def hole_cards(self, seat: int) -> tuple[int, int]:
        """A seat's private cards. For server-side use, such as a computer opponent."""
        _check_seat(seat)
        return self._holes[seat]

    def legal_actions(self) -> LegalActions | None:
        """Options for ``self.actor``, or ``None`` when the hand is over."""
        seat = self.actor
        if seat is None:
            return None
        other = 1 - seat
        to_call = max(0, self.committed[other] - self.committed[seat])
        call_amount = min(to_call, self.stacks[seat])
        current = max(self.committed)
        # The most this seat can usefully put in: limited by both stacks.
        cap = min(
            self.committed[seat] + self.stacks[seat],
            self.committed[other] + self.stacks[other],
        )
        if cap <= current:
            return LegalActions(to_call == 0, call_amount, None)
        kind = ActionType.BET if current == 0 else ActionType.RAISE
        min_to = min(current + self._last_raise, cap)
        return LegalActions(to_call == 0, call_amount, kind, min_to, cap)

    def view(self, seat: int) -> dict:
        """Everything ``seat`` may see, as plain JSON-friendly data."""
        _check_seat(seat)
        other = 1 - seat
        reveal = self.result is not None and self.result.showdown
        legal = self.legal_actions() if self.actor == seat else None
        return {
            "seat": seat,
            "button": self.button,
            "small_blind": self.small_blind,
            "big_blind": self.big_blind,
            "street": self.street.value,
            "board": [card_str(c) for c in self.board],
            "hole": [card_str(c) for c in self._holes[seat]],
            "opponent_hole": [card_str(c) for c in self._holes[other]] if reveal else None,
            "stacks": list(self.stacks),
            "committed": list(self.committed),
            "pot": self.pot,
            "actor": self.actor,
            "sequence": self.sequence,
            "legal": None
            if legal is None
            else {
                "actions": [a.value for a in legal.types],
                "call_amount": legal.call_amount,
                "min_to": legal.min_to,
                "max_to": legal.max_to,
            },
            "events": [
                {
                    "street": e.street.value,
                    "seat": e.seat,
                    "action": e.action,
                    "amount": e.amount,
                    "to": e.to,
                }
                for e in self.events
            ],
            "result": None
            if self.result is None
            else {
                "winners": list(self.result.winners),
                "pot": self.result.pot,
                "payouts": list(self.result.payouts),
                "showdown": self.result.showdown,
                "hand_names": list(self.result.hand_names) if self.result.hand_names else None,
            },
        }

    # ---- actions ----

    def act(
        self,
        seat: int,
        action: ActionType | str,
        to: int | None = None,
        *,
        sequence: int | None = None,
    ) -> None:
        """Apply one action. Pass the ``sequence`` the player saw to reject repeats."""
        if sequence is not None and sequence != self.sequence:
            raise StaleAction(f"action was for step {sequence}, the hand is at {self.sequence}")
        legal = self.legal_actions()
        if legal is None:
            raise IllegalAction("the hand is over")
        if seat != self.actor:
            raise IllegalAction("it is not this seat's turn")
        try:
            action = ActionType(action)
        except ValueError:
            raise IllegalAction(f"unknown action: {action!r}") from None
        if action not in legal.types:
            raise IllegalAction(f"{action.value} is not allowed now")
        aggressive = action in (ActionType.BET, ActionType.RAISE)
        if aggressive:
            if to is None or not _is_chips(to):
                raise IllegalAction(f"{action.value} needs a whole-number 'to' amount")
            if not legal.min_to <= to <= legal.max_to:
                raise IllegalAction(f"'to' must be from {legal.min_to} to {legal.max_to}")
        elif to is not None:
            raise IllegalAction(f"{action.value} does not take an amount")

        # Everything is validated; only now change state.
        self.sequence += 1
        other = 1 - seat
        added = 0
        if aggressive:
            assert to is not None
            increase = to - max(self.committed)
            if increase >= self._last_raise:
                self._last_raise = increase
            added = to - self.committed[seat]
            self._put_in(seat, added)
            self._acted[other] = False
        elif action is ActionType.CALL:
            added = legal.call_amount
            self._put_in(seat, added)
        self._acted[seat] = True
        self.events.append(Event(self.street, seat, action.value, added, self.committed[seat]))

        if action is ActionType.FOLD:
            self._finish_by_fold(winner=other)
        else:
            self._advance(first=other)

    # ---- internals ----

    def _put_in(self, seat: int, amount: int) -> None:
        assert 0 <= amount <= self.stacks[seat]
        self.stacks[seat] -= amount
        self.committed[seat] += amount
        self.total_in[seat] += amount

    def _post(self, seat: int, blind: int, name: str) -> None:
        amount = min(blind, self.stacks[seat])
        self._put_in(seat, amount)
        self.events.append(Event(self.street, seat, name, amount, self.committed[seat]))

    def _must_act(self, seat: int) -> bool:
        other = 1 - seat
        if self.stacks[seat] == 0:
            return False
        if self.committed[seat] < self.committed[other]:
            return True
        return not self._acted[seat] and self.stacks[other] > 0

    def _advance(self, first: int) -> None:
        """Pass the turn, or close the street and deal until someone must act."""
        while True:
            for seat in (first, 1 - first):
                if self._must_act(seat):
                    self.actor = seat
                    return
            self._return_unmatched()
            if self.street is Street.RIVER:
                self._showdown()
                return
            self.street = _NEXT_STREET[self.street]
            self.board = self._deck[4 : 4 + _BOARD_SIZE[self.street]]
            self.committed = [0, 0]
            self._acted = [False, False]
            self._last_raise = self.big_blind
            first = 1 - self.button

    def _return_unmatched(self) -> None:
        high = 0 if self.committed[0] >= self.committed[1] else 1
        extra = self.committed[high] - self.committed[1 - high]
        if extra:
            self.stacks[high] += extra
            self.committed[high] -= extra
            self.total_in[high] -= extra

    def _finish_by_fold(self, winner: int) -> None:
        self._return_unmatched()
        payouts = [0, 0]
        payouts[winner] = sum(self.total_in)
        self._finish((winner,), payouts, showdown=False, names=None)

    def _showdown(self) -> None:
        ranks = [evaluate([*self._holes[s], *self.board]) for s in SEATS]
        names = (hand_category(ranks[0]), hand_category(ranks[1]))
        pot = sum(self.total_in)
        payouts = [0, 0]
        if ranks[0] == ranks[1]:
            winners: tuple[int, ...] = SEATS
            payouts = [pot // 2, pot // 2]
        else:
            winner = 0 if ranks[0] > ranks[1] else 1
            winners = (winner,)
            payouts[winner] = pot
        self._finish(winners, payouts, showdown=True, names=names)

    def _finish(
        self,
        winners: tuple[int, ...],
        payouts: list[int],
        *,
        showdown: bool,
        names: tuple[str, str] | None,
    ) -> None:
        pot = sum(self.total_in)
        assert sum(payouts) == pot, "chips must be conserved"
        for seat in SEATS:
            self.stacks[seat] += payouts[seat]
        self.committed = [0, 0]
        self.actor = None
        self.street = Street.COMPLETE
        self.result = Result(winners, pot, (payouts[0], payouts[1]), showdown, names)


class Match:
    """Hands played one after another until one seat has all the chips.

    Blinds stay fixed. The button moves to the other seat after every hand.
    """

    def __init__(
        self,
        starting_stack: int = 10_000,
        *,
        small_blind: int = 50,
        big_blind: int = 100,
        first_button: int = 0,
    ) -> None:
        if not _is_chips(starting_stack) or starting_stack <= 0:
            raise ValueError("starting_stack must be a positive whole number")
        _check_seat(first_button)
        if not (_is_chips(small_blind) and _is_chips(big_blind) and 0 < small_blind <= big_blind):
            raise ValueError("blinds must be whole numbers with 0 < small_blind <= big_blind")
        self.small_blind = small_blind
        self.big_blind = big_blind
        self.hand: Hand | None = None
        self.hand_number = 0
        self._stacks = [starting_stack, starting_stack]
        self._first_button = first_button

    @property
    def stacks(self) -> list[int]:
        """Chips behind each seat; chips already in a live pot are not included."""
        return list(self._stacks if self.hand is None else self.hand.stacks)

    @property
    def winner(self) -> int | None:
        """The seat holding every chip, or ``None`` while the match is still going."""
        if self.hand is None or not self.hand.is_complete:
            return None
        for seat in SEATS:
            if self.hand.stacks[1 - seat] == 0:
                return seat
        return None

    def start_hand(self, *, deck: Sequence[int] | None = None) -> Hand:
        """Deal the next hand. ``deck`` is for tests and replays only."""
        if self.hand is not None and not self.hand.is_complete:
            raise IllegalAction("the current hand is not over")
        if self.winner is not None:
            raise IllegalAction("the match is over")
        hand = Hand(
            self.stacks,
            (self._first_button + self.hand_number) % 2,
            small_blind=self.small_blind,
            big_blind=self.big_blind,
            deck=deck,
        )
        self.hand = hand
        self.hand_number += 1
        return hand

    def act(
        self,
        seat: int,
        action: ActionType | str,
        to: int | None = None,
        *,
        hand_number: int,
        sequence: int,
    ) -> None:
        """Apply an action to the current hand, rejecting repeats and late arrivals.

        ``sequence`` restarts at 0 each hand, so both numbers are required: without
        ``hand_number`` a delayed request could be applied to a later hand.
        """
        if self.hand is None:
            raise IllegalAction("no hand has been dealt")
        if hand_number != self.hand_number:
            raise StaleAction(f"action was for hand {hand_number}, now at {self.hand_number}")
        self.hand.act(seat, action, to, sequence=sequence)

    def view(self, seat: int) -> dict:
        """``Hand.view`` plus the match fields."""
        if self.hand is None:
            raise IllegalAction("no hand has been dealt")
        return {
            **self.hand.view(seat),
            "hand_number": self.hand_number,
            "match_winner": self.winner,
        }


def _is_chips(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _check_seat(seat: int) -> None:
    if seat not in SEATS:
        raise ValueError("seat must be 0 or 1")
