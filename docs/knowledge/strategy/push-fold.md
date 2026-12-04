---
title: Short stacks: all-in or fold
---

# Short stacks: all-in or fold

With only a few big blinds behind, the choice is often between going all-in and folding. The app's push/fold chart shows the best strategy for that choice in a simple two-player game. This article explains what the chart models, what it shows and what it leaves out.

## The model

The small blind, who holds the button, posts half a big blind. The big blind posts one. Both players have the same effective stack, counted in big blinds. The small blind either folds, losing its half blind, or goes all-in. The big blind then either folds, losing its blind, or calls. If it calls, the two hands go to a showdown for a pot of twice the stack. There are no antes, no limps and no raises beyond the all-in.

## What the chart shows

The chart gives two numbers for each of the 169 hand types. One is how often the small blind pushes (goes all-in) with that type. The other is how often the big blind calls with that type. The solver uses CFR+, so a type can be pushed or called only some of the time.

Percent of all 1,326 combos, from engine runs:

- 5 big blinds: push about 72%, call about 62%.
- 10 big blinds: push about 58%, call about 37%.
- 20 big blinds: push about 40%, call about 22%.
- 25 big blinds: push about 36%, call about 17%.

Shorter stacks push more hands. At 10 big blinds, 111 of the 169 hand types are pushed at least 99% of the time, and 34 are pushed only part of the time. At 20 big blinds, 79 types are pushed at least 99% of the time.

Some examples at 10 big blinds. Seven-two offsuit is never pushed or called. Seven-six suited is pushed in practically every case but never called. At 20 big blinds, ace-two offsuit is always pushed but never called.

## Is the chart unbeatable?

The chart's exploitability at 10 big blinds is about 0.000005 big blinds, which is essentially zero. Within this model, a strategy that exploits it gains almost nothing. The app calls the chart a strategy that cannot be beaten, and that holds only inside the model above.

Real games differ. Players limp, raise, use antes and play after the flop. The equities in the solver's table come from simulation, so the chart is an approximation of the exact game.

## Using the chart to learn

Use the chart to see the shape of the strategy. Pushing gets wider as the stack shrinks. At 10 big blinds, seven-two offsuit is never pushed. Seven-six suited, which wins about 45% against a random hand compared with about 35% for seven-two offsuit, is pushed in practically every case.

Use it as study material with play chips. Its numbers describe one simplified game and are not advice for real-money play.
