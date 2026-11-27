"""A rule-based computer opponent. It is a practice partner, not an optimal player.

The bot is given only its own player view (``Hand.view`` or ``Match.view``), the same data a
person in that seat receives, so it has no way to see the other player's cards.

How it decides:

1. Estimate its equity against a random hand by simulation.
2. Lower that estimate when facing a bet, because people who bet tend to hold better than
   random cards. The size of this penalty is a hand-picked rule of thumb.
3. Bet or raise with strong hands (and now and then as a bluff), call when the estimate
   beats the pot odds, and otherwise check or fold.

It does not model the opponent, remember earlier hands or plan later streets.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from itertools import combinations

from .cards import FULL_DECK, parse_card
from .equity import equity
from .game import ActionType

_ANY_TWO = [(a, b) for a, b in combinations(FULL_DECK, 2)]


@dataclass(frozen=True)
class Style:
    name: str
    value_threshold: float  # strength needed to bet or raise for value
    value_frequency: float  # how often it does so with such a hand
    bluff_frequency: float  # how often it bets a weaker hand when not facing a bet
    call_margin: float  # extra strength wanted on top of the pot odds
    pressure: float  # penalty for facing a pot-sized bet or larger
    bet_size: float  # bet or raise size as a fraction of the pot


CAUTIOUS = Style("cautious", 0.72, 0.70, 0.04, 0.05, 0.18, 0.5)
BALANCED = Style("balanced", 0.65, 0.80, 0.12, 0.00, 0.14, 0.66)
AGGRESSIVE = Style("aggressive", 0.58, 0.90, 0.25, -0.04, 0.10, 0.9)
STYLES = {s.name: s for s in (CAUTIOUS, BALANCED, AGGRESSIVE)}


@dataclass(frozen=True)
class Decision:
    action: ActionType
    to: int | None = None


def estimate_equity(view: dict, rng: random.Random, iterations: int) -> float:
    """Equity of the viewer's cards against one random hand."""
    hole = [parse_card(c) for c in view["hole"]]
    board = [parse_card(c) for c in view["board"]]
    result = equity(
        [hole, _ANY_TWO],
        board=board,
        method="montecarlo",
        iterations=iterations,
        seed=rng.getrandbits(32),
    )
    return result.equity[0]


def choose_action(
    view: dict,
    style: Style = BALANCED,
    *,
    rng: random.Random | None = None,
    iterations: int = 3000,
) -> Decision:
    """Pick a legal action for the seat that ``view`` belongs to. It must be its turn."""
    legal = view["legal"]
    if legal is None:
        raise ValueError("it is not this seat's turn")
    rng = rng or random.Random()
    allowed = {ActionType(a) for a in legal["actions"]}
    call = legal["call_amount"]
    pot = view["pot"]

    strength = estimate_equity(view, rng, iterations)
    # Preflop the small blind "faces a bet" of half a blind, which says nothing about the
    # opponent's cards, so only chips above the big blind count as pressure.
    pressure_chips = call
    if view["street"] == "preflop":
        raised_by = max(view["committed"]) - view["big_blind"]
        pressure_chips = min(call, max(0, raised_by))
    if pressure_chips:
        strength -= style.pressure * min(1.0, pressure_chips / max(1, pot - call))

    aggression = next((a for a in (ActionType.BET, ActionType.RAISE) if a in allowed), None)
    if aggression is not None:
        value = strength >= style.value_threshold and rng.random() < style.value_frequency
        bluff = call == 0 and rng.random() < style.bluff_frequency
        if value or bluff:
            size = round(style.bet_size * (pot + call))
            to = max(view["committed"]) + size
            return Decision(aggression, min(max(to, legal["min_to"]), legal["max_to"]))

    if ActionType.CHECK in allowed:
        return Decision(ActionType.CHECK)
    pot_odds = call / (pot + call)
    if strength >= pot_odds + style.call_margin:
        return Decision(ActionType.CALL)
    return Decision(ActionType.FOLD)
