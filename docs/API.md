# API contract (v1)

Base path `/api/v1`. JSON in/out. Errors: HTTP 422 with `{"detail": "<message>"}`.
Card strings like `"As"`, hands `"AsKd"`, ranges `"TT+, AKs"`. Hand classes are the 169 labels
(`"AA"`, `"AKs"`, `"AKo"`, ...) in `pokerengine.ranges.HAND_CLASSES` order (AA=0 ... 22=168).

## POST /equity
Request: `{"players": ["AsAh", "KK, AKs"], "board": "Td7c2h", "dead": "", "method": "auto",
"iterations": 100000, "seed": 42}` (board/dead/method/iterations/seed optional; iterations <= 2,000,000;
2..10 players).
Response: `{"equity": [..], "win": [..], "tie": [..], "stderr": [..], "samples": int,
"method": "exact"|"montecarlo", "players": [..], "board": "Td7c2h", "cached": bool, "elapsed_ms": float}`

## POST /ranges/parse
Request: `{"range": "TT+, AKs"}`
Response: `{"combos": int, "percent": float, "classes": ["AA", ...], "grid": [[float x13] x13]}`
(grid = fraction of each class present, row/col 0 = Ace, suited above diagonal).

## POST /solve/pushfold
Request: `{"stack_bb": 10}` (1 <= stack_bb <= 50; small blind 0.5, big blind 1, no ante).
Response: `{"stack_bb": 10, "push": {"AA": 1.0, ...169}, "call": {"AA": 1.0, ...169},
"push_percent": float, "call_percent": float, "exploitability_bb": float, "iterations": int,
"cached": bool, "elapsed_ms": float}`
Engine function: `pokerengine.solver.pushfold.solve_pushfold(stack_bb: float, iterations: int = ...,
tol: float = ...) -> PushFoldResult` (frozen dataclass with the fields above minus cached/elapsed_ms,
plus `.as_dict()`).

## POST /solve/toy
Request: `{"game": "kuhn"|"leduc", "variant": "cfr"|"cfr+", "iterations": 1000}` (iterations <= 20,000 kuhn, 2,000 leduc).
Response: `{"game": .., "variant": .., "iterations": int, "game_value": float, "exploitability": float,
"curve": [{"iteration": int, "exploitability": float}], "strategy": {infoset: {action: prob}},
"elapsed_ms": float}`

## Games (play money)

The player is seat 0 and the computer seat 1. Exact shapes are in `web/openapi.json` or `/docs`.

| Request | Body | Reply |
|---|---|---|
| `POST /games` | `{"style": "cautious" \| "balanced" \| "aggressive"}` | 201 `{"token", "game"}` |
| `GET /games/{id}` | | the game view |
| `POST /games/{id}/actions` | `{"hand_number", "sequence", "action", "to"?}` | the game view, after the computer replies |
| `POST /games/{id}/hands` | `{"hand_number"}` (the finished hand) | the game view with the next hand |
| `GET /games/{id}/hands/{number}/review` | | equity per street and the price of each call |

- All but `POST /games` need the `X-Player-Token` header. A wrong token gets 404.
- `to` is the total put in on this street after a bet or raise.
- 409: the game has moved on (repeat, double click or second tab). Fetch it again.
- 422: the move is not allowed. 503: the database is unavailable.
- The view never contains the computer's cards unless the hand reached a showdown.
- Reviews are for finished hands only (409 otherwise; 404 for a hand that does not exist). They
  never use the computer's cards. `equity_any` and `equity_strong` are shares from 0 to 1.
  `price` is the share of the final pot that calling paid for, or `null` with no bet to call;
  `verdict` is `above`, `below`, `close` (within 1.5 points) or `depends`.

## Hand coach (play money, needs a model key)

`POST /games/{id}/hands/{number}/coach` with the `X-Player-Token` header and
`{"question": "...", "history": [{"role": "user" | "assistant", "content": "..."}]}` (question
1 to 500 characters, at most 10 earlier turns). The reply is
`{"hand_number", "answer", "refused", "model", "tool_calls", "unverified_numbers"}`.

