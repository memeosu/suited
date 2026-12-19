"""What the coach may know about one hand: the person's own view, never the computer's cards.

The model only ever sees text built here. Every view is passed through ``redact_view`` before
it is stored, so the computer's hole cards and hand name stay out of the prompt, the tools and
the answer, even after a showdown.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any

from pokerengine.cards import parse_cards, rank_of, suit_of
from pokerengine.evaluator import evaluate, hand_category, hand_category_index


class LiveHandError(Exception):
    """The hand is still being played, so the coach must not look at it yet."""


@dataclass(frozen=True)
class HandContext:
    hand_number: int
    final_view: dict  # the person's view after the hand, already redacted
    decision_views: list[dict]  # the person's views before each of their actions, redacted
    # The computer's views before each of its moves in this hand, with its cards removed, and
    # the move it made: {"view": ..., "action": ...}. Its rules are public; its cards are not.
    computer_moves: list[dict] = field(default_factory=list)
    computer_style: str | None = None  # None when the opponent is not the computer
    # The person's finished hands in this match so far, this one included, redacted:
    # {"number": ..., "final": ..., "decisions": [...]}.
    match_hands: list[dict] = field(default_factory=list)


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


def _hide_computer(view: dict[str, Any]) -> dict[str, Any]:
    """A computer's view with its own cards removed (and anything shown at the end)."""
    hidden = copy.deepcopy(view)
    hidden["hole"] = None
    hidden["opponent_hole"] = None
    hidden["result"] = None
    return hidden


