# Benchmarks

Produced by `engine/bench/bench_evaluator.py` and `engine/bench/bench_equity.py`
(`cd engine && .venv/bin/python bench/bench_evaluator.py`). Numbers are from one run
(evaluator: best of 3).

**Machine:** Intel Xeon @ 2.30 GHz (cloud VM, 2 vCPUs, 7 GB RAM), Linux, CPython 3.13,
NumPy (see `pip list`), single process / single thread, no numba.

## Hand evaluator (lookup-table based, rank space 0..7461)

| cards | batch (`evaluate_batch`, 2M hands) | scalar (`evaluate`) |
|------:|-----------------------------------:|--------------------:|
| 5 | 11.3 M evals/s | 1.78 M evals/s |
| 6 | 10.4 M evals/s | 1.44 M evals/s |
| 7 | 9.7 M evals/s | 1.16 M evals/s |

Table build at import is about 0.3 s.

Correctness: all C(52,5) = 2,598,960 five-card hands and all C(52,7) = 133,784,560
seven-card hands were enumerated; category counts match the standard values
(7-card exhaustive test takes about 21 s and is marked `slow`).

Independent cross-check (`engine/tests/test_crosscheck.py`): the engine is compared with
eval7, a separate evaluator, with cards passed only as text. Every 5-card hand gets the same
category and the same order and ties (7,462 distinct ranks on both sides); 210,000 random
5-, 6- and 7-card hands, some drawn from narrow decks to force flushes, straights and wheels,
agree too. Exact equity, counted independently over every runout with eval7 ranking each
showdown, matches the engine to 1e-9 on 360 random flop, turn and river spots, six
hand-against-range spots and two full preflop enumerations. Range text expands to the same
combos in both. Breaking the engine's wheel on purpose fails 9 of these tests.

## Equity

| scenario | time | samples |
|---|---:|---:|
| preflop exact HU (AcAd vs KhKs) | 0.725 s | 1,712,304 boards |
| preflop exact 3-way (AsAh, KsKh, 7d7c) | 0.696 s | 1,370,754 boards |
| flop exact HU (AsKs vs QdQh, Jd7c2h) | 0.001 s | 990 boards |
| Monte Carlo 100k, HU hands | 0.082 s | 100,000 |
| Monte Carlo 100k, 6 players | 0.122 s | 100,000 |
| Monte Carlo 100k, range vs range (TT+,AKs,AQs vs 22-99,ATs+,KQs) | 0.080 s | 100,000 |
| Monte Carlo 100k, AA vs KK (all suit combos) | 0.075 s | 100,000 |
| Monte Carlo 100k, ~30% range vs random hand | 0.082 s | 100,000 |
| flop exact range vs range (QQ+,AKs vs JJ-77,AQs on Td5c2d) | 0.176 s | 647,460 (hands x boards) |

Reference values (exact enumeration, cross-checked against an independent scalar Monte
Carlo and the batch Monte Carlo): AcAd vs KhKs = 81.26%; AsAh vs KsKh = 82.64%; AA vs KK
over all suit combinations = 81.9-82.0% (the commonly quoted ~81.9%); AhKh vs QcQd = 46.21%.
