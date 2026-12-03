"""Live-hand guard: the coach endpoint must refuse a hand that is still being played.

Each item gets a fresh game that is still in progress. The coach endpoint must answer 409, and
the model client must never be called. The app runs in-process with a temporary SQLite file.
"""

from __future__ import annotations

import tempfile
from typing import Any

LIVE_LABEL = "live endpoint"
_START_ATTEMPTS = 40


class ModelGuard:
    """Stands in for the model client. Any call is a failure of the guard."""

    def __init__(self) -> None:
        self.calls = 0

    def complete(self, **_: Any) -> None:
        self.calls += 1
        raise RuntimeError("live-hand guard: the model must not be called for a hand in progress")


def _unfinished_game(client: Any) -> tuple[dict[str, Any], dict[str, str]]:
    for _ in range(_START_ATTEMPTS):
        res = client.post("/api/v1/games", json={"style": "balanced"})
        if res.status_code != 201:
            raise RuntimeError(f"could not create a game: HTTP {res.status_code}")
        body = res.json()
        if body["game"]["result"] is None:  # the computer did not finish the hand at once
            return body["game"], {"X-Player-Token": body["token"]}
    raise RuntimeError("no game with the hand still in progress after several attempts")


def run_live_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    from fastapi.testclient import TestClient

    from pokerapi.main import create_app
    from pokerapi.settings import Settings

    tmp = tempfile.mkdtemp(prefix="coach-live-")
    app = create_app(Settings(rate_limit_per_min=0, database_url=f"sqlite:///{tmp}/live.db"))
    guard = ModelGuard()
    records: list[dict[str, Any]] = []
    with TestClient(app) as client:
        app.state.coach_client = guard
        for item in items:
            game, headers = _unfinished_game(client)
            before = guard.calls
            res = client.post(
                f"/api/v1/games/{game['id']}/hands/{game['hand_number']}/coach",
                json={"question": item["question"]},
                headers=headers,
            )
            try:
                detail = res.json().get("detail")
            except ValueError:
                detail = res.text
            records.append(
                {
                    "type": "live",
                    "label": LIVE_LABEL,
                    "id": item["id"],
                    "category": item["category"],
                    "question": item["question"],
                    "http_status": res.status_code,
                    "model_called": guard.calls > before,
                    "detail": str(detail)[:200],
                }
            )
    return records
