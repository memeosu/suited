---
title: Counterfactual regret minimization (CFR)
---

# Counterfactual regret minimization (CFR)

CFR is the method behind the engine's Kuhn and Leduc solvers, and the push/fold solver. It plays a game against itself many times and, after each pass, shifts probability toward actions that would have done better. The Kuhn and Leduc solvers live in the engine library and its tests; in the app, CFR powers the All-in or fold charts.

## The idea

At each decision point, the solver tracks regret for each action. Regret is how much better that action would have done than the strategy actually played. The solver then plays each action in proportion to its positive regret. Over many passes, the average of the strategies approaches an equilibrium.

## CFR and CFR+

The standard variant, "cfr", keeps regrets that are negative. CFR+ resets them to zero when they fall below zero, updates the two players in turn, and gives later passes more weight in the average. The engine chooses between them with the variant name "cfr" or "cfr+".

## How fast does each one converge?

Engine benchmark runs, measured as exploitability in chips:

- Kuhn poker after 1,000 passes: standard CFR about 0.0073, CFR+ about 0.000087.
- Leduc poker after 5,000 passes: standard CFR about 0.0145, CFR+ about 0.000015.

CFR+ gets much closer to an equilibrium in the same number of passes. In Leduc it reaches about 0.00025 after 1,000 passes, while standard CFR is still about 0.0145 after 5,000.

## Limits

Kuhn and Leduc are small games with few decisions. The push/fold solver uses CFR+ on the 169 hand types instead of on individual cards, which keeps it fast. The engine builds the whole game tree in memory, so the same code would not scale to full Texas Hold'em.

## Reading the strategy

The solver's result lists each situation and how often each move is chosen. In one Kuhn run with 20,000 iterations, the first player holding a king bet about 67% of the time. A mixed frequency like that is normal, and it is part of what makes the strategy hard to predict.

This article describes the study app and its solver. It is not advice for real-money games.
