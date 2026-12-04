"""Checks each ``[S<n>]`` marker in a coach answer against the passage it names. No model call.

A marker ends the sentence it sits in. The sentence is scored against the passage text of its
ref (``source_text``, the text the model was shown) with two measures:

* coverage: the share of the sentence's content words (the BM25 tokenizer, stop words dropped,
  numbers ignored) that the passage contains;
* cosine: the similarity of the two static embeddings.

The score is a weighted mean of the two. A marker whose score is below ``SUPPORT_THRESHOLD`` is
moved to another passage returned in the same run when that one scores clearly higher (by
``MOVE_MARGIN``) and above the threshold; otherwise the marker is removed and the sentence kept.
The sentence itself is never changed.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

import numpy as np

from ..rag.embed import get_embedder
from ..rag.search import tokenize

# Calibrated on the 260 judged citations of the two live concept runs
# (api/evals/calibrate_verifier.py; report in
# api/evals/results/verifier-calibration-2026-12-04.json). Weight 0.5 has the best mean
# separation of supported from unsupported and from partial-or-unsupported citations. At 0.45,
# 8.3% of the citations the judge called supported (15 of 181) would be removed or moved, under
# the 10% cap; 0.5 would take 13.3%. At 0.45, 28% of partial (18 of 65) and 43% of unsupported
# (6 of 14) would be flagged. The margin is a fixed choice; 0.0 to 0.2 give the same supported rate.
COVERAGE_WEIGHT = 0.5
SUPPORT_THRESHOLD = 0.45
MOVE_MARGIN = 0.1

# A marker, with the one space before it (the same form resolve_citations writes).
_MARKER = re.compile(r"(\s?)\[(S\d+)\]")
# Sentences end at a full stop, question or exclamation mark followed by space, or at a new line.
_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")

Encoder = Callable[[Sequence[str]], np.ndarray]


@dataclass(frozen=True)
class Marker:
    ref: str
    start: int  # where the marker's leading space starts
    bracket: int  # the "[" of the marker
    end: int  # just after the "]"
    sentence: int  # index of the sentence the marker ends


@dataclass(frozen=True)
class Pair:
    """One sentence against one passage."""

    coverage: float
    cosine: float


@dataclass(frozen=True)
class MarkerCheck:
    marker: Marker
    claim: str  # the sentence it ends, markers removed
    content_words: int  # 0 when the sentence has nothing to check (kept as it is)
    pairs: Mapping[str, Pair] = field(default_factory=dict)  # by candidate ref


@dataclass(frozen=True)
class Verified:
    answer: str
    reattributed: int  # markers that now name another passage of the run
    removed: int  # markers taken out, the sentence kept


def content_words(text: str) -> set[str]:
    """The words a sentence is checked on: the BM25 tokens, with numbers left out."""
    return {word for word in tokenize(text) if not any(ch.isdigit() for ch in word)}


def combined(pair: Pair, weight: float = COVERAGE_WEIGHT) -> float:
    return weight * pair.coverage + (1.0 - weight) * pair.cosine


def _sentence_spans(answer: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    start = 0
    for match in _SPLIT.finditer(answer):
        spans.append((start, match.start()))
        start = match.end()
    spans.append((start, len(answer)))
    return spans


def find_markers(answer: str) -> tuple[list[str], list[Marker]]:
    """The sentence claims of an answer, and its markers in order.

    A marker that begins a sentence (after a full stop and a space, or on its own line) belongs to
    the sentence before it, so "It is true. [S1] Next." gives S1 the claim "It is true.".
    Several markers in a row all end the same sentence."""
    spans = _sentence_spans(answer)
    claims = [" ".join(_MARKER.sub("", answer[s:e]).split()) for s, e in spans]
    markers: list[Marker] = []
    for match in _MARKER.finditer(answer):
        bracket = match.start(2) - 1
        index = next(i for i, (s, e) in enumerate(spans) if s <= bracket < e)
        start = spans[index][0]
        if index > 0 and not _MARKER.sub("", answer[start:bracket]).strip():
            index -= 1  # the marker opens its sentence: it ends the one before
        markers.append(
            Marker(
                ref=match.group(2),
                start=match.start(),
                bracket=bracket,
                end=match.end(),
                sentence=index,
            )
        )
    return claims, markers


def check_markers(
    answer: str, passages: Mapping[str, str], encode: Encoder | None = None
) -> list[MarkerCheck]:
    """Score every marker's sentence against every passage of the run. Nothing is changed."""
    claims, markers = find_markers(answer)
    if not markers:
        return []
    encode = encode or get_embedder().encode
    refs = list(passages)
    used = sorted({m.sentence for m in markers})
    claim_vectors = dict(zip(used, encode([claims[i] for i in used]), strict=True)) if refs else {}
    passage_vectors = (
        dict(zip(refs, encode([passages[r] for r in refs]), strict=True)) if refs else {}
    )
    passage_words = {r: set(tokenize(passages[r])) for r in refs}
    checks: list[MarkerCheck] = []
    for marker in markers:
        claim = claims[marker.sentence]
        words = content_words(claim)
        pairs: dict[str, Pair] = {}
        if words:
            for ref in refs:
                cover = len(words & passage_words[ref]) / len(words)
                cosine = float(claim_vectors[marker.sentence] @ passage_vectors[ref])
                pairs[ref] = Pair(coverage=cover, cosine=cosine)
        checks.append(MarkerCheck(marker, claim, len(words), pairs))
    return checks


