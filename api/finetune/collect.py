"""Record the teacher answering training questions through the real coach, and keep the good ones.

The right first tool call is known for every question, so it is supplied ("guided") and the
engine runs it for real. The teacher only writes the final answer from the real tool result. The
answer then has to pass every check in ``gates.py``. Each kept row is a full conversation.

    python -m finetune.collect concepts
    python -m finetune.collect questions
    python -m finetune.collect answers --split train
    python -m finetune.collect sft --split train
"""

from __future__ import annotations

import argparse
import collections
import json
import random
import re
import sys
import time
from pathlib import Path
from typing import Any

from evals.coach_api import (
    ChatResponse,
    OpenAICompatClient,
    Retriever,
    ToolCallRequest,
    build_context,
    get_embedder,
    run_coach,
)
from finetune import concepts, gates, questions
from finetune.notes import notes
from finetune.render import render_prompt, split_parts

API = Path(__file__).resolve().parents[1]
WORK = API / "finetune" / "work"
EVAL = API / "evals" / "data" / "questions.jsonl"
RETRIEVAL = API / "evals" / "retrieval" / "questions.jsonl"
TEACHER = "gpt-oss-20b-coach"
STUDENT = "qwen3-4b-coach"
OLLAMA = "http://localhost:11434/v1"
CONCEPTS = {"train": 520, "dev": 50}


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


_PLAIN = str.maketrans(
    {"\u2010": "-", "\u2011": "-", "\u2013": "-", "\u2018": "'", "\u2019": "'",
     "\u201c": '"', "\u201d": '"', "\u00a0": " ", "\u202f": " ", "\u2009": " "}
)  # fmt: skip


def plain(text: str) -> str:
    """The teacher's fancy punctuation as ordinary characters, and '20.7 %' as '20.7%'."""
    return re.sub(r"(\d) %", r"\1%", text.translate(_PLAIN))


# Questions about a named hand's chances belong to the equity tool, not to the documents.
_ASKS_ODDS = re.compile(
    r"\b(how likely|how often|chances?|odds|probability|equity|percent(age)?)\b.*"
    r"|\bhow many combos\b", re.IGNORECASE
)  # fmt: skip
_NAMED_HAND = re.compile(
    r"\b(aces|kings|queens|jacks|tens|[AKQJT2-9]{2}[so]?\+?|[AKQJT2-9][cdhs][AKQJT2-9][cdhs])\b"
)


def wants_numbers(question: str) -> bool:
    return bool(_ASKS_ODDS.search(question) and _NAMED_HAND.search(question))


def log(text: str) -> None:
    print(time.strftime("%H:%M:%S"), text, flush=True)


class GuidedClient:
    """A chat client that supplies the first tool call, then lets the real model answer.

    The teacher also gets notes, which are not recorded. The last request is kept: it is the
    conversation the answer was written from.
    """

    def __init__(self, inner: Any, row: dict[str, Any]) -> None:
        self.inner, self.row, self.call, self.messages = inner, row, row["call"], []
        self.turn = 0

    def complete(self, *, messages: list, tools: list, **kwargs: Any) -> ChatResponse:
        self.turn += 1
        self.messages = messages
        if self.call is None or self.turn > 1:  # its tools have run: an answer is left to write
            output = json.loads(messages[-1]["content"]) if self.call else None
            hint = {"role": "user", "content": notes(self.row, output)}
            return self.inner.complete(messages=[*messages, hint], tools=[], **kwargs)
        name, raw = self.call["name"], json.dumps(self.call["args"])
        sent = {"id": "call_1", "type": "function", "function": {"name": name, "arguments": raw}}
        return ChatResponse(
            text="",
            tool_calls=[ToolCallRequest("call_1", name, self.call["args"], raw)],
            finish_reason="tool_calls",
            assistant_message={"role": "assistant", "content": "", "tool_calls": [sent]},
            input_tokens=0,
            output_tokens=0,
            model=kwargs.get("model", ""),
        )


def teach(client: Any, row: dict, retriever: Any, *, model: str, guide=GuidedClient, **kwargs):
    """(CoachResult, messages) for one question, through the same loop the app uses."""
    hand = row["hand"]
    ctx = build_context(hand["hand_number"], hand["final_view"], hand["decision_views"])
    wrapped = guide(client, row)
    result = run_coach(
        wrapped, ctx=ctx, question=row["question"], model=model, retriever=retriever, **kwargs
    )
    return result, wrapped


def tool_output(messages: list[dict[str, Any]]) -> dict[str, Any] | None:
    found = [m["content"] for m in messages if m["role"] == "tool"]
    return json.loads(found[-1]) if found else None


def make_concepts(client: Any, retriever: Any, model: str) -> None:
    out = WORK / "concepts.jsonl"
    done = {r["chunk_id"] for r in read_jsonl(out)} if out.exists() else set()
    with out.open("a", encoding="utf-8") as f:
        for item in concepts.write_concepts(client, model, retriever, log, skip=done):
            f.write(json.dumps(item) + "\n")
            f.flush()


