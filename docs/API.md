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

## GET /health
`{"status": "ok", "version": "0.1.0"}`
