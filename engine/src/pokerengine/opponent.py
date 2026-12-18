"""Read the computer's likely hand from what it did, and price the options you had against it.

The computer opponent (``pokerengine.bot``) follows fixed, published rules for its style. So for
every two-card hand it could hold, the chance that those rules make each move it actually made
can be worked out. Multiplying those chances over its moves and normalising (Bayes' rule) gives
a weighted range: how likely each hand is, given only what it did. Its real cards are never
read. The caller passes the computer's views with its hole cards removed, and the only cards
used are the board and your own hole cards, which the computer cannot hold.

With that range, each of your decisions is priced again:

- your equity against the computer's likely hand at that moment, next to the call price;
- the average result of each option you had (fold, check, call, and bets or raises at a few
  sizes), in chips, where the computer's reply to a bet comes from the same rules.

Simplifications, stated in every result:

- The computer's strength is estimated the way it estimates it: equity against a random hand.
  The flop uses a fixed sample of runouts, so values are close to, not equal to, its own
  simulation; a small noise term covers the difference.
- An option is priced on this street only: a call or a called bet is settled at showdown with
  your equity, a check is checked down, and when the computer re-raises your bet you fold.
  Later betting is left out.
- Before the flop, equity between two starting hands comes from the 169x169 class table and
  ignores card removal between them.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from functools import lru_cache
from itertools import combinations

import numpy as np

from .bot import STYLES, Style
from .cards import card_str, parse_card
from .evaluator import CATEGORY_NAMES, RANK_TO_CATEGORY, evaluate_batch
from .ranges import HAND_CLASSES, class_index, hand_class
from .review import call_price
from .solver.pushfold import load_matrices

# Every two-card hand, as card pairs, with its class index.
COMBOS = np.array(list(combinations(range(52), 2)), dtype=np.int64)  # (1326, 2)
_CLASS = np.array([class_index(hand_class(int(a), int(b))) for a, b in COMBOS], dtype=np.int64)
_CARD_BITS = (np.int64(1) << COMBOS[:, 0]) | (np.int64(1) << COMBOS[:, 1])

NOISE = 0.02  # spread of the strength estimate, as equity (the bot's own sample is about 0.009)
FLOOR = 0.002  # no move is treated as impossible: the strength estimate is approximate
FLOP_RUNOUTS = 60  # sampled turn and river cards for the computer's flop strength
BET_SIZES = (0.33, 0.66, 1.0)  # bets and raises priced, as fractions of the pot
TOP_CLASSES = 8
CORE_SHARE = 0.9  # the range size is the share of hands holding this much of the weight

_AGGRESSIVE = ("bet", "raise")
_BLINDS = ("small_blind", "big_blind")

ASSUMPTIONS = [
    "The computer's range comes from its own published rules and what it did, never its cards.",
    "Options are priced on this street only: calls and called bets go to showdown with your "
    "equity, checks are checked down, and you fold when the computer re-raises.",
    "Before the flop, hand-against-hand equity comes from the class table without card removal.",
]


# ---------------------------------------------------------------- the computer's strength


def _mask(cards: Sequence[int]) -> int:
    bits = 0
    for c in cards:
        bits |= 1 << c
    return bits


def _live(cards: Sequence[int]) -> np.ndarray:
    """Which of the 1326 hands share no card with ``cards``."""
    return (_CARD_BITS & np.int64(_mask(cards))) == 0


@lru_cache(maxsize=1)
def _preflop_strength() -> np.ndarray:
    """Each hand's equity against a random hand, from the class table."""
    e, w = load_matrices()
    by_class = (e * w).sum(axis=1) / w.sum(axis=1)
    return by_class[_CLASS]


def _ranks(board: Sequence[int], idx: np.ndarray) -> np.ndarray:
    cards = np.concatenate(
        [COMBOS[idx], np.broadcast_to(np.array(board, dtype=np.int64), (len(idx), len(board)))],
        axis=1,
    )
    return evaluate_batch(cards).astype(np.int32)


def _river_strength(board: Sequence[int]) -> tuple[np.ndarray, np.ndarray]:
    """(hand indices, equity against a random hand) on a five-card board."""
    idx = np.nonzero(_live(board))[0]
    r = _ranks(board, idx)
    bits = _CARD_BITS[idx]
    valid = (bits[:, None] & bits[None, :]) == 0
    score = (r[:, None] > r[None, :]) + 0.5 * (r[:, None] == r[None, :])
    return idx, (score * valid).sum(axis=1) / valid.sum(axis=1)


