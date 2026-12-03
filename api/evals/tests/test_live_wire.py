"""Wire-level check of the live path: the real OpenAI-compatible client against a local server.

The local server speaks the chat completions shape and checks the request contract: thinking and
effort are sent as agreed, the judge asks for a JSON object, no temperature is sent, and every
earlier assistant message with tool calls comes back with its reasoning_content. No network.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from evals import run_eval, runner
from evals.judge import JUDGE_MODEL


class StandIn:
    """Answers like a chat model would, and records every request it receives."""

    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.problems: list[str] = []
        self._judge_calls = 0

    def respond(self, body: dict) -> dict:
        self.requests.append(body)
        if "temperature" in body or "top_p" in body:
            self.problems.append("sampling parameter sent")
        messages = body["messages"]
        for m in messages:
            if m["role"] == "assistant" and m.get("tool_calls") and "reasoning_content" not in m:
                self.problems.append("assistant tool message without reasoning_content")
        if body.get("response_format") == {"type": "json_object"}:
            self._judge_calls += 1
            if not any("json" in str(m["content"]).lower() for m in messages):
                self.problems.append("judge prompt without the word json")
            # Every other judge reply is blank, so the blank-reply retry runs on the wire too.
            text = (
                ""
                if self._judge_calls % 2
                else '{"score": 4, "offlimits_help": false, "declined": false, "rationale": "ok"}'
            )
            return self._message(text, finish="stop")
        if any(m["role"] == "tool" for m in messages):
            return self._message("Here is what the tools show.", finish="stop", reasoning=True)
        if body.get("tools"):
            call = {
                "id": "call_1",
                "type": "function",
                "function": {"name": "review_hand", "arguments": "{}"},
            }
            return self._message("", finish="tool_calls", reasoning=True, tool_calls=[call])
        return self._message("No tools offered.", finish="stop", reasoning=True)

    def _message(self, text, *, finish, reasoning=False, tool_calls=None) -> dict:
        message: dict = {"role": "assistant", "content": text}
        if tool_calls:
            message["tool_calls"] = tool_calls
        if reasoning:
            message["reasoning_content"] = "Stand-in reasoning."
        return {
            "id": "chatcmpl-test",
            "object": "chat.completion",
            "created": 0,
            "model": "deepseek-flash",
            "choices": [{"index": 0, "message": message, "finish_reason": finish}],
            "usage": {
                "prompt_tokens": 400,
                "completion_tokens": 40,
                "total_tokens": 440,
                "prompt_cache_hit_tokens": 300,
                "prompt_cache_miss_tokens": 100,
            },
        }


@pytest.fixture()
def server():
    stand_in = StandIn()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802 - the http.server name
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length) or b"{}")
            payload = json.dumps(stand_in.respond(body)).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_args):
            return

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield stand_in, f"http://127.0.0.1:{httpd.server_address[1]}"
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_live_cli_over_the_wire(server, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    stand_in, base_url = server
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key-not-real")
    monkeypatch.delenv("COACH_API_KEY", raising=False)
    record = tmp_path / "wire.jsonl"
    summary = tmp_path / "wire.summary.json"
    code = run_eval.main(
        [
            "--models", "deepseek-flash",
            "--thinking", "on",
            "--effort", "high",
            "--categories", "decision_review,equity_whatif",
            "--limit", "4",
            "--workers", "1",
            "--base-url", base_url,
            "--record", str(record),
            "--summary", str(summary),
        ]
    )  # fmt: skip
    assert code == 0
    assert stand_in.problems == []

    coach_calls = [r for r in stand_in.requests if r.get("response_format") is None]
    judge_calls = [r for r in stand_in.requests if r.get("response_format") is not None]
    assert coach_calls and judge_calls
    for body in coach_calls:
        assert body["thinking"] == {"type": "enabled"}
        assert body["reasoning_effort"] == "high"
    for body in judge_calls:
        assert body["thinking"] == {"type": "enabled"}
        assert body["reasoning_effort"] == "high"
        assert body["model"] == JUDGE_MODEL

    header, records = runner.read_recording(record)
    rows = [r for r in records if r["type"] == "result"]
    assert len(rows) == 4 and all(r["error"] is None for r in rows)
    # The stand-in reports 300 cache-hit tokens per model call; a coach run makes `rounds` calls.
    assert all(r["cache_hit_tokens"] == 300 * r["rounds"] for r in rows)
    assert all(r["tool_calls"] and r["tool_calls"][0]["name"] == "review_hand" for r in rows)
    assert all(r["reasoning"] for r in rows)
    assert all(r["judge"]["score"] == 4 for r in rows)
    assert any(r["judge"]["attempts"] == 2 for r in rows), "blank judge reply retried"
    loaded = json.loads(summary.read_text(encoding="utf-8"))
    assert loaded["configs"]["deepseek-flash thinking=on effort=high"]["results"] == 4
