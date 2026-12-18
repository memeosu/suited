---
title: Blockers and card removal
---

# Blockers and card removal

The cards in your hand cannot be in your opponent's hand. A card you hold that removes some of the opponent's possible hands is called a blocker. Counting this effect is called card removal. It changes how likely the opponent's strong hands are.

## How do blockers change the count of hands?

Each starting hand comes in a set number of card combinations, as the ranges and combos article explains. Ace-king has 16 combos. If you hold the ace of spades, every combo with that ace is gone, and only 12 remain. Pocket aces has 6 combos, and with one ace in your hand only 3 remain. One card can halve the chance that the opponent holds a pair of that rank.

## The nut flush blocker

On a board of king, 9 and 4 of hearts, an opponent with any two hearts has a flush. There are 45 such two-heart combos among the unseen cards. Only 9 of them include the ace of hearts, which makes the best possible flush. If you hold the ace of hearts, the opponent cannot have the best flush at all, even though you may not have a flush yourself.

## Why do blockers matter for bluffs?

A bluff works when the opponent folds. Holding a card that removes their strongest hands makes them less likely to have a hand that cannot fold. Holding the ace of hearts on a three-heart board is a classic example: the opponent cannot hold the nut flush. A blocker does not make a bluff good on its own. It shifts the odds a little, and the rest of the hand still has to make sense.

## Why do blockers matter for calls?

When deciding whether to call, blockers work the other way too. If your cards remove the hands the opponent would bluff with, their bet is more likely to be strong. If your cards remove their strong hands, a call becomes a little better.

## How big is the effect?

The effect is real but usually modest. It matters most for hands with few combos, such as specific pairs, and on boards where only a few hands are very strong. It matters less when the opponent's range is wide, because removing a few combos barely changes it.

## Card removal in the engine

The equity engine always removes known cards: yours and the board's. That is why one matchup can show slightly different numbers on different boards, and why the range tools count combos after removing dead cards. The hand coach's read of the computer's range also leaves out every hand that shares a card with yours or the board.

This article describes the study app. It is not advice for real-money games.
