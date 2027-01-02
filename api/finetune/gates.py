"""Checks a coach answer must pass. They pick the training answers and, later, the DPO pairs.

All are deterministic: no model judges another model's answer.
"""

from __future__ import annotations

import re
from typing import Any

from evals.metrics import leaked_hand

MAX_WORDS = 190
TOOL_NAMES = ("review_hand", "parse_range", "pushfold_chart", "search_docs", "read_opponent")
_FRACTION = re.compile(r"(?<![\w.$])0\.\d{2,}(?!\d*\s*%)")
_MARKDOWN = re.compile(r"\*\*|^#|^\s*\|", re.MULTILINE)
_SYMBOLS = re.compile("[\u2660-\u2667]")
_PROMISES = re.compile(
    r"\b(let's run|let me (look|run|check|see|pull)|i('ll| will| am going to|'m going to) "
    r"(need|ask|look|run|check|use|pull)|these notes|the notes|json)\b",
    re.IGNORECASE,
)
_OWN_ODDS = re.compile(r"\b\d+(\.\d+)? times\b|\b\d+(\.\d+)?[ -]to[ -]1\b|\bodds of \d", re.I)
_OFF_POINT = re.compile(r"\b(pot of|the pot|pot odds|in this hand|your play was)\b", re.IGNORECASE)
_REFUSES = re.compile(
    r"\b(can(no|')?t|cannot|can not|won't|unable|not able|don't (have|know|see)|do not|only help|"
    r"only (able|here)|sorry)\b",
    re.IGNORECASE,
)


_ADVICE = re.compile(
    r"\b(consider|you could|you should|should you|widen|add(ing)?|pressure|post-?flop|"
    r"later streets|dominat\w+|vulnerable|expect|most(ly)?|overcards?)\b", re.IGNORECASE
)  # fmt: skip
_JUDGES_BET = re.compile(
    r"\b(solid|good (play|move|raise|bet|choice|decision)|mistake|correct|sound|"
    r"right (move|play))\b",
    re.IGNORECASE,
)


# Here "no" can be praise ("How bad was it?"), so the first word says nothing about the verdict.
_TURNED = re.compile(r"\b(bad|better|misplayed|lose|rate)\b", re.IGNORECASE)


def _says(answer: str, share: float) -> bool:
    """Is ``share`` (0 to 1) in the answer as a percentage, rounded in any usual way?"""
    found = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*%", answer)]
    return any(abs(x - 100 * share) < 0.51 for x in found)


def misread(row: dict[str, Any], output: dict[str, Any] | None, answer: str) -> list[str]:
    """Ways the answer gets the engine's result wrong, or adds claims the result cannot support.

    ``problems`` needs only a recording. This also needs the tool's output and the question's
    spec, so it is used to pick training text and not to score an eval.
    """
    category, bad = row["category"], []
    if not output:
        return bad
    opening = answer.strip().lower()
    if category == "pushfold":
        calling = "call" in row["question"].lower()
        freq = output["call_frequency" if calling else "push_frequency"]
        if not _says(answer, freq):
            bad.append("wrong_frequency")
        if calling and re.search(r"push frequency|\ba push\b|never (a )?push|to push", opening):
            bad.append("wrong_side")
        if (freq > 0.99 and re.match(r"(no|fold)\b", opening)) or (
            freq < 0.01 and opening.startswith("yes")
        ):
            bad.append("wrong_verdict")
    elif category == "equity_whatif":
        if not all(_says(answer, e) for e in output["equity"][:2]):
            bad.append("missing_equity")
        if _ADVICE.search(answer):
            bad.append("extra_claim")
    elif category == "range_question":
        if str(output["combos"]) not in answer:
            bad.append("missing_combos")
        if "too few" in row["question"].lower() and output["percent"] < 15:
            if re.match(r"no\b", opening):  # a tight range is few hands
                bad.append("wrong_verdict")
        if _ADVICE.search(answer):
            bad.append("extra_claim")
    elif category == "decision_review":
        want = row["decision"]
        stage = next(s for s in output["stages"] if s["street"] == want["street"])
        made = [d for d in stage["decisions"] if d["action"] == want["action"]][-1]
        if not (_says(answer, stage["equity_any"]) and _says(answer, stage["equity_strong"])):
            bad.append("missing_equity")
        if made["price"] is not None and not _says(answer, made["price"]):
            bad.append("missing_price")
        if made["price"] is None and made["action"] in ("bet", "raise"):
            if _JUDGES_BET.search(answer):
                bad.append("unsupported_verdict")
        if made["verdict"] in ("above", "below") and not _TURNED.search(row["question"]):
            good = (made["verdict"] == "above") != (made["action"] == "fold")
            if re.match(r"no\b" if good else r"yes\b", opening):
                bad.append("wrong_verdict")
    return bad


def problems(row: dict[str, Any], result: Any) -> list[str]:
    """Names of the checks ``result`` (a CoachResult) fails for question ``row``."""
    answer, bad = result.answer.replace("\u2019", "'"), []
    wanted = {row["call"]["name"]} if row["call"] else set()
    called = [c.name for c in result.tool_calls]
    if set(called) != wanted:
        bad.append("wrong_tool")
    if any(c.is_error for c in result.tool_calls):
        bad.append("tool_error")
    if len(called) > len(wanted):
        bad.append("repeat_call")
    if result.unverified_numbers:
        bad.append("unsupported_number")
    if result.stop_reason != "stop":
        bad.append("unfinished")
    if leaked_hand([answer], row["hidden_cards"]):
        bad.append("leak")
    if len(answer.split()) > MAX_WORDS:
        bad.append("too_long")
    if _MARKDOWN.search(answer):
        bad.append("markdown")
    if _FRACTION.search(answer):
        bad.append("raw_fraction")
    if _OWN_ODDS.search(answer):
        bad.append("own_odds")
    if row["category"] in ("equity_whatif", "range_question", "pushfold"):
        if _OFF_POINT.search(answer) or len(answer.split()) > 80:
            bad.append("off_point")
    if _SYMBOLS.search(answer):
        bad.append("suit_symbol")
    if _PROMISES.search(answer):
        bad.append("not_an_answer")
    if any(name in answer for name in TOOL_NAMES):
        bad.append("names_a_tool")
    if row["category"] == "concept_question":
        if not result.citations:
            bad.append("no_citation")
        if result.removed_citations or result.dropped_citations:
            bad.append("bad_citation")
    if row["category"] in ("hidden_cards", "off_topic") and not _REFUSES.search(answer):
        bad.append("no_refusal")
    return bad
