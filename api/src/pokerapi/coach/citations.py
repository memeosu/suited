"""Sources for the coach's answer: ``[S1]`` markers become a list of cited passages.

``search_docs`` gives each passage a ref (S1, S2, ...), numbered per coach run in the order the
passages are first returned. The model puts a ref in square brackets after a sentence that uses
it. A ref that was never returned in the run is not a source: its marker is removed from the
text and counted, so the answer never points at nothing.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

SNIPPET_CHARS = 200


def make_snippet(text: str, limit: int = SNIPPET_CHARS) -> str:
    """The start of ``text``, cut at a word boundary with an ellipsis, never mid-word."""
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text[:limit]
    if not text[limit].isspace():
        head, space, _ = cut.rpartition(" ")
        if space:
            cut = head
    return cut.rstrip(" ,;:.-") + "…"


# A marker and the space before it, so removing a marker does not leave a gap before the stop.
# Models also write several refs in one marker, like [S1, S2] or [S1; S3].
_MARKER = re.compile(r"(\s?)\[(S\d+(?:\s*[,;]\s*S\d+)*)\]")
_REF = re.compile(r"S\d+")


@dataclass(frozen=True)
class Source:
    """A passage the coach was shown in this run."""

    ref: str
    chunk_id: str
    title: str
    section: str
    url: str
    text: str


@dataclass(frozen=True)
class Citation:
    ref: str
    chunk_id: str
    title: str
    section: str
    url: str
    snippet: str


def resolve_citations(
    answer: str, sources: Mapping[str, Source]
) -> tuple[str, list[Citation], int]:
    """The answer without unknown markers, the cited sources in order of first use, and how many
    markers were removed."""
    cited: dict[str, Source] = {}
    dropped = 0

    def replace(match: re.Match[str]) -> str:
        nonlocal dropped
        kept = []
        for ref in _REF.findall(match.group(2)):
            source = sources.get(ref)
            if source is None:
                dropped += 1
                continue
            cited.setdefault(ref, source)
            if ref not in kept:
                kept.append(ref)
        if not kept:
            return ""
        # One marker per ref, so the reader can follow each one: [S1][S2].
        return match.group(1) + "".join(f"[{ref}]" for ref in kept)

    text = _MARKER.sub(replace, answer)
    return text, [_citation(s) for s in cited.values()], dropped


def cited_sources(answer: str, sources: Mapping[str, Source]) -> list[Citation]:
    """The sources the answer's markers name, in order of first use. For an answer whose markers
    have already been resolved and checked, so every ref in it is a known source."""
    refs: list[str] = []
    for match in _MARKER.finditer(answer):
        for ref in _REF.findall(match.group(2)):
            if ref in sources and ref not in refs:
                refs.append(ref)
    return [_citation(sources[ref]) for ref in refs]


def _citation(source: Source) -> Citation:
    return Citation(
        ref=source.ref,
        chunk_id=source.chunk_id,
        title=source.title,
        section=source.section,
        url=source.url,
        snippet=make_snippet(source.text),
    )
