import numpy as np
import pytest

from pokerengine.ranges import HAND_CLASSES, class_combo_count, class_index
from pokerengine.solver.pushfold import PushFoldResult, load_matrices, solve_pushfold


@pytest.fixture(scope="module")
def mats():
    return load_matrices()


def test_weights_total_and_rows(mats):
    _, w = mats
    assert w.shape == (169, 169)
    assert w.sum() == 1326 * 1225
    counts = np.array([class_combo_count(c) for c in HAND_CLASSES])
    assert counts.sum() == 1326
    # each combo of class i is blocked from exactly 1225 opponent combos in total
    assert np.allclose(w.sum(axis=1), counts * 1225)
    assert np.array_equal(w, w.T)
    # pocket aces vs pocket aces: 6 combos, 1 non-blocking ordered pair each side -> 6 * 1 = 6
    assert w[0, 0] == 6


def test_equity_symmetry(mats):
    e, _ = mats
    assert np.allclose(e + e.T, 1.0, atol=1e-6)
    assert np.allclose(np.diag(e), 0.5)
    assert (e >= 0).all() and (e <= 1).all()


def test_known_cells(mats):
    e, _ = mats
    aa, kk, ako, d2 = (class_index(x) for x in ("AA", "KK", "AKo", "22"))
    assert e[aa, kk] == pytest.approx(0.82, abs=0.01)
    assert 0.465 <= e[ako, d2] <= 0.485
    # 72o is the worst hand: below 50% against everything
    assert (e[class_index("72o")] < 0.5).sum() >= 140


def test_result_shape_and_api():
    r = solve_pushfold(10)
    assert isinstance(r, PushFoldResult)
    assert set(r.push) == set(HAND_CLASSES) == set(r.call)
    d = r.as_dict()
    assert set(d) == {
        "stack_bb", "push", "call", "push_percent", "call_percent",
        "exploitability_bb", "iterations",
    }
    assert all(0.0 <= v <= 1.0 for v in r.push.values())
    with pytest.raises(ValueError):
        solve_pushfold(0.5)


def test_stack_10_chart():
    r = solve_pushfold(10)
    assert 50.0 <= r.push_percent <= 65.0
    assert 30.0 <= r.call_percent <= 42.0
    assert r.exploitability_bb < 0.01
    assert r.push["AA"] == 1.0 and r.call["AA"] == 1.0


@pytest.mark.parametrize("s", [2, 5, 10, 20, 35, 50])
def test_aa_always_and_exploitability(s):
    r = solve_pushfold(s)
    assert r.push["AA"] == pytest.approx(1.0)
    assert r.call["AA"] == pytest.approx(1.0)
    assert r.exploitability_bb < 0.01


def test_72o_never_pushes_at_20():
    assert solve_pushfold(20).push["72o"] == 0.0


def test_push_percent_monotonic():
    pcts = [solve_pushfold(s).push_percent for s in range(5, 21)]
    assert all(a >= b - 1e-6 for a, b in zip(pcts, pcts[1:], strict=False))


def test_solve_is_fast():
    import time

    t = time.perf_counter()
    solve_pushfold(12)
    assert time.perf_counter() - t < 1.0
