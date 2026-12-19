"""Retrieval for the hand coach: the embedder, chunking, BM25, fusion, the reranker, the coach's
search_docs tool and citations, the HTTP routes, the database sync and the bundle build.

All offline. The embedder is checked against vectors from the real model2vec library, and the
corpus used here is ``tests/data/rag_corpus``, a small corpus of our own.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import numpy as np
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import func, inspect, select, text

from pokerapi.coach.agent import run_coach
from pokerapi.coach.citations import Source, resolve_citations
from pokerapi.coach.tools import DOC_TOOL_SPECS, TOOL_SPECS, Toolbox, tool_specs
from pokerapi.db import MIGRATIONS, DocChunkRow, RagMetaRow, make_engine, upgrade
from pokerapi.rag import build as build_cli
from pokerapi.rag.build import collect, main, render
from pokerapi.rag.bundle import DATA_DIR, BundleError, load_bundle
from pokerapi.rag.chunking import (
    Chunk,
    chunk_glossary,
    chunk_markdown,
    doc_slug,
    github_slug,
    split_front_matter,
)
from pokerapi.rag.embed import MODEL_DIR, StaticEmbedder, get_embedder
from pokerapi.rag.rerank import LLMReranker, parse_scores
from pokerapi.rag.search import (
    BM25Index,
    PgVectorBackend,
    Retriever,
    tokenize,
)
from pokerapi.rag.sync import HASH_KEY, sync_corpus
from pokerapi.settings import Settings

from .conftest import DATABASE_URL, make_client
from .test_coach import FakeChat, call, coach_url, ctx_for_showdown, finished_game, reply

DATA = Path(__file__).parent / "data"
CORPUS = DATA / "rag_corpus"
DOCS = "/api/v1/docs/search"


# ---------------------------------------------------------------- helpers


def words(n: int, prefix: str = "w") -> str:
    """n distinct words that are not stop words, so word counts are exact."""
    return " ".join(f"{prefix}{i}" for i in range(n))


def chunk(chunk_id: str, text: str, **fields) -> Chunk:
    base = dict(
        doc_id="docs/x.md",
        doc_title="Doc",
        section="Section",
        url="https://example.test/x",
        kind="markdown",
    )
    base.update(fields)
    return Chunk(chunk_id=chunk_id, text=text, **base)


class StubEmbedder:
    """Every text gets the same non-zero vector, so only BM25 and the backend decide order."""

    def encode(self, texts):
        return np.ones((len(texts), 4), dtype=np.float32) / 2.0


class ListBackend:
    """A vector backend that returns a fixed ranking."""

    def __init__(self, ranking: list[tuple[str, float]]):
        self.ranking = ranking

    def search(self, vector, k):
        return self.ranking[:k]


class ScriptedReranker:
    def __init__(self, scores: list[int]):
        self.scores = scores
        self.calls: list[tuple[str, list[str]]] = []

    def score(self, query, passages):
        self.calls.append((query, list(passages)))
        return self.scores


class BrokenReranker:
    def __init__(self, error: Exception):
        self.error = error

    def score(self, query, passages):
        raise self.error


def corpus_retriever() -> Retriever:
    """A retriever over the test corpus, in memory."""
    chunks = []
    for entry in json.loads((CORPUS / "docs/knowledge/sources.json").read_text()):
        path = CORPUS / entry["path"]
        if entry["kind"] == "markdown":
            chunks += chunk_markdown(path.read_text(encoding="utf-8"), entry["path"])
        else:
            chunks += chunk_glossary(json.loads(path.read_text(encoding="utf-8")), entry["path"])
    return Retriever.from_chunks(chunks)


def copy_corpus(tmp_path: Path) -> Path:
    root = tmp_path / "root"
    shutil.copytree(CORPUS, root)
    return root


# ---------------------------------------------------------------- the embedder


def test_embedder_matches_the_reference_vectors_from_model2vec():
    ref = json.loads((DATA / "potion_reference.json").read_text(encoding="utf-8"))
    vectors = get_embedder().encode(ref["sentences"])
    assert vectors.shape == (len(ref["sentences"]), 256)
    assert vectors.dtype == np.float32
    for sentence, expected, got in zip(ref["sentences"], ref["vectors"], vectors, strict=True):
        expected = np.asarray(expected, dtype=np.float32)
        if not expected.any():
            assert not got.any(), sentence
            continue
        cosine = float(expected @ got / (np.linalg.norm(expected) * np.linalg.norm(got)))
        assert cosine >= 0.9999, sentence


def test_embedder_outputs_unit_rows_and_zero_for_empty_text():
    out = get_embedder().encode(["pot odds", "", "equity of aces", "   "])
    assert np.allclose(np.linalg.norm(out[[0, 2]], axis=1), 1.0, atol=1e-5)
    assert not out[1].any() and not out[3].any()
    assert get_embedder().encode([]).shape == (0, 256)


def test_embedder_truncates_long_text_and_loads_once():
    long_text = words(5000, prefix="pot")
    out = get_embedder().encode([long_text])
    assert np.linalg.norm(out[0]) == pytest.approx(1.0, abs=1e-5)
    assert get_embedder(MODEL_DIR) is get_embedder(MODEL_DIR)
    assert isinstance(get_embedder(), StaticEmbedder)


# ---------------------------------------------------------------- anchors and front matter


@pytest.mark.parametrize(
    ("heading", "anchor"),
    [
        ("Why does a short all-in not reopen?", "why-does-a-short-all-in-not-reopen"),
        ("Push/fold (10 bb)", "pushfold-10-bb"),
        ("Heads-up 3-bet pots", "heads-up-3-bet-pots"),
        ("The raise amount", "the-raise-amount"),
        ("Café odds: 50%", "café-odds-50"),
        # GitHub keeps underscores, as in a file name in a heading.
        ("Storage (migration `0002_tables.py`)", "storage-migration-0002_tablespy"),
    ],
)
def test_github_slug_drops_punctuation_and_joins_words_with_hyphens(heading, anchor):
    assert github_slug(heading) == anchor


def test_doc_slug_drops_the_extension_and_joins_path_parts():
    assert doc_slug("docs/knowledge/rules/short-all-in.md") == "docs-knowledge-rules-short-all-in"
    assert doc_slug("web/content/glossary.json") == "web-content-glossary"


def test_front_matter_is_read_and_the_rest_is_the_body():
    meta, body = split_front_matter('---\ntitle: "A title"\nurl: https://x.test/a\n---\n# Hi\n')
    assert meta == {"title": "A title", "url": "https://x.test/a"}
    assert body == "# Hi\n"
    assert split_front_matter("# No front matter\n") == ({}, "# No front matter\n")
    # An unclosed block is body text.
    assert split_front_matter("---\ntitle: x\n# Body\n")[0] == {}


# ---------------------------------------------------------------- chunking


def test_sections_follow_the_headings_and_keep_the_heading_path():
    text = (
        f"# Doc title\n\n## Alpha\n\n{words(50)}\n\n### Beta\n\n{words(50, 'b')}\n\n"
        f"## Gamma\n\n{words(50, 'g')}\n"
    )
    chunks = chunk_markdown(text, "docs/x.md")
    assert [c.section for c in chunks] == ["Alpha", "Alpha > Beta", "Gamma"]
    assert {c.doc_title for c in chunks} == {"Doc title"}
    assert chunks[1].indexed_text == "Doc title > Alpha > Beta\n" + chunks[1].text


def test_title_comes_from_front_matter_then_first_heading_then_file_name():
    body = f"## Only\n\n{words(50)}\n"
    assert chunk_markdown("---\ntitle: From meta\n---\n# H1\n" + body, "a.md")[0].doc_title == (
        "From meta"
    )
    assert chunk_markdown("# From heading\n\n" + body, "a.md")[0].doc_title == "From heading"
    assert chunk_markdown(body, "docs/short-name.md")[0].doc_title == "short-name"


def test_the_first_level_one_heading_is_the_title_not_a_section():
    text = f"# The title\n\n{words(50)}\n\n## Real section\n\n{words(50, 'r')}\n"
    chunks = chunk_markdown(text, "docs/x.md")
    assert [c.section for c in chunks] == ["The title", "Real section"]
    assert chunks[0].chunk_id.endswith("--_top--0")
    assert chunks[0].url == "https://github.com/memeosu/suited/blob/main/docs/x.md"


def test_small_sections_merge_into_the_next_one_and_keep_their_words():
    text = f"## Small\n\n{words(10, 's')}\n\n## Big\n\n{words(80, 'b')}\n"
    chunks = chunk_markdown(text, "docs/x.md")
    assert len(chunks) == 1
    assert chunks[0].section == "Big"
    assert chunks[0].text.startswith("Small\n\n" + words(10, "s"))
    assert "## " not in chunks[0].text  # the merged heading is plain text
    assert chunks[0].url.endswith("docs/x.md#big")


def test_a_small_last_section_stands_alone():
    text = f"## Long one\n\n{words(80, 'l')}\n\n## Last\n\n{words(5, 'z')}\n"
    chunks = chunk_markdown(text, "docs/x.md")
    assert [c.section for c in chunks] == ["Long one", "Last"]


def test_a_long_section_splits_at_paragraphs_with_the_last_paragraph_carried_over():
    # 120 + 120 + 35 words fit in one chunk (275). The next 120 would make 395, so the chunk
    # ends after the 35-word paragraph, and that paragraph (under 40 words) opens the next one.
    first, second, tail, last = (
        words(120, "a"),
        words(120, "b"),
        words(35, "tail"),
        words(120, "n"),
    )
    text = "## Long\n\n" + "\n\n".join([first, second, tail, last]) + "\n"
    chunks = chunk_markdown(text, "docs/x.md")
    assert len(chunks) == 2
    assert all(len(c.text.split()) <= 300 for c in chunks)
    assert chunks[0].text == "\n\n".join([first, second, tail])
    assert chunks[1].text == tail + "\n\n" + last
    assert [c.chunk_id for c in chunks] == ["docs-x--long--0", "docs-x--long--1"]


def test_a_long_paragraph_carries_its_last_forty_words_forward():
    first, second, third = words(120, "one"), words(120, "two"), words(120, "three")
    text = "## Long\n\n" + "\n\n".join([first, second, third]) + "\n"
    chunks = chunk_markdown(text, "docs/x.md")
    assert len(chunks) == 2
    assert chunks[1].text.startswith(" ".join(second.split()[-40:]))
    assert "one0" not in chunks[1].text


def test_fenced_code_is_never_split_and_headings_inside_it_are_not_sections():
    code = "\n".join(f"value_{i} = {i}" for i in range(200))
    fence = f"```python\n# not a heading\n{code}\n```"
    text = f"## Code\n\n{words(80)}\n\n{fence}\n\n{words(80, 'after')}\n"
    chunks = chunk_markdown(text, "docs/x.md")
    assert len(chunks) >= 2
    assert {c.section for c in chunks} == {"Code"}
    assert not any(c.section.endswith("not a heading") for c in chunks)
    holder = [c for c in chunks if "value_0 = 0" in c.text]
    assert len(holder) == 1
    assert "value_199 = 199\n```" in holder[0].text
    for c in chunks:
        assert c.text.count("```") % 2 == 0


def test_tables_are_kept_whole():
    rows = "\n".join(f"| row{i} | {i} |" for i in range(120))
    text = f"## Table\n\n{words(20)}\n\n| a | b |\n|---|---|\n{rows}\n\n{words(20, 'end')}\n"
    chunks = chunk_markdown(text, "docs/x.md")
    holder = [c for c in chunks if "| row0 |" in c.text]
    assert len(holder) == 1
    assert "| row119 |" in holder[0].text


def test_repeated_headings_get_github_style_anchors():
    body = words(50)
    text = f"## Intro\n\n{body}\n\n## Intro\n\n{body}\n\n## Intro\n\n{body}\n"
    urls = [c.url.rsplit("#", 1)[1] for c in chunk_markdown(text, "docs/x.md")]
    assert urls == ["intro", "intro-1", "intro-2"]


def test_the_url_override_links_to_the_page_without_an_anchor():
    text = (
        f"---\nurl: https://poker-equity-engine.vercel.app/tables\n---\n## Seats\n\n{words(50)}\n"
    )
    (only,) = chunk_markdown(text, "docs/knowledge/app/tables.md")
    assert only.url == "https://poker-equity-engine.vercel.app/tables"


def test_chunk_ids_are_stable_for_the_same_text():
    text = f"## Alpha\n\n{words(50)}\n\n## Beta\n\n{words(50, 'b')}\n"
    first = [c.chunk_id for c in chunk_markdown(text, "docs/x.md")]
    second = [c.chunk_id for c in chunk_markdown(text, "docs/x.md")]
    assert first == second == ["docs-x--alpha--0", "docs-x--beta--0"]


def test_glossary_makes_one_chunk_per_term_linked_to_its_about_anchor():
    entries = [
        {"term": "Equity", "slug": "equity", "definition": "Your share of the pot."},
        {"term": "Pot odds", "slug": "pot-odds", "definition": "Price compared to equity."},
    ]
    equity, pot = chunk_glossary(entries, "web/content/glossary.json")
    assert equity.text == "Equity: Your share of the pot."
    assert equity.kind == "glossary"
    assert equity.url == "https://poker-equity-engine.vercel.app/about#term-equity"
    assert pot.chunk_id == "web-content-glossary--pot-odds--0"
    assert pot.section == "Pot odds"


@pytest.mark.parametrize(
    "entries",
    [
        {"term": "x"},
        [{"term": "x", "slug": "x"}],
        [{"term": "x", "slug": "Bad Slug", "definition": "y"}],
        ["not an object"],
    ],
)
def test_glossary_rejects_malformed_entries(entries):
    with pytest.raises(ValueError):
        chunk_glossary(entries, "web/content/glossary.json")


def test_glossary_aliases_are_part_of_the_text_the_search_reads():
    entries = [
        {
            "term": "Button",
            "slug": "button",
            "definition": "The dealer marker.",
            "aliases": ["dealer button", "the dealer"],
        },
    ]
    (button,) = chunk_glossary(entries, "web/content/glossary.json")
    assert button.text == "Button (also: dealer button, the dealer): The dealer marker."
    assert button.url == "https://poker-equity-engine.vercel.app/about#term-button"
    index = BM25Index([button.chunk_id], [button.indexed_text])
    assert index.search("dealer button", 1)[0][0] == button.chunk_id


@pytest.mark.parametrize("aliases", ["dealer", [""], [3], [None]])
def test_glossary_aliases_must_be_a_list_of_text(aliases):
    entries = [{"term": "x", "slug": "x", "definition": "y", "aliases": aliases}]
    with pytest.raises(ValueError):
        chunk_glossary(entries, "web/content/glossary.json")


# ---------------------------------------------------------------- BM25 and tokens


def test_tokens_keep_hyphenated_words_and_their_parts_and_drop_stop_words():
    assert tokenize("Short all-in, 3-bet and the push/fold") == [
        "short",
        "all-in",
        "all",
        "3-bet",
        "3",
        "bet",
        "push",
        "fold",
    ]
    assert tokenize("does not reopen") == ["not", "reopen"]


def test_bm25_ranks_an_exact_term_match_first():
    index = BM25Index(
        ["a", "b", "c", "d"],
        [
            "Short all-in does not reopen the betting",
            "Equity is your share of the pot",
            "3-bet ranges from the button",
            "Pot odds compare the call to the pot",
        ],
    )
    assert index.search("3-bet", 4)[0][0] == "c"
    assert index.search("all-in", 4)[0][0] == "a"
    assert index.search("unrelated words only", 4) == []


def test_bm25_gives_nothing_for_stop_words_only():
    index = BM25Index(["a"], ["the pot and the blind"])
    assert index.search("the and of", 3) == []


# ---------------------------------------------------------------- fusion, search and rerank


def test_rrf_fuses_the_two_rankings_by_reciprocal_rank():
    chunks = [chunk("a", "alpha story"), chunk("b", "beta"), chunk("c", "gamma")]
    retriever = Retriever(
        chunks,
        ListBackend([("b", 0.9), ("a", 0.8), ("c", 0.7)]),
        embedder=StubEmbedder(),
    )
    hits = retriever.search("alpha", k=3, bm25_weight=1.0)
    assert [h.chunk.chunk_id for h in hits] == ["a", "b", "c"]
    top = hits[0]
    assert top.score == pytest.approx(1 / 61 + 1 / 62)
    assert (top.bm25_rank, top.vector_rank) == (1, 2)
    assert (hits[1].bm25_rank, hits[1].vector_rank) == (None, 1)


def test_rrf_breaks_ties_by_chunk_id():
    chunks = [chunk("zeta", "alpha"), chunk("beta", "other words")]
    retriever = Retriever(chunks, ListBackend([("beta", 0.5)]), embedder=StubEmbedder())
    # "zeta" is first in BM25 (rank 1) and "beta" first in the vectors (rank 1): equal scores.
    hits = retriever.search("alpha", k=2, bm25_weight=1.0)
    assert [h.chunk.chunk_id for h in hits] == ["beta", "zeta"]


def test_bm25_weight_moves_the_lexical_match_up_the_fused_order():
    # "aaa" is only in the vectors (rank 1); "zzz" is only in BM25 (rank 1). Plain fusion ties
    # them and the chunk id decides; a BM25 weight of 2 puts the lexical match first.
    chunks = [chunk("aaa", "gamma"), chunk("zzz", "alpha")]
    retriever = Retriever(chunks, ListBackend([("aaa", 0.9)]), embedder=StubEmbedder())
    plain = retriever.search("alpha", k=2, bm25_weight=1.0)
    assert [h.chunk.chunk_id for h in plain] == ["aaa", "zzz"]
    assert plain[0].score == pytest.approx(1 / 61)
    weighted = retriever.search("alpha", k=2, bm25_weight=2.0)
    assert [h.chunk.chunk_id for h in weighted] == ["zzz", "aaa"]
    assert weighted[0].score == pytest.approx(2 / 61)
    assert [h.chunk.chunk_id for h in retriever.search("alpha", k=2, bm25_weight=0.0)] == [
        "aaa",
        "zzz",
    ]
    assert retriever.search("alpha", k=2)[0].chunk.chunk_id == "zzz"  # the default is weighted
    with pytest.raises(ValueError):
        retriever.search("alpha", bm25_weight=-1.0)


def test_single_method_searches_return_their_own_ranking():
    chunks = [chunk("a", "alpha"), chunk("b", "beta alpha alpha")]
    retriever = Retriever(chunks, ListBackend([("a", 0.2), ("b", 0.9)]), embedder=StubEmbedder())
    bm25 = retriever.search("alpha", k=2, method="bm25")
    assert [h.chunk.chunk_id for h in bm25] == ["b", "a"]
    assert bm25[0].vector_rank is None
    # The vector order is the backend's order: the backend has already ranked by similarity.
    vector = retriever.search("alpha", k=2, method="vector")
    assert [h.chunk.chunk_id for h in vector] == ["a", "b"]
    assert vector[0].score == pytest.approx(0.2)
    assert vector[0].bm25_rank is None
    with pytest.raises(ValueError):
        retriever.search("alpha", method="nope")


def test_hybrid_search_finds_the_corpus_passage_for_a_rules_question():
    hits = corpus_retriever().search("short all-in reopen betting", k=3)
    assert hits[0].chunk.doc_title == "Short all-ins and reopening the betting"
    assert hits[0].bm25_rank is not None


def test_reranker_reorders_the_top_ten_and_leaves_the_rest_alone():
    chunks = [chunk(f"c{i:02d}", f"alpha {i}") for i in range(12)]
    ranking = [(c.chunk_id, 1.0 - i / 100) for i, c in enumerate(chunks)]
    retriever = Retriever(chunks, ListBackend(ranking), embedder=StubEmbedder())
    reranker = ScriptedReranker([0] * 9 + [3])  # the tenth passage is the best
    hits = retriever.search("alpha", k=10, method="vector", reranker=reranker)
    assert hits[0].chunk.chunk_id == "c09"
    assert [h.chunk.chunk_id for h in hits[1:3]] == ["c00", "c01"]
    assert reranker.calls[0][0] == "alpha"
    assert len(reranker.calls[0][1]) == 10  # only the top ten are sent
    assert hits[0].score == pytest.approx(0.91)  # the score is kept, only the order changes


@pytest.mark.parametrize(
    "reranker",
    [
        BrokenReranker(ValueError("bad json")),
        BrokenReranker(RuntimeError("network")),
        ScriptedReranker([3, 2]),  # the wrong number of scores
    ],
)
def test_a_failing_reranker_keeps_the_fused_order(reranker):
    chunks = [chunk("a", "alpha"), chunk("b", "alpha alpha"), chunk("c", "alpha")]
    retriever = Retriever(chunks, ListBackend([]), embedder=StubEmbedder())
    plain = retriever.search("alpha", k=3)
    reranked = retriever.search("alpha", k=3, reranker=reranker)
    assert [h.chunk.chunk_id for h in reranked] == [h.chunk.chunk_id for h in plain]


class FakeScoreClient:
    def __init__(self, text: str):
        self.text = text
        self.kwargs: dict = {}

    def complete(self, **kwargs):
        self.kwargs = kwargs
        return type("R", (), {"text": self.text})()


def test_the_llm_reranker_asks_for_json_scores_with_thinking_off():
    client = FakeScoreClient('{"scores": [3, 0]}')
    scores = LLMReranker(client).score("why", ["first passage", "second passage"])
    assert scores == [3, 0]
    assert client.kwargs["thinking"] is False
    assert client.kwargs["tools"] == []
    assert client.kwargs["response_format"] == {"type": "json_object"}
    assert client.kwargs["model"] == "deepseek-flash"
    assert "Passage 2:" in client.kwargs["messages"][1]["content"]


@pytest.mark.parametrize(
    "reply_text",
    [
        "not json",
        "[3, 0]",
        '{"scores": [3]}',
        '{"scores": [3, 4]}',
        '{"scores": [3, 1.5]}',
        '{"scores": [true, 0]}',
        '{"other": [3, 0]}',
    ],
)
def test_bad_rerank_replies_are_rejected(reply_text):
    with pytest.raises(ValueError):
        LLMReranker(FakeScoreClient(reply_text)).score("q", ["a", "b"])
    with pytest.raises(ValueError):
        parse_scores(reply_text, 2)


def test_search_with_a_bad_reply_from_the_model_keeps_the_order():
    retriever = corpus_retriever()
    plain = retriever.search("short all-in reopen betting", k=4)
    client = FakeScoreClient("garbage")
    reranked = retriever.search("short all-in reopen betting", k=4, reranker=LLMReranker(client))
    assert [h.chunk.chunk_id for h in reranked] == [h.chunk.chunk_id for h in plain]


# ---------------------------------------------------------------- the bundle and the build


def test_the_bundle_loads_and_its_hash_matches_corpus_json():
    bundle = load_bundle()
    meta = json.loads((DATA_DIR / "corpus.json").read_text(encoding="utf-8"))
    assert bundle.hash == meta["hash"]
    assert len(bundle.chunks) == meta["chunks"] > 0


def test_a_changed_bundle_file_is_refused(tmp_path):
    for name in ("chunks.jsonl", "corpus.json"):
        shutil.copy(DATA_DIR / name, tmp_path / name)
    with (tmp_path / "chunks.jsonl").open("a", encoding="utf-8") as fh:
        fh.write("\n")
    with pytest.raises(BundleError):
        load_bundle(tmp_path)
    with pytest.raises(BundleError):
        load_bundle(tmp_path / "missing")


def test_build_writes_the_bundle_and_check_passes_then_fails_after_an_edit(tmp_path):
    root = copy_corpus(tmp_path)
    out = tmp_path / "bundle"
    assert main(["--root", str(root), "--out", str(out)]) == 0
    assert main(["--check", "--root", str(root), "--out", str(out)]) == 0

    article = root / "docs/knowledge/rules/short-all-in.md"
    article.write_text(article.read_text(encoding="utf-8") + "\nA new sentence.\n", "utf-8")
    assert main(["--check", "--root", str(root), "--out", str(out)]) == 1
    assert main(["--root", str(root), "--out", str(out)]) == 0
    assert main(["--check", "--root", str(root), "--out", str(out)]) == 0


def test_check_fails_when_the_bundle_is_missing(tmp_path):
    assert main(["--check", "--root", str(CORPUS), "--out", str(tmp_path / "none")]) == 1


def test_build_output_is_sorted_and_deterministic():
    entries, chunks = collect(CORPUS)
    first = render(entries, chunks)
    second = render(entries, list(reversed(chunks)) and collect(CORPUS)[1])
    assert first == second
    ids = [json.loads(line)["chunk_id"] for line in first["chunks.jsonl"].splitlines()]
    assert ids == sorted(ids)
    meta = json.loads(first["corpus.json"])
    assert meta["chunks"] == len(chunks)
    assert meta["sources"] == entries


@pytest.mark.parametrize(
    "manifest",
    [
        None,
        "{not json",
        '[{"path": "a.md"}]',
        '[{"path": "../escape.md", "kind": "markdown"}]',
        '[{"path": "a.md", "kind": "pdf"}]',
        '[{"path": "a.md", "kind": "markdown"}, {"path": "a.md", "kind": "markdown"}]',
        '[{"path": "missing.md", "kind": "markdown"}]',
    ],
)
def test_build_reports_a_bad_manifest_with_exit_code_two(tmp_path, manifest):
    root = tmp_path / "root"
    (root / "docs/knowledge").mkdir(parents=True)
    if manifest is not None:
        (root / "docs/knowledge/sources.json").write_text(manifest, encoding="utf-8")
    assert main(["--root", str(root), "--out", str(tmp_path / "out")]) == 2


def test_build_refuses_two_sources_that_would_share_a_chunk_id(tmp_path):
    root = tmp_path / "root"
    (root / "docs/knowledge/a").mkdir(parents=True)
    (root / "docs/knowledge/a-b.md").write_text(f"## One\n\n{words(50)}\n", encoding="utf-8")
    (root / "docs/knowledge/a/b.md").write_text(f"## One\n\n{words(50)}\n", encoding="utf-8")
    (root / "docs/knowledge/sources.json").write_text(
        json.dumps(
            [
                {"path": "docs/knowledge/a-b.md", "kind": "markdown"},
                {"path": "docs/knowledge/a/b.md", "kind": "markdown"},
            ]
        ),
        encoding="utf-8",
    )
    assert build_cli.main(["--root", str(root), "--out", str(tmp_path / "out")]) == 2


# ---------------------------------------------------------------- the coach's search_docs tool


def test_search_docs_is_offered_only_with_a_retriever():
    assert [s["function"]["name"] for s in tool_specs(False)] == [
        s["function"]["name"] for s in TOOL_SPECS
    ]
    assert tool_specs(False) is TOOL_SPECS
    assert tool_specs(True) is DOC_TOOL_SPECS
    assert DOC_TOOL_SPECS[-1]["function"]["name"] == "search_docs"

    fake = FakeChat(reply(text="ok"))
    run_coach(fake, ctx=ctx_for_showdown(), question="q")
    names = [s["function"]["name"] for s in fake.requests[0]["tools"]]
    assert "search_docs" not in names

    fake = FakeChat(reply(text="ok"))
    run_coach(fake, ctx=ctx_for_showdown(), question="q", retriever=corpus_retriever())
    names = [s["function"]["name"] for s in fake.requests[0]["tools"]]
    assert names[-1] == "search_docs"


def test_search_docs_without_a_retriever_is_an_unknown_tool():
    out, is_error = Toolbox(ctx_for_showdown()).run("search_docs", {"query": "pot odds"})
    assert is_error is True
    assert "unknown tool" in out["error"]


@pytest.mark.parametrize("query", ["ab", "x" * 201, 5])
def test_search_docs_checks_the_query_length_and_type(query):
    out, is_error = Toolbox(ctx_for_showdown(), retriever=corpus_retriever()).run(
        "search_docs", {"query": query}
    )
    assert is_error is True
    assert out["error"]


def test_search_docs_results_have_the_documented_shape_and_capped_text():
    retriever = Retriever.from_chunks([chunk("big", "word " * 2000, doc_title="Big doc")])
    out, is_error = Toolbox(ctx_for_showdown(), retriever=retriever).run(
        "search_docs", {"query": "word word"}
    )
    assert is_error is False
    (result,) = out["results"]
    assert set(result) == {"ref", "title", "section", "url", "text"}
    assert result["ref"] == "S1"
    assert result["title"] == "Big doc"
    assert len(result["text"]) == 2000  # the passage text is capped at SOURCE_CHARS


def test_search_docs_refs_are_stable_across_calls_in_one_run():
    retriever = corpus_retriever()
    box = Toolbox(ctx_for_showdown(), retriever=retriever, top_k=4)
    first, _ = box.run("search_docs", {"query": "short all-in reopen betting"})
    second, _ = box.run("search_docs", {"query": "reopen betting short all-in"})
    refs_first = {r["title"] + r["section"]: r["ref"] for r in first["results"]}
    for r in second["results"]:
        key = r["title"] + r["section"]
        if key in refs_first:
            assert r["ref"] == refs_first[key]
    assert first["results"][0]["ref"] == "S1"
    # A new run starts numbering again.
    fresh_out, _ = Toolbox(ctx_for_showdown(), retriever=retriever).run(
        "search_docs", {"query": "short all-in reopen betting"}
    )
    assert fresh_out["results"][0]["ref"] == "S1"


def test_coach_run_cites_search_results_and_drops_refs_it_never_saw():
    retriever = corpus_retriever()
    fake = FakeChat(
        reply(tool_calls=[call("c1", "search_docs", '{"query": "short all-in reopen"}')]),
        reply(
            text="A short all-in does not reopen the betting [S1]. A short all-in is a raise that "
            "adds less than a full raise [S7] and [S1]."
        ),
    )
    result = run_coach(fake, ctx=ctx_for_showdown(), question="why?", retriever=retriever)
    assert result.answer == (
        "A short all-in does not reopen the betting [S1]. A short all-in is a raise that adds "
        "less than a full raise and [S1]."
    )
    assert result.dropped_citations == 1
    assert [c.ref for c in result.citations] == ["S1"]
    cited = result.citations[0]
    assert cited.snippet == cited.snippet[:200]
    assert cited.url.startswith("https://github.com/memeosu/suited/blob/main/")
    # The tool output the model saw is still counted for number checks.
    assert result.unverified_numbers == []


def test_citations_are_listed_in_order_of_first_use():
    retriever = corpus_retriever()
    fake = FakeChat(
        reply(tool_calls=[call("c1", "search_docs", '{"query": "equity pot odds chips"}')]),
        reply(
            text="All-in means putting every chip you have into the pot [S2]. Equity is your "
            "share of the pot [S1]."
        ),
    )
    result = run_coach(fake, ctx=ctx_for_showdown(), question="q", retriever=retriever)
    refs = [r["ref"] for r in result.tool_calls[0].output["results"]]
    assert {"S1", "S2"} <= set(refs)
    assert [c.ref for c in result.citations] == ["S2", "S1"]
    assert result.dropped_citations == 0


def test_resolve_citations_on_plain_text_without_sources():
    text, citations, dropped = resolve_citations("Nothing cited here.", {})
    assert text == "Nothing cited here."
    assert citations == [] and dropped == 0
    source = Source("S1", "c", "T", "Sec", "https://x.test", "the body text")
    text, citations, dropped = resolve_citations("Yes [S1][S2]", {"S1": source})
    assert text == "Yes [S1]"
    assert citations[0].snippet == "the body text"
    assert dropped == 1


# ---------------------------------------------------------------- settings


def test_rag_settings_are_read_and_checked():
    s = Settings.from_env({})
    assert s.rag_enabled is True and s.rag_top_k == 4 and s.rag_rerank == "none"
    s = Settings.from_env({"RAG_ENABLED": "0", "RAG_TOP_K": "7", "RAG_RERANK": "LLM"})
    assert s.rag_enabled is False and s.rag_top_k == 7 and s.rag_rerank == "llm"
    for env in (
        {"RAG_TOP_K": "0"},
        {"RAG_TOP_K": "11"},
        {"RAG_RERANK": "yes"},
        {"RAG_ENABLED": "2"},
    ):
        with pytest.raises(ValueError):
            Settings.from_env(env)


# ---------------------------------------------------------------- HTTP


def test_docs_search_returns_hits_without_calling_a_model(client):
    client.app.state.coach_client = None
    res = client.get(DOCS, params={"q": "short all-in reopen betting", "k": 3})
    assert res.status_code == 200, res.text
    hits = res.json()["hits"]
    assert 1 <= len(hits) <= 3
    assert set(hits[0]) == {
        "chunk_id",
        "title",
        "section",
        "url",
        "snippet",
        "score",
        "bm25_rank",
        "vector_rank",
    }
    assert len(hits[0]["snippet"]) <= 200
    assert hits[0]["title"] == "Short all-ins and reopening the betting"


@pytest.mark.parametrize("method", ["bm25", "vector", "hybrid"])
def test_docs_search_accepts_each_method(client, method):
    res = client.get(DOCS, params={"q": "all-in", "method": method, "k": 2})
    assert res.status_code == 200
    if method == "bm25":
        assert all(h["vector_rank"] is None for h in res.json()["hits"])


@pytest.mark.parametrize(
    "params",
    [
        {"q": ""},
        {"q": "x" * 201},
        {"q": "a", "k": 0},
        {"q": "a", "k": 11},
        {"q": "a", "method": "x"},
    ],
)
def test_docs_search_checks_its_parameters(client, params):
    assert client.get(DOCS, params=params).status_code == 422


def test_docs_search_is_503_when_rag_is_off(tmp_path):
    with make_client(rag_enabled=False, database_url=f"sqlite:///{tmp_path}/off.db") as off:
        res = off.get(DOCS, params={"q": "pot odds"})
    assert res.status_code == 503
    assert res.json() == {"detail": "document search is turned off"}


def test_coach_response_lists_the_citations_without_chunk_ids(client):
    game, headers = finished_game(client)
    fake = FakeChat(
        reply(tool_calls=[call("c1", "search_docs", '{"query": "short all-in reopen"}')]),
        reply(text="A short all-in does not reopen the betting [S1]."),
    )
    client.app.state.coach_client = fake
    res = client.post(coach_url(game), json={"question": "why?"}, headers=headers)
    assert res.status_code == 200, res.text
    (citation,) = res.json()["citations"]
    assert set(citation) == {"ref", "title", "section", "url", "snippet"}
    assert citation["ref"] == "S1"
    assert "[S1]" in res.json()["answer"]
    assert [t["name"] for t in res.json()["tool_calls"]] == ["search_docs"]


def test_the_coach_has_no_search_tool_when_rag_is_off(tmp_path):
    with make_client(rag_enabled=False, database_url=f"sqlite:///{tmp_path}/c.db") as off:
        game, headers = finished_game(off)
        fake = FakeChat(reply(text="ok"))
        off.app.state.coach_client = fake
        res = off.post(coach_url(game), json={"question": "why?"}, headers=headers)
    assert res.status_code == 200
    names = [t["function"]["name"] for t in fake.requests[0]["tools"]]
    assert "search_docs" not in names
    assert res.json()["citations"] == []


# ---------------------------------------------------------------- database


def test_startup_writes_the_corpus_rows_and_a_second_startup_leaves_them(tmp_path):
    url = f"sqlite:///{tmp_path}/rag.db"
    bundle = load_bundle()
    with make_client(database_url=url):
        pass
    engine = make_engine(url)
    with engine.connect() as conn:
        assert conn.scalar(select(func.count()).select_from(DocChunkRow)) == len(bundle.chunks)
        assert (
            conn.scalar(select(RagMetaRow.value).where(RagMetaRow.key == HASH_KEY)) == bundle.hash
        )
    # Same hash: nothing is rewritten.
    assert sync_corpus(engine, bundle, get_embedder()) is False
    engine.dispose()


def test_a_changed_hash_rewrites_all_rows_in_place(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path}/hash.db")
    upgrade(engine)
    bundle = load_bundle()
    assert sync_corpus(engine, bundle, get_embedder()) is True
    assert sync_corpus(engine, bundle, get_embedder()) is False

    smaller = type(bundle)(hash="different", chunks=bundle.chunks[:2])
    assert sync_corpus(engine, smaller, get_embedder()) is True
    with engine.connect() as conn:
        assert conn.scalar(select(func.count()).select_from(DocChunkRow)) == 2
        assert conn.scalar(select(func.count()).select_from(RagMetaRow)) == 1
        stored = conn.execute(select(DocChunkRow.embedding).limit(1)).scalar()
    assert len(stored) == 256
    engine.dispose()


def test_a_failing_sync_at_startup_is_logged_and_the_app_still_starts(
    tmp_path, monkeypatch, caplog
):
    import pokerapi.main as main_module

    def boom(engine):
        raise RuntimeError("database trouble")

    monkeypatch.setattr(main_module, "sync_bundle", boom)
    with make_client(database_url=f"sqlite:///{tmp_path}/boom.db") as c:
        assert c.get("/health").status_code == 200
    assert "could not write the document corpus" in caplog.text


def test_the_migration_creates_and_drops_the_rag_tables(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path}/migrate.db")
    upgrade(engine)
    names = set(inspect(engine).get_table_names())
    assert {"doc_chunks", "rag_meta"} <= names

    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0004")
    names = set(inspect(engine).get_table_names())
    assert "doc_chunks" not in names and "rag_meta" not in names
    assert "coach_questions" in names
    engine.dispose()


@pytest.mark.skipif(not DATABASE_URL.startswith("postgresql"), reason="needs PostgreSQL")
def test_postgres_keeps_vectors_in_pgvector_and_searches_them_in_sql():
    engine = make_engine(DATABASE_URL)
    upgrade(engine)
    bundle = load_bundle()
    sync_corpus(engine, bundle, get_embedder())
    with engine.connect() as conn:
        column_type = conn.scalar(
            text(
                "SELECT format_type(atttypid, atttypmod) FROM pg_attribute "
                "WHERE attrelid = 'doc_chunks'::regclass AND attname = 'embedding'"
            )
        )
        index = conn.scalar(
            text("SELECT indexdef FROM pg_indexes WHERE indexname = 'ix_doc_chunks_embedding'")
        )
    assert column_type == "vector(256)"
    assert "hnsw" in index and "vector_cosine_ops" in index

    retriever = Retriever.from_bundle(backend=PgVectorBackend(engine))
    hits = retriever.search("short all-in reopen betting", k=3, method="vector")
    assert hits and hits[0].chunk.chunk_id in {c.chunk_id for c in bundle.chunks}
    assert hits[0].vector_rank == 1
    engine.dispose()


def test_the_rag_tables_are_the_ones_the_models_describe(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path}/shape.db")
    upgrade(engine)
    for model in (DocChunkRow, RagMetaRow):
        columns = {c["name"] for c in inspect(engine).get_columns(model.__tablename__)}
        assert columns == {c.name for c in model.__table__.columns}
    engine.dispose()


def test_the_docs_prompt_tells_the_model_to_search_and_cite():
    from pokerapi.coach.agent import DOCS_PROMPT, SYSTEM_PROMPT

    assert "call search_docs" in DOCS_PROMPT
    assert "square brackets, like [S1]" in DOCS_PROMPT
    assert "rather than answering from memory" in DOCS_PROMPT
    # Without a retriever the model is not told about a tool it does not have.
    assert "search_docs" not in SYSTEM_PROMPT


def test_several_refs_in_one_marker_are_split_and_unknown_ones_dropped():
    source = Source("S1", "c1", "T", "S", "u", "text")
    other = Source("S2", "c2", "T2", "S", "u2", "text")
    text, citations, dropped = resolve_citations(
        "Yes [S1, S2]. No [S1; S9]. Gone [S7].", {"S1": source, "S2": other}
    )
    assert text == "Yes [S1][S2]. No [S1]. Gone."
    assert [c.ref for c in citations] == ["S1", "S2"]
    assert dropped == 2


@pytest.mark.skipif(not DATABASE_URL.startswith("postgresql"), reason="needs PostgreSQL")
def test_postgres_migration_0005_round_trips_and_keeps_the_extension():
    engine = make_engine(DATABASE_URL)
    upgrade(engine)
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS))
    try:
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.downgrade(config, "0004")
        with engine.connect() as conn:
            assert conn.scalar(text("SELECT to_regclass('doc_chunks')")) is None
            assert conn.scalar(text("SELECT to_regclass('rag_meta')")) is None
            # The extension stays: other tables may use it.
            assert (
                conn.scalar(text("SELECT count(*) FROM pg_extension WHERE extname = 'vector'")) == 1
            )
    finally:
        upgrade(engine)  # the rest of the suite expects the head revision
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT to_regclass('doc_chunks')")) is not None
    engine.dispose()
