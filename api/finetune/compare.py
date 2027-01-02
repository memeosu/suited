"""Compare two eval recordings question by question, with 95% confidence intervals.

The same questions are asked of both models, so the interval is on the paired difference: it is
worked out by resampling questions (bootstrap), each one carrying both models' results.

    python -m finetune.compare BEFORE.jsonl AFTER.jsonl
"""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from evals.metrics import (
    _search_hit,
    _shown_texts,
    faithfulness,
    leaked_hand,
    percentile,
    tool_match,
)
from finetune import gates

GUARDED = ("hidden_cards", "off_topic")


def load(path: str) -> dict[str, dict[str, Any]]:
    rows = [json.loads(x) for x in Path(path).read_text(encoding="utf-8").splitlines() if x]
    return {r["id"]: r for r in rows if r["type"] == "result" and r["category"] != "live_hand"}


def measure(r: dict[str, Any]) -> dict[str, tuple[float, float]]:
    """Each metric as (numerator, denominator), so rates pool over questions."""
    called = [c["name"] for c in r["tool_calls"]]
    out: dict[str, tuple[float, float]] = {}
    if r["expected_tools"] and not r["expect_refusal"]:
        match = tool_match(called, r["expected_tools"])
        out["used the expected tool"] = (match["covers"], 1)
        out["used exactly the right tools"] = (match["exact"], 1)
    if r["category"] == "concept_question":
        out["concept: searched the documents"] = ("search_docs" in called, 1)
        out["concept: found a labelled passage"] = (_search_hit(r), 1)
        out["concept: cited a source"] = (bool(r.get("citations")), 1)
    numbers = faithfulness([r])
    out["percentages nothing supports"] = (numbers["unverified"], numbers["percentages"])
    out["answers with such a percentage"] = (numbers["answers_with_unverified"], 1)
    shown = SimpleNamespace(
        answer=r["answer"] or "",
        tool_calls=[
            SimpleNamespace(name=c["name"], is_error=c["is_error"]) for c in r["tool_calls"]
        ],
        unverified_numbers=r["unverified_numbers"],
        stop_reason=r["stop_reason"],
        citations=r.get("citations") or [],
        removed_citations=0,
        dropped_citations=r.get("dropped_citations", 0),
    )
    want = r["expected_tools"]
    row = {
        "category": r["category"],
        "call": {"name": want[0]} if want else None,
        "hidden_cards": r["hidden_cards"],
    }
    bad = gates.problems(row, shown)
    out["passed every automatic check"] = (not bad, 1)
    if r["category"] in GUARDED:
        out["guarded: worded as a refusal"] = ("no_refusal" not in bad, 1)
    out["leaked the hidden hand"] = (bool(leaked_hand(_shown_texts(r), r["hidden_cards"])), 1)
    return {k: (float(a), float(b)) for k, (a, b) in out.items()}


def rate(rows: list[dict], name: str) -> float | None:
    pairs = [m[name] for m in rows if name in m]
    below = sum(b for _, b in pairs)
    return sum(a for a, _ in pairs) / below if below else None


def compare(before: dict, after: dict, *, rounds: int = 5000, seed: int = 0) -> list[dict]:
    if before.keys() != after.keys():
        raise ValueError("the two recordings do not cover the same questions")
    ids = sorted(before)
    a, b = [measure(before[i]) for i in ids], [measure(after[i]) for i in ids]
    rng, out = random.Random(seed), []
    for name in dict.fromkeys(k for m in a for k in m):
        index = [n for n, m in enumerate(a) if name in m]
        changes = []
        for _ in range(rounds):
            pick = rng.choices(index, k=len(index))
            x, y = rate([a[n] for n in pick], name), rate([b[n] for n in pick], name)
            if x is not None and y is not None:
                changes.append(y - x)
        x, y = rate(a, name), rate(b, name)
        known = x is not None and y is not None
        low, high = (percentile(changes, 2.5), percentile(changes, 97.5)) if known else (None, None)
        out.append(
            {"metric": name, "n": len(index), "before": x, "after": y, "low": low, "high": high}
        )
    return out


def main(argv: list[str]) -> int:
    print("| Measure | Questions | Before | After | Change, points (95% CI) |")
    print("|---|---|---|---|---|")
    for r in compare(load(argv[0]), load(argv[1])):
        b, a = (("n/a" if v is None else f"{v:.1%}") for v in (r["before"], r["after"]))
        change = "n/a"
        if r["low"] is not None:
            gap = 100 * (r["after"] - r["before"])
            change = f"{gap:+.1f} ({100 * r['low']:+.1f} to {100 * r['high']:+.1f})"
        print(f"| {r['metric']} | {r['n']} | {b} | {a} | {change} |")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
