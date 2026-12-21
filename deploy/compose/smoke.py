"""Smoke test for the docker compose stack: every service, reached the way a visitor would.

    docker compose up -d --build --wait
    python deploy/compose/smoke.py            # site, API, engine, cache, document search, a game
    python deploy/compose/smoke.py --coach    # also ask the coach (needs its model running)

Standard library only, so it runs anywhere Python does. Exits 1 at the first failure.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request
from typing import Any


def call(
    method: str,
    url: str,
    body: Any = None,
    headers: dict[str, str] | None = None,
    timeout: float = 30,
) -> tuple[int, Any]:
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={"content-type": "application/json", **(headers or {})},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            kind = resp.headers.get("content-type", "")
            return resp.status, json.loads(raw) if "json" in kind else raw.decode(
                "utf-8", "replace"
            )
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"{'ok  ' if ok else 'FAIL'} {name}{': ' + detail if detail else ''}")
    if not ok:
        sys.exit(1)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--api", default="http://localhost:8000")
    p.add_argument("--web", default="http://localhost:3000")
    p.add_argument("--coach", action="store_true", help="also ask the coach a question")
    args = p.parse_args(argv)
    # Model answers can hold characters a Windows console cannot show.
    sys.stdout.reconfigure(errors="replace")
    api = args.api.rstrip("/") + "/api/v1"

    status, body = call("GET", args.api.rstrip("/") + "/health")
    check("api health", status == 200 and body.get("status") == "ok", str(body))

    status, page = call("GET", args.web)
    check("web page", status == 200 and "<html" in page.lower(), f"HTTP {status}")
    # The site's API address is baked into its scripts at build time; a wrong one only shows
    # when a visitor clicks something, so look for it in the scripts the page loads.
    scripts = re.findall(r'src="(/_next/static/[^"]+\.js)"', page)
    baked = any(api in call("GET", args.web.rstrip("/") + src)[1] for src in scripts)
    check("web points at the API", baked, f"{api} in {len(scripts)} scripts")

    spec = {"players": ["AsKs", "QhQd"], "board": "Qs7d2c"}
    status, first = call("POST", f"{api}/equity", spec)
    check(
        "equity",
        status == 200 and len(first.get("equity", [])) == 2,
        f"{first.get('equity')} by {first.get('method')}",
    )
    status, again = call("POST", f"{api}/equity", spec)
    check("equity cached", status == 200 and again.get("cached") is True)

    status, found = call(
        "GET", f"{api}/docs/search?q=what+does+raise+to+mean&k=3&method=vector"
    )
    hits = found.get("hits", []) if isinstance(found, dict) else []
    check(
        "document search (vector)",
        status == 200 and len(hits) > 0,
        hits[0]["title"] if hits else str(found)[:200],
    )

    status, created = call("POST", f"{api}/games", {})
    check("new game", status in (200, 201) and "token" in created, f"HTTP {status}")
    token, game = created["token"], created["game"]
    auth = {"X-Player-Token": token}
    move = {
        "hand_number": game["hand_number"],
        "sequence": game["sequence"],
        "action": "fold",
    }
    status, after = call("POST", f"{api}/games/{game['id']}/actions", move, auth)
    result = after.get("game", after).get("result") if isinstance(after, dict) else None
    check(
        "play a hand (fold)",
        status == 200 and bool(result),
        f"HTTP {status}, result {result}",
    )
    status, saved = call("GET", f"{api}/games/{game['id']}", headers=auth)
    kept = saved.get("game", saved).get("result") if isinstance(saved, dict) else None
    check(
        "game saved", status == 200 and kept == result, "the finished hand reads back"
    )

    if args.coach:
        started = time.monotonic()
        status, reply = call(
            "POST",
            f"{api}/games/{game['id']}/hands/1/coach",
            {"question": "Was folding that hand a good play?"},
            auth,
            timeout=300,
        )
        text = reply.get("answer", "") if isinstance(reply, dict) else str(reply)
        check(
            "coach answer",
            status == 200 and bool(text),
            f"{time.monotonic() - started:.1f} s: {text[:160]!r}",
        )

    print("all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
