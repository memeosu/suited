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
    citations = [
        Citation(
            ref=s.ref,
            chunk_id=s.chunk_id,
            title=s.title,
            section=s.section,
            url=s.url,
            snippet=s.text[:SNIPPET_CHARS],
        )
        for s in cited.values()
    ]
    return text, citations, dropped
