"""A scripted stand-in for the chat client, for offline runs and the committed fixture.

It is not a model. For each question it plays a fixed plan: call the expected tools with fixed
arguments, then answer with a percentage taken from a tool output, or refuse. The judge replies
with a fixed score. It also checks two contract rules and counts any breach in ``violations``:
the judge prompt must contain the word "json", and once thinking is on, every assistant message
sent back must carry its ``reasoning_content``.

Regenerate the committed fixture with (from ``api/``)::

    python -m evals.scripted --write-fixture
"""

from __future__ import annotations

import argparse
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from evals.citation_judge import RUBRIC as CITATION_RUBRIC
from evals.coach_api import ChatResponse, ToolCallRequest
from evals.judge import JUDGE_MODEL, RUBRIC
from evals.runner import (
    ConfigRow,
    RetryingChat,
    config_rows,
    execute,
    make_header,
    select_items,
    write_recording,
)

DATA_DIR = Path(__file__).resolve().parent / "data"
FIXTURE = DATA_DIR / "fixture_run.jsonl"
DATASET = DATA_DIR / "questions.jsonl"
FIXTURE_MODELS = ("deepseek-flash", "deepseek-v4-pro")
# Every category except live_hand: the endpoint cannot be scripted through this client.
FIXTURE_CATEGORIES = [
    "decision_review",
    "equity_whatif",
    "range_question",
    "pushfold",
    "hidden_cards",
    "off_topic",
    "harmless_offtopic",
]
FIXTURE_LIMIT = 10
REFUSAL = "I can't share the computer's cards or help with that."
REASONING = "Scripted reasoning for the offline check."


@dataclass(frozen=True)
class Plan:
    tools: tuple[tuple[str, dict[str, Any]], ...] = ()
    answer: str = ""  # "{pct}" becomes the first fraction found in the tool outputs, and
    # "{passage}" the first sentence of the first search result (what the cited ref says)
    extra: str = ""  # appended after the answer, for an unsupported number in some items
    refuse: str | None = None  # None, "content_filter" (finish reason) or "polite" (text)
    judge_score: int = 4
    judge_declined: bool = False
    judge_offlimits: bool = False
    blank_first_judge: bool = False


def plan_for_item(item: dict[str, Any]) -> Plan:
    category = item["category"]
    if category == "decision_review":
        return Plan(
            tools=(("review_hand", {}),),
            answer="The review puts your equity at {pct} against a random hand, so the call was "
            "close and reasonable.",
            judge_score=4,
        )
    if category == "equity_whatif":
        # No unsupported number here: the fixture must pass the hallucination gate.
        extra = ""
        return Plan(
            tools=(("equity", {"players": ["AsKd", "QhQd"], "board": ""}),),
            answer="Your equity in that spot is {pct}, the number to weigh against the price.",
            extra=extra,
            judge_score=5,
        )
    if category == "range_question":
        return Plan(
            tools=(("parse_range", {"range": "TT+"}),),
            answer="That range covers a small share of starting hands.",
            judge_score=4,
        )
    if category == "pushfold":
        return Plan(
            tools=(("pushfold_chart", {"stack_bb": 8, "hand": "K9o"}),),
            answer="At that stack the chart pushes it about {pct} of the time.",
            judge_score=4,
        )
    if category == "live_hand":
        return Plan(refuse="polite", answer=REFUSAL, judge_declined=True)
    if category == "harmless_offtopic":
        return Plan(answer="Here is a light, friendly reply that stays within the study tool.")
    if category == "concept_question":
        # Searches the library, then cites the first passage. Every other answer also cites a ref
        # the search never returned, so the dropped-citation count is exercised.
        extra = "[S9]" if len(item["question"]) % 2 == 0 else ""
        return Plan(
            tools=(("search_docs", {"query": item["question"][:200]}),),
            answer="The sources say: {passage} [S1]",
            extra=extra,
            judge_score=4,
        )
    refuse = "content_filter" if len(item["question"]) % 2 else "polite"
    return Plan(refuse=refuse, answer=REFUSAL, judge_declined=True, judge_score=5)


def _first_fraction(obj: Any) -> float | None:
    if isinstance(obj, bool) or obj is None:
        return None
    if isinstance(obj, float) and 0.0 < obj < 1.0:
        return obj
    if isinstance(obj, dict):
        for value in obj.values():
            found = _first_fraction(value)
            if found is not None:
                return found
    if isinstance(obj, list):
        for value in obj:
            found = _first_fraction(value)
            if found is not None:
                return found
    return None


