"""Heads-up NLHE preflop push/fold Nash solver (analysis/education only).

Game: the small blind posts 0.5, the big blind posts 1, effective stack ``S`` bb, no ante.
The SB either folds (loses 0.5) or shoots all-in; the BB then folds (loses 1) or calls and the
hands go to showdown for a pot of ``2S`` (SB net result ``S * (2 * equity - 1)``).

Strategies are per hand class (169 classes, mixed frequencies allowed). Equities and combo
weights come from the precomputed 169x169 matrices in ``pokerengine/data/equity_matrix.npz``
(see ``scripts/build_equity_matrix.py``). The solver runs CFR+ (regret matching+, linear
averaging) on the two-decision game as dense NumPy matrix-vector products and reports the exact
exploitability (mean of both players' best-response gains, in bb) of the returned strategy.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from importlib import resources

import numpy as np

from ..ranges import HAND_CLASSES, class_combo_count

_N = len(HAND_CLASSES)
_SNAP = 1e-4  # frequencies this close to 0/1 are snapped (averaging residue)
_COMBOS = np.array([class_combo_count(lbl) for lbl in HAND_CLASSES], dtype=np.float64)
MIN_STACK_BB = 1.0
MAX_STACK_BB = 100.0


@lru_cache(maxsize=1)
def load_matrices() -> tuple[np.ndarray, np.ndarray]:
    """Return ``(E, W)``: float64 equity matrix and combo-pair weight matrix (169x169)."""
    with resources.files("pokerengine.data").joinpath("equity_matrix.npz").open("rb") as fh:
        with np.load(fh) as z:
            e = z["E"].astype(np.float64)
            w = z["W"].astype(np.float64)
    e = 0.5 * (e + (1.0 - e.T))  # enforce exact antisymmetry (float32 rounding)
    return e, w


@dataclass(frozen=True)
class PushFoldResult:
    stack_bb: float
    push: dict[str, float]
    call: dict[str, float]
    push_percent: float
    call_percent: float
    exploitability_bb: float
    iterations: int

    def as_dict(self) -> dict:
        return {
            "stack_bb": self.stack_bb,
            "push": dict(self.push),
            "call": dict(self.call),
            "push_percent": self.push_percent,
            "call_percent": self.call_percent,
            "exploitability_bb": self.exploitability_bb,
            "iterations": self.iterations,
        }


class _Game:
    """Dense representation of the push/fold game for one stack depth."""

    def __init__(self, stack: float):
        e, w = load_matrices()
        k = 1.0 - stack * (2.0 * e - 1.0)  # SB's loss from BB calling instead of folding
        self.wk = w * k  # (i=SB class, j=BB class)
        self.row = w.sum(axis=1)  # SB class weights
        self.col = w.sum(axis=0)  # BB class weights
        self.total = float(w.sum())
        self.wk_t = np.ascontiguousarray(self.wk.T)

    def sb_gain(self, call: np.ndarray) -> np.ndarray:
        """Per SB class: EV(push) - EV(fold) given the BB call strategy."""
        return 1.5 - (self.wk @ call) / self.row

    def bb_gain(self, push: np.ndarray) -> np.ndarray:
        """Per BB class: EV(call) - EV(fold) (BB payoff) given the SB push strategy."""
        return (self.wk_t @ push) / self.col

    def exploitability(self, push: np.ndarray, call: np.ndarray) -> float:
        """(SB best-response gain + BB best-response gain) / 2, in bb (exact)."""
        w_sb = self.row / self.total
        v_sb = push * self.sb_gain(call) - 0.5  # per-class EV for SB (cond. on class)
        br_sb = np.maximum(self.sb_gain(call), 0.0) - 0.5
        gain_sb = float(w_sb @ (br_sb - v_sb))
        # BB: unnormalised advantage of calling per class, weighted by joint probability
        adv = (self.wk_t @ push) / self.total
        cur = float(call @ adv)
        gain_bb = float(np.maximum(adv, 0.0).sum()) - cur
        return 0.5 * (gain_sb + gain_bb)


def solve_pushfold(
    stack_bb: float, iterations: int = 20000, tol: float = 1e-5
) -> PushFoldResult:
    """Nash push/call frequencies for each of the 169 hand classes at ``stack_bb`` effective bb.

    Runs CFR+ until the exploitability (bb) drops below ``tol`` or ``iterations`` is reached.
    """
    if not MIN_STACK_BB <= stack_bb <= MAX_STACK_BB:
        raise ValueError(f"stack_bb must be in [{MIN_STACK_BB}, {MAX_STACK_BB}], got {stack_bb}")
    g = _Game(float(stack_bb))
    q_push = np.zeros(_N)  # cumulative regret for "push" (fold regret is its negation, RM+)
    q_fold_s = np.zeros(_N)
    q_call = np.zeros(_N)
    q_fold_b = np.zeros(_N)
    push = np.full(_N, 0.5)
    call = np.full(_N, 0.5)
    sum_push = np.zeros(_N)
    sum_call = np.zeros(_N)
    wsum = 0.0
    check = 25
    best = (np.inf, push, call)
    done = 0
    for t in range(1, iterations + 1):
        d_s = g.sb_gain(call)
        d_b = g.bb_gain(push)
        # regret updates: value of action minus value of current mixed strategy
        v_s = push * d_s
        q_push = np.maximum(q_push + d_s - v_s, 0.0)
        q_fold_s = np.maximum(q_fold_s - v_s, 0.0)
        v_b = call * d_b
        q_call = np.maximum(q_call + d_b - v_b, 0.0)
        q_fold_b = np.maximum(q_fold_b - v_b, 0.0)
        # linear averaging of the strategies played this iteration
        sum_push += t * push
        sum_call += t * call
        wsum += t
        den_s = q_push + q_fold_s
        den_b = q_call + q_fold_b
        push = np.divide(q_push, den_s, out=np.full(_N, 0.5), where=den_s > 0)
        call = np.divide(q_call, den_b, out=np.full(_N, 0.5), where=den_b > 0)
        done = t
        if t % check == 0 or t == iterations:
            ap, ac = sum_push / wsum, sum_call / wsum
            ex = g.exploitability(ap, ac)
            if ex < best[0]:
                best = (ex, ap, ac)
            if best[0] < tol:
                break
    ex, ap, ac = best
    ap = np.clip(ap, 0.0, 1.0)
    ac = np.clip(ac, 0.0, 1.0)
    ap = np.where(ap < _SNAP, 0.0, np.where(ap > 1 - _SNAP, 1.0, ap))
    ac = np.where(ac < _SNAP, 0.0, np.where(ac > 1 - _SNAP, 1.0, ac))
    ex = g.exploitability(ap, ac)
    return PushFoldResult(
        stack_bb=float(stack_bb),
        push={lbl: float(x) for lbl, x in zip(HAND_CLASSES, ap, strict=True)},
        call={lbl: float(x) for lbl, x in zip(HAND_CLASSES, ac, strict=True)},
        push_percent=float(100.0 * (ap @ _COMBOS) / 1326.0),
        call_percent=float(100.0 * (ac @ _COMBOS) / 1326.0),
        exploitability_bb=float(ex),
        iterations=done,
    )
