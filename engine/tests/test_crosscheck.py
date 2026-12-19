"""Cross-check the engine against an independent library.

eval7 (https://github.com/JulianAndrews/pyeval7, MIT) is a separate hand evaluator written in
Cython. Nothing here shares code with the engine: cards pass between the two only as text
("As", "Td"), and every equity on the eval7 side is counted here by plain enumeration, with
eval7 only ranking hands. The two must agree exactly:

- hand rankings: same category, and the same order (and the same ties) between any hands;
- ranges: the same combos for the same range text;
- exact equity: the same number, to rounding error, for hands and ranges on every street.

The random spots use fixed seeds, so a failure always repeats.
"""

from __future__ import annotations

import itertools
import random

import numpy as np
import pytest

from pokerengine.cards import card_str, parse_cards
from pokerengine.equity import equity
from pokerengine.evaluator import evaluate, evaluate_batch, hand_category
from pokerengine.ranges import parse_range

eval7 = pytest.importorskip(
    "eval7", reason="install the engine's dev extras: pip install -e '.[dev]'"
)

# eval7's names for the nine categories, mapped to the engine's.
CATEGORY = {
    "High Card": "High Card",
    "Pair": "Pair",
    "Two Pair": "Two Pair",
    "Trips": "Three of a Kind",
    "Straight": "Straight",
    "Flush": "Flush",
    "Full House": "Full House",
    "Quads": "Four of a Kind",
    "Straight Flush": "Straight Flush",
}

E7 = {c: eval7.Card(card_str(c)) for c in range(52)}


def e7_rank(cards) -> int:
    return eval7.evaluate([E7[c] for c in cards])


def assert_same_order(ours: list[int], theirs: list[int]) -> None:
    """The two rankings sort every hand the same way, with ties in the same places."""
    pairs = sorted(set(zip(ours, theirs, strict=True)))
    for (a1, b1), (a2, b2) in itertools.pairwise(pairs):
        assert a1 < a2, f"one engine rank {a1} maps to two eval7 ranks {b1}, {b2}"
        assert b1 < b2, f"engine ranks {a1} < {a2} but eval7 ranks {b1} >= {b2}"


def random_hands(rng: random.Random, n: int, size: int, cards: list[int]) -> list[list[int]]:
    return [rng.sample(cards, size) for _ in range(n)]


# ---------------------------------------------------------------- hand rankings