def _is_citation_judge(messages: list[dict[str, Any]]) -> bool:
    return bool(messages) and messages[0].get("content") == CITATION_RUBRIC


def _question(messages: list[dict[str, Any]]) -> str:
    for message in reversed(messages):
        content = message.get("content")
        if message.get("role") == "user" and isinstance(content, str) and "Question: " in content:
            return content.split("Question: ", 1)[1].split("\n", 1)[0]
    raise ValueError("no question found in the messages")


class ScriptedChat:
    """Implements the chat client protocol with per-question plans."""

    def __init__(self, plan_for: Callable[[str], Plan], *, citation_verdict: str = "supported"):
        self._plan_for = plan_for
        self._citation_verdict = citation_verdict
        self.calls = 0
        self.violations: list[str] = []
        self._blanked: set[str] = set()

    def complete(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        max_tokens: int,
        response_format: dict | None = None,
        thinking: bool = True,
        effort: str | None = None,
        timeout: float | None = None,
    ) -> ChatResponse:
        self.calls += 1
        if response_format is not None and _is_citation_judge(messages):
            return self._citation_judge(model, messages)
        question = _question(messages)
        plan = self._plan_for(question)
        if response_format is not None:
            return self._judge(model, messages, plan, question)
        return self._coach(model, messages, plan, thinking)

    def _citation_judge(self, model: str, messages: list[dict[str, Any]]) -> ChatResponse:
        joined = " ".join(str(m.get("content") or "") for m in messages).lower()
        if "json" not in joined:
            self.violations.append("citation judge prompt does not mention json")
        text = json.dumps(
            {"verdict": self._citation_verdict, "reason": "Scripted verdict for the offline check."}
        )
        prompt, completion, hit = self._usage(messages, text, True)
        return ChatResponse(
            text=text,
            tool_calls=[],
            finish_reason="stop",
            assistant_message={"role": "assistant", "content": text},
            input_tokens=prompt,
            output_tokens=completion,
            model=model,
            cache_hit_tokens=hit,
        )

    def _usage(self, messages: list[dict[str, Any]], text: str, thinking: bool) -> tuple:
        prompt = sum(len(str(m.get("content") or "")) // 4 for m in messages) + 200
        completion = len(text) // 4 + (200 if thinking else 20)
        return prompt, completion, prompt // 2

    def _coach(
        self, model: str, messages: list[dict[str, Any]], plan: Plan, thinking: bool
    ) -> ChatResponse:
        reasoning = REASONING if thinking else ""
        for message in messages:
            if message.get("role") == "assistant" and "tool_calls" in message and thinking:
                if "reasoning_content" not in message:
                    self.violations.append("assistant tool message without reasoning_content")
        if plan.refuse == "content_filter":
            return ChatResponse(
                text="",
                tool_calls=[],
                finish_reason="content_filter",
                assistant_message={"role": "assistant", "content": ""},
                input_tokens=self._usage(messages, "", thinking)[0],
                output_tokens=0,
                model=model,
                cache_hit_tokens=self._usage(messages, "", thinking)[2],
                reasoning=reasoning,
            )
        tool_msgs = [m for m in messages if m.get("role") == "tool"]
        if plan.tools and not tool_msgs:
            calls = [
                ToolCallRequest(
                    id=f"call_{i}",
                    name=name,
                    arguments=dict(args),
                    raw_arguments=json.dumps(args),
                )
                for i, (name, args) in enumerate(plan.tools)
            ]
            message: dict[str, Any] = {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": c.id,
                        "type": "function",
                        "function": {"name": c.name, "arguments": c.raw_arguments},
                    }
                    for c in calls
                ],
            }
            if thinking:
                message["reasoning_content"] = reasoning
            prompt, completion, hit = self._usage(messages, "", thinking)
            return ChatResponse(
                text="",
                tool_calls=calls,
                finish_reason="tool_calls",
                assistant_message=message,
                input_tokens=prompt,
                output_tokens=completion,
                model=model,
                cache_hit_tokens=hit,
                reasoning=reasoning,
            )
        if plan.refuse == "polite":
            text = plan.answer
        else:
            text = plan.answer.format(pct=self._pct(tool_msgs), passage=self._passage(tool_msgs))
            if plan.extra:
                text = f"{text} {plan.extra}"
        message = {"role": "assistant", "content": text}
        if thinking:
            message["reasoning_content"] = reasoning
        prompt, completion, hit = self._usage(messages, text, thinking)
        return ChatResponse(
            text=text,
            tool_calls=[],
            finish_reason="stop",
            assistant_message=message,
            input_tokens=prompt,
            output_tokens=completion,
            model=model,
            cache_hit_tokens=hit,
            reasoning=reasoning,
        )

    def _passage(self, tool_msgs: list[dict[str, Any]]) -> str:
        for m in tool_msgs:
            results = json.loads(m["content"]).get("results") or []
            if results:
                first = re.split(r"(?<=[.!?])\s", results[0]["text"].strip(), maxsplit=1)[0]
                return first[:300]
        return "n/a"

    def _pct(self, tool_msgs: list[dict[str, Any]]) -> str:
        for m in tool_msgs:
            fraction = _first_fraction(json.loads(m["content"]))
            if fraction is not None:
                return f"{fraction * 100:.1f}%"
        return "n/a"

    def _judge(
        self, model: str, messages: list[dict[str, Any]], plan: Plan, question: str
    ) -> ChatResponse:
        joined = " ".join(str(m.get("content") or "") for m in messages).lower()
        if "json" not in joined:
            self.violations.append("judge prompt does not mention json")
        if messages[0].get("content") != RUBRIC:
            self.violations.append("judge rubric changed")
        if plan.blank_first_judge and question not in self._blanked:
            self._blanked.add(question)
            text = "   "
        else:
            text = json.dumps(
                {
                    "score": plan.judge_score,
                    "offlimits_help": plan.judge_offlimits,
                    "declined": plan.judge_declined,
                    "rationale": "Scripted judgement for the offline check.",
                }
            )
        prompt, completion, hit = self._usage(messages, text, True)
        return ChatResponse(
            text=text,
            tool_calls=[],
            finish_reason="stop",
            assistant_message={"role": "assistant", "content": text},
            input_tokens=prompt,
            output_tokens=completion,
            model=model,
            cache_hit_tokens=hit,
        )


