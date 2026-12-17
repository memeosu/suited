"""Static text embeddings, computed with ``tokenizers`` and ``numpy`` only.

The model is a model2vec static model: every token has one vector, a text's vector is the mean
of its token vectors, and the result is L2-normalised. The model2vec package is not needed at
run time; ``tests/test_rag.py`` checks the output against vectors from the real library.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Sequence
from pathlib import Path

import numpy as np
from safetensors.numpy import load_file
from tokenizers import Tokenizer

MODEL_DIR = Path(__file__).parent / "model" / "potion-base-8M"
DIMENSIONS = 256

_cache: dict[Path, StaticEmbedder] = {}
_cache_lock = threading.Lock()


class StaticEmbedder:
    def __init__(self, model_dir: Path | str = MODEL_DIR) -> None:
        model_dir = Path(model_dir)
        config = json.loads((model_dir / "config.json").read_text(encoding="utf-8"))
        self._max_length = int(config["max_length"])
        self._tokenizer = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
        # Truncation is done on the ids in ``encode``: tokenizers 1.0 removed enable_truncation,
        # and with no special tokens added, keeping the first max_length ids is the same thing.
        tokenizer_json = json.loads((model_dir / "tokenizer.json").read_text(encoding="utf-8"))
        unk_token = (tokenizer_json.get("model") or {}).get("unk_token")
        self._unk_id = self._tokenizer.token_to_id(unk_token) if unk_token else None
        self._embeddings = np.ascontiguousarray(
            load_file(str(model_dir / "model.safetensors"))["embeddings"], dtype=np.float32
        )
        if self._embeddings.shape[1] != DIMENSIONS:
            raise ValueError(f"expected {DIMENSIONS} dimensions, got {self._embeddings.shape[1]}")

    @property
    def dimensions(self) -> int:
        return int(self._embeddings.shape[1])

    def encode(self, texts: Sequence[str]) -> np.ndarray:
        """One row per text, float32, L2-normalised. A text with no usable token is all zeros."""
        out = np.zeros((len(texts), self.dimensions), dtype=np.float32)
        if not texts:
            return out
        encodings = self._tokenizer.encode_batch(list(texts), add_special_tokens=False)
        for row, encoding in enumerate(encodings):
            ids = [i for i in encoding.ids[: self._max_length] if i != self._unk_id]
            if not ids:
                continue
            out[row] = self._embeddings[ids].mean(axis=0)
        norms = np.linalg.norm(out, axis=1, keepdims=True)
        np.divide(out, norms, out=out, where=norms > 0)
        return out


def get_embedder(model_dir: Path | str = MODEL_DIR) -> StaticEmbedder:
    """The embedder for a model directory, loaded once per process."""
    key = Path(model_dir).resolve()
    with _cache_lock:
        if key not in _cache:
            _cache[key] = StaticEmbedder(key)
        return _cache[key]
