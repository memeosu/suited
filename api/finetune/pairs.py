"""Build DPO pairs: the fine-tuned model's own mistakes, next to what it should have written.

Each training question is asked at the two points where the coach can go wrong:

* **The first move.** Several samples. A wrong tool, wrong arguments or no tool at all is paired
  with the right call.
* **The answer.** The right call is supplied and run, then several answers are sampled. One that
  fails a check in ``gates.py`` is paired with one that passes, or with the teacher's answer.

Both halves of a pair follow exactly the same text, so the only difference is the behaviour.

    python -m finetune.pairs --model qwen3-4b-coach-sft-hot --limit 600
"""

from __future__ import annotations

import argparse
import collections
import json
import random
import sys
from typing import Any

from evals.coach_api import OpenAICompatClient, Retriever
from finetune import gates, questions
from finetune.collect import (
    OLLAMA,
    STUDENT,
    WORK,
    GuidedClient,
    log,
    read_jsonl,
    teach,
    tool_output,
)
from finetune.render import CLOSE, render_prompt
from pokerapi.coach.tools import tool_specs


def call_text(name: str, args: dict[str, Any]) -> str:
    """A tool call as the model writes it."""
    body = json.dumps({"name": name, "arguments": args}, ensure_ascii=False)
    return f"<tool_call>\n{body}\n</tool_call>"


def right_call(row: dict[str, Any], name: str, args: dict[str, Any] | None) -> bool:
    """Is this the call the question needs? A search may use any words; other arguments count."""
    want = row["call"]
    if args is None or name != want["name"]:
        return False
    if name in ("search_docs", "review_hand"):
        return True
    try:
        return questions.spot(name, args) == questions.spot(name, want["args"])
    except (KeyError, TypeError, ValueError, AttributeError):  # not the arguments the tool takes
        return False


class Unguided(GuidedClient):
    """Supplies the tool call, then lets the student go on with no notes and all its tools.

    ``replies`` keeps what it wrote next and the messages it wrote that from.
    """

    def __init__(self, inner: Any, row: dict[str, Any]) -> None:
        super().__init__(inner, row)
        self.replies: list[tuple[list, Any]] = []

    def complete(self, *, messages: list, tools: list, **kwargs: Any):
        if self.call is not None and self.turn == 0:
            return super().complete(messages=messages, tools=tools, **kwargs)
        self.turn += 1
        reply = self.inner.complete(messages=messages, tools=tools, **kwargs)
        self.replies.append((list(messages), reply))
        return reply


def first_move(client: Any, row: dict, messages: list, model: str) -> tuple[bool, str] | None:
    """(right, text) of one sampled first reply."""
    reply = client.complete(
        model=model, messages=messages, tools=tool_specs(True), max_tokens=400, thinking=False
    )
    if not reply.tool_calls:
        return (row["call"] is None, reply.text.strip()) if reply.text.strip() else None
    call = reply.tool_calls[0]
    text = "\n".join(call_text(c.name, c.arguments or {}) for c in reply.tool_calls)
    right = (
        row["call"] is not None
        and len(reply.tool_calls) == 1
        and right_call(row, call.name, call.arguments)
    )
    return right, text


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--model", required=True)
    parser.add_argument("--samples", type=int, default=3)
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args(argv)
    client = OpenAICompatClient(api_key="local", base_url=OLLAMA, timeout=180.0, dialect="open")
    retriever = Retriever.from_bundle()
    rows = {r["id"]: r for r in read_jsonl(WORK / "questions-train.jsonl")}
    taught = [r for r in read_jsonl(WORK / "answers-train.jsonl") if not r["problems"]]
    random.Random(questions.SEED + 9).shuffle(taught)
    out = WORK / "pairs.jsonl"
    done = {r["id"] for r in read_jsonl(out)} if out.exists() else set()
    tally: collections.Counter = collections.Counter()
    todo = [t for t in taught[: args.limit or None] if t["id"] not in done]
    with out.open("a", encoding="utf-8") as f:
        for n, good in enumerate(todo, start=1):
            row, found = rows[good["id"]], []
            start = [m for m in good["messages"][:-1] if m["role"] in ("system", "user")]
            if row["call"]:
                moves = [first_move(client, row, start, args.model) for _ in range(args.samples)]
                wrong = sorted({m[1] for m in moves if m and not m[0]})
                tally["first move right"] += sum(1 for m in moves if m and m[0])
                tally["first move wrong"] += sum(1 for m in moves if m and not m[0])
                if wrong:
                    want = call_text(row["call"]["name"], row["call"]["args"])
                    found.append(("first_move", start, want, wrong[0], ["wrong_call"]))
            passed, failed = [], []
            for _ in range(args.samples):
                result, student = teach(
                    client, row, retriever, model=args.model, guide=Unguided,
                    max_tokens=700, thinking=False,
                )  # fmt: skip
                messages, reply = student.replies[0]
                if reply.tool_calls:  # it has the result it needs, and calls a tool again
                    text = "\n".join(call_text(c.name, c.arguments or {}) for c in reply.tool_calls)
                    bad, answer = ["called_again"], text
                else:
                    answer = result.answer
                    bad = gates.problems(row, result)
                    bad += gates.misread(row, tool_output(messages), answer)
                    if bad or len(student.replies) > 1:  # the words it wrote, before any repair
                        answer = reply.text
                    if bad == ["own_odds"]:  # a strict rule for the teacher, not a real mistake
                        bad = []
                (failed if bad else passed).append((answer, bad, messages))
                tally["answer failed" if bad else "answer passed"] += 1
                tally.update(bad)
            failed = [x for x in failed if x[0].strip()]
            if failed:
                answer, bad, messages = failed[0]
                chosen = passed[0][0] if passed else good["messages"][-1]["content"]
                found.append(("answer", messages, chosen, answer, bad))
            pairs = [
                {
                    "kind": kind,
                    "prompt": render_prompt(STUDENT, messages),
                    "chosen": chosen.strip() + CLOSE,
                    "rejected": rejected.strip() + CLOSE,
                    "why": why,
                }
                for kind, messages, chosen, rejected, why in found
            ]
            tally["pairs"] += len(pairs)
            record = {"id": row["id"], "category": row["category"], "pairs": pairs}
            f.write(json.dumps(record) + "\n")
            f.flush()
            if n % 20 == 0 or n == len(todo):
                log(f"{n}/{len(todo)} {dict(tally)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
