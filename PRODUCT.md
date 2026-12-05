# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

- Primary: a group of 2 to 4 friends having a poker night. One of them creates a private table and
  sends an invite link; the others open it, usually on a phone held upright, often inside Telegram
  as a Mini App. They want to sit down and play within seconds, with no account and no money.
- Secondary: one person playing Texas Hold'em against the computer, as a warm-up before friends
  arrive or as solo practice, then reading the hand review and asking the hand coach.
- Tertiary: someone studying a spot with the odds calculator, hand charts or the all-in-or-fold
  charts.

## Product Purpose

A play-money Texas Hold'em app for friends, with study tools built on a real equity engine.
Success is a poker night that starts from one shared link and runs without anyone explaining
the rules or the interface: everyone can see whose turn it is, what they can do, and what just
happened.

## Positioning

The game sits on its own equity engine. The same engine that deals and settles hands also
computes exact odds, push/fold equilibria and the hand review, and the hand coach cites numbers
from it rather than guessing. No real money ever touches it.

## Operating Context

- Invite links (`/tables?join=…`) and the Telegram Mini App link
  (`https://t.me/memeosuPokerBot/pokernight`) are the main ways in.
- Tables poll the API every 2 seconds; turns have a 30-second timer; the next hand deals after a
  5-second pause; players who go quiet for 90 seconds sit out.
- The free API host sleeps when idle, so the first request can take up to a minute.
- The host (table creator) can remove players and close the table.

## Capabilities and Constraints

- Game: heads-up No-Limit Hold'em against a rule-based computer with three styles (cautious,
  balanced, aggressive), saved between reloads; private tables for 2 to 4 players with side pots,
  short all-ins, a turn timer, sitting out and host controls.
- After a hand: a review of your equity per street and break-even needs, and an AI hand coach
  that answers with engine numbers and cited articles.
- Study tools: odds calculator (hands and ranges), hand-range builder, all-in-or-fold charts. They
  stay as top-level pages in the main navigation, beside Play.
- Hidden cards never leave the server; the UI only ever has the viewer's own cards.
- Stack: Next.js 16 App Router, React 19, TypeScript, Tailwind v4, TanStack Query. Every API
  response is checked with Zod against generated types. Existing URLs must keep working.

## Brand Commitments

- Name in use: "Suited" (a poker term for two cards of one suit). Formerly "Poker Odds Lab". Telegram bot `@memeosuPokerBot`, Mini App name "pokernight".
- Play money only: chips cannot be bought, cashed out or exchanged, and the app must say so
  plainly. No real-money features, no gambling connections, no casino upsell language.
- Look (owner's pin, 2026-12-04): clean, mature and premium, in the spirit of Offsuit and a
  little of Apple's own interfaces. No felt, neon or casino ornament.

## Evidence on Hand

- Live app: https://suited-ai.vercel.app (the old address, https://poker-equity-engine.vercel.app, also works). Real engine output (equity, push/fold
  frequencies, hand review numbers) can be shown.
- No users, testimonials, ratings, player counts or screenshots from real games exist. Do not
  invent them.

## Product Principles

1. Seat to first hand in seconds: an invite link should land a friend at the table, not on a
   form or a marketing page.
2. The table is the product: whose turn, what to call, the pot and the board are readable at a
   glance on a phone.
3. Honest numbers: every percentage comes from the engine; the coach cites its sources.
4. Play money, said plainly, never dressed up as gambling.
5. Study tools stay one tap away and look like part of the same app, not a different site.

## Accessibility & Inclusion

- Cards must be readable by rank and suit without relying on red/black colour alone, and the
  table must work with a keyboard and a screen reader (actions, turn changes and results are
  announced). Respect reduced motion.