- The model answers by calling the engine as tools: `review_hand` (this hand's review),
  `equity`, `parse_range` and `pushfold_chart`. Each call's input and output is in
  `tool_calls`, so every number can be traced.
- `unverified_numbers` lists percentages in the answer that match no tool output, the hand
  summary or the question (within 0.6 points). Other numbers (odds, chips) are not checked.
- Enforced by the server, not by the prompt: 409 while the hand is being played, before any
  model call; the model is given only your own view with the computer's cards and showdown
  hand name removed, and never the deck; 404 for a wrong token or a hand that does not exist.
- 429: too many questions from this address (`COACH_RATE_PER_MIN`, `COACH_RATE_BURST`;
  `Retry-After` says when to ask again). 502: the model service failed. 503: no model key set.
- Any OpenAI-compatible chat API works. Settings: `COACH_API_KEY` (or `DEEPSEEK_API_KEY`),
  `COACH_BASE_URL` (default `https://api.deepseek.com`), `COACH_MODEL` (default
  `deepseek-flash`), `COACH_THINKING` (1 or 0), `COACH_EFFORT` (`low`, `high` or `max`),
  `COACH_MAX_ROUNDS` (model calls per question, default 6).
- Quality is measured by `api/evals/` (see `docs/BENCHMARKS_LLM.md`).

## Private tables (play money)

Up to four people play at a table they share by invite code. No computer players. Chips are
free: there is no buying, cashing out, transfer or payment. Exact shapes are in
`web/openapi.json` or `/docs`.

Players (all `/api/v1`):

| Request | Body | Reply |
|---|---|---|
| `POST /players` | `{"name"}` (1 to 24 characters, trimmed) | 201 `{"token", "player": {"id", "name"}}` |
| `POST /players/telegram` | `{"init_data"}` (Telegram Mini App init data) | the same, a new token each time |
| `GET /players/me` | | `{"id", "name"}` |

Tables (all need the `X-Player-Token` header; an unknown token gets 401):

| Request | Body | Reply |
|---|---|---|
| `POST /tables` | `{"name"?}` | 201 table view; the creator takes seat 0 |
| `GET /tables` | | `[{"id", "code", "name", "players", "your_seat"}]`, the caller's tables |
| `GET /tables/join/{code}` | | `{"code", "name", "seats": [name or null] x4}` |
| `POST /tables/join/{code}` | | table view; takes the lowest free seat with the starting stack |
| `GET /tables/{id}` | | table view (poll this every 2 seconds) |
| `POST /tables/{id}/actions` | `{"hand_number", "sequence", "action", "to"?}` | table view |
| `POST /tables/{id}/hands` | `{"hand_number"}` (the last hand seen, 0 before the first) | table view with the next hand, dealt now |
| `POST /tables/{id}/rebuy` | | table view; refills a stack of 0 |
| `POST /tables/{id}/leave` | | 204 |
| `POST /tables/{id}/back` | | table view; stop sitting out after missed turns |
| `POST /tables/{id}/kick` | `{"seat"}` | table view; host only. The player cannot rejoin |
| `POST /tables/{id}/close` | | table view; host only. Ends the game for everyone |

Table view: `{"id", "code", "name", "small_blind", "big_blind", "starting_stack",
"turn_seconds", "you": seat or null, "host": seat or null, "closed", "seats": [null or {"seat",
"player_id", "name", "stack", "leaving", "away"}] x4, "hand": null or {"number", "button", "street", "board", "hole", "pot", "actor",
"sequence", "legal", "players": [null or {"seat", "dealt", "stack", "committed", "total_in",
"folded", "all_in", "hole", "name"}] x4, "events", "result", "turn_deadline"},
"next_hand_at", "can_deal", "can_rebuy"}`.

- Seats are numbered 0 to 3. `seats[].stack` is the chips behind right now, blinds and bets
  included. `players[].hole` is your own cards, or `null`; other seats only show cards after a
  showdown, and never for a folded seat. The deck is never sent.
- `legal` is only set for the seat to act: `{"actions", "call_amount", "min_to", "max_to"}`.
  `min_to` and `max_to` are `null` when no bet or raise is possible (nobody could respond).
  `to` is the total put in on this street after a bet or raise.
- `result` (after a hand): `{"pots": [{"amount", "winners"}], "payouts", "showdown",
  "hand_names"}`. `payouts` is the chips each seat won, not net of what it put in.
- A hand is dealt when at least two seated players have chips, `TABLE_NEXT_HAND_SECONDS`
  (default 5) after the later of the last hand ending and the latest player joining
  (`next_hand_at`; so friends who join within that pause are dealt into the first hand), or at
  once with `POST /tables/{id}/hands`. Players who join during a hand are dealt in next hand.
- A player who has not acted by `turn_deadline` (`TABLE_TURN_SECONDS`, default 30) is checked
  if that is free, otherwise folded. There is no background worker: the next request for the
  table applies it, so a table nobody is looking at does not move.
- `rebuy` needs a stack of 0 and no live hand for the seat (`can_rebuy`). `leave` frees the seat
  at once between hands; during a hand the seat is marked `leaving`, folds when its turn comes
  and is freed when the hand ends. Joining again before then cancels it.
- The host is the player who created the table, or, once they leave, the lowest seat taken.
  `kick` works like `leave` for that seat, and the player's later joins get 403. `close` plays
  every remaining turn of the hand in play at once (check if free, otherwise fold), then deals
  no more: joining, dealing and rebuying get 409, and the table drops out of `GET /tables`.
- A seat is `away` (sitting out) when its player has not sent a request to the table for
  `TABLE_AWAY_SECONDS` (default 90; an open page polls every 2 seconds), or when the timer has
  played two of their turns in a row. Away seats are not dealt in, and if one is in the hand
  its turns are played at once. Opening the page again, or `back` after missed turns, ends it.
  So a table everyone has closed stops dealing instead of running down the clock.
- 403: only the host can remove players or close the table, or you were removed.
- 404: not seated at the table (and the table does not exist, the answer is the same). 409: the
  table moved on (repeat, double click or second tab), the table is full, nothing to rebuy, or
  not enough players to deal. 422: the move is not allowed or not your turn. 503: no database,
  or for Telegram sign-in no `TELEGRAM_BOT_TOKEN`.
- Telegram sign-in checks the init data signature as Telegram documents it, rejects data older
  than 24 hours (401), and creates or reuses the player for that Telegram user id. The bot
  token is only read from the server environment and is never returned or logged. A new
  sign-in replaces the previous token for that player.

## GET /health
`{"status": "ok", "version": "0.1.0"}`