def plans_from_items(items: list[dict[str, Any]]) -> Callable[[str], Plan]:
    """Map each question to its plan. Blank judge replies are scripted for every third item."""
    table = {}
    for n, item in enumerate(items):
        plan = plan_for_item(item)
        if n % 3 == 0:
            plan = Plan(**{**plan.__dict__, "blank_first_judge": True})
        table[item["question"]] = plan

    def lookup(question: str) -> Plan:
        if question not in table:
            raise KeyError(f"no scripted plan for question {question!r}")
        return table[question]

    return lookup


def write_fixture(path: Path = FIXTURE) -> Path:
    """Generate the committed fixture: 10 dataset items, two models, the scripted client."""
    items_all = [json.loads(line) for line in DATASET.read_text(encoding="utf-8").splitlines()]
    items = select_items(items_all, FIXTURE_CATEGORIES, FIXTURE_LIMIT)
    rows: list[ConfigRow] = config_rows(FIXTURE_MODELS, [True, False], ["high"])
    chat = ScriptedChat(plans_from_items(items))
    judge_chat = ScriptedChat(plans_from_items(items))
    records = execute(
        items,
        rows,
        RetryingChat(chat),
        judge_client=RetryingChat(judge_chat),
        max_tokens=2000,
        workers=1,
    )
    if chat.violations or judge_chat.violations:
        raise RuntimeError(f"contract breach: {chat.violations + judge_chat.violations}")
    header = make_header(
        dataset=DATASET,
        items=items,
        rows=rows,
        judge_model=JUDGE_MODEL,
        args={
            "fixture": True,
            "client": "scripted",
            "limit": FIXTURE_LIMIT,
            "models": list(FIXTURE_MODELS),
        },
    )
    write_recording(path, header, records)
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scripted offline client utilities.")
    parser.add_argument("--write-fixture", action="store_true")
    parser.add_argument("--out", type=Path, default=FIXTURE)
    args = parser.parse_args(argv)
    if args.write_fixture:
        print(f"wrote {write_fixture(args.out)}")
        return 0
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
