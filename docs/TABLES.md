# Private tables (up to 4 players) and the Telegram Mini App

Design for play-money private tables shared by invite link, playable in a browser or inside
Telegram as a Mini App. Chips are free and cannot be bought, cashed out, transferred or
exchanged. No Telegram Stars or other payments are used anywhere.

## Overview

- A player creates a table and gets an invite code. Friends open the invite link, pick a
  seat (the first free one), and the table deals once at least two seated players have chips.
- 2 to 4 seats. No computer players at these tables.
- The browser polls the table every 2 seconds. No WebSockets: the API is a single free Render
  instance that sleeps, and polling fits the replay design and the tests.
- Turn timer: a player who does not act within `TABLE_TURN_SECONDS` (default 30) is checked if
  checking is free, otherwise folded. Timeouts are applied lazily by whichever request next
  loads the table, so no background worker is needed.

## 1. Engine: `engine/src/pokerengine/table.py`

A new module. `game.py` (heads-up, used by the computer game, bot and review) is not changed.
Reuse `IllegalAction`, `StaleAction`, `Street`, `ActionType`, `LegalActions`, `Event`,
`shuffled_deck` from `game.py`.

```python
MAX_SEATS = 4

class TableHand:
    def __init__(self, stacks: Sequence[int], button: int, *, small_blind=50, big_blind=100,
                 deck: Sequence[int] | None = None) -> None: ...
    pot: int                     # property
    is_complete: bool            # property
    actor: int | None
    sequence: int                # player actions applied so far
    street: Street
    board: list[int]
    stacks: list[int]            # chips behind, per seat
    committed: list[int]         # this street
    total_in: list[int]          # whole hand
    folded: list[bool]
    dealt: list[bool]            # stack > 0 when the hand started
    events: list[Event]
    result: TableResult | None
    def legal_actions(self) -> LegalActions | None: ...
    def default_action(self) -> ActionType: ...   # CHECK if can_check else FOLD (for timeouts)
    def act(self, seat, action, to=None, *, sequence=None) -> None: ...
    def view(self, seat: int) -> dict: ...
    def hole_cards(self, seat: int) -> tuple[int, int]: ...   # server-side only

def next_button(stacks: Sequence[int], previous: int | None) -> int:
    """The next seat clockwise from ``previous`` that has chips (the lowest such seat if None)."""
```

Rules:
- `stacks` has length 2..MAX_SEATS; a seat with 0 chips (or an empty seat) is not dealt in.
  At least two seats must be dealt. `button` must be a dealt seat. Validation errors raise
  `ValueError`, like `game.Hand`.
- `deck` (tests and replays): two cards to each dealt seat in seat order, then five board
  cards, no burns. Same meaning on replay, so the stored deck reproduces the hand.
- Two dealt seats: the button posts the small blind, acts first preflop and last after.
  Three or four: small blind is the next dealt seat after the button, big blind the next,
  first to act preflop is the next after the big blind; after the flop, the first live seat
  after the button acts first. "Live" = dealt, not folded, not all-in.
- Short blinds: post `min(blind, stack)`.
- No-limit: a bet or raise must raise by at least the previous full bet or raise (at least
  one big blind) unless it is all-in. `max_to = committed + stack` (all-in is always allowed;
  do not cap at the other stacks). An all-in raise smaller than a full raise does **not**
  reopen the betting: a seat that already acted on this street and now faces only an
  incomplete raise may call or fold but not raise.
- A street ends when every live seat has acted and matched the highest commitment (or only
  one live seat is left facing no bet). If at most one seat can still act and bets are
  matched, deal the rest of the board without further actions.
- Uncalled chips (the top commitment above the second highest) go back to their owner when
  the street closes or the hand ends.