def build_context(
    hand_number: int,
    final_view: dict[str, Any],
    decision_views: list[dict[str, Any]],
    *,
    computer_moves: list[dict[str, Any]] = (),  # type: ignore[assignment]
    computer_style: str | None = None,
    match_hands: list[dict[str, Any]] = (),  # type: ignore[assignment]
) -> HandContext:
    """Context for a finished hand. Raises ``LiveHandError`` for a hand still in progress."""
    if final_view.get("result") is None:
        raise LiveHandError("the hand is not over")
    return HandContext(
        hand_number=hand_number,
        final_view=redact_view(final_view),
        decision_views=[redact_view(v) for v in decision_views],
        computer_moves=[
            {"view": _hide_computer(m["view"]), "action": m["action"]} for m in computer_moves
        ],
        computer_style=computer_style,
        match_hands=[
            {
                "number": h["number"],
                "final": redact_view(h["final"]),
                "decisions": [redact_view(v) for v in h["decisions"]],
            }
            for h in match_hands
        ],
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


def _seat_count(view: dict[str, Any]) -> int:
    # A heads-up view lists stacks; a table view (pokerengine.table) lists players.
    return len(view["players"]) if "players" in view else len(view["stacks"])


def _dealt_seats(view: dict[str, Any]) -> list[int]:
    if "players" in view:
        return [p["seat"] for p in view["players"] if p["dealt"]]
    return list(range(len(view["stacks"])))


def action_order(view: dict[str, Any]) -> dict[str, int]:
    """Who acts first and last before the flop and after it, from the seat data in a view.

    The rules are the engine's (see the pokerengine.table docstring). With two dealt seats the
    button posts the small blind and acts first before the flop; with more, the seat after the
    big blind does. After the flop the first seat after the button still in the hand acts first.
    Before the flop, the seats that folded are read from the events. An all-in seat before the
    flop is not known from the view; it is still named in the order.
    Returns the seats as ``preflop_first``, ``preflop_last``, ``postflop_first``, ``postflop_last``.
    """
    n = _seat_count(view)
    dealt = set(_dealt_seats(view))
    button = view["button"]

    def after(seat: int, eligible: set[int]) -> int:
        for step in range(1, n + 1):
            candidate = (seat + step) % n
            if candidate in eligible:
                return candidate
        raise ValueError("no seat is eligible")  # pragma: no cover - callers keep two or more

    if len(dealt) == 2:
        small = button
    else:
        small = after(button, dealt)
    big = after(small, dealt)
    preflop_first = after(big, dealt)
    folded_preflop = {
        e["seat"] for e in view["events"] if e["street"] == "preflop" and e["action"] == "fold"
    }
    live = dealt - folded_preflop
    postflop_first = after(button, live) if live else button
    # The last seat to act after the flop is the last live seat in the order from the button:
    # the button itself when it is live, else the first live seat before it.
    postflop_last = next(
        ((button - step) % n for step in range(n) if (button - step) % n in live),
        button,
    )
    return {
        "preflop_first": preflop_first,
        "preflop_last": big,
        "postflop_first": postflop_first,
        "postflop_last": postflop_last,
    }


_RANK_NAMES = {
    0: "twos", 1: "threes", 2: "fours", 3: "fives", 4: "sixes", 5: "sevens", 6: "eights",
    7: "nines", 8: "tens", 9: "jacks", 10: "queens", 11: "kings", 12: "aces",
}  # fmt: skip
_ORDINALS = ("top", "second", "third", "fourth", "fifth")


def _pair_detail(hole: list[int], board: list[int]) -> str:
    """Which pair a one-pair hand is, read from the ranks: the words players use for it."""
    hole_ranks = [rank_of(c) for c in hole]
    board_ranks = sorted({rank_of(c) for c in board}, reverse=True)
    if hole_ranks[0] == hole_ranks[1]:
        pair = hole_ranks[0]
        if pair > board_ranks[0]:
            return f"an overpair, {_RANK_NAMES[pair]}"
        return f"a pocket pair of {_RANK_NAMES[pair]} below the top board card"
    paired = [r for r in hole_ranks if r in board_ranks]
    if not paired:
        return "a pair on the board only; your own cards play as kickers"
    pair = paired[0]
    place = board_ranks.index(pair)
    if place and place == len(board_ranks) - 1:
        word = "bottom"
    else:
        word = _ORDINALS[place]
    return f"{word} pair, {_RANK_NAMES[pair]}"


_STRAIGHT_INDEX, _FLUSH_INDEX = 4, 5  # hand_category_index of a straight and of a flush


def _low_aces(ranks: set[int]) -> set[int]:
    """Ranks with an ace also counted low (as -1), for the five-high straight."""
    return ranks | {-1} if 12 in ranks else ranks


def _straight_completers(hole: list[int], board: list[int]) -> list[int]:
    """The ranks that would complete a straight that uses at least one of the hole cards."""
    have = {rank_of(c) for c in hole + board}
    mine = _low_aces({rank_of(c) for c in hole})
    found = []
    for rank in range(13):
        if rank in have:
            continue
        ranks = _low_aces(have | {rank})
        for low in range(-1, 9):
            window = set(range(low, low + 5))
            if rank in window or (rank == 12 and low == -1):
                if window <= ranks and window & mine:
                    found.append(rank)
                    break
    return found


def describe_draws(hole: list[int], board: list[int]) -> list[str]:
    """The draws a hand has on the flop or turn, counting only draws that use a hole card:
    a flush draw (four to a flush), a backdoor flush draw (three to a flush on the flop), and
    open-ended, double gutshot or gutshot straight draws. Empty on the river or once the hand
    has already made what the draw would make."""
    if len(board) not in (3, 4):
        return []
    made = hand_category_index(evaluate(hole + board))
    draws = []
    if made < _FLUSH_INDEX:
        for suit in range(4):
            count = sum(suit_of(c) == suit for c in hole + board)
            if not any(suit_of(c) == suit for c in hole):
                continue
            if count == 4:
                draws.append("a flush draw")
            elif count == 3 and len(board) == 3:
                draws.append("a backdoor flush draw")
    if made < _STRAIGHT_INDEX:
        completers = _straight_completers(hole, board)
        if len(completers) >= 2:
            # Open-ended: the two cards that complete it are five ranks apart, like 5 and 9
            # for 6-7-8-9. An ace counts low too, for A-2-3-4-5.
            spots = set(completers) | ({-1} if 12 in completers else set())
            ends = any(b - a == 5 for a in spots for b in spots)
            draws.append(
                "an open-ended straight draw" if ends else "a double gutshot straight draw"
            )
        elif completers:
            draws.append("a gutshot straight draw")
    return draws


def describe_made_hand(hole: list[int], board: list[int]) -> str:
    """A hand's made hand on a board of 3 to 5 cards, in the words players use, with its draws
    on the flop and turn: 'Pair (second pair, queens), with a flush draw', 'Two Pair (one of
    the pairs is on the board)', 'Three of a Kind'."""
    category = hand_category(evaluate(hole + board))
    if category == "Pair":
        made = f"{category} ({_pair_detail(hole, board)})"
    elif category == "Two Pair":
        # The two pairs that play are the two highest ranks paired among all the cards.
        every = [rank_of(c) for c in hole + board]
        on_board = [rank_of(c) for c in board]
        playing = sorted({r for r in every if every.count(r) >= 2}, reverse=True)[:2]
        board_pairs = sum(on_board.count(r) >= 2 for r in playing)
        if board_pairs >= 2:
            made = f"{category} (both pairs are on the board)"
        elif board_pairs == 1:
            made = f"{category} (one of the pairs is on the board)"
        else:
            made = category
    else:
        made = category
    draws = describe_draws(hole, board)
    if not draws:
        return made if len(board) == 5 else f"{made}, with no draw"
    return f"{made}, with " + " and ".join(draws)


def made_hands(view: dict[str, Any]) -> list[str]:
    """The person's made hand on each street that was dealt, such as 'flop: Pair (second pair,
    queens)'. Worked out by the engine, so the coach does not have to read the cards itself."""
    if not view.get("hole") or not view.get("board"):
        return []
    hole = parse_cards("".join(view["hole"]))
    board = parse_cards("".join(view["board"]))
    return [
        f"{street}: {describe_made_hand(hole, board[:count])}"
        for street, count in (("flop", 3), ("turn", 4), ("river", 5))
        if len(board) >= count
    ]


def hand_summary(ctx: HandContext) -> str:
    """A short plain-text account of the hand, for the prompt.

    It names the person's own cards, the board, the blinds, who acts first and last before the
    flop and after it, every action by street, the pot and the result. It never names the
    computer's cards or hand.
    """
    view = ctx.final_view
    seat = view["seat"]
    names = {seat: "you", 1 - seat: "the computer"}
    position = "the button (small blind)" if view["button"] == seat else "the big blind"
    board = " ".join(view["board"]) if view["board"] else "none (no flop was dealt)"
    order = action_order(view)
    lines = [
        f"Hand {ctx.hand_number}, finished.",
        f"Blinds {view['small_blind']}/{view['big_blind']}. You were {position}.",
        f"Your hole cards: {' '.join(view['hole'])}.",
        f"Board: {board}.",
    ]
    made = made_hands(view)
    if made:
        lines.append("Your made hand: " + "; ".join(made) + ".")
    lines += [
        f"Action order: before the flop, the first to act is {names[order['preflop_first']]} "
        f"and the last is {names[order['preflop_last']]}. After the flop, the first to act is "
        f"{names[order['postflop_first']]} and the last is {names[order['postflop_last']]}.",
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
