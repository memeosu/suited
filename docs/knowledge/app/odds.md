---
title: Odds page: what are your chances?
url: https://poker-equity-engine.vercel.app/
---

# Odds page: what are your chances?

The odds page is the home page of the app. It shows how often each hand wins, ties or loses against the others. You do not need poker experience to use it.

## What you enter

Choose two cards for yourself and two for each opponent. The page allows up to six players. Each player can use exact cards, or a range of hands such as TT+ or AKs, AKo. Ranges are described in the hand charts article.

You can also add shared cards: three for the flop, then one for the turn and one for the river. A board of one or two cards is refused, because shared cards come in a set of three or more.

## The examples

Five buttons fill the page with a ready-made matchup: aces against kings, ace-king against queens, ace-king against ace-queen, a flush draw against a pair, and jacks against a random hand. Before the flop the page simulates, so its figures are close to the exact ones rather than identical. For example, aces against kings come out at about 82% for the aces and about 18% for the kings.

## Automatic, exact and simulation

The Automatic method simulates before the flop. Once the board has cards, it counts exactly when the number of possibilities is small enough, and simulates otherwise. The Exact method always counts every possibility. With many players or wide ranges that is too much work, and the calculation then fails with a message that suggests simulation instead. The Simulation method deals a set number of random boards. The default is 100,000 random deals.

More random deals make the estimate steadier. Exact results do not change between runs.

## Reading the result

Each player has an equity, which is the average share of the pot. The page also shows the chance of winning outright and the chance of a tie. Equity is the win chance plus the share of the ties.

The equity counts only cards that are still unknown. A card you hold, or one on the board, cannot appear in an opponent's range.

## Limits

Equity is about the cards, not about what players will do. The result does not count later betting, folds or bluffs. Use it to compare hands, not to predict one hand.

The app is for study with no real money. Its results describe the cards, not advice for a real-money game.
