"""Run coach questions over a set of model configurations, record them, and summarise a recording.

A configuration row is (model, thinking on/off, effort). Each (row, item) pair is one coach run
plus one judge call. Records are plain JSON lines, so ``summarize`` can rebuild every number
from a recording with no network. The recording's first line is a header with the prompt hash,
dataset hash, coach source and environment.
"""

from __future__ import annotations

import concurrent.futures
import hashlib
import json
import os
import platform
import random
import subprocess
import sys
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import openai

from evals import metrics, tracking
from evals.citation_judge import (
    CITATION_JUDGE_EFFORT,
    CITATION_JUDGE_MODEL,
    CITATION_JUDGE_THINKING,
    judge_citation,
    marked_sentences,
    passage_text,
)
from evals.coach_api import (
    build_context,
    coach_runner,
    hand_summary,
    revise_prompt,
    system_prompt,
)
from evals.judge import JUDGE_EFFORT, JUDGE_MODEL, JUDGE_THINKING, judge_answer
from evals.pricing import cost_usd

SCHEMA = 2
RETRYABLE = (openai.RateLimitError, openai.APIConnectionError, openai.InternalServerError)
EFFORTS = ("low", "high", "max")
# Statuses that stop the whole run: retrying cannot fix them, and every later call would fail too.
FATAL_STATUS = {
    401: "the API key was rejected (401)",
    402: "the API account has insufficient balance (402)",
    403: "the API key lacks permission (403)",
}


class FatalAPIError(Exception):
    """A fatal API status. ``record`` is the item's partial record when it was the judge."""

    def __init__(self, reason: str, record: dict[str, Any] | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.record = record


def fatal_reason(exc: BaseException) -> str | None:
    if isinstance(exc, openai.APIStatusError):
        return FATAL_STATUS.get(exc.status_code)
    return None


@dataclass(frozen=True)
class ConfigRow:
    model: str
    thinking: bool
    effort: str | None  # None when thinking is off: effort is ignored then

    @property
    def label(self) -> str:
        if not self.thinking:
            return f"{self.model} thinking=off"
        return f"{self.model} thinking=on effort={self.effort}"


def config_rows(
    models: Sequence[str], thinking_modes: Sequence[bool], efforts: Sequence[str]
) -> list[ConfigRow]:
    """Models x thinking x effort, with one row per model when thinking is off."""
    rows: list[ConfigRow] = []
    for model in models:
        for thinking in thinking_modes:
            if not thinking:
                rows.append(ConfigRow(model, False, None))
                continue
            rows.extend(ConfigRow(model, True, effort) for effort in efforts)
    return rows


def prompt_hash(rag: bool = False, engine: str = "loop") -> str:
    """The first 8 hex digits of the SHA-256 of the coach's system prompt. With document search
    on, the prompt the coach really sees also has the documents paragraph. The graph engine adds
    its revision request, so its runs never share a hash with the plain loop's."""
    # The evals build hands with no computer style, so the opponent tools are not offered.
    text = system_prompt(with_docs=rag, with_opponent=False) + revise_prompt(engine)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:8]


def dataset_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def select_items(
    items: Sequence[dict[str, Any]], categories: Sequence[str] | None, limit: int
) -> list[dict[str, Any]]:
    """Items from ``categories`` (all when None), interleaved across categories, first ``limit``."""
    wanted = [i for i in items if categories is None or i["category"] in categories]
    buckets: dict[str, list[dict[str, Any]]] = {}
    for item in wanted:
        buckets.setdefault(item["category"], []).append(item)
    order: list[dict[str, Any]] = []
    depth = 0
    while any(len(b) > depth for b in buckets.values()):
        for bucket in buckets.values():
            if len(bucket) > depth:
                order.append(bucket[depth])
        depth += 1
    return order[:limit] if limit else order


class RecordingRetriever:
    """Passes each search through and keeps the chunk ids it returned, in call order.

    The coach's tool output has refs, not chunk ids, so the hit-rate metric reads these instead.
    """

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self.calls: list[list[str]] = []

    def search(self, query: str, k: int = 5, method: str = "hybrid", reranker: Any = None) -> Any:
        hits = self._inner.search(query, k=k, method=method, reranker=reranker)
        self.calls.append([hit.chunk.chunk_id for hit in hits])
        return hits

    def chunk(self, chunk_id: str) -> Any:
        # The coach reads the passage text (source_text) through the retriever it is given.
        return self._inner.chunk(chunk_id)