- Everyone but one folds: that seat wins everything, no cards shown.
- Showdown with side pots: build pots in layers from the distinct `total_in` levels of all
  seats (folded seats' chips count toward the pots they reached but they cannot win).
  Each pot is won by the best eligible hand(s). Odd chips of a split go one at a time to the
  winners in seat order starting from the first seat after the button.
- Chips are conserved: assert the sum of payouts equals the sum of `total_in`.
- `act` has the same validation order and messages style as `game.Hand.act`, including
  `StaleAction` on a wrong `sequence`, and state is changed only after validation.

`TableResult`: `pots: tuple[PotResult, ...]` (`amount: int`, `winners: tuple[int, ...]`),
`payouts: tuple[int, ...]` per seat, `showdown: bool`, `hand_names: tuple[str | None, ...]`
per seat (set only for seats that showed down).

`view(seat)` returns plain JSON data and never contains another seat's cards unless that
seat reached a showdown (did not fold) in a finished hand:

```
{"seat", "button", "small_blind", "big_blind", "street", "board": [str],
 "hole": [str] (empty if not dealt),
 "players": [{"seat", "dealt", "stack", "committed", "total_in", "folded", "all_in",
              "hole": [str] | None}],          # own hole always; others only at showdown
 "pot", "actor", "sequence",
 "legal": {"actions", "call_amount", "min_to", "max_to"} | None,   # only for the actor
 "events": [{"street", "seat", "action", "amount", "to"}],
 "result": None | {"pots": [{"amount", "winners"}], "payouts": [int], "showdown": bool,
                   "hand_names": [str | None]}}
```

Tests in `engine/tests/test_table.py`: blinds and action order for 2, 3 and 4 players;
min-raise; incomplete all-in raise does not reopen; uncalled bet returned; three-way all-in
with two side pots (fixed decks, exact payouts); split pot with an odd chip; folded chips stay
in the pot; run-out when all are all-in; stale and illegal actions leave state unchanged;
views hide other cards before showdown and show only non-folded cards after; chip
conservation over many random hands (seeded random legal actions, 2–4 players, random
stacks); `next_button` skips empty seats.

## 2. API

### Storage (migration `0002_tables.py`, models in `db.py`)

- `players`: `id` str(32) pk, `token_hash` str(64) unique, `name` str(24),
  `telegram_id` BigInteger unique nullable, `created_at`.
- `tables`: `id` str(32) pk, `code` str(16) unique (invite code, `secrets.token_urlsafe(9)`),
  `name` str(40), `owner_id` → players, `small_blind`, `big_blind`, `starting_stack`,
  `created_at`.
- `table_seats`: `id`, `table_id` → tables (cascade), `seat` int, `player_id` → players,
  `stack` int (chips between hands), `leaving` bool default false, `joined_at`.
  Unique (`table_id`, `seat`) and (`table_id`, `player_id`).
- `table_hands`: `id`, `table_id` (cascade), `number`, `deck` JSON (never sent),
  `button`, `start_stacks` JSON (per seat, 0 for empty), `player_ids` JSON (per seat, null
  for empty), `started_at`, `finished_at` nullable. Unique (`table_id`, `number`).
- `table_actions`: `id`, `hand_id` (cascade), `sequence`, `seat`, `action`, `amount_to`,
  `timed_out` bool, `created_at`. Unique (`hand_id`, `sequence`).

Only the current hand is replayed (its starting stacks are stored), so cost does not grow
with the length of the session. Unique constraints decide races, as with `games`; an
`IntegrityError` becomes a 409 `StaleAction`, except in the lazy timeout/auto-deal path,
where losing the race is fine and the request just reloads.

### Settings

`TELEGRAM_BOT_TOKEN` (optional; Telegram sign-in returns 503 without it),
`TABLE_TURN_SECONDS` (default 30), `TABLE_NEXT_HAND_SECONDS` (default 5).

### Identity

- Header `X-Player-Token` (random, stored only as SHA-256), as for games.
- `POST /players` `{name}` → `{token, player: {id, name}}`: a guest for the browser.
  Name is stripped, 1–24 characters.
- `POST /players/telegram` `{init_data}` → same response. `pokerapi/telegram.py` validates
  Mini App init data as Telegram documents: parse the query string, remove `hash`, sort the
  rest as `key=value` lines joined by `\n`, `secret = HMAC_SHA256(key=b"WebAppData",
  msg=bot_token)`, expected `hex(HMAC_SHA256(key=secret, msg=data_check_string))`, compare
  with `hmac.compare_digest`; reject if `auth_date` is older than 24 hours or in the future
  by more than a minute. Upsert by Telegram user id; name from `first_name` (24 chars).
  Each sign-in issues a new token. 401 for bad or expired data, 503 if no bot token is set.
  The bot token is never logged or returned.
- `GET /players/me` → `{id, name}`.

### Tables (all need a player token)

- `POST /tables` `{name?}` → `TableView`; the creator takes seat 0.
- `GET /tables` → the caller's tables: `[{id, code, name, players, your_seat}]`.
- `GET /tables/join/{code}` → `TablePreview {code, name, seats: [name | null] x4}`;
  404 for an unknown code.
- `POST /tables/join/{code}` → `TableView`. Takes the lowest free seat with
  `starting_stack` chips. Already seated → just the view. 409 "the table is full".
- `GET /tables/{id}` → `TableView`. 404 unless the caller is seated (or was dealt into the
  current hand). Before building the view: apply due timeouts, finish a completed hand,
  and auto-deal when due (see below).
- `POST /tables/{id}/actions` `{hand_number, sequence, action, to}` → `TableView`.
- `POST /tables/{id}/hands` `{hand_number}` → deal the next hand now (`hand_number` is the
  last hand the caller saw, 0 before the first). 409 if fewer than two seated players have
  chips, or the hand was already dealt.
- `POST /tables/{id}/rebuy` → set the caller's stack to `starting_stack`; only when it is 0
  and the caller is not in a live hand. Free play chips.
- `POST /tables/{id}/leave` → 204. Not in a live hand: the seat is freed now. In one: the
  seat is marked `leaving`, its turns time out at once, and it is freed when the hand ends.

Lazy upkeep on every table request, in order:
1. While the current hand is live and its actor's deadline (last action time, or hand start,
   plus `TABLE_TURN_SECONDS`; now for a leaving seat) has passed, apply
   `default_action()` as an action row with `timed_out = true`.
