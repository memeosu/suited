---
title: Equity and pot odds
---

# Equity and pot odds

Equity is your average share of the pot. Pot odds are the share of the final pot that a call would pay for. Comparing the two tells you whether a call breaks even.

## What is equity?

Equity is the share of the pot you would win on average if the remaining cards were dealt many times. A win counts as 1, a tie is split between the tied players, and a loss counts as 0.

The app's equity tool counts every possible runout when it can. When there are too many, it deals random boards instead, and the engine reports a standard error for that estimate. The odds page labels these two methods as exact and simulation.

Some exact results from the engine, with no board, for two players:

- Pocket aces against pocket kings: about 82% for the aces. They win outright about 81.7% of the time and tie about 0.5%.
- Ace-king suited against queens: about 46% for the ace-king and about 54% for the queens.
- Ace-king offsuit against ace-queen offsuit: about 74% for the ace-king.

On a flop of 2 of hearts, 7 of hearts and jack of clubs, the ace-king of hearts has a flush draw. Against pocket queens it is about 54% to the draw and about 46% to the queens.

Against a random hand, pocket jacks have about 77% equity, from a simulation of 400,000 deals.

## What are pot odds?

Pot odds compare the call with the pot after you call. The price is the call divided by the pot after the call.

Example: the pot holds 300 chips, including a 100-chip bet from your opponent. Calling costs 100, so the pot after your call is 400. The price is 100 out of 400, which is 25%. If your equity is above 25%, the call breaks even or better, before any later betting.

## Comparing the two

When your equity is higher than the price, a call wins more than it costs over many repeats. When it is lower, the call loses on average. Close results need care, because the numbers ignore future bets.

The hand review panel in the app shows the price of each call and compares it with your equity. Its own notes say that this comparison ignores later betting and raises, so it is not a verdict on the best move.

## Limits

Equity against a random hand is often too high when the opponent has bet, because a bet usually means a stronger hand than random. Pot odds also ignore the chance to raise later. Use the numbers as a starting point, not as a full answer.

This article describes the study app and its engine. It is not advice for real-money games.
