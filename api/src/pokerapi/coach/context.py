"""What the coach may know about one hand: the person's own view, never the computer's cards.

The model only ever sees text built here. Every view is passed through ``redact_view`` before
it is stored, so the computer's hole cards and hand name stay out of the prompt, the tools and
the answer, even after a showdown.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any


class LiveHandError(Exception):
    """The hand is still being played, so the coach must not look at it yet."""


@dataclass(frozen=True)
class HandContext:
    hand_number: int
    final_view: dict  # the person's view after the hand, already redacted
    decision_views: list[dict]  # the person's views before each of their actions, redacted


def redact_view(view: dict[str, Any]) -> dict[str, Any]:
    """A copy of a ``Match.view`` with everything about the other seat's cards removed.

    ``Match.view`` reveals the other seat's cards only at a showdown, under ``opponent_hole``,
    and names its hand under ``result.hand_names``. Both are cleared, so the model cannot see
    them even if a later change to the engine adds more fields.
    """
    red = copy.deepcopy(view)
    other = 1 - int(red["seat"])
    red["opponent_hole"] = None
    result = red.get("result")
    if result is not None and result.get("hand_names") is not None:
        names = list(result["hand_names"])
        names[other] = None
        result["hand_names"] = names
    return red


def build_context(
    hand_number: int, final_view: dict[str, Any], decision_views: list[dict[str, Any]]
) -> HandContext:
    """Context for a finished hand. Raises ``LiveHandError`` for a hand still in progress."""
    if final_view.get("result") is None:
        raise LiveHandError("the hand is not over")
    return HandContext(
        hand_number=hand_number,
        final_view=redact_view(final_view),
        decision_views=[redact_view(v) for v in decision_views],
    )


_VERBS = {"check": "checked", "fold": "folded", "call": "called", "bet": "bet", "raise": "raised"}


def _describe(event: dict[str, Any], names: dict[int, str]) -> str:
    name = names[event["seat"]]
    action = event["action"]
    if action in ("small_blind", "big_blind"):
        return f"{name} posted the {action.replace('_', ' ')} of {event['amount']}"
    if action == "call":
        return f"{name} called {event['amount']}"
    if action in ("bet", "raise"):
        return f"{name} {_VERBS[action]} to {event['to']}"
    return f"{name} {_VERBS.get(action, action)}"


def hand_summary(ctx: HandContext) -> str:
    """A short plain-text account of the hand, for the prompt.

    It names the person's own cards, the board, the blinds, every action by street, the pot
    and the result. It never names the computer's cards or hand.
    """
    view = ctx.final_view
    seat = view["seat"]
    names = {seat: "you", 1 - seat: "the computer"}
    position = "the button (small blind)" if view["button"] == seat else "the big blind"
    board = " ".join(view["board"]) if view["board"] else "none (no flop was dealt)"
    lines = [
        f"Hand {ctx.hand_number}, finished.",
        f"Blinds {view['small_blind']}/{view['big_blind']}. You were {position}.",
        f"Your hole cards: {' '.join(view['hole'])}.",
        f"Board: {board}.",
        "Actions:",
    ]
    by_street: dict[str, list[str]] = {}
    for event in view["events"]:
        by_street.setdefault(event["street"], []).append(_describe(event, names))
    for street, actions in by_street.items():
        lines.append(f"- {street.capitalize()}: " + "; ".join(actions) + ".")

    result = view["result"]
    lines.append(f"Pot: {result['pot']} chips.")
    if result["showdown"]:
        lines.append("The hand went to a showdown.")
    if len(result["winners"]) == 2:
        lines.append(
            f"Result: the pot was split. You received {result['payouts'][seat]} chips and the "
            f"computer {result['payouts'][1 - seat]}."
        )
    else:
        winner = result["winners"][0]
        lines.append(f"Result: {names[winner]} won the pot of {result['pot']} chips.")
    return "\n".join(lines)
