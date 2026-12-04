"""Retrieval over the project's knowledge corpus: chunks, static embeddings, BM25 and vectors.

The corpus is built into ``data/`` by ``python -m pokerapi.rag.build``. The runtime reads only
those bundled files and the embedding model in ``model/``.
"""
