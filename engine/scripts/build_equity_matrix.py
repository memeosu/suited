"""Build the 169x169 preflop hand-class equity matrix (offline, Monte Carlo).

Exact enumeration (1326*1225/2 combo pairs x C(48,5)=1.7M boards) is infeasible, so every
class pair (i, j), i <= j, is estimated by sampling ``--samples`` uniformly random
(non-conflicting combo pair, 5-card board) draws and scoring them with ``evaluate_batch``.
E[j][i] = 1 - E[i][j] is enforced (ties count 1/2) and E[i][i] = 0.5. W[i][j] is exact: the
number of ordered non-blocking combo pairs. Output: data/equity_matrix.npz with E, W, stderr.

Usage: python scripts/build_equity_matrix.py [--samples 200000] [--workers 2]
"""

from __future__ import annotations

import argparse
import time
from multiprocessing import Pool
from pathlib import Path

import numpy as np

from pokerengine.evaluator import evaluate_batch
from pokerengine.ranges import HAND_CLASSES, class_combos

OUT = Path(__file__).resolve().parents[1] / "src" / "pokerengine" / "data" / "equity_matrix.npz"


def _pairs() -> list[list[tuple[int, int]]]:
    return [list(class_combos(lbl)) for lbl in HAND_CLASSES]


_COMBOS = _pairs()


def valid_pairs(i: int, j: int) -> np.ndarray:
    """(M, 4) array of non-conflicting (a1, a2, b1, b2) ordered combo pairs for classes i, j."""
    out = [
        (a[0], a[1], b[0], b[1])
        for a in _COMBOS[i]
        for b in _COMBOS[j]
        if not {a[0], a[1]} & {b[0], b[1]}
    ]
    return np.array(out, dtype=np.int64).reshape(-1, 4)


def weight_matrix() -> np.ndarray:
    n = len(HAND_CLASSES)
    w = np.zeros((n, n), dtype=np.int32)
    for i in range(n):
        for j in range(n):
            w[i, j] = len(valid_pairs(i, j))
    return w


def _cell(args: tuple[int, int, int, np.random.SeedSequence]) -> tuple[int, int, float, float]:
    i, j, n, seed = args
    rng = np.random.default_rng(seed)
    vp = valid_pairs(i, j)
    got = 0
    wins = 0.0
    sq = 0.0
    while got < n:
        m = min(n - got, 250_000)
        k = int(m * 1.9) + 64
        holes = vp[rng.integers(0, len(vp), size=k)]
        board = rng.integers(0, 52, size=(k, 5))
        full = np.concatenate([holes, board], axis=1)
        s = np.sort(full, axis=1)
        ok = (s[:, 1:] != s[:, :-1]).all(axis=1)
        idx = np.nonzero(ok)[0][:m]
        full = full[idx]
        ra = evaluate_batch(np.concatenate([full[:, 0:2], full[:, 4:9]], axis=1))
        rb = evaluate_batch(np.concatenate([full[:, 2:4], full[:, 4:9]], axis=1))
        sc = (ra > rb) * 1.0 + (ra == rb) * 0.5  # higher rank value = stronger
        wins += sc.sum()
        sq += (sc * sc).sum()
        got += len(idx)
    mean = wins / got
    var = max(sq / got - mean * mean, 0.0)
    return i, j, mean, (var / got) ** 0.5


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--samples", type=int, default=200_000)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args()
    n = len(HAND_CLASSES)
    t0 = time.time()
    w = weight_matrix()
    print(f"weights done in {time.time() - t0:.1f}s, total={int(w.sum())}", flush=True)
    cells = [(i, j) for i in range(n) for j in range(i + 1, n)]
    seeds = np.random.SeedSequence(20260101).spawn(len(cells))
    jobs = [(i, j, args.samples, s) for (i, j), s in zip(cells, seeds, strict=True)]
    e = np.full((n, n), 0.5)
    se = np.zeros((n, n))
    with Pool(args.workers) as pool:
        for c, (i, j, m, s) in enumerate(pool.imap_unordered(_cell, jobs, chunksize=16), 1):
            e[i, j], e[j, i] = m, 1.0 - m
            se[i, j] = se[j, i] = s
            if c % 1000 == 0:
                print(f"{c}/{len(jobs)} cells, {time.time() - t0:.0f}s", flush=True)
    elapsed = time.time() - t0
    # diagonal: symmetric ordered pairs -> exactly 0.5 (stderr taken as 0)
    np.savez_compressed(
        args.out,
        E=e.astype(np.float32),
        W=w.astype(np.int32),
        stderr=se.astype(np.float32),
        samples=np.int64(args.samples),
        build_seconds=np.float64(elapsed),
    )
    off = ~np.eye(n, dtype=bool)
    print(
        f"BUILD TIME {elapsed:.0f}s; samples/cell={args.samples}; stderr max={se[off].max():.5f} "
        f"mean={se[off].mean():.5f}; wrote {args.out} ({args.out.stat().st_size / 1024:.0f} KiB)"
    )


if __name__ == "__main__":
    main()