@lru_cache(maxsize=16)
def computer_strength(board: tuple[int, ...]) -> np.ndarray:
    """The strength the computer's rules would give each hand on ``board``: its equity against
    a random hand, as it estimates it. NaN for hands that share a card with the board."""
    if not board:
        return _preflop_strength().copy()
    out = np.full(len(COMBOS), np.nan)
    if len(board) == 5:
        idx, eq = _river_strength(board)
        out[idx] = eq
        return out
    rest = [c for c in range(52) if c not in board]
    if len(board) == 4:
        runouts = [(c,) for c in rest]
    else:
        pairs = list(combinations(rest, 2))
        rng = np.random.default_rng(0)
        picks = rng.choice(len(pairs), size=min(FLOP_RUNOUTS, len(pairs)), replace=False)
        runouts = [pairs[i] for i in sorted(picks)]
    total = np.zeros(len(COMBOS))
    count = np.zeros(len(COMBOS))
    for extra in runouts:
        idx, eq = _river_strength((*board, *extra))
        total[idx] += eq
        count[idx] += 1
    seen = count > 0
    out[seen] = total[seen] / count[seen]
    return out


# ---------------------------------------------------------------- the computer's moves


def _at_least(strength: np.ndarray, threshold: float) -> np.ndarray:
    """Chance that the computer's estimate reaches ``threshold``, allowing for its noise."""
    z = (strength - threshold) / (NOISE * math.sqrt(2))
    return 0.5 * (1 + np.vectorize(math.erf)(z))


def _penalised(view: dict, strength: np.ndarray, style: Style) -> np.ndarray:
    """The strength after the bot's discount for facing a bet (see ``bot.choose_action``)."""
    call = view["legal"]["call_amount"]
    pot = view["pot"]
    pressure_chips = call
    if view["street"] == "preflop":
        raised_by = max(view["committed"]) - view["big_blind"]
        pressure_chips = min(call, max(0, raised_by))
    if pressure_chips:
        return strength - style.pressure * min(1.0, pressure_chips / max(1, pot - call))
    return strength


def move_chances(view: dict, strength: np.ndarray, style: Style) -> dict[str, np.ndarray]:
    """For each hand, the chance of each legal move, under the bot's rules at ``view``.

    ``view`` is the computer's view before it acts; its hole cards are not used.
    """
    legal = view["legal"]
    allowed = set(legal["actions"])
    call = legal["call_amount"]
    s = _penalised(view, strength, style)
    aggression = next((a for a in _AGGRESSIVE if a in allowed), None)
    p_aggr = np.zeros_like(s)
    if aggression is not None:
        p_value = _at_least(s, style.value_threshold) * style.value_frequency
        p_bluff = style.bluff_frequency if call == 0 else 0.0
        p_aggr = 1 - (1 - p_value) * (1 - p_bluff)
    rest = 1 - p_aggr
    out: dict[str, np.ndarray] = {}
    if aggression is not None:
        out[aggression] = p_aggr
    if "check" in allowed:
        out["check"] = rest
        return out
    p_call = _at_least(s, call / (view["pot"] + call) + style.call_margin)
    out["call"] = rest * p_call
    out["fold"] = rest * (1 - p_call)
    return out


def _weights_after(
    moves: Sequence[dict], style: Style, before: int | None, dead: Sequence[int]
) -> np.ndarray:
    """Weight of each hand given the computer's moves (those with a sequence below ``before``)
    and the cards it cannot hold."""
    w = _live(dead).astype(np.float64)
    for move in moves:
        view = move["view"]
        if before is not None and view["sequence"] >= before:
            continue
        board = tuple(parse_card(c) for c in view["board"])
        chances = move_chances(view, computer_strength(board), style)
        p = chances.get(move["action"])
        if p is None:
            continue  # a move the rules never make here; it carries no information
        w *= np.maximum(np.nan_to_num(p, nan=0.0), FLOOR)
    total = w.sum()
    return w / total if total > 0 else w


def describe_range(weights: np.ndarray, board: Sequence[int] = ()) -> dict:
    """The size of a weighted range, its most likely hand classes and, after the flop, the
    made hands it holds on ``board`` (pair, two pair and so on)."""
    by_class = np.bincount(_CLASS, weights=weights, minlength=len(HAND_CLASSES))
    order = np.argsort(-weights)
    cumulative = np.cumsum(weights[order])
    core = int(np.searchsorted(cumulative, CORE_SHARE) + 1)
    top = np.argsort(-by_class)[:TOP_CLASSES]
    return {
        "range_percent": round(100 * core / len(COMBOS), 1),
        "likely_classes": [
            {"class": HAND_CLASSES[i], "share": round(float(by_class[i]), 3)}
            for i in top
            if by_class[i] > 0.005
        ],
        **({"made_hands": _made_hands(weights, board)} if len(board) >= 3 else {}),
    }


