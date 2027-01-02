"""Concept questions, written by the teacher model from the coach's own document chunks.

One call per chunk gives a few questions and a search query for each. A question is kept only if
its query really finds the chunk, so every example teaches a search that works. A fifth of the
chunks go to the dev set and are never used for training.
"""

from __future__ import annotations

import json
import re
import zlib
from collections.abc import Callable
from typing import Any

PROMPT = (
    "Below is one passage from the help library of a poker study app. Write {n} different "
    "questions that a player might type and that this passage answers. Use everyday words, vary "
    "the length and wording, and do not mention 'the passage' or copy its title. At least one "
    "should describe a situation rather than ask for a definition. For each, also write a search "
    "query of 3 to 8 words that would find the passage.\n"
    'Reply with JSON only: {{"items": [{{"question": "...", "query": "..."}}]}}\n\n'
    "Title: {title}\nSection: {section}\n\n{text}"
)
MIN_CHARS = 150  # shorter chunks are mostly headings


def split_of(chunk_id: str) -> str:
    return "dev" if zlib.crc32(chunk_id.encode()) % 5 == 0 else "train"


def parse_items(text: str) -> list[dict[str, str]]:
    match = re.search(r"\{.*\}", text, re.DOTALL)
    try:
        items = json.loads(match.group(0))["items"] if match else []
    except (ValueError, KeyError, TypeError):
        return []
    return [
        {"question": i["question"].strip(), "query": i["query"].strip()}
        for i in items
        if isinstance(i, dict)
        and isinstance(i.get("question"), str)
        and isinstance(i.get("query"), str)
        and 10 <= len(i["question"]) <= 220
        and 3 <= len(i["query"]) <= 200
    ]


def write_concepts(
    chat: Any, model: str, retriever: Any, log: Callable[[str], None], n: int = 4, skip=frozenset()
):
    """Yield {question, query, chunk_id, split} for every usable question."""
    chunks = [c for c in retriever.chunks if len(c.text) >= MIN_CHARS and c.chunk_id not in skip]
    for index, chunk in enumerate(chunks, start=1):
        prompt = PROMPT.format(n=n, title=chunk.doc_title, section=chunk.section, text=chunk.text)
        try:
            reply = chat.complete(
                model=model,
                messages=[{"role": "user", "content": prompt}],
                tools=[],
                max_tokens=1500,
                thinking=True,
                effort="low",
            )
        except Exception as exc:  # one bad chunk does not stop the run
            log(f"{chunk.chunk_id}: {type(exc).__name__}")
            continue
        items = parse_items(reply.text)
        kept = 0
        for item in items:
            hits = retriever.search(item["query"], k=4, method="hybrid")
            if chunk.chunk_id in {h.chunk.chunk_id for h in hits}:
                kept += 1
                yield {**item, "chunk_id": chunk.chunk_id, "split": split_of(chunk.chunk_id)}
        log(f"{index}/{len(chunks)} {chunk.chunk_id}: {kept} of {len(items)}")
