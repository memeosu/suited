"""Build the bundled corpus: ``python -m pokerapi.rag.build [--check] [--root DIR] [--out DIR]``.

Reads ``docs/knowledge/sources.json`` under the repository root and writes ``chunks.jsonl``
(one chunk per line, sorted by chunk_id) and ``corpus.json`` (the hash of the jsonl, the chunk
count and the sources) into the package's ``data`` folder. ``--check`` writes nothing and exits
1 when those files would change, so CI fails when the corpus was edited without a rebuild.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from dataclasses import asdict
from pathlib import Path, PurePosixPath

from .bundle import DATA_DIR
from .chunking import Chunk, chunk_glossary, chunk_markdown

REPO_ROOT = Path(__file__).resolve().parents[4]
MANIFEST = "docs/knowledge/sources.json"
KINDS = ("markdown", "glossary")


class CorpusError(ValueError):
    """The manifest or a source file is missing or malformed."""


def read_manifest(root: Path) -> list[dict[str, str]]:
    path = root / MANIFEST
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise CorpusError(f"no manifest at {path}") from None
    except json.JSONDecodeError as exc:
        raise CorpusError(f"{path} is not valid JSON: {exc}") from None
    if not isinstance(data, list):
        raise CorpusError(f"{path} must be a JSON list")
    entries: list[dict[str, str]] = []
    seen: set[str] = set()
    for entry in data:
        if not isinstance(entry, dict) or set(entry) != {"path", "kind"}:
            raise CorpusError(f"{path}: each entry needs exactly 'path' and 'kind'")
        rel, kind = entry["path"], entry["kind"]
        if not isinstance(rel, str) or not rel or PurePosixPath(rel).is_absolute():
            raise CorpusError(f"{path}: {rel!r} must be a path relative to the repository root")
        if ".." in PurePosixPath(rel).parts:
            raise CorpusError(f"{path}: {rel!r} must not leave the repository")
        if kind not in KINDS:
            raise CorpusError(f"{path}: kind must be one of {', '.join(KINDS)}, got {kind!r}")
        if rel in seen:
            raise CorpusError(f"{path}: {rel} is listed twice")
        seen.add(rel)
        entries.append({"path": rel, "kind": kind})
    return entries


def collect(root: Path) -> tuple[list[dict[str, str]], list[Chunk]]:
    """The manifest entries and every chunk they produce, sorted by chunk_id."""
    entries = read_manifest(root)
    chunks: list[Chunk] = []
    for entry in entries:
        source = root / entry["path"]
        try:
            text = source.read_text(encoding="utf-8")
        except FileNotFoundError:
            raise CorpusError(f"listed in the manifest but missing: {entry['path']}") from None
        try:
            if entry["kind"] == "markdown":
                chunks.extend(chunk_markdown(text, entry["path"]))
            else:
                chunks.extend(chunk_glossary(json.loads(text), entry["path"]))
        except (ValueError, KeyError) as exc:
            raise CorpusError(str(exc)) from None
    chunks.sort(key=lambda c: c.chunk_id)
    ids = [c.chunk_id for c in chunks]
    duplicates = sorted({i for i in ids if ids.count(i) > 1})
    if duplicates:
        raise CorpusError(f"chunk ids are not unique: {', '.join(duplicates)}")
    return entries, chunks


def render(entries: list[dict[str, str]], chunks: list[Chunk]) -> dict[str, str]:
    """The exact text of each bundled file."""
    lines = "".join(json.dumps(asdict(c), ensure_ascii=False) + "\n" for c in chunks)
    digest = hashlib.sha256(lines.encode("utf-8")).hexdigest()
    meta = {"hash": digest, "chunks": len(chunks), "sources": entries}
    return {
        "chunks.jsonl": lines,
        "corpus.json": json.dumps(meta, indent=2, ensure_ascii=False) + "\n",
    }


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m pokerapi.rag.build",
        description="Build the bundled retrieval corpus from docs/knowledge/sources.json.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="write nothing; exit 1 if the bundled files are out of date",
    )
    parser.add_argument(
        "--root", type=Path, default=REPO_ROOT, help="repository root (default: this checkout)"
    )
    parser.add_argument(
        "--out", type=Path, default=DATA_DIR, help="folder for the bundle (default: the package)"
    )
    args = parser.parse_args(argv)

    try:
        entries, chunks = collect(args.root)
    except CorpusError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    files = render(entries, chunks)

    if args.check:
        stale = [name for name, text in files.items() if _read(args.out / name) != text]
        if stale:
            names = ", ".join(stale)
            print(
                f"out of date: {names}. Run: python -m pokerapi.rag.build",
                file=sys.stderr,
            )
            return 1
        print(f"ok: {len(chunks)} chunks from {len(entries)} sources")
        return 0

    args.out.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (args.out / name).write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {len(chunks)} chunks from {len(entries)} sources to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
