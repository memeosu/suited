"""The heads-up push/fold equilibrium as a linear program, solved exactly with OR-Tools.

Same game, data and result type as ``pushfold.solve_pushfold`` (CFR+), different method. CFR+
approaches the equilibrium over hundreds of iterations; push/fold is a two-player zero-sum game in
which each player decides once, so its equilibrium is also the optimum of one linear program.

With ``r_i`` the SB class weights, ``A = W * K`` (combo-pair weights times what a call costs the
SB, see ``pushfold._Game``), both divided by the number of deals, ``p_i`` the SB push frequency
and ``q_j`` the BB call frequency, the SB's expected result is::

    EV(p, q) = -0.5 + 1.5 * r.p - p.A.q

The BB answers ``p`` by calling with every class ``j`` where ``(A'p)_j > 0``, so the SB's
guaranteed value is ``-0.5 + 1.5 * r.p - sum_j max(0, (A'p)_j)``. Maximising that is the LP::

    maximise    1.5 * r.p - sum_j u_j
    subject to  u_j >= (A'p)_j,  u_j >= 0,  0 <= p_i <= 1        (169 + 169 variables)

Its optimum is the SB's equilibrium strategy and the game value. The BB's equilibrium strategy
comes from the same solve: ``q_j`` is the dual value (shadow price) of constraint ``j``. Raising
``(A'p)_j`` by one unit costs the SB exactly ``q_j``, which is how often the BB calls with ``j``.

Needs the ``[lp]`` extra (``ortools``). GLOP is OR-Tools' primal-dual simplex solver.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import numpy as np

from ..ranges import HAND_CLASSES
from .pushfold import _COMBOS, _N, MAX_STACK_BB, MIN_STACK_BB, PushFoldResult, _Game

# Frequencies this close to 0 or 1 are snapped, as in the CFR+ solver; the simplex leaves
# round-off of about 1e-12 on values that are exactly 0 or 1.
_SNAP = 1e-9


class LPError(RuntimeError):
    """The solver did not report an optimal solution."""


@dataclass(frozen=True)
class LPSolveInfo:
    """What the solve itself reports, beside the strategies."""

    game_value_bb: float  # the SB's expected result per hand at equilibrium (BB's is minus this)
    simplex_iterations: int
    build_ms: float
    solve_ms: float


def _lp_parts(stack: float) -> tuple[np.ndarray, np.ndarray]:
    """``(r, A)`` scaled to probabilities, so the LP's numbers are all of order one."""
    g = _Game(stack)
    return g.row / g.total, g.wk / g.total


def solve_pushfold_lp_detailed(stack_bb: float) -> tuple[PushFoldResult, LPSolveInfo]:
    """The equilibrium and the solver's own report (game value, iterations, timings)."""
    if not MIN_STACK_BB <= stack_bb <= MAX_STACK_BB:
        raise ValueError(f"stack_bb must be in [{MIN_STACK_BB}, {MAX_STACK_BB}], got {stack_bb}")
    from ortools.linear_solver import pywraplp

    t0 = time.perf_counter()
    r, a = _lp_parts(float(stack_bb))
    solver = pywraplp.Solver.CreateSolver("GLOP")
    if solver is None:  # pragma: no cover - GLOP ships with every OR-Tools wheel
        raise LPError("OR-Tools GLOP is not available")
    push = [solver.NumVar(0.0, 1.0, f"p_{i}") for i in range(_N)]
    excess = [solver.NumVar(0.0, solver.infinity(), f"u_{j}") for j in range(_N)]
    # u_j - (A'p)_j >= 0: the BB's gain from calling with class j, when it is positive.
    rows = []
    for j in range(_N):
        row = solver.Constraint(0.0, solver.infinity(), f"call_{j}")
        row.SetCoefficient(excess[j], 1.0)
        for i in np.flatnonzero(a[:, j]):
            row.SetCoefficient(push[i], -float(a[i, j]))
        rows.append(row)
    objective = solver.Objective()
    for i in range(_N):
        objective.SetCoefficient(push[i], 1.5 * float(r[i]))
        objective.SetCoefficient(excess[i], -1.0)
    objective.SetMaximization()
    t1 = time.perf_counter()
    status = solver.Solve()
    t2 = time.perf_counter()
    if status != pywraplp.Solver.OPTIMAL:
        raise LPError(f"GLOP returned status {status}, not OPTIMAL")

    p = np.array([v.solution_value() for v in push])
    # The dual of a >= row in a maximisation is <= 0 in GLOP's sign convention; the call
    # frequency is its size. Clip the solver's round-off into [0, 1].
    q = np.abs(np.array([c.dual_value() for c in rows]))
    p = _snap(np.clip(p, 0.0, 1.0))
    q = _snap(np.clip(q, 0.0, 1.0))
    g = _Game(float(stack_bb))
    result = PushFoldResult(
        stack_bb=float(stack_bb),
        push={lbl: float(x) for lbl, x in zip(HAND_CLASSES, p, strict=True)},
        call={lbl: float(x) for lbl, x in zip(HAND_CLASSES, q, strict=True)},
        push_percent=float(100.0 * (p @ _COMBOS) / 1326.0),
        call_percent=float(100.0 * (q @ _COMBOS) / 1326.0),
        # Exact up to round-off, which can come out as -1e-17: an exploitability is never below 0.
        exploitability_bb=max(0.0, float(g.exploitability(p, q))),
        iterations=int(solver.iterations()),
    )
    info = LPSolveInfo(
        game_value_bb=float(objective.Value()) - 0.5,
        simplex_iterations=int(solver.iterations()),
        build_ms=1000.0 * (t1 - t0),
        solve_ms=1000.0 * (t2 - t1),
    )
    return result, info


def solve_pushfold_lp(stack_bb: float) -> PushFoldResult:
    """Nash push/call frequencies for the 169 hand classes, from one linear program.

    A drop-in for ``solve_pushfold``: same result type, with ``iterations`` the simplex
    iterations and ``exploitability_bb`` measured the same exact way.
    """
    return solve_pushfold_lp_detailed(stack_bb)[0]


def _snap(x: np.ndarray) -> np.ndarray:
    return np.where(x < _SNAP, 0.0, np.where(x > 1.0 - _SNAP, 1.0, x))
