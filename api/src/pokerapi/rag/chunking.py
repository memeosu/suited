"""Cut the knowledge corpus into chunks for retrieval.

A Markdown file becomes sections, one per heading (levels 1 to 4). A section under 40 words is
merged into the next section of the same file. A section over 300 words is split at paragraph
boundaries, and each new chunk starts with the last paragraph (or its last 40 words) of the one
before, so a sentence that straddles a boundary is found in either chunk. Fenced code and tables
are never split. A glossary becomes one chunk per term.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import PurePosixPath

REPO_BLOB_URL = "https://github.com/memeosu/suited/blob/main/"
GLOSSARY_URL = "https://poker-equity-engine.vercel.app/about"
GLOSSARY_TITLE = "Glossary"

MIN_WORDS = 40
MAX_WORDS = 300
OVERLAP_WORDS = 40

_HEADING = re.compile(r"^(#{1,4})[ \t]+(\S.*?)(?:[ \t]+#+)?[ \t]*$")
_FENCE = re.compile(r"^[ \t]{0,3}(`{3,}|~{3,})")
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_SLUG_KEY = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_KEY = re.compile(r"[A-Za-z_][\w-]*")


@dataclass(frozen=True)
class Chunk:
    """One retrievable passage. Field order is the order written to ``chunks.jsonl``."""

    chunk_id: str
    doc_id: str
    doc_title: str
    section: str
    url: str
    kind: str
    text: str

    @property
    def indexed_text(self) -> str:
        """What BM25 and the embedding model read: the title and section, then the text."""
        return f"{self.doc_title} > {self.section}\n{self.text}"


def github_slug(heading: str) -> str:
    """GitHub's anchor for a heading: lower case, drop everything but letters, digits,
    underscores, spaces and hyphens, then spaces become hyphens."""
    kept = "".join(ch for ch in heading.lower() if ch.isalnum() or ch in "-_ ")
    return kept.replace(" ", "-")


def doc_slug(doc_id: str) -> str:
    """A path without its extension, as lower-case words joined by hyphens."""
    stem = PurePosixPath(doc_id).with_suffix("").as_posix()
    return re.sub(r"[^a-z0-9]+", "-", stem.lower()).strip("-")


def split_front_matter(text: str) -> tuple[dict[str, str], str]:
    """The ``key: value`` pairs between leading ``---`` lines, and the rest of the file."""
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        return {}, text
    for end in range(1, len(lines)):
        if lines[end].strip() == "---":
            meta: dict[str, str] = {}
            for line in lines[1:end]:
                key, sep, value = line.partition(":")
                if sep and _KEY.fullmatch(key.strip()):
                    meta[key.strip()] = _unquote(value.strip())
            return meta, "\n".join(lines[end + 1 :])
    return {}, text  # an unclosed block is body text, not front matter


def _unquote(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def _plain(heading: str) -> str:
    """A heading's text as it reads: links become their label, code and emphasis marks go."""
    return re.sub(r"[`*]", "", _LINK.sub(r"\1", heading)).strip()


def _unique(anchor: str, used: set[str]) -> str:
    """GitHub's rule for repeated headings: the second "intro" is "intro-1", and so on."""
    candidate, n = anchor, 0
    while candidate in used:
        n += 1
        candidate = f"{anchor}-{n}"
    used.add(candidate)
    return candidate


@dataclass
class _Block:
    text: str
    atomic: bool = False  # a code fence or a table: never split
    heading: bool = False  # a heading line carried into a merged chunk; counts no words


@dataclass
class _Section:
    level: int  # 0 for the text before the first heading
    path: tuple[str, ...]  # the heading titles from the top down to this section's own
    anchor: str  # GitHub anchor of the section's own heading; "" before the first heading
    blocks: list[_Block]


def _parse(body: str) -> tuple[list[_Section], str | None]:
    """Sections in document order, and the title: the text of the first level-1 heading."""
    sections = [_Section(0, (), "", [])]
    stack: list[tuple[int, str]] = []
    used: set[str] = set()
    title: str | None = None
    seen_heading = False
    buf: list[str] = []
    buf_kind = ""  # "para", "table" or "fence"
    marker: str | None = None

    def flush() -> None:
        nonlocal buf, buf_kind
        if buf:
            text = "\n".join(buf).strip("\n")
            sections[-1].blocks.append(_Block(text, atomic=buf_kind != "para"))
        buf, buf_kind = [], ""

    for line in body.split("\n"):
        if marker is not None:
            buf.append(line)
            s = line.strip()
            if len(s) >= len(marker) and s == marker[0] * len(s):
                flush()
                marker = None
            continue
        opener = _FENCE.match(line)
        if opener:
            flush()
            marker = opener.group(1)
            buf, buf_kind = [line], "fence"
            continue
        heading = _HEADING.match(line)
        if heading:
            flush()
            level = len(heading.group(1))
            text = _plain(heading.group(2))
            if not seen_heading and level == 1:
                # The document's title line: it names the document and is not a section.
                seen_heading = True
                title = text
                continue
            seen_heading = True
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, text))
            anchor = _unique(github_slug(text) or "section", used)
            sections.append(_Section(level, tuple(t for _, t in stack), anchor, []))
            continue
        stripped = line.strip()
        if not stripped:
            flush()
            continue
        kind = "table" if stripped.startswith("|") else "para"
        if buf and buf_kind != kind:
            flush()
        buf_kind = kind
        buf.append(line)
    flush()
    return sections, title


def _words(text: str) -> int:
    return len(text.split())


