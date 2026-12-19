"""Search the knowledge corpus directly: ``GET /api/v1/docs/search``.

The same hybrid search the coach uses, without a model. It never reranks, so it costs nothing
to run. It answers 503 when document search is turned off (``RAG_ENABLED=0``).
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from .coach.citations import make_snippet


router = APIRouter(tags=["docs"])


class DocHit(BaseModel):
    chunk_id: str
    title: str
    section: str
    url: str
    snippet: str
    score: float
    bm25_rank: int | None
    vector_rank: int | None


class DocsSearchResponse(BaseModel):
    hits: list[DocHit]


@router.get(
    "/docs/search",
    response_model=DocsSearchResponse,
    summary="Search the knowledge corpus (no model call)",
    responses={503: {"description": "document search is turned off"}},
)
async def search_docs(
    request: Request,
    q: str = Query(min_length=1, max_length=200),
    k: int = Query(default=5, ge=1, le=10),
    method: Literal["hybrid", "bm25", "vector"] = "hybrid",
) -> DocsSearchResponse:
    retriever = request.app.state.retriever
    if retriever is None:
        raise HTTPException(503, "document search is turned off")
    hits = await run_in_threadpool(retriever.search, q, k, method)
    return DocsSearchResponse(
        hits=[
            DocHit(
                chunk_id=h.chunk.chunk_id,
                title=h.chunk.doc_title,
                section=h.chunk.section,
                url=h.chunk.url,
                snippet=make_snippet(h.chunk.text),
                score=h.score,
                bm25_rank=h.bm25_rank,
                vector_rank=h.vector_rank,
            )
            for h in hits
        ]
    )