def _board_category(board: Sequence[int]) -> int:
    """The made hand the board alone shows (0 high card, 1 pair, 2 two pair, 3 trips, ...)."""
    if len(board) == 5:
        return int(RANK_TO_CATEGORY[evaluate_batch(np.array([board], dtype=np.int64))[0]])
    counts = sorted(np.bincount([c >> 2 for c in board], minlength=13), reverse=True)
    if counts[0] == 4:
        return 7
    if counts[0] == 3:
        return 3
    if counts[0] == 2:
        return 2 if counts[1] == 2 else 1
    return 0


NOTHING_EXTRA = "Nothing beyond the board"


def _made_hands(weights: np.ndarray, board: Sequence[int]) -> list[dict]:
    """Share of the range holding each kind of made hand on the board, most common first. A
    hand whose cards add nothing to what the board shows counts as nothing beyond the board."""
    idx = np.nonzero(weights > 0)[0]
    idx = idx[_live(board)[idx]]
    cats = RANK_TO_CATEGORY[_ranks(board, idx)].astype(np.int64)
    cats = np.where(cats > _board_category(board), cats, -1) + 1  # 0 means nothing extra
    shares = np.bincount(cats, weights=weights[idx], minlength=len(CATEGORY_NAMES) + 1)
    total = shares.sum()
    names = (NOTHING_EXTRA, *CATEGORY_NAMES)
    return [
        {"hand": names[i], "share": round(float(shares[i] / total), 3)}
        for i in np.argsort(-shares)
        if total > 0 and shares[i] / total > 0.01
    ]


# ---------------------------------------------------------------- your equity and options


def equity_by_hand(hole: Sequence[int], board: Sequence[int], idx: np.ndarray) -> np.ndarray:
    """Your equity against each hand in ``idx`` (indices into ``COMBOS``) on ``board``,
    over every runout. Hands that share a card with yours or the board give NaN."""
    return _equity_all(tuple(hole), tuple(board))[idx]


@lru_cache(maxsize=16)
def _equity_all(hole: tuple[int, ...], board: tuple[int, ...]) -> np.ndarray:
    idx = np.arange(len(COMBOS))
    out = np.full(len(idx), np.nan)
    ok = (_CARD_BITS[idx] & np.int64(_mask([*hole, *board]))) == 0
    sub = idx[ok]
    if not len(sub):
        return out
    if not board:
        e, _ = load_matrices()
        out[ok] = e[class_index(hand_class(hole[0], hole[1])), _CLASS[sub]]
        return out
    used = {*hole, *board}
    rest = [c for c in range(52) if c not in used]
    runouts = list(combinations(rest, 5 - len(board)))
    total = np.zeros(len(sub))
    count = np.zeros(len(sub))
    sub_bits = _CARD_BITS[sub]
    for extra in runouts:
        full = (*board, *extra)
        live = (sub_bits & np.int64(_mask(extra))) == 0
        mine = int(evaluate_batch(np.array([[*hole, *full]], dtype=np.int64))[0])
        theirs = _ranks(full, sub[live])
        total[live] += (mine > theirs) + 0.5 * (mine == theirs)
        count[live] += 1
    seen = count > 0
    vals = np.full(len(sub), np.nan)
    vals[seen] = total[seen] / count[seen]
    out[ok] = vals
    return out


def _weighted(values: np.ndarray, weights: np.ndarray) -> float:
    keep = ~np.isnan(values) & (weights > 0)
    total = weights[keep].sum()
    return float((values[keep] * weights[keep]).sum() / total) if total > 0 else float("nan")


def _reply_view(view: dict, to: int) -> dict:
    """The computer's view after you bet or raise to ``to`` (enough of it for its rules)."""
    seat = view["seat"]
    other = 1 - seat
    committed = list(view["committed"])
    stacks = list(view["stacks"])
    added = to - committed[seat]
    committed[seat] = to
    stacks[seat] -= added
    call = min(to - committed[other], stacks[other])
    actions = ["fold", "call"]
    if stacks[other] > call and stacks[seat] > 0:
        actions.append("raise")
    return {
        "street": view["street"],
        "big_blind": view["big_blind"],
        "committed": committed,
        "pot": view["pot"] + added,
        "legal": {"actions": actions, "call_amount": call},
    }