@pytest.mark.parametrize("size", [5, 6, 7])
def test_rankings_agree_on_random_hands(size):
    rng = random.Random(size)
    deck = list(range(52))
    # Hands from the full deck, plus hands from narrow decks that force flushes, straights,
    # wheels and big pairs far more often than chance would.
    two_suits = [c for c in deck if c % 4 < 2]
    low_and_aces = [c for c in deck if c // 4 in (0, 1, 2, 3, 4, 12)]
    few_ranks = [c for c in deck if c // 4 in (3, 7, 11)]
    hands = (
        random_hands(rng, 40_000, size, deck)
        + random_hands(rng, 10_000, size, two_suits)
        + random_hands(rng, 10_000, size, low_and_aces)
        + random_hands(rng, 10_000, size, few_ranks)
    )
    ours = [evaluate(h) for h in hands]
    theirs = [e7_rank(h) for h in hands]
    for hand, a, b in zip(hands, ours, theirs, strict=True):
        assert hand_category(a) == CATEGORY[eval7.handtype(b)], [card_str(c) for c in hand]
    assert_same_order(ours, theirs)
    # The batch evaluator gives the same ranks as the scalar one.
    if size == 7:
        assert evaluate_batch(np.array(hands, dtype=np.uint8)).tolist() == ours


def test_rankings_agree_on_hands_that_are_easy_to_get_wrong():
    hands = [
        "As2d3c4h5s",  # the wheel: five-high, below a six-high straight
        "2d3c4h5s6s",
        "Ah2h3h4h5h",  # steel wheel
        "9h8h7h6h5h",
        "AsKsQsJsTs",
        "AsKdQcJhTs",
        "KsQdJcTh9s",
        "AsAdAcKhKs",  # full house: trips decide, then the pair
        "KsKdKcAhAs",
        "2s2d2cAhAs",
        "3s3d3c2h2s",
        "AsAdKcKhQs",  # two pair: kicker decides
        "AsAdKcKhJs",
        "AsAdKcKhQsQdJc",  # three pairs: the best two plus the best kicker
        "AsAdKcKhQsQdTc",
        "AhKhQh9h7h6h2c",  # six of a suit: the best five count
        "AhKhQh9h8h6h2c",
        "7s7d7c7h2s3d4c",  # quads with a kicker
        "7s7d7c7hAs3d4c",
        "AsKdQc9h7s5d4c",  # high card down to the last kicker
        "AsKdQc9h7s5d3c",
        "As5s4d3h2cKsQs",  # a straight and a flush: the flush wins
        "6s5s4s3s2sAdKd",  # a straight flush beats the wheel in the same cards
    ]
    parsed = [parse_cards(h) for h in hands]
    ours = [evaluate(h) for h in parsed]
    theirs = [e7_rank(h) for h in parsed]
    for hand, a, b in zip(hands, ours, theirs, strict=True):
        assert hand_category(a) == CATEGORY[eval7.handtype(b)], hand
    assert_same_order(ours, theirs)


@pytest.mark.slow
def test_rankings_agree_on_every_five_card_hand():
    hands = np.array(list(itertools.combinations(range(52), 5)), dtype=np.uint8)
    ours = evaluate_batch(hands).tolist()
    cards = [E7[c] for c in range(52)]
    theirs = [eval7.evaluate([cards[c] for c in h]) for h in hands.tolist()]
    assert len(set(ours)) == len(set(theirs)) == 7462
    assert_same_order(ours, theirs)


# ---------------------------------------------------------------- ranges


@pytest.mark.parametrize(
    "text",
    [
        "AA",
        "QQ+",
        "22-55",
        "AKs",
        "AKo",
        "AK",
        "A2s+",
        "KTo+",
        "AQo+",
        "AhKh",
        "JJ+, AKs, AQo+, KQs",
    ],
)
def test_ranges_expand_to_the_same_combos(text):
    ours = {frozenset(card_str(c) for c in combo) for combo in parse_range(text)}
    theirs = {frozenset(str(c) for c in hand) for hand, _ in eval7.HandRange(text).hands}
    assert ours == theirs


# ---------------------------------------------------------------- exact equity


def reference_equity(hero: list[int], villains: list[tuple[int, int]], board: list[int]) -> float:
    """Hero's share of the pot against a range, counted over every villain hand and runout,
    with eval7 ranking each showdown. Each villain hand left after card removal counts the
    same, and so does each runout."""
    total = count = 0.0
    for villain in villains:
        used = set(hero) | set(board) | set(villain)
        if len(used) != len(hero) + len(board) + 2:
            continue  # the villain hand shares a card with the hero or the board
        rest = [c for c in range(52) if c not in used]
        for runout in itertools.combinations(rest, 5 - len(board)):
            cards = board + list(runout)
            mine, theirs = e7_rank(hero + cards), e7_rank(list(villain) + cards)
            total += 1.0 if mine > theirs else 0.5 if mine == theirs else 0.0
            count += 1
    return total / count


def ours_equity(hero: list[int], villain, board: list[int]) -> float:
    result = equity([hero, villain], board=board, method="exact")
    assert result.method == "exact"
    return result.equity[0]


@pytest.mark.parametrize("board_size", [3, 4, 5])
def test_hand_vs_hand_equity_agrees_on_random_spots(board_size):
    rng = random.Random(100 + board_size)
    for _ in range(60 if board_size == 3 else 150):
        cards = rng.sample(range(52), 4 + board_size)
        hero, villain, board = cards[:2], cards[2:4], cards[4:]
        expected = reference_equity(hero, [tuple(villain)], board)
        assert ours_equity(hero, villain, board) == pytest.approx(expected, abs=1e-9), [
            card_str(c) for c in cards
        ]


@pytest.mark.parametrize(
    ("hero", "villain", "board"),
    [
        ("AsKs", "QQ+, AKo", "Ts7s2d"),  # nut flush draw against overpairs
        ("7h7d", "random", "Kc8h7s"),  # a set against every hand
        ("JcTc", "22-55, A2s+", "9c8d2h"),  # open-ended straight draw
        ("AhQd", "KTo+, JJ+", "Qs9h4c3d"),  # top pair on the turn
        ("5d4d", "AA, KK, AKs", "6d3s2dKh"),  # made straight against draws to a flush
        ("AcAd", "random", "KsQsJs8h2c"),  # a river against every hand
    ],
)
def test_hand_vs_range_equity_agrees(hero, villain, board):
    hero_cards, board_cards = parse_cards(hero), parse_cards(board)
    combos = [tuple(c) for c in parse_range(villain)]
    expected = reference_equity(hero_cards, combos, board_cards)
    assert ours_equity(hero_cards, villain, board_cards) == pytest.approx(expected, abs=1e-9)


@pytest.mark.parametrize(("hero", "villain"), [("AcAd", "KhKs"), ("7s6s", "AhKd")])
def test_preflop_equity_agrees_with_eval7_sampling(hero, villain):
    # Every preflop runout is 1.7 million boards; the exhaustive count is the slow test below.
    # Here eval7's own sampler must land within five standard errors of the engine's exact value.
    ours = ours_equity(parse_cards(hero), villain, [])
    n = 400_000
    theirs = eval7.py_hand_vs_range_monte_carlo(
        [E7[c] for c in parse_cards(hero)], eval7.HandRange(villain), [], n
    )
    stderr = (ours * (1 - ours) / n) ** 0.5
    assert abs(theirs - ours) < 5 * stderr + 1e-4


@pytest.mark.slow
@pytest.mark.parametrize(("hero", "villain"), [("AcAd", "KhKs"), ("7s6s", "AhKd")])
def test_preflop_equity_agrees_exactly(hero, villain):
    hero_cards, villain_cards = parse_cards(hero), parse_cards(villain)
    expected = reference_equity(hero_cards, [tuple(villain_cards)], [])
    assert ours_equity(hero_cards, villain_cards, []) == pytest.approx(expected, abs=1e-9)
