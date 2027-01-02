"""Turn recorded conversations into training text, rendered by the server that will run the model.

Ollama rewrites tool definitions (key order, for one), so text built by another copy of the chat
template would differ from what the model sees in use. Asking Ollama to render each conversation
makes the two the same by construction.

Each row becomes parts: ``{"text": ..., "train": bool}``. Only the assistant's words are trained
on: its tool call, its answer, and the end-of-turn marker after each.
"""

from __future__ import annotations

import json
import urllib.request
from typing import Any

from pokerapi.coach.tools import tool_specs

URL = "http://127.0.0.1:11434/api/chat"  # "localhost" waits 2 s on IPv6 each time
OPEN, CLOSE = "<|im_start|>assistant\n", "<|im_end|>"


def native(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """OpenAI-style messages as Ollama's own API takes them: tool arguments are an object."""
    out = []
    for m in messages:
        if m.get("tool_calls"):
            calls = [
                {
                    "function": {
                        "name": c["function"]["name"],
                        "arguments": json.loads(c["function"]["arguments"]),
                    }
                }
                for c in m["tool_calls"]
            ]
            out.append(
                {"role": "assistant", "content": m.get("content") or "", "tool_calls": calls}
            )
        else:
            out.append({"role": m["role"], "content": m["content"]})
    return out


def render_prompt(model: str, messages: list[dict[str, Any]], url: str = URL) -> str:
    """The exact text the model is given before it writes its next message."""
    body = {
        "model": model,
        "messages": native(messages),
        "tools": tool_specs(with_docs=True),
        "stream": False,
        "_debug_render_only": True,
    }
    request = urllib.request.Request(
        url, json.dumps(body).encode(), {"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=120) as response:
        return json.load(response)["_debug_info"]["rendered_template"]


def split_parts(prompt: str, answer: str) -> list[dict[str, Any]]:
    """Mark the assistant turns already in ``prompt``, and ``answer`` after it, as trained text."""
    if not prompt.endswith(OPEN):
        raise ValueError("the prompt does not end where the model starts to write")
    parts: list[dict[str, Any]] = []
    start = 0
    while (at := prompt.find(OPEN, start)) != -1 and at + len(OPEN) < len(prompt):
        begin = at + len(OPEN)
        end = prompt.index(CLOSE, begin) + len(CLOSE)
        parts.append({"text": prompt[start:begin], "train": False})
        parts.append({"text": prompt[begin:end], "train": True})
        start = end
    parts.append({"text": prompt[start:], "train": False})
    parts.append({"text": answer.strip() + CLOSE, "train": True})
    return parts