def price_options(
    view: dict, weights: np.ndarray, style: Style, hole: Sequence[int], board: Sequence[int]
) -> dict:
    """The average result of each option at one of your decisions, in chips won back from the
    pot minus chips put in from this point. Folding is 0."""
    idx = np.nonzero(weights > 1e-9)[0]
    w = weights[idx]
    eq = equity_by_hand(hole, board, idx)
    eq_all = _weighted(eq, w)
    legal = view["legal"]
    seat = view["seat"]
    pot = view["pot"]
    options: list[dict] = []
    call, price = call_price(view)
    if "fold" in legal["actions"]:
        options.append({"option": "fold", "chips": 0.0})
    if "check" in legal["actions"]:
        options.append({"option": "check", "chips": round(eq_all * pot, 1)})
    if "call" in legal["actions"] and price is not None:
        options.append({"option": f"call {call}", "chips": round(eq_all * call / price - call, 1)})
    kind = next((a for a in _AGGRESSIVE if a in legal["actions"]), None)
    if kind is not None:
        strength = computer_strength(tuple(board))[idx]
        current = max(view["committed"])
        targets = sorted(
            {
                min(
                    max(current + round(f * (pot + legal["call_amount"])), legal["min_to"]),
                    legal["max_to"],
                )
                for f in BET_SIZES
            }
        )
        other = 1 - seat
        for to in targets:
            reply = _reply_view(view, to)
            chances = move_chances(reply, strength, style)
            added = to - view["committed"][seat]
            matched = min(to, view["committed"][other] + view["stacks"][other])
            final_pot = (
                pot + (matched - view["committed"][seat]) + (matched - view["committed"][other])
            )
            paid = matched - view["committed"][seat]
            p_fold = chances["fold"]
            p_call = chances["call"]
            p_raise = chances.get("raise", np.zeros_like(p_call))
            value = p_fold * pot + p_call * (np.nan_to_num(eq) * final_pot - paid) - p_raise * added
            keep = ~np.isnan(eq)
            total = w[keep].sum()
            options.append(
                {
                    "option": f"{kind} to {to}",
                    "chips": round(float((value[keep] * w[keep]).sum() / total), 1),
                    "computer_folds": round(float((p_fold[keep] * w[keep]).sum() / total), 3),
                    "computer_raises": round(float((p_raise[keep] * w[keep]).sum() / total), 3),
                }
            )
    best = max(options, key=lambda o: o["chips"])["option"] if options else None
    return {
        "equity_vs_likely_range": round(eq_all, 3),
        "call_price": None if price is None else round(price, 3),
        "options": options,
        "best_option": best,
    }


# ---------------------------------------------------------------- the whole hand


def _did(event: dict) -> str:
    if event["action"] in _AGGRESSIVE:
        return f"{event['action']} to {event['to']}"
    return event["action"]


def read_hand(
    final_view: dict,
    decision_views: Sequence[dict],
    computer_moves: Sequence[dict],
    style: str,
) -> dict:
    """The computer's likely range street by street, and each of your decisions priced against it.

    ``final_view`` and ``decision_views`` are your own views (as for ``review_hand``).
    ``computer_moves`` are ``{"view": ..., "action": ...}`` for each computer move, where the view
    is the computer's view just before it acted with its hole cards removed. ``style`` is the
    computer's style name.
    """
    if final_view.get("result") is None:
        raise ValueError("only a finished hand can be read")
    rules = STYLES[style]
    hole = [parse_card(c) for c in final_view["hole"]]
    seat = final_view["seat"]
    yours = [e for e in final_view["events"] if e["seat"] == seat and e["action"] not in _BLINDS]

    streets = []
    for street in ("preflop", "flop", "turn", "river"):
        moves = [m for m in computer_moves if m["view"]["street"] == street]
        if not moves:
            continue
        seen_upto = moves[-1]["view"]["sequence"] + 1
        board = [parse_card(c) for c in moves[-1]["view"]["board"]]
        w = _weights_after(computer_moves, rules, seen_upto, [*hole, *board])
        streets.append(
            {
                "street": street,
                "board": "".join(card_str(c) for c in board),
                "computer_did": [m["action"] for m in moves],
                **describe_range(w, board),
            }
        )

    decisions = []
    for view, event in zip(decision_views, yours, strict=False):
        board = [parse_card(c) for c in view["board"]]
        w = _weights_after(computer_moves, rules, view["sequence"], [*hole, *board])
        priced = price_options(view, w, rules, hole, board)
        decisions.append(
            {
                "street": view["street"],
                "board": "".join(card_str(c) for c in board),
                "you_did": _did(event),
                **priced,
            }
        )
    return {
        "computer_style": style,
        "computer_range_by_street": streets,
        "your_decisions": decisions,
        "assumptions": ASSUMPTIONS,
    }
