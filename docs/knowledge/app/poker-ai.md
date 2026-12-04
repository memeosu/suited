---
title: Poker AI page: watch a solver learn Kuhn and Leduc poker
url: https://poker-equity-engine.vercel.app/solvers
---

# Poker AI page: watch a solver learn Kuhn and Leduc poker

The Poker AI page lets you train a small solver and watch it learn. The solver plays a simplified card game against itself, and after each practice game it adjusts its strategy. The page shows how its mistakes shrink.

## Choose a game

Kuhn poker uses three cards (jack, queen and king) and one bet. It is tiny, but it shows real ideas such as bluffing. Leduc poker uses six cards and two betting rounds, with one card shared between the players. It is a step closer to real poker.

## Choose a method

Standard is the basic method, called CFR. Faster uses CFR+, which reaches a low exploitability in fewer practice games. The article on counterfactual regret minimization explains the difference.

## Set the number of practice games

You can run up to 20,000 practice games for Kuhn poker and up to 2,000 for Leduc poker. More games give a closer result but take longer.

## Read the results

The summary gives a skill label, the exploitability and the game value. Exploitability is zero for a perfect strategy. The game value is the average result for the first player, in chips. In Kuhn poker, the exact value is minus 1/18, about minus 0.0556.

The curve shows the exploitability at several points during training. A line going down means fewer mistakes.

The table lists each situation the solver can face, with the share of time it picks each move. A mix such as 70% and 30% is deliberate. It keeps opponents guessing.

## What it is not

The page is a demonstration on tiny games. The results describe those games, not a strategy for real poker. The app is for study with no real money.
