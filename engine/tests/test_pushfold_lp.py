"""The linear-program push/fold solver, checked against the equilibrium conditions and CFR+."""

import numpy as np
import pytest

pytest.importorskip("ortools")

from pokerengine.ranges import HAND_CLASSES  # noqa: E402
from pokerengine.solver.pushfold import PushFoldResult, _Game, solve_pushfold  # noqa: E402
from pokerengine.solver.pushfold_lp import (  # noqa: E402
    solve_pushfold_lp,
    solve_pushfold_lp_detailed,
)

STACKS = (1, 2, 5, 10, 12, 20, 50, 100)
TOL = 1e-9


def _vectors(r: PushFoldResult) -> tuple[np.ndarray, np.ndarray]:
    return (
        np.array([r.push[c] for c in HAND_CLASSES]),
        np.array([r.call[c] for c in HAND_CLASSES]),
    )


@pytest.mark.parametrize("stack", STACKS)
def test_each_strategy_is_a_best_response_to_the_other(stack):
    """The equilibrium conditions, class by class: an action played with any frequency is at
    least as good as the alternative, and a class mixes only when it is indifferent."""
    r = solve_pushfold_lp(stack)
    p, q = _vectors(r)
    g = _Game(float(stack))
    for freq, gain in ((p, g.sb_gain(q)), (q, g.bb_gain(p))):
        assert (gain[freq == 1.0] >= -TOL).all()
        assert (gain[freq == 0.0] <= TOL).all()
        mixed = (freq > 0.0) & (freq < 1.0)
        assert np.abs(gain[mixed]).max(initial=0.0) <= 1e-7
    assert r.exploitability_bb < TOL


@pytest.mark.parametrize("stack", (2, 10, 25, 100))
def test_the_lp_agrees_with_cfr_plus(stack):
    lp, info = solve_pushfold_lp_detailed(stack)
    cfr = solve_pushfold(stack)
    g = _Game(float(stack))
    p, q = _vectors(cfr)
    cfr_value = -0.5 + float(g.row @ p) * 1.5 / g.total - float(p @ g.wk @ q) / g.total
    # A strategy pair with exploitability e is within 2e of the game value.
    assert abs(cfr_value - info.game_value_bb) <= 2 * cfr.exploitability_bb + TOL
    assert lp.exploitability_bb <= cfr.exploitability_bb
    assert abs(lp.call_percent - cfr.call_percent) < 0.05
    assert abs(lp.push_percent - cfr.push_percent) < 1.0
    # CFR+ can be off on a class that is close to indifferent (gain of a few thousandths of a bb)
    # and rare, which barely moves its exploitability. What those classes cost it, against the
    # exact equilibrium, is within that exploitability.
    lp_push, lp_call = _vectors(lp)
    gain = g.sb_gain(lp_call)
    cost = float((g.row / g.total) @ (np.abs(lp_push - p) * np.abs(gain)))
    assert cost <= 2 * cfr.exploitability_bb + TOL


def test_the_game_value_is_the_expected_result_of_the_returned_strategies():
    r, info = solve_pushfold_lp_detailed(10)
    p, q = _vectors(r)
    g = _Game(10.0)
    ev = -0.5 + 1.5 * float(g.row @ p) / g.total - float(p @ g.wk @ q) / g.total
    assert ev == pytest.approx(info.game_value_bb, abs=TOL)
    # The SB loses a little at 10bb, and more as stacks deepen toward folding the blind.
    assert -0.5 < info.game_value_bb < 0.0
    values = [solve_pushfold_lp_detailed(s)[1].game_value_bb for s in (5, 10, 20, 50)]
    assert values == sorted(values, reverse=True)
    assert info.simplex_iterations == r.iterations >= 0


def test_known_spots():
    r = solve_pushfold_lp(10)
    cfr = solve_pushfold(10)
    for hand, push, call in (("AA", 1.0, 1.0), ("A2o", 1.0, 1.0), ("72o", 0.0, 0.0)):
        assert (r.push[hand], r.call[hand]) == (cfr.push[hand], cfr.call[hand]) == (push, call)
    assert 50.0 <= r.push_percent <= 65.0 and 30.0 <= r.call_percent <= 42.0


def test_same_result_type_and_limits_as_the_cfr_solver():
    r = solve_pushfold_lp(12)
    assert isinstance(r, PushFoldResult)
    assert set(r.as_dict()) == set(solve_pushfold(12).as_dict())
    assert all(0.0 <= v <= 1.0 for v in [*r.push.values(), *r.call.values()])
    for bad in (0.5, 101):
        with pytest.raises(ValueError):
            solve_pushfold_lp(bad)
