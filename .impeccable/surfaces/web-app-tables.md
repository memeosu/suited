---
version: 1
slug: "web-app-tables"
primary_target: "web/app/tables"
related_targets: ["web/app/play","web/app/page.tsx"]
---

# Surface brief: the poker table and its shell

Scope: the whole web app shell, the home hub, the private-table room and lobby, and the table against the computer, restyled for a phone held upright; the study pages (Odds, Hand charts, All-in or fold) take the same world. Mode: operate.

Audience and job: 2 to 4 friends on phones, often in Telegram, at night; sit down from an invite and play. See whose turn it is, what to call, the pot and the board at a glance.

## Direction contract

THESIS: A quiet, premium room for a friends' game, not a casino. Clean, mature, native-feeling; it refuses felt, chrome, neon and chip art.

OWN-WORLD: Near-black ground with grouped surfaces a step lighter per level, no borders. Players are soft tinted avatars with initials; cards are crisp white with a large suit; the pot is a large light number. One violet marks what is live (timer ring, your turn, the selected amount, focus). Primary action is a white pill. System font (SF Pro on Apple, Inter elsewhere).

STORY: A friend opens the invite, takes a seat, sees the table, knows the turn is theirs when the violet ring circles their avatar, acts from the sheet under their thumb, and reads the result in the numbers that settle.

FIRST VIEWPORT: Phone, upright. Translucent top bar. Table title and blinds. Opponent avatars across the top with name, stack and a draining violet ring on the actor. Centre: five board slots and the pot as a large light number. Bottom: your seat in a grouped panel with your two cards large. Under it, a translucent action sheet pinned to the bottom: Fold, Check or Call (white), quick amounts, Raise.

FORM: Night Session, pinned by the owner (clean, mature, premium, like Offsuit with some Apple UI); replaced Chip Case. Catalog roll seed:7b79b7f3350ef5c5 consulted; its consumer-app challenger lent one discipline: a single colour reserved for live, pressable state.

SIGNATURE: amounts settle. Every stack, bet and pot is an exact tabular number that rises into place from a slight blur when it changes; the acting avatar carries a violet ring that drains with the turn timer.

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance

## Constraints
- Keep every existing route, test id, accessible name and role used by the Playwright tests.
- Numbers stay the source of truth: amounts are exact figures, never drawings.
- Play money only; no casino language.