def _body_words(blocks: list[_Block]) -> int:
    return sum(_words(b.text) for b in blocks if not b.heading)


def _has_body(blocks: list[_Block]) -> bool:
    return any(not b.heading for b in blocks)


def _pack_sentences(text: str) -> list[str]:
    """A long paragraph cut into runs of sentences, each about MAX_WORDS or fewer."""
    pieces: list[str] = []
    current: list[str] = []
    count = 0
    for sentence in re.split(r"(?<=[.!?])\s+", text.strip()):
        n = _words(sentence)
        if current and count + n > MAX_WORDS:
            pieces.append(" ".join(current))
            current, count = [], 0
        current.append(sentence)
        count += n
    if current:
        pieces.append(" ".join(current))
    return pieces


def _expand(blocks: list[_Block]) -> list[_Block]:
    out: list[_Block] = []
    for block in blocks:
        if block.atomic or block.heading or _words(block.text) <= MAX_WORDS:
            out.append(block)
        else:
            out.extend(_Block(piece) for piece in _pack_sentences(block.text))
    return out


def _overlap(blocks: list[_Block]) -> list[_Block]:
    """What the next chunk starts with: the last paragraph, or its last 40 words."""
    last = blocks[-1]
    if last.atomic or last.heading:
        return []
    words = last.text.split()
    if len(words) <= OVERLAP_WORDS:
        return [last]
    return [_Block(" ".join(words[-OVERLAP_WORDS:]))]


def _pack(blocks: list[_Block]) -> list[list[_Block]]:
    groups: list[list[_Block]] = []
    current: list[_Block] = []
    size = 0
    for block in blocks:
        n = 0 if block.heading else _words(block.text)
        if current and _has_body(current) and size + n > MAX_WORDS:
            groups.append(current)
            current = _overlap(current)
            size = _body_words(current)
            if size + n > MAX_WORDS:
                current, size = [], 0
        current.append(block)
        size += n
    if current:
        groups.append(current)
    return groups


def chunk_markdown(text: str, doc_id: str) -> list[Chunk]:
    """Chunks for one Markdown file. ``doc_id`` is its path from the repository root."""
    meta, body = split_front_matter(text.replace("\r\n", "\n"))
    sections, first_title = _parse(body)
    doc_title = meta.get("title") or first_title or PurePosixPath(doc_id).stem
    override = meta.get("url") or None
    slug = doc_slug(doc_id)
    sections = [s for s in sections if s.blocks]

    # Merge small sections forward: a section under MIN_WORDS joins the next one in the file.
    # Its heading is kept as a plain line so the words are not lost; the receiving section's own
    # heading is not repeated in its text, because the section name already says it.
    merged: list[tuple[_Section, list[_Block]]] = []
    carried: list[_Block] = []
    last = len(sections) - 1
    for index, section in enumerate(sections):
        own = list(section.blocks)
        if _body_words(carried + own) < MIN_WORDS and index < last:
            heading = [_Block(section.path[-1], heading=True)] if section.level else []
            carried = carried + heading + own
        else:
            merged.append((section, carried + own))
            carried = []

    chunks: list[Chunk] = []
    for section, blocks in merged:
        anchor = section.anchor
        if override:
            url = override
        else:
            url = REPO_BLOB_URL + doc_id + (f"#{anchor}" if anchor else "")
        section_name = " > ".join(section.path) if section.path else doc_title
        for n, group in enumerate(_pack(_expand(blocks))):
            chunks.append(
                Chunk(
                    chunk_id=f"{slug}--{anchor or '_top'}--{n}",
                    doc_id=doc_id,
                    doc_title=doc_title,
                    section=section_name,
                    url=url,
                    kind="markdown",
                    text="\n\n".join(b.text for b in group),
                )
            )
    return chunks


def chunk_glossary(entries: object, doc_id: str) -> list[Chunk]:
    """One chunk per glossary term. ``entries`` is the parsed glossary JSON. An optional
    ``aliases`` list of other names for the term goes into the chunk's text."""
    if not isinstance(entries, list):
        raise ValueError(f"{doc_id}: the glossary must be a JSON list")
    slug = doc_slug(doc_id)
    chunks: list[Chunk] = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError(f"{doc_id}: every glossary entry must be an object")
        term, term_slug, definition = entry.get("term"), entry.get("slug"), entry.get("definition")
        if not all(isinstance(v, str) and v.strip() for v in (term, term_slug, definition)):
            raise ValueError(f"{doc_id}: each entry needs non-empty term, slug and definition")
        if not _SLUG_KEY.fullmatch(term_slug):
            raise ValueError(f"{doc_id}: slug {term_slug!r} must be lower-case words and hyphens")
        aliases = entry.get("aliases", [])
        if not isinstance(aliases, list) or not all(
            isinstance(a, str) and a.strip() for a in aliases
        ):
            raise ValueError(f"{doc_id}: aliases must be a list of non-empty strings")
        term, definition = term.strip(), definition.strip()
        aliases = [a.strip() for a in aliases]
        # The aliases go in the text the search reads, so "dealer button" finds "Button".
        label = f"{term} (also: {', '.join(aliases)})" if aliases else term
        chunks.append(
            Chunk(
                chunk_id=f"{slug}--{term_slug}--0",
                doc_id=doc_id,
                doc_title=GLOSSARY_TITLE,
                section=term,
                url=f"{GLOSSARY_URL}#term-{term_slug}",
                kind="glossary",
                text=f"{label}: {definition}",
            )
        )
    return chunks
