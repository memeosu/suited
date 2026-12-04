"""The bundled corpus the runtime reads: ``data/chunks.jsonl`` checked against ``corpus.json``."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .chunking import Chunk

DATA_DIR = Path(__file__).resolve().parent / "data"


class BundleError(RuntimeError):
    """The bundled files are missing, or do not match their recorded hash."""


@dataclass(frozen=True)
class Bundle:
    hash: str
    chunks: tuple[Chunk, ...]


@lru_cache(maxsize=4)
def load_bundle(data_dir: Path = DATA_DIR) -> Bundle:
    try:
        meta = json.loads((data_dir / "corpus.json").read_text(encoding="utf-8"))
        raw = (data_dir / "chunks.jsonl").read_bytes()
    except FileNotFoundError as exc:
        raise BundleError(f"the corpus bundle is missing ({exc.filename})") from None
    digest = hashlib.sha256(raw).hexdigest()
    if digest != meta.get("hash"):
        raise BundleError("the corpus bundle does not match corpus.json; rebuild it")
    chunks = tuple(
        Chunk(**json.loads(line)) for line in raw.decode("utf-8").splitlines() if line.strip()
    )
    if len(chunks) != meta.get("chunks"):
        raise BundleError("the corpus bundle has a different chunk count than corpus.json")
    return Bundle(hash=digest, chunks=chunks)
