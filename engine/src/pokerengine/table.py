"""No-Limit Texas Hold'em for two to four seats, with side pots (play money only).

This is the multi-player counterpart of :mod:`pokerengine.game`, which stays heads-up only.
Like that module it is pure game state: no network, storage or user interface. A server owns a
:class:`TableHand`, applies player actions to it and sends each player ``hand.view(seat)``,
which never includes cards that player is not allowed to see.

Chips are whole numbers. Bet and raise amounts are "to" amounts: the total a seat has put in on
the current street after the action, so "raise to 300" is unambiguous.

Rules used here:

* A seat with no chips is not dealt in. It is skipped for the button, the blinds and the
  order of play. At least two seats must be dealt.
* With two dealt seats the button posts the small blind, acts first before the flop and last
  after it. With three or four, the small blind is the next dealt seat after the button, the
  big blind the next after that, and the seat after the big blind acts first before the flop.
  After the flop the first live seat after the button acts first. A live seat is one that is
  dealt in, has not folded and is not all-in. A blind a seat cannot afford is posted for
  what it has.
* A bet or raise must add at least as much as the previous full bet or raise (at least one
  big blind), unless it is an all-in for less. Going all-in is always allowed and is not
  capped at the other stacks. An all-in that adds less than a full raise does not reopen the
  betting: a seat that already acted can then only call or fold, unless the short raises
  since its last action add up to a full raise.
* Chips nobody can match (the top commitment above the second highest) go back to their
  owner when the street closes or the hand ends. When at most one seat can still act and the
  bets are matched, the rest of the board is dealt without further actions.
* At a showdown the chips are split into pots in layers, one layer for each distinct total a
  seat put in. Chips from folded seats stay in the pots they reached but those seats cannot
  win them. Each pot goes to the best hand among the seats still in it; when a pot splits,
  the odd chips go one at a time to the winners in seat order starting after the button.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from .cards import card_str, check_no_duplicates
from .evaluator import evaluate, hand_category
from .game import (
    ActionType,
    Event,
    IllegalAction,
    LegalActions,
    StaleAction,
    Street,
    shuffled_deck,
)

__all__ = [
    "MAX_SEATS",
    "PotResult",
    "TableHand",
    "TableResult",
    "next_button",
]

MAX_SEATS = 4

_BOARD_SIZE = {Street.PREFLOP: 0, Street.FLOP: 3, Street.TURN: 4, Street.RIVER: 5}
_NEXT_STREET = {Street.PREFLOP: Street.FLOP, Street.FLOP: Street.TURN, Street.TURN: Street.RIVER}


@dataclass(frozen=True)
class PotResult:
    amount: int
    winners: tuple[int, ...]  # more than one seat means a split pot


@dataclass(frozen=True)
class TableResult:
    pots: tuple[PotResult, ...]  # main pot first, then side pots
    payouts: tuple[int, ...]  # chips won per seat (not net of what the seat put in)
    showdown: bool
    hand_names: tuple[str | None, ...]  # only set for seats that showed down


class TableHand:
    """One hand of No-Limit Hold'em with two to four dealt seats.

    ``stacks`` has one entry per seat (an empty seat has 0). ``deck`` fixes the card order for
    tests and replays: two cards to each dealt seat in seat order, then five board cards (no
    burn cards). Never accept it from a player.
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
        if not 2 <= len(stacks) <= MAX_SEATS:
            raise ValueError(f"stacks must have 2 to {MAX_SEATS} seats")
        if any(not _is_chips(s) or s < 0 for s in stacks):
            raise ValueError("stacks must be whole numbers, 0 or more")
        dealt = [s > 0 for s in stacks]
        if sum(dealt) < 2:
            raise ValueError("at least two seats need chips")
        if not _is_chips(button) or not 0 <= button < len(stacks) or not dealt[button]:
            raise ValueError("button must be a seat that has chips")
        if not (_is_chips(small_blind) and _is_chips(big_blind) and 0 < small_blind <= big_blind):
            raise ValueError("blinds must be whole numbers with 0 < small_blind <= big_blind")
        cards = shuffled_deck() if deck is None else list(deck)
        needed = 2 * sum(dealt) + 5
        if len(cards) < needed:
            raise ValueError(f"deck needs at least {needed} cards")
        check_no_duplicates(cards)

        n = len(stacks)
        self.n = n
        self.button = button
        self.small_blind = small_blind
        self.big_blind = big_blind
        self.stacks = list(stacks)
        self.dealt = dealt
        self._deck = cards
        self._holes: list[tuple[int, int] | None] = [None] * n
        position = 0
        for seat in range(n):
            if dealt[seat]:
                self._holes[seat] = (cards[position], cards[position + 1])
                position += 2
        self._board_cards = cards[position : position + 5]

        self.board: list[int] = []
        self.street = Street.PREFLOP
        self.committed = [0] * n  # chips put in on this street
        self.total_in = [0] * n  # chips put in during the whole hand
        self.folded = [False] * n
        self.actor: int | None = None
        self.result: TableResult | None = None
        self.events: list[Event] = []
        self.sequence = 0  # number of player actions applied so far
        self._all_in = [False] * n
        self._acted = [False] * n  # acted since the last full bet or raise
        self._last_raise = big_blind

        if sum(dealt) == 2:
            small, big = button, self._next_dealt(button)
        else:
            small = self._next_dealt(button)
            big = self._next_dealt(small)
        self._post(small, small_blind, "small_blind")
        self._post(big, big_blind, "big_blind")
        self._advance(start=self._next_dealt(big))

    # ---- queries ----

    @property
    def pot(self) -> int:
        return 0 if self.result else sum(self.total_in)

    @property
    def is_complete(self) -> bool:
        return self.result is not None

    def hole_cards(self, seat: int) -> tuple[int, int]:
        """A seat's private cards. For server-side use only."""
        self._check_seat(seat)
        cards = self._holes[seat]
        if cards is None:
            raise ValueError("that seat was not dealt in")
        return cards

    def legal_actions(self) -> LegalActions | None:
        """Options for ``self.actor``, or ``None`` when the hand is over."""
        seat = self.actor
        if seat is None:
            return None
        current = max(self.committed)
        to_call = current - self.committed[seat]
        call_amount = min(to_call, self.stacks[seat])
        can_check = to_call == 0
        cap = self.committed[seat] + self.stacks[seat]
        # Raising is pointless when nobody else can still act, and a seat that already acted
        # may only raise again if the betting was reopened (a full raise, or short raises that
        # add up to one).
        reopened = not self._acted[seat] or to_call >= self._last_raise
        others_can_act = any(self._is_live(o) for o in range(self.n) if o != seat)
        if cap <= current or not reopened or not others_can_act:
            return LegalActions(can_check, call_amount, None)
        kind = ActionType.BET if current == 0 else ActionType.RAISE
        min_to = min(current + self._last_raise, cap)
        return LegalActions(can_check, call_amount, kind, min_to, cap)

    def default_action(self) -> ActionType:
        """What to do for a seat that ran out of time: check if that is free, else fold."""
        legal = self.legal_actions()
        if legal is None:
            raise IllegalAction("the hand is over")
        return ActionType.CHECK if legal.can_check else ActionType.FOLD

    def view(self, seat: int) -> dict:
        """Everything ``seat`` may see, as plain JSON-friendly data."""
        self._check_seat(seat)
        showdown = self.result is not None and self.result.showdown
        legal = self.legal_actions() if self.actor == seat else None
        players = []
        for s in range(self.n):
            cards = self._holes[s]
            visible = cards is not None and (s == seat or (showdown and not self.folded[s]))
            players.append(
                {
                    "seat": s,
                    "dealt": self.dealt[s],
                    "stack": self.stacks[s],
                    "committed": self.committed[s],
                    "total_in": self.total_in[s],
                    "folded": self.folded[s],
                    "all_in": self._all_in[s] and not self.folded[s],
                    "hole": [card_str(c) for c in cards] if visible and cards else None,
                }
            )
        own = self._holes[seat]
        return {
            "seat": seat,
            "button": self.button,
            "small_blind": self.small_blind,
            "big_blind": self.big_blind,
            "street": self.street.value,
            "board": [card_str(c) for c in self.board],
            "hole": [card_str(c) for c in own] if own else [],
            "players": players,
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
                "pots": [
                    {"amount": p.amount, "winners": list(p.winners)} for p in self.result.pots
                ],
                "payouts": list(self.result.payouts),
                "showdown": self.result.showdown,
                "hand_names": list(self.result.hand_names),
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
        if not _is_chips(seat) or seat != self.actor:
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
        added = 0
        if action is ActionType.FOLD:
            self.folded[seat] = True
        elif aggressive:
            assert to is not None
            increase = to - max(self.committed)
            added = to - self.committed[seat]
            self._put_in(seat, added)
            if increase >= self._last_raise:
                # A full bet or raise: everyone else gets to respond again, raise included.
                self._last_raise = increase
                for other in range(self.n):
                    self._acted[other] = False
        elif action is ActionType.CALL:
            added = legal.call_amount
            self._put_in(seat, added)
        self._acted[seat] = True
        self.events.append(Event(self.street, seat, action.value, added, self.committed[seat]))

        if sum(self._in_hand(s) for s in range(self.n)) == 1:
            self._finish_by_fold()
        else:
            self._advance(start=(seat + 1) % self.n)

    # ---- internals ----

    def _check_seat(self, seat: int) -> None:
        if not _is_chips(seat) or not 0 <= seat < self.n:
            raise ValueError(f"seat must be from 0 to {self.n - 1}")

    def _next_dealt(self, seat: int) -> int:
        for step in range(1, self.n + 1):
            candidate = (seat + step) % self.n
            if self.dealt[candidate]:
                return candidate
        raise AssertionError("no dealt seat")  # pragma: no cover

    def _in_hand(self, seat: int) -> bool:
        return self.dealt[seat] and not self.folded[seat]

    def _is_live(self, seat: int) -> bool:
        return self._in_hand(seat) and not self._all_in[seat]

    def _put_in(self, seat: int, amount: int) -> None:
        assert 0 <= amount <= self.stacks[seat]
        self.stacks[seat] -= amount
        self.committed[seat] += amount
        self.total_in[seat] += amount
        if self.stacks[seat] == 0:
            self._all_in[seat] = True

    def _post(self, seat: int, blind: int, name: str) -> None:
        amount = min(blind, self.stacks[seat])
        self._put_in(seat, amount)
        self.events.append(Event(self.street, seat, name, amount, self.committed[seat]))

    def _must_act(self, seat: int) -> bool:
        if not self._is_live(seat):
            return False
        if self.committed[seat] < max(self.committed):
            return True
        # Matched already, but the seat has not had its turn since the betting last opened,
        # and there is somebody left to bet against.
        return not self._acted[seat] and any(self._is_live(o) for o in range(self.n) if o != seat)

    def _advance(self, start: int) -> None:
        """Pass the turn, or close the street and deal until someone must act."""
        while True:
            for step in range(self.n):
                seat = (start + step) % self.n
                if self._must_act(seat):
                    self.actor = seat
                    return
            self._return_uncalled()
            if self.street is Street.RIVER:
                self._showdown()
                return
            self.street = _NEXT_STREET[self.street]
            self.board = self._board_cards[: _BOARD_SIZE[self.street]]
            self.committed = [0] * self.n
            self._acted = [False] * self.n
            self._last_raise = self.big_blind
            start = (self.button + 1) % self.n

    def _return_uncalled(self) -> None:
        top = max(self.committed)
        holders = [s for s in range(self.n) if self.committed[s] == top]
        if top == 0 or len(holders) != 1:
            return
        seat = holders[0]
        second = max(c for s, c in enumerate(self.committed) if s != seat)
        extra = top - second
        self.stacks[seat] += extra
        self.committed[seat] -= extra
        self.total_in[seat] -= extra

    def _finish_by_fold(self) -> None:
        self._return_uncalled()
        winner = next(s for s in range(self.n) if self._in_hand(s))
        pot = sum(self.total_in)
        payouts = [0] * self.n
        payouts[winner] = pot
        self._finish(
            TableResult((PotResult(pot, (winner,)),), tuple(payouts), False, (None,) * self.n)
        )

    def _showdown(self) -> None:
        contenders = [s for s in range(self.n) if self._in_hand(s)]
        ranks: dict[int, int] = {}
        for s in contenders:
            hole = self._holes[s]
            assert hole is not None
            ranks[s] = evaluate([*hole, *self.board])
        names = tuple(hand_category(ranks[s]) if s in ranks else None for s in range(self.n))

        payouts = [0] * self.n
        pots = []
        for amount, eligible in self._layers():
            best = max(ranks[s] for s in eligible)
            winners = tuple(s for s in eligible if ranks[s] == best)
            share, odd = divmod(amount, len(winners))
            # Odd chips go to the winners in seat order starting after the button.
            by_position = sorted(winners, key=lambda s: (s - self.button - 1) % self.n)
            for index, s in enumerate(by_position):
                payouts[s] += share + (1 if index < odd else 0)
            pots.append(PotResult(amount, winners))
        self._finish(TableResult(tuple(pots), tuple(payouts), True, names))

    def _layers(self) -> list[tuple[int, list[int]]]:
        """Pots from the lowest total up: (chips, seats that can win it), merging equal ones."""
        layers: list[tuple[int, list[int]]] = []
        previous = 0
        for level in sorted({t for t in self.total_in if t > 0}):
            amount = sum(min(t, level) - min(t, previous) for t in self.total_in)
            eligible = [s for s in range(self.n) if self._in_hand(s) and self.total_in[s] >= level]
            previous = level
            if not eligible:
                # Only folded seats reached this far: their chips join the pot below.
                assert layers, "a pot nobody can win"
                layers[-1] = (layers[-1][0] + amount, layers[-1][1])
            elif layers and layers[-1][1] == eligible:
                layers[-1] = (layers[-1][0] + amount, eligible)
            else:
                layers.append((amount, eligible))
        return layers

    def _finish(self, result: TableResult) -> None:
        assert all(p >= 0 for p in result.payouts), "payouts cannot be negative"
        assert sum(result.payouts) == sum(self.total_in), "chips must be conserved"
        assert sum(p.amount for p in result.pots) == sum(self.total_in)
        for seat in range(self.n):
            self.stacks[seat] += result.payouts[seat]
        self.committed = [0] * self.n
        self.actor = None
        self.street = Street.COMPLETE
        self.result = result


def next_button(stacks: Sequence[int], previous: int | None) -> int:
    """The next seat clockwise from ``previous`` that has chips (the lowest such seat if None)."""
    if not 2 <= len(stacks) <= MAX_SEATS or any(not _is_chips(s) or s < 0 for s in stacks):
        raise ValueError(f"stacks must be 2 to {MAX_SEATS} whole numbers, 0 or more")
    n = len(stacks)
    if previous is None:
        start = -1
    elif _is_chips(previous) and 0 <= previous < n:
        start = previous
    else:
        raise ValueError(f"previous must be None or a seat from 0 to {n - 1}")
    for step in range(1, n + 1):
        seat = (start + step) % n
        if stacks[seat] > 0:
            return seat
    raise ValueError("no seat has chips")


def _is_chips(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)
