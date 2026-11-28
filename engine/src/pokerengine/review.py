"""Look back at a finished hand: your equity at each stage, and the price of each call.

Like the computer opponent, this module is given only one player's views, and it never reads
the other player's cards, even when they were shown at the end. Judging a decision with cards
the player could not see would teach the wrong lesson.

The unknown hand has to be assumed, so every stage is worked out twice: against any two
cards, and against a fixed set of strong starting hands. A bet usually means more than a
random hand, and the gap between the two numbers shows how much that assumption matters.

When there was a bet to call, the *price* is the share of the final pot the call pays for.
Comparing equity with the price answers a narrow question: would calling break even if no
more chips went in? It ignores later betting and the chance to raise, so it is not a verdict
on the best move.
"""

from __future__ import annotations

from collections.abc import Sequence
from itertools import combinations

from .cards import FULL_DECK, parse_card
from .equity import equity
from .ranges import parse_range, range_percent

STRONG_RANGE = "55+, A8s+, ATo+, KTs+, KQo, QTs+, JTs"
STRONG_RANGE_PERCENT = range_percent(parse_range(STRONG_RANGE))

# Equity this close to the price is not worth calling either way. It is also comfortably more
# than the simulation error, which is under 0.4 points at the default iteration count.
CLOSE_MARGIN = 0.015

_ANY_TWO = [(a, b) for a, b in combinations(FULL_DECK, 2)]
_BOARD_SIZE = {"preflop": 0, "flop": 3, "turn": 4, "river": 5}
_BLINDS = ("small_blind", "big_blind")


def call_price(view: dict) -> tuple[int, float | None]:
    """(chips needed to call, share of the final pot they pay for) at a decision.

    ``view`` is the player's view just before acting. The price is ``None`` when there was
    nothing to call. Chips the caller cannot match are left out of the pot, because they go
    back to the bettor.
    """
    seat = view["seat"]
    call = view["legal"]["call_amount"]
    if call == 0:
        return 0, None
    mine, theirs = view["committed"][seat], view["committed"][1 - seat]
    unmatched = max(0, theirs - (mine + call))
    return call, call / (view["pot"] - unmatched + call)


def judge(equities: Sequence[float], price: float) -> str:
    """How the equities compare with the price: above, below, close or depends."""
    if all(e >= price + CLOSE_MARGIN for e in equities):
        return "above"
    if all(e <= price - CLOSE_MARGIN for e in equities):
        return "below"
    if all(abs(e - price) < CLOSE_MARGIN for e in equities):
        return "close"
    return "depends"


def review_hand(
    final_view: dict,
    decision_views: Sequence[dict],
    *,
    iterations: int = 20_000,
) -> dict:
    """Review a finished hand from one seat.

    ``final_view`` is that seat's view after the hand ended. ``decision_views`` are its views
    just before each of its own actions, in order. The same hand always gives the same
    numbers.
    """
    if final_view["result"] is None:
        raise ValueError("only a finished hand can be reviewed")
    seat = final_view["seat"]
    actions = [e for e in final_view["events"] if e["seat"] == seat and e["action"] not in _BLINDS]
    if len(actions) != len(decision_views):
        raise ValueError("there must be one decision view for each of the player's actions")

    hole = [parse_card(c) for c in final_view["hole"]]
    board = [parse_card(c) for c in final_view["board"]]
    stages = []
    for street, size in _BOARD_SIZE.items():
        if len(board) < size:
            break

        def share(opponent, cards=board[:size]) -> float:
            return equity(
                [hole, opponent],
                board=cards,
                # Count every case on the turn and river; sample the earlier, larger streets.
                method="auto",
                exact_limit=100_000,
                iterations=iterations,
                seed=0,
            ).equity[0]

        against_any = share(_ANY_TWO)
        against_strong = share(STRONG_RANGE)
        decisions = []
        for event, before in zip(actions, decision_views, strict=True):
            if event["street"] != street:
                continue
            call, price = call_price(before)
            decisions.append(
                {
                    "action": event["action"],
                    "amount": event["amount"],
                    "to": event["to"],
                    "call_amount": call,
                    "price": price,
                    "verdict": None
                    if price is None
                    else judge((against_any, against_strong), price),
                }
            )
        stages.append(
            {
                "street": street,
                "board": final_view["board"][:size],
                "equity_any": against_any,
                "equity_strong": against_strong,
                "decisions": decisions,
            }
        )
    return {
        "hole": list(final_view["hole"]),
        "strong_range": STRONG_RANGE,
        "strong_range_percent": STRONG_RANGE_PERCENT,
        "stages": stages,
    }