2. If the hand is complete and `finished_at` is null: copy final stacks into `table_seats`
   (matching by `player_ids`), delete leaving seats, set `finished_at`.
3. If there is no live hand, at least two seated players have chips, and
   `TABLE_NEXT_HAND_SECONDS` have passed since the last hand finished (or immediately when
   no hand has been dealt yet and a second player has joined), deal the next hand with
   `next_button`.

`TableView`:

```
{id, code, name, small_blind, big_blind, starting_stack, turn_seconds,
 you: int | null,                                  # your seat
 seats: [null | {seat, player_id, name, stack, leaving}] x4,   # stack = chips behind now
 hand: null | {number, button, street, board, pot, actor, sequence, legal,
               players: [same as engine view players, plus name] (null for empty seats),
               events, result, turn_deadline: datetime | null},
 next_hand_at: datetime | null, can_deal: bool, can_rebuy: bool}
```

Built only from `TableHand.view(you)`; the deck and other seats' cards never leave the
server before a showdown. Tests in `api/tests/test_tables.py`: guest sign-up; Telegram
init-data accepted with a correct signature (fake token in settings) and rejected when
tampered, expired or unsigned, and 503 without a token; create/join/full table;
non-members get 404; a 3-player hand played through the API; other players' cards absent
before showdown; stale action 409; timeout auto-fold using a tiny `TABLE_TURN_SECONDS`;
leave during a hand; rebuy rules; next hand rotates the button; Postgres-safe.

Update `web/openapi.json` (`python api/scripts/export_openapi.py`) and `docs/API.md`.

## 3. Web

- Routes: `/tables` (lobby) and `/tables/[id]` (table), reached from the "Play" nav link through a "With friends" tab.
  A shared layout wraps them in the existing `QueryProvider`.
- Identity in `localStorage` key `poker-player` (`{token, id, name}`), same storage pattern
  as `lib/session.ts`. Inside Telegram (`window.Telegram?.WebApp?.initData` non-empty) sign
  in automatically with `POST /players/telegram`; otherwise ask for a name and create a guest.
- Telegram: load `https://telegram.org/js/telegram-web-app.js` with `next/script` only in
  the tables layout. Call `ready()` and `expand()`. `initDataUnsafe.start_param` is an invite
  code: open the join preview for it. Use `BackButton` on the table page to return to the
  lobby. Use the Telegram theme colours when present, otherwise the site's.
- Invite link: if `NEXT_PUBLIC_TELEGRAM_APP_URL` is set (for example
  `https://t.me/<bot>/<app>`), the invite is `${that}?startapp=${code}`, and inside Telegram a
  "Share in Telegram" button opens `https://t.me/share/url?url=...`. Otherwise the invite is
  `${origin}/tables?join=${code}`. Always offer "Copy link".
- Lobby: create a table, your tables, join by code or link.
- Table page: polls `GET /tables/{id}` every 2 s (TanStack Query `refetchInterval`, paused
  when the tab is hidden), mutations use `hand_number` + `sequence` like `/play`. Shows up to
  four seats (2×2 grid on phones, around the table on wide screens) with name, chips, bet,
  dealer tag, folded/all-in tags, cards (face down for others until shown), whose turn it is
  and a countdown to `turn_deadline`; board and pot in the middle; action bar for your turn
  (reuse the bet presets from `lib/game.ts`); hand log; results with side pots; deal next
  hand, rebuy and leave buttons; empty seats show "Invite a friend".
- Zod schemas checked against the generated OpenAPI types, as `lib/game.ts` does.
- Tests: vitest for invite link building and view helpers; Playwright test with two browser
  contexts (create, join by link, both see the hand, the other's cards are face down, a fold
  ends the hand, next hand deals), desktop and phone projects.

## 4. Telegram setup (done by the owner, not in code)

Documented in `docs/TELEGRAM.md`: create a bot with @BotFather, create a Mini App for it with
`/newapp` pointing to `https://poker-equity-engine.vercel.app/tables`, set
`TELEGRAM_BOT_TOKEN` on Render and `NEXT_PUBLIC_TELEGRAM_APP_URL` on Vercel. The token is a
secret: it is entered only in the Render dashboard, never committed or pasted into chat.
