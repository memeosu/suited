"""Patterns in one player's decisions across the hands of a match.

Built only from that player's own views of finished hands, like ``review``. It counts how often
they fold, call, check, bet and raise in common spots, how the hands ended, and how their calls
compared with the price (equity against any two cards, from ``review_hand``). It does not judge
single decisions: a share only means something over enough hands, and the result says how many.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence

from .review import review_hand

_BLINDS = ("small_blind", "big_blind")
SMALL_SAMPLE = 20
REVIEWED_HANDS = 30  # the most recent hands whose calls are checked against the price
REVIEW_ITERATIONS = 4000


def _shares(counts: Counter, keys: Sequence[str]) -> dict:
    total = sum(counts[k] for k in keys)
    return {
        "times": total,
        **{k: (round(counts[k] / total, 3) if total else None) for k in keys},
    }


def _net(final: dict) -> int:
    seat = final["seat"]
    put_in = sum(e["amount"] for e in final["events"] if e["seat"] == seat)
    return final["result"]["payouts"][seat] - put_in


def match_habits(hands: Sequence[dict]) -> dict:
    """``hands`` are ``{"number", "final", "decisions"}`` for each finished hand, oldest first,
    from one player's side (the views ``review_hand`` takes)."""
    sb_first: Counter = Counter()
    bb_vs_limp: Counter = Counter()
    vs_raise_pre: Counter = Counter()
    facing_bet: Counter = Counter()
    unopened: Counter = Counter()
    showdowns = showdown_wins = wins_without_showdown = 0
    nets: list[tuple[int, int]] = []
    big_blind = None

    for hand in hands:
        final = hand["final"]
        seat = final["seat"]
        big_blind = final["big_blind"]
        result = final["result"]
        nets.append((hand["number"], _net(final)))
        if result["showdown"]:
            showdowns += 1
            showdown_wins += seat in result["winners"]
        elif seat in result["winners"]:
            wins_without_showdown += 1

        mine = [e for e in final["events"] if e["seat"] == seat and e["action"] not in _BLINDS]
        first_pre = True
        for view, event in zip(hand["decisions"], mine, strict=False):
            action = event["action"]
            to_call = view["legal"]["call_amount"]
            if view["street"] == "preflop":
                raised = max(view["committed"]) > final["big_blind"]
                if first_pre and final["button"] == seat and not raised:
                    sb_first[action] += 1
                elif raised and to_call:
                    vs_raise_pre[action] += 1
                elif first_pre:
                    bb_vs_limp[action] += 1
                first_pre = False
            elif to_call:
                facing_bet[action] += 1
            else:
                unopened[action] += 1

    reviewed = calls_judged = 0
    verdicts: Counter = Counter()
    below_examples: list[int] = []
    for hand in hands[-REVIEWED_HANDS:]:
        if not any(v["legal"]["call_amount"] for v in hand["decisions"]):
            continue
        review = review_hand(hand["final"], hand["decisions"], iterations=REVIEW_ITERATIONS)
        reviewed += 1
        decisions = [d for stage in review["stages"] for d in stage["decisions"]]
        for decision in decisions:
            if decision.get("action") != "call" or decision.get("verdict") is None:
                continue
            calls_judged += 1
            verdicts[decision["verdict"]] += 1
            if decision["verdict"] == "below" and hand["number"] not in below_examples:
                below_examples.append(hand["number"])

    n = len(hands)
    total = sum(x for _, x in nets)
    worst = sorted((x for x in nets if x[1] < 0), key=lambda x: x[1])[:3]
    return {
        "hands": n,
        "small_sample": n < SMALL_SAMPLE,
        "net_chips": total,
        "net_big_blinds_per_hand": round(total / big_blind / n, 2) if n and big_blind else None,
        "preflop_small_blind_first_move": _shares(sb_first, ["fold", "call", "raise"]),
        "preflop_big_blind_after_a_limp": _shares(bb_vs_limp, ["check", "raise"]),
        "preflop_facing_a_raise": _shares(vs_raise_pre, ["fold", "call", "raise"]),
        "after_the_flop_facing_a_bet": _shares(facing_bet, ["fold", "call", "raise"]),
        "after_the_flop_with_no_bet": _shares(unopened, ["check", "bet"]),
        "showdowns": {"reached": showdowns, "won": showdown_wins},
        "won_without_showdown": wins_without_showdown,
        "calls_against_the_price": {
            "hands_checked": reviewed,
            "calls": calls_judged,
            "above": verdicts["above"],
            "close": verdicts["close"],
            "depends": verdicts["depends"],
            "below": verdicts["below"],
            "hands_with_a_call_below_the_price": below_examples[:5],
        },
        "biggest_losses": [{"hand": h, "chips": c} for h, c in worst],
        "notes": [
            "Shares are of your own decisions in each spot; times says how many there were.",
            f"Under {SMALL_SAMPLE} hands, shares say little.",
            f"Calls are checked in the last {REVIEWED_HANDS} hands, against any two cards and a "
            "strong range, as in the hand review.",
        ],
    }
