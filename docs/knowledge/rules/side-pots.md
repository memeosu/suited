---
title: Side pots, uncalled chips and odd chips
---

# Side pots, uncalled chips and odd chips

When players have put different amounts into a hand, the chips are split into more than one pot. This happens at private tables. The computer game is heads-up, so it never makes side pots.

## What is a side pot?

A player who is all-in can only win chips that it could match. The engine splits the chips in layers, one for each distinct amount that a seat has put into the hand. The lowest layer is the main pot. Each higher layer is a side pot, and only players who put in at least that much can win it.

Example from an engine run with three players. Their stacks are 500, 1000 and 2000 chips. The button goes all-in for 500. Seat 1 goes all-in for 1000. Seat 2 calls 1000. The first layer is 1500 chips (500 from each player). Seat 0 holds aces and wins it. The second layer is 1000 chips from seats 1 and 2, and seat 1 holds kings and wins it, because seat 2 holds queens. Seat 2 wins nothing.

## Chips nobody can match go back

If one player puts in more than every other player can match, the extra chips are returned when the betting on that street closes.

Example from an engine run with two players. One player has 10,000 chips and the other has 600. The first player raises to 1000. The second player can only call all-in for its 600 chips. The 400 chips above 600 go back to the first player when the street closes. The pot is then 1200 chips, and the winner takes it.

## Odd chips

When a pot does not divide evenly, the odd chips go one at a time to the winners in seat order. The count starts at the first seat after the button.

Example from an engine run with three players, each with 67 chips in. The pot is 201 chips. Seats 1 and 2 tie for the best hand. Seat 0 is the button, so seat 1 is the first seat after it. Seat 1 receives 101 chips and seat 2 receives 100.

## Folded players

A player who folds cannot win the pot. The chips it put in stay in the pots it reached, so they still count for the layers above its total. The result panel lists each pot and its winners, which is the place to check.

## Why this matters

Side pots are a common source of confusion, because a player can win one pot and lose another in the same hand. Read the result layer by layer: the main pot first, then each side pot, from lowest to highest.

This article describes the rules of the study app. It is not advice for real-money games.