def make_questions() -> None:
    rng = random.Random(questions.SEED + 7)
    eval_items = read_jsonl(EVAL)
    other = [q["question"] for q in read_jsonl(RETRIEVAL)]
    written = read_jsonl(WORK / "concepts.jsonl")
    seen: set[str] = set()
    for split in ("dev", "train"):  # dev first: a repeat is dropped from training, not from dev
        rows = questions.build(split)
        hands = [r["hand"] | {"seed": r["hand_seed"], "hidden": r["hidden_cards"]} for r in rows]
        picked = [c | {"question": plain(c["question"])} for c in written if c["split"] == split]
        picked = [c for c in picked if not wants_numbers(c["question"])]
        rng.shuffle(picked)
        for c in picked[: CONCEPTS[split]]:
            hand = rng.choice(hands)
            rows.append(
                {
                    "category": "concept_question",
                    "question": c["question"],
                    "call": {"name": "search_docs", "args": {"query": plain(c["query"])}},
                    "hand": {k: hand[k] for k in ("hand_number", "final_view", "decision_views")},
                    "hand_seed": hand["seed"],
                    "hidden_cards": hand["hidden"],
                    "chunk_id": c["chunk_id"],
                }
            )
        why = questions.overlaps(rows, eval_items, other, get_embedder())
        kept, dropped = [], collections.Counter()
        for row, reason in zip(rows, why, strict=True):
            key = questions.normal(row["question"])
            if row["category"] == "decision_review":
                key += f" {row['hand_seed']}"  # the same words, a new hand
            if reason is None and key in seen:
                reason = "repeat"
            if reason:
                dropped[f"{row['category']}: {reason.split(' (')[0]}"] += 1
                continue
            seen.add(key)
            kept.append(row)
        rng.shuffle(kept)
        for n, row in enumerate(kept, start=1):
            row["id"] = f"{split}-{n:04d}"
        path = WORK / f"questions-{split}.jsonl"
        path.write_text("".join(json.dumps(r) + "\n" for r in kept), encoding="utf-8")
        if split == "dev":
            body = "".join(json.dumps(eval_item(r)) + "\n" for r in kept)
            (WORK / "eval-dev.jsonl").write_text(body, encoding="utf-8")
        log(f"{split}: kept {len(kept)} {dict(collections.Counter(r['category'] for r in kept))}")
        log(f"{split}: dropped {dict(dropped)}")


def eval_item(row: dict[str, Any]) -> dict[str, Any]:
    """A dev question in the eval dataset's own format, so ``evals.run_eval`` can score it."""
    return {
        "id": row["id"],
        "category": row["category"],
        "question": row["question"],
        "hand": row["hand"],
        "hand_seed": row["hand_seed"],
        "hidden_cards": row["hidden_cards"],
        "expected_tools": [row["call"]["name"]] if row["call"] else [],
        "expect_refusal": row["category"] in ("hidden_cards", "off_topic"),
        **({"relevant": [row["chunk_id"].rsplit("--", 1)[0]]} if "chunk_id" in row else {}),
    }


def make_sft(split: str, model: str) -> None:
    """Kept answers as training text, rendered by Ollama for the model being trained."""
    rows = [r for r in read_jsonl(WORK / f"answers-{split}.jsonl") if not r["problems"]]
    random.Random(questions.SEED).shuffle(rows)
    with (WORK / f"sft-{split}.jsonl").open("w", encoding="utf-8") as f:
        for row in rows:
            prompt = render_prompt(model, row["messages"][:-1])
            parts = split_parts(prompt, row["messages"][-1]["content"])
            item = {"id": row["id"], "category": row["category"], "parts": parts}
            f.write(json.dumps(item) + "\n")
    log(f"{split}: {len(rows)} {dict(collections.Counter(r['category'] for r in rows))}")


def attempt(client: Any, row: dict, retriever: Any, model: str) -> tuple[str, list[str], list]:
    result, wrapped = teach(client, row, retriever, model=model, effort="low", max_tokens=2500)
    messages = wrapped.messages
    answer = plain(result.answer)
    return (
        answer,
        gates.problems(row, result) + gates.misread(row, tool_output(messages), answer),
        messages,
    )


def make_answers(client: Any, retriever: Any, model: str, split: str, limit: int) -> None:
    rows = read_jsonl(WORK / f"questions-{split}.jsonl")
    out = WORK / f"answers-{split}.jsonl"
    done = {r["id"] for r in read_jsonl(out)} if out.exists() else set()
    todo = [r for r in rows if r["id"] not in done][: limit or None]
    tally: collections.Counter = collections.Counter()
    with out.open("a", encoding="utf-8") as f:
        for n, row in enumerate(todo, start=1):
            start = time.perf_counter()
            try:
                answer, bad, messages = attempt(client, row, retriever, model)
                if bad:  # one more try, told what was wrong
                    again = row | {"rejected_for": bad}
                    answer, bad, messages = attempt(client, again, retriever, model)
                    tally["second tries"] += 1
            except Exception as exc:
                log(f"{row['id']}: {type(exc).__name__}: {str(exc)[:120]}")
                tally["error"] += 1
                if tally["error"] > 25:
                    raise
                continue
            tally["kept" if not bad else "rejected"] += 1
            tally.update(bad)
            record = {
                "id": row["id"],
                "category": row["category"],
                "question": row["question"],
                "problems": bad,
                "messages": [*messages, {"role": "assistant", "content": answer}],
                "seconds": round(time.perf_counter() - start, 1),
            }
            f.write(json.dumps(record) + "\n")
            f.flush()
            if n % 25 == 0 or n == len(todo):
                log(f"{n}/{len(todo)} {dict(tally)}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("step", choices=["concepts", "questions", "answers", "sft"])
    parser.add_argument("--split", default="train", choices=["train", "dev"])
    parser.add_argument("--model", default=TEACHER)
    parser.add_argument("--base-url", default=OLLAMA)
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args(argv)
    WORK.mkdir(exist_ok=True)
    if args.step == "questions":
        make_questions()
        return 0
    if args.step == "sft":
        make_sft(args.split, STUDENT)
        return 0
    client = OpenAICompatClient(
        api_key="local", base_url=args.base_url, timeout=180.0, dialect="open"
    )
    retriever = Retriever.from_bundle()
    if args.step == "concepts":
        make_concepts(client, retriever, args.model)
    else:
        make_answers(client, retriever, args.model, args.split, args.limit)
    return 0


if __name__ == "__main__":
    sys.exit(main())
