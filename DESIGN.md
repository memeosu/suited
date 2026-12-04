---
name: Poker Odds Lab
description: Night Session. A quiet, near-black room, clean white cards and one violet for what is live. Play-money Texas Hold'em for friends, phone first.
colors:
  bg: "oklch(0.145 0.004 286)"
  surface: "oklch(0.215 0.004 286)"
  surface-2: "oklch(0.275 0.005 286)"
  surface-3: "oklch(0.335 0.006 286)"
  text: "oklch(0.97 0.002 286)"
  text-2: "oklch(0.76 0.006 286)"
  text-3: "oklch(0.66 0.008 286)"
  hairline: "oklch(0.6 0.01 286 / 0.28)"
  tint: "oklch(0.78 0.12 295)"
  accent: "oklch(0.97 0.002 286)"
  on-accent: "oklch(0.16 0.004 286)"
  win: "oklch(0.8 0.17 150)"
  lose: "oklch(0.7 0.19 25)"
  card: "oklch(0.995 0 0)"
  card-red: "oklch(0.6 0.21 25)"
typography:
  display:
    fontFamily: "-apple-system, SF Pro Display, Inter, Segoe UI, system-ui, sans-serif"
    fontSize: "clamp(2.5rem, 7.5vw, 4.5rem)"
    fontWeight: 700
    lineHeight: 1.02
    letterSpacing: "-0.035em"
  title:
    fontFamily: "-apple-system, SF Pro Display, Inter, Segoe UI, system-ui, sans-serif"
    fontSize: "1.75rem"
    fontWeight: 700
    letterSpacing: "-0.022em"
  amount:
    fontFamily: "-apple-system, SF Pro Display, Inter, Segoe UI, system-ui, sans-serif"
    fontSize: "2.25rem"
    fontWeight: 300
    letterSpacing: "-0.03em"
  body:
    fontFamily: "-apple-system, SF Pro Text, Inter, Segoe UI, system-ui, sans-serif"
    fontSize: "1.0625rem"
    fontWeight: 400
    lineHeight: 1.5
  caption:
    fontFamily: "-apple-system, SF Pro Text, Inter, Segoe UI, system-ui, sans-serif"
    fontSize: "0.8125rem"
    fontWeight: 400
rounded:
  field: "12px"
  group: "18px"
  sheet: "22px"
  pill: "999px"
components:
  button-primary:
    backgroundColor: "{colors.accent}"
    textColor: "{colors.on-accent}"
    rounded: "{rounded.pill}"
    height: "52px"
  button-secondary:
    backgroundColor: "{colors.surface-2}"
    textColor: "{colors.text}"
    rounded: "{rounded.pill}"
  preset-selected:
    backgroundColor: "{colors.tint}"
    textColor: "{colors.tint}"
    rounded: "{rounded.pill}"
  field:
    backgroundColor: "{colors.surface-2}"
    textColor: "{colors.text}"
    rounded: "{rounded.field}"
  grouped-list:
    backgroundColor: "{colors.surface}"
    rounded: "{rounded.group}"
---

# Poker Odds Lab design

## Overview

Night Session: clean, mature and premium, in the spirit of modern phone poker apps and Apple's own dark-mode interfaces. There is no felt, no rail and no casino ornament. The room is near-black, players are soft avatars, the cards are crisp white, and the numbers are large and light. The quality bar is the best poker apps on the App Store: it should feel native on an iPhone.

## Colors

- The ground is near-black. Surfaces step lighter by level (`surface`, `surface-2`, `surface-3`) the way grouped lists do in dark mode. There are no borders between levels; only `hairline` separators inside a group.
- **One colour, violet (`tint`)**, marks what is live: the acting player's timer ring, your turn, the selected bet amount, focus rings and text links. It is never used as decoration.
- The primary action is a **white pill**. Only one shows at a time.
- `win` and `lose` appear only on hand outcomes.
- Seat avatars use four muted tints (rose, sky, mint, sand) in seat order.

## Typography

- The system font: SF Pro on Apple devices, with Inter everywhere else.
- Headings are bold with tight tracking (-0.02 to -0.035em).
- The pot is shown large and light (weight 300).
- Every amount uses tabular figures.

## Layout

- Phone first, at 375px. On a table screen the other seats sit across the top, with the board and pot in the middle. At the bottom, your seat sits in a grouped panel with your cards at full size.
- On phones the moves sit in a translucent sheet pinned to the bottom. From 64rem the sheet is a static panel and the hand log takes a side column.
- The home page leads with one white and one grey button. The hand coach follows as its own feature section, then the study tools as a single inset grouped list with chevrons.
- The nav is Play, Coach, Odds and Hand charts.

## Elevation & Depth

- Depth comes from lighter surfaces, not shadows.
- Only cards carry a shadow.
- The nav and the action sheet are translucent, blurring the page behind them (`saturate(180%) blur(20px)`).

## Shapes

- Buttons and presets are pills.
- Fields are 12px, groups 18px, and the action sheet's top corners 22px.
- Card corners are 13% of the card's width.

## Components

- **Avatar:** initials on a soft tint. While the seat acts, a violet ring around it drains with the turn timer.
- **Amount:** stacks, bets and the pot. When a number changes it settles into place: a 280ms rise from a slight blur. It is skipped with reduced motion, and the markup is only ever the number.
- **Playing card:** a white face with the rank and a small suit in the top corner and a large suit at the bottom right. The back is graphite with a fine violet weave.
- **Action sheet:** Fold (only when checking isn't free) is grey, Check or Call is white. Quick amounts are grey pills, and the selected one turns violet. A filled Raise field shows its range written out below it.
- **Grouped list:** rows inside one rounded surface, separated by hairlines inset from the left.
- **Hand coach (the featured capability):** it appears in three places.
  - **Coach page:** a feature hero with an example exchange, a "How it answers" three-step list, measured results as large light numbers in one hairline grid, and a live search over the coach's sources.
  - **Home page:** a feature section that links to the Coach page.
  - **In the game:** a chat panel that opens under every finished hand.

  The coach's avatar is a violet speech mark. Your questions are violet bubbles on the right; answers are grey bubbles on the left, with numbered violet citation pills and a sources list. An inset "From the engine" block holds the computed number.
- **Example content:** any made-up hand shown as an example is labelled "Example", and its numbers are the engine's real output for that hand.

## Do's and Don'ts

- Do keep one white primary action per screen and violet only for live state.
- Do keep motion short and eased (`cubic-bezier(0.23, 1, 0.32, 1)`):
  - buttons press to `scale(0.97)`;
  - cards deal in 60ms apart;
  - the action sheet rises with the drawer curve.

  Everything stays under 300ms and respects reduced motion.
- Don't bring back felt, wood, metal, neon or chip art. The numbers carry the money.
- Don't add real-money language, prices or anything that suggests chips can be bought or cashed out.
- Don't use emoji or unicode glyphs as icons. Use the SVG `Icon` component.