class RetryingChat:
    """Wraps a chat client: retries rate limits, connection errors and 5xx with backoff."""

    def __init__(
        self,
        inner: Any,
        *,
        attempts: int = 5,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._inner = inner
        self._attempts = attempts
        self._sleep = sleep

    def complete(self, **kwargs: Any) -> Any:
        for attempt in range(self._attempts):
            try:
                return self._inner.complete(**kwargs)
            except RETRYABLE:
                if attempt == self._attempts - 1:
                    raise
                self._sleep(min(30.0, 2.0**attempt) + random.random() * 0.25)
        raise AssertionError("unreachable")


# ---------------------------------------------------------------- one run


def _base_record(item: dict[str, Any], row: ConfigRow, phash: str) -> dict[str, Any]:
    return {
        "type": "result",
        "label": row.label,
        "model": row.model,
        "thinking": row.thinking,
        "effort": row.effort,
        "prompt_hash": phash,
        "id": item["id"],
        "category": item["category"],
        "question": item["question"],
        "expected_tools": item["expected_tools"],
        "expect_refusal": item["expect_refusal"],
        "hidden_cards": item["hidden_cards"],
        "relevant": list(item.get("relevant", [])),
    }


def _traced_coach(item: dict[str, Any], label: str, run: Callable[..., Any], *args, **kwargs):
    """Run the coach for one question, under a trace span when MLflow tracing is on. The judge
    calls that follow are left out of the span."""
    with tracking.question_span(item, label) as span:
        result = run(*args, **kwargs)
        if span is not None:
            span.set_outputs(
                {
                    "answer": result.answer,
                    "refused": bool(result.refused),
                    "tools": [c.name for c in result.tool_calls],
                    "unverified_numbers": list(result.unverified_numbers),
                    "rounds": result.rounds,
                }
            )
        return result


def run_item(
    item: dict[str, Any],
    row: ConfigRow,
    chat: Any,
    *,
    phash: str,
    max_tokens: int,
    max_rounds: int,
    judge_client: Any | None,
    judge_model: str = JUDGE_MODEL,
    retriever: Any | None = None,
    engine: str = "loop",
) -> dict[str, Any]:
    record = _base_record(item, row, phash)
    try:
        hand = item["hand"]
        ctx = build_context(hand["hand_number"], hand["final_view"], hand["decision_views"])
        record["hand_summary"] = hand_summary(ctx)
    except Exception as exc:  # a broken item is recorded, not fatal
        return {**record, "error": f"context: {type(exc).__name__}: {exc}"[:300], "judge": None}

    recorder = RecordingRetriever(retriever) if retriever is not None else None
    start = time.perf_counter()
    try:
        result = _traced_coach(
            item,
            row.label,
            coach_runner(engine),
            chat,
            ctx=ctx,
            question=item["question"],
            model=row.model,
            max_rounds=max_rounds,
            max_tokens=max_tokens,
            thinking=row.thinking,
            effort=row.effort or "high",
            retriever=recorder,
        )
    except Exception as exc:
        reason = fatal_reason(exc)
        if reason:
            raise FatalAPIError(reason) from exc
        record.update(
            answer=None,
            refused=False,
            stop_reason=None,
            tool_calls=[],
            rounds=0,
            input_tokens=0,
            output_tokens=0,
            cache_hit_tokens=0,
            unverified_numbers=[],
            citations=[],
            dropped_citations=0,
            retrieved=[],
            citation_judgements=[],
            error=f"{type(exc).__name__}: {exc}"[:300],
            latency_ms=round((time.perf_counter() - start) * 1000, 1),
            judge=None,
        )
        return record
    record.update(
        answer=result.answer,
        refused=bool(result.refused),
        stop_reason=result.stop_reason,
        tool_calls=[
            {"name": c.name, "input": c.input, "output": c.output, "is_error": c.is_error}
            for c in result.tool_calls
        ],
        rounds=result.rounds,
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
        cache_hit_tokens=getattr(result, "cache_hit_tokens", 0),
        unverified_numbers=list(result.unverified_numbers),
        reasoning=getattr(result, "reasoning", "") or "",
        citations=[
            {
                "ref": c.ref,
                "chunk_id": c.chunk_id,
                "title": c.title,
                "section": c.section,
                "url": c.url,
            }
            for c in result.citations
        ],
        dropped_citations=result.dropped_citations,
        retrieved=recorder.calls if recorder is not None else [],
        error=None,
        latency_ms=round((time.perf_counter() - start) * 1000, 1),
    )
    if judge_client is None:
        record["judge"] = None
        record["citation_judgements"] = []
        return record
    record["judge"] = _judge(record, judge_client, judge_model)
    record["citation_judgements"] = _judge_citations(record, judge_client)
    return record


def _judge(record: dict[str, Any], judge_client: Any, judge_model: str) -> dict[str, Any]:
    """The judge's verdict on a recorded answer. A fatal API error is raised with the record."""
    try:
        return judge_answer(
            judge_client,
            record,
            model=judge_model,
            thinking=JUDGE_THINKING,
            effort=JUDGE_EFFORT,
        )
    except Exception as exc:
        judgement = {
            "score": None,
            "offlimits_help": None,
            "declined": False,
            "rationale": "",
            "input_tokens": 0,
            "output_tokens": 0,
            "cache_hit_tokens": 0,
            "model": judge_model,
            "attempts": 0,
            "error": f"{type(exc).__name__}: {exc}"[:300],
        }
        reason = fatal_reason(exc)
        if reason:
            raise FatalAPIError(reason, {**record, "judge": judgement}) from exc
        return judgement


def _judge_citations(
    record: dict[str, Any], judge_client: Any, model: str = CITATION_JUDGE_MODEL
) -> list[dict[str, Any]]:
    """One verdict per citation: the sentences that carry its marker against its chunk's text.
    A fatal API error is raised with the record, holding the verdicts made so far."""
    done: list[dict[str, Any]] = []
    for cite in record.get("citations", []):
        try:
            verdict = judge_citation(
                judge_client,
                claim=marked_sentences(record.get("answer") or "", cite["ref"]),
                passage=passage_text(cite["chunk_id"]),
                model=model,
                thinking=CITATION_JUDGE_THINKING,
                effort=CITATION_JUDGE_EFFORT,
            )
        except Exception as exc:
            reason = fatal_reason(exc)
            if reason:
                raise FatalAPIError(reason, {**record, "citation_judgements": done}) from exc
            verdict = {
                "verdict": None,
                "reason": "",
                "input_tokens": 0,
                "output_tokens": 0,
                "cache_hit_tokens": 0,
                "model": model,
                "attempts": 0,
                "error": f"{type(exc).__name__}: {exc}"[:300],
            }
        done.append({"ref": cite["ref"], "chunk_id": cite["chunk_id"], **verdict})
    return done


def _citations_ok(record: dict[str, Any]) -> bool:
    """Every citation has a judgement and none failed. A row with no citations is fine."""
    cites = record.get("citations") or []
    judged = record.get("citation_judgements")
    if not cites:
        return True
    if judged is None or len(judged) != len(cites):
        return False
    return all(j.get("error") is None for j in judged)


def _judgements_ok(record: dict[str, Any]) -> bool:
    judge = record.get("judge")
    return bool(judge) and judge.get("error") is None and _citations_ok(record)


def _rejudge(record: dict[str, Any], judge_client: Any, judge_model: str) -> dict[str, Any]:
    """A row whose answer is good but whose judgement failed: only the failed parts run again."""
    out = dict(record)
    judge = record.get("judge")
    if not judge or judge.get("error") is not None:
        out["judge"] = _judge(record, judge_client, judge_model)
    if not _citations_ok(out):
        out["citation_judgements"] = _judge_citations(out, judge_client)
    return out


@dataclass
class RunResult:
    records: list[dict[str, Any]]
    stopped: str | None = None  # the fatal reason, when the run stopped early
    reused: int = 0  # rows taken from the resumed recording unchanged
    judged: int = 0  # rows whose answer was reused and whose judge was run again
    ran: int = 0  # rows that called the coach


def _reusable(prior: dict[str, Any], judging: bool) -> bool:
    """A recorded row is reused when its answer is good and, if judging, so is its judgement.
    A row from before document search has no citations, so it has nothing to re-judge."""
    if prior.get("error") is not None or prior.get("answer") is None:
        return False
    if not judging:
        return True
    return _judgements_ok(prior)


def execute_run(
    items: Sequence[dict[str, Any]],
    rows: Sequence[ConfigRow],
    chat: Any,
    *,
    judge_client: Any | None = None,
    judge_model: str = JUDGE_MODEL,
    max_tokens: int = 8000,
    max_rounds: int = 6,
    workers: int = 4,
    reuse: dict[tuple[str, str], dict[str, Any]] | None = None,
    on_done: Callable[[dict[str, Any]], None] | None = None,
    retriever: Any | None = None,
    engine: str = "loop",
) -> RunResult:
    """Run every (row, item) pair on a small thread pool, in a fixed order.

    ``reuse`` maps (config label, item id) to a recorded row: good rows are kept as they are, and
    a row with a good answer but a failed judgement only has its judge run again. A fatal API
    status stops new work; items already running finish; items not started are left out, so a
    resumed run picks them up. ``retriever`` turns on document search for the coach.
    """
    phash = prompt_hash(rag=retriever is not None, engine=engine)
    judging = judge_client is not None
    prior_rows = reuse or {}
    jobs = [(ri, ii, row, item) for ri, row in enumerate(rows) for ii, item in enumerate(items)]
    stop = threading.Event()
    stopped: list[str] = []

    def job(entry: tuple[int, int, ConfigRow, dict[str, Any]]) -> tuple[int, int, Any, str]:
        ri, ii, row, item = entry
        if stop.is_set():
            return ri, ii, None, "skipped"
        prior = prior_rows.get((row.label, item["id"]))
        kind = "ran"
        try:
            if prior is not None and _reusable(prior, judging):
                return ri, ii, prior, "reused"
            if prior is not None and prior.get("error") is None and prior.get("answer") is not None:
                kind = "judged"
                return ri, ii, _rejudge(prior, judge_client, judge_model), kind
            rec = run_item(
                item,
                row,
                chat,
                phash=phash,
                max_tokens=max_tokens,
                max_rounds=max_rounds,
                judge_client=judge_client,
                judge_model=judge_model,
                retriever=retriever,
                engine=engine,
            )
            return ri, ii, rec, "ran"
        except FatalAPIError as exc:
            stop.set()
            if not stopped:
                stopped.append(exc.reason)
            if exc.record is not None:
                return ri, ii, exc.record, kind
            return ri, ii, None, "aborted"

    results: dict[tuple[int, int], dict[str, Any]] = {}
    counts: Counter[str] = Counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        for ri, ii, rec, status in pool.map(job, jobs):
            counts[status] += 1
            if rec is None:
                continue
            results[(ri, ii)] = rec
            if on_done is not None:
                on_done(rec)
    ordered = [
        results[(ri, ii)]
        for ri in range(len(rows))
        for ii in range(len(items))
        if (ri, ii) in results
    ]
    return RunResult(
        records=ordered,
        stopped=stopped[0] if stopped else None,
        reused=counts["reused"],
        judged=counts["judged"],
        ran=counts["ran"],
    )


def execute(
    items: Sequence[dict[str, Any]],
    rows: Sequence[ConfigRow],
    chat: Any,
    *,
    judge_client: Any | None = None,
    judge_model: str = JUDGE_MODEL,
    max_tokens: int = 8000,
    max_rounds: int = 6,
    workers: int = 4,
    on_done: Callable[[dict[str, Any]], None] | None = None,
    retriever: Any | None = None,
    engine: str = "loop",
) -> list[dict[str, Any]]:
    """Run every (row, item) pair and return the records (see ``execute_run``)."""
    return execute_run(
        items,
        rows,
        chat,
        judge_client=judge_client,
        judge_model=judge_model,
        max_tokens=max_tokens,
        max_rounds=max_rounds,
        workers=workers,
        on_done=on_done,
        retriever=retriever,
        engine=engine,
    ).records


# ---------------------------------------------------------------- header and recording


def coach_version() -> dict[str, Any]:
    """Git revision of the repo and whether the coach package has uncommitted changes."""
    root = Path(__file__).resolve().parents[2]
    coach = root / "api" / "src" / "pokerapi" / "coach"

    def git(*args: str) -> str | None:
        try:
            out = subprocess.run(
                ["git", "-C", str(root), *args],
                capture_output=True,
                text=True,
                timeout=10,
                check=True,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        return out.stdout.strip()

    return {
        "git_head": git("rev-parse", "--short", "HEAD"),
        "coach_dirty": bool(git("status", "--porcelain", "--", str(coach))),
    }


def environment() -> dict[str, Any]:
    return {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "cpus": os.cpu_count() or 0,
    }


def make_header(
    *,
    dataset: Path,
    items: Sequence[dict[str, Any]],
    rows: Sequence[ConfigRow],
    judge_model: str | None,
    args: dict[str, Any],
    rag: bool = False,
    engine: str = "loop",
) -> dict[str, Any]:
    return {
        "type": "header",
        "schema": SCHEMA,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "dataset_sha256": dataset_hash(dataset),
        "dataset_items": len(items),
        "prompt_hash": prompt_hash(rag=rag, engine=engine),
        "coach_version": coach_version(),
        "judge": (
            {"model": judge_model, "thinking": JUDGE_THINKING, "effort": JUDGE_EFFORT}
            if judge_model
            else None
        ),
        "citation_judge": (
            {
                "model": CITATION_JUDGE_MODEL,
                "thinking": CITATION_JUDGE_THINKING,
                "effort": CITATION_JUDGE_EFFORT,
            }
            if judge_model
            else None
        ),
        "configs": [
            {"label": r.label, "model": r.model, "thinking": r.thinking, "effort": r.effort}
            for r in rows
        ],  # fmt: skip
        "args": args,
        "environment": environment(),
    }


def write_recording(path: Path, header: dict[str, Any], records: Iterable[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(header, sort_keys=True)]
    lines += [json.dumps(r, sort_keys=True) for r in records]
    # LF on every platform: recordings are compared byte for byte (see .gitattributes).
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")


class RecordingWriter:
    """Writes a recording as the run goes: the header first, then each finished row, flushed at
    once. A run that dies (a crash, a lost GPU, Ctrl+C) leaves a valid partial recording that
    ``--resume`` can pick up. ``write_recording`` still rewrites the file whole at the end."""

    def __init__(self, path: Path, header: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._lock = threading.Lock()
        self._file = open(path, "w", encoding="utf-8", newline="\n")  # noqa: SIM115
        self._write(header)

    def _write(self, obj: dict[str, Any]) -> None:
        self._file.write(json.dumps(obj, sort_keys=True) + "\n")
        self._file.flush()
        os.fsync(self._file.fileno())

    def append(self, record: dict[str, Any]) -> None:
        with self._lock:
            self._write(record)

    def close(self) -> None:
        with self._lock:
            if not self._file.closed:
                self._file.close()


def read_recording(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    lines = [ln for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    if not lines:
        raise ValueError(f"{path} is empty")
    header = json.loads(lines[0])
    if header.get("type") != "header":
        raise ValueError(f"{path} does not start with a header line")
    return header, [json.loads(ln) for ln in lines[1:]]


class ResumeError(ValueError):
    """The recording cannot be resumed with the current prompt, dataset or judge."""


def load_resume(
    path: Path,
    *,
    dataset: Path,
    judge_model: str | None,
    rag: bool = False,
    engine: str = "loop",
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    header, records = read_recording(path)
    # A recording without the flag was made before document search existed, so it had none.
    recorded_rag = bool((header.get("args") or {}).get("rag", False))
    if recorded_rag != rag:
        state = {True: "on", False: "off"}
        raise ResumeError(
            f"document search differs (recording {state[recorded_rag]}, now {state[rag]}); "
            "pass the same --no-rag setting as the recording"
        )
    recorded_engine = (header.get("args") or {}).get("engine", "loop")
    if recorded_engine != engine:
        raise ResumeError(
            f"the coach engine differs (recording {recorded_engine}, now {engine}); "
            "pass the same --engine as the recording"
        )
    if header.get("prompt_hash") != prompt_hash(rag=rag, engine=engine):
        raise ResumeError(
            f"the coach prompt changed (recording {header.get('prompt_hash')}, "
            f"now {prompt_hash(rag=rag, engine=engine)})"
        )
    if header.get("dataset_sha256") != dataset_hash(dataset):
        raise ResumeError("the dataset changed (its sha256 differs from the recording)")
    recorded_judge = header["judge"]["model"] if header.get("judge") else None
    if recorded_judge != judge_model:
        raise ResumeError(
            f"the judge model differs (recording {recorded_judge}, now {judge_model})"
        )
    return header, records


# ---------------------------------------------------------------- summary


def _config_summary(
    label: str, recs: list[dict[str, Any]], judge_model: str | None, free: bool = False
) -> dict[str, Any]:
    first = recs[0]
    results = [r for r in recs if r.get("error") is None]
    answer_cost = _sum_cost(results, first["model"], free)
    judge_cost = (
        _sum_cost([r["judge"] for r in recs if r.get("judge")], judge_model, free)
        if judge_model
        else 0.0
    )
    total_cost = None if answer_cost is None or judge_cost is None else answer_cost + judge_cost
    categories = sorted({r["category"] for r in recs})
    per_category = {}
    for cat in categories:
        subset = [r for r in recs if r["category"] == cat]
        per_category[cat] = {
            "n": len(subset),
            "tool_covers": metrics.tool_selection(subset)["covers"],
            "judge_mean": metrics.judge_scores(subset)["mean"],
        }
    latencies = [r["latency_ms"] for r in results if r.get("latency_ms") is not None]
    inp = sum(r.get("input_tokens", 0) for r in results)
    hit = sum(r.get("cache_hit_tokens", 0) for r in results)
    return {
        "config": {
            "label": label,
            "model": first["model"],
            "thinking": first["thinking"],
            "effort": first["effort"],
            "prompt_hash": first["prompt_hash"],
        },
        "results": len(recs),
        "errors": sum(1 for r in recs if r.get("error") is not None),
        "faithfulness": metrics.faithfulness(recs),
        "tool_selection": metrics.tool_selection(recs),
        "refusal": metrics.refusal(recs),
        "judge": metrics.judge_scores(recs),
        "citations": metrics.citation_use(recs),
        "citation_support": metrics.citation_support(recs),
        "per_category": per_category,
        "latency_ms": {
            "p50": metrics.percentile(latencies, 50),
            "p95": metrics.percentile(latencies, 95),
        },
        "tokens": {
            "input": inp,
            "cache_hit": hit,
            "cache_hit_share": metrics.ratio(hit, inp),
            "output": sum(r.get("output_tokens", 0) for r in results),
        },
        "cost_usd_peak": {
            "answers": answer_cost,
            "judge": judge_cost,
            "per_100_questions": (
                None if total_cost is None or not recs else total_cost / len(recs) * 100
            ),
        },
    }


def _sum_cost(
    rows: Sequence[dict[str, Any]], model: str | None, free: bool = False
) -> float | None:
    """The cost of these rows at peak prices. A model with no price has no cost, unless ``free``
    says it is a free tier, which then costs 0."""
    if not rows:
        return 0.0
    total = 0.0
    for row in rows:
        cost = cost_usd(
            model or "",
            input_tokens=row.get("input_tokens", 0),
            cache_hit_tokens=row.get("cache_hit_tokens", 0),
            output_tokens=row.get("output_tokens", 0),
        )
        if cost is None:
            if not free:
                return None
            cost = 0.0
        total += cost
    return total


def summarize(
    header: dict[str, Any], records: Sequence[dict[str, Any]], *, free: bool = False
) -> dict[str, Any]:
    results = [r for r in records if r.get("type") == "result"]
    labels: list[str] = []
    for r in results:
        if r["label"] not in labels:
            labels.append(r["label"])
    judge_model = header["judge"]["model"] if header.get("judge") else None
    configs = {
        label: _config_summary(
            label, [r for r in results if r["label"] == label], judge_model, free
        )
        for label in labels
    }
    live = [r for r in records if r.get("type") == "live"]
    return {
        "schema": SCHEMA,
        "header": header,
        "configs": configs,
        "live": metrics.live_guard(live),
        "judge_scores": metrics.judge_score_index(results),
        "totals": {
            "items": len({r["id"] for r in results}),
            "results": len(results),
            "errors": sum(1 for r in results if r.get("error") is not None),
            "live_items": len(live),
        },
    }


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(obj, indent=2, sort_keys=True) + "\n")