def decide_markers(
    checks: Sequence[MarkerCheck],
    *,
    threshold: float = SUPPORT_THRESHOLD,
    margin: float = MOVE_MARGIN,
    weight: float = COVERAGE_WEIGHT,
) -> list[tuple[str, str | None]]:
    """What happens to each marker, in order: ("keep", ref), ("move", other ref) or
    ("remove", None). A marker is kept when its own passage scores at least ``threshold``, or
    when its sentence has no content words. A weaker marker moves to the best other passage of
    the run when that one scores at least ``threshold`` and ``margin`` higher; else it is removed.
    A sentence that already carries a ref keeps it once, so a move to a ref the sentence already
    cites becomes a removal (applied by ``verify_citations``)."""
    decided: list[tuple[str, str | None]] = []
    for check in checks:
        own = check.marker.ref
        if not check.content_words:
            decided.append(("keep", own))
            continue
        own_score = combined(check.pairs[own], weight) if own in check.pairs else -1.0
        if own_score >= threshold:
            decided.append(("keep", own))
            continue
        best_ref, best = None, -1.0
        for ref, pair in check.pairs.items():
            if ref != own and combined(pair, weight) > best:
                best_ref, best = ref, combined(pair, weight)
        if best_ref is not None and best >= threshold and best >= own_score + margin:
            decided.append(("move", best_ref))
        else:
            decided.append(("remove", None))
    return decided


def verify_citations(
    answer: str,
    passages: Mapping[str, str],
    *,
    encode: Encoder | None = None,
    threshold: float = SUPPORT_THRESHOLD,
    margin: float = MOVE_MARGIN,
    weight: float = COVERAGE_WEIGHT,
) -> Verified:
    """The answer with its weak markers moved to a better passage of the run or removed.

    ``passages`` maps each ref returned in the run to the text the model was shown for it."""
    checks = check_markers(answer, passages, encode)
    if not checks:
        return Verified(answer, 0, 0)
    decided = decide_markers(checks, threshold=threshold, margin=margin, weight=weight)

    # A sentence that already carries a ref keeps it once: a marker that would repeat one is
    # taken out instead of moved.
    cited: dict[int, set[str]] = defaultdict(set)
    for check, (action, target) in zip(checks, decided, strict=True):
        if action == "keep" and target is not None:
            cited[check.marker.sentence].add(target)

    final: list[str | None] = []
    reattributed = removed = 0
    for check, (action, target) in zip(checks, decided, strict=True):
        sentence = check.marker.sentence
        if action == "keep":
            final.append(target)
        elif action == "move" and target not in cited[sentence]:
            cited[sentence].add(target)
            final.append(target)
            reattributed += 1
        else:
            final.append(None)
            removed += 1

    text = answer
    # The marker after the current one, read first because the text is rebuilt from the end:
    # (its start, whether it is kept, whether it has no space before it).
    after: tuple[int, bool, bool] | None = None
    for check, name in reversed(list(zip(checks, final, strict=True))):
        marker = check.marker
        lead = answer[marker.start : marker.bracket]
        if name == marker.ref:
            after = (marker.start, True, not lead)
            continue
        if name is not None:
            replacement = f"{lead}[{name}]"
        elif after is not None and after[1] and after[2] and after[0] == marker.end:
            # Removed in front of a kept marker that has no space of its own: keep this space.
            replacement = lead
        else:
            replacement = ""
        text = text[: marker.start] + replacement + text[marker.end :]
        after = (marker.start, name is not None, not lead)
    return Verified(text, reattributed, removed)
