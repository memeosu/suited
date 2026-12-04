"""Write docs/BENCHMARKS_RAG.md from the retrieval results and, optionally, coach summaries.

From ``api/``::

    python -m evals.rag_report evals/results/retrieval-2026-12-04.json \\
        [evals/runs/<coach>.summary.json ...] --out ../docs/BENCHMARKS_RAG.md [--notes notes.md]

Every number comes from the JSON files. ``--notes`` adds a hand-written findings section; that
section is not generated. Without coach summaries the document says the live run is not recorded.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from evals.retrieval.metrics import CATEGORIES, K_VALUES

REPO_ROOT = Path(__file__).resolve().parents[2]
DOC = REPO_ROOT / "docs" / "BENCHMARKS_RAG.md"
GATE_NOTE = "Hybrid recall@5 has a CI floor in `.github/workflows/ci.yml`."


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


def _table(headers: list[str], rows: list[list[str]]) -> list[str]:
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    out += ["| " + " | ".join(row) + " |" for row in rows]
    return out


def _methods(retrieval: dict[str, Any]) -> list[str]:
    return list(retrieval["methods"])


def _retrieval_sections(retrieval: dict[str, Any]) -> list[str]:
    methods = retrieval["methods"]
    lines = ["## Retrieval by method and k", ""]
    lines.append(
        f"{retrieval['questions']['count']} questions. A question is a hit at k when a chunk in "
        "the top k is labelled relevant for it. MRR@10 is the mean of 1/rank of the first "
        "relevant chunk within the top 10 (0 when there is none)."
    )
    lines.append("")
    headers = ["method"] + [f"recall@{k}" for k in K_VALUES] + ["MRR@10"]
    rows = []
    for name, stats in methods.items():
        mrr = stats["mrr10"]
        rows.append(
            [f"`{name}`"]
            + [_pct(stats["recall"][str(k)]) for k in K_VALUES]
            + [f"{mrr:.3f}" if mrr is not None else "n/a"]
        )
    lines += _table(headers, rows)
    lines.append("")

    lines += ["## Recall@5 by category", ""]
    lines.append(
        "Each category's questions are counted on their own. The categories follow the "
        "corpus: rules, concepts, strategy, solvers, the app's own pages and tables, and the "
        "glossary."
    )
    lines.append("")
    names = _methods(retrieval)
    headers = ["category", "questions"] + [f"`{name}` r@5" for name in names]
    rows = []
    first = methods[names[0]]["by_category"]
    for cat in CATEGORIES:
        if cat not in first:
            continue
        rows.append(
            [cat, str(first[cat]["n"])]
            + [_pct(methods[name]["by_category"][cat]["recall"]["5"]) for name in names]
        )
    lines += _table(headers, rows)
    lines.append("")

    misses = retrieval["misses"]
    lines += [
        f"## Misses at k=5 (`{misses['method']}`)",
        "",
        f"{len(misses['items'])} of {retrieval['questions']['count']} questions have no relevant "
        "chunk in the top 5. The top 3 chunks are listed as the retriever ranked them.",
        "",
    ]
    for item in misses["items"]:
        lines.append(f"- **{item['id']}** ({item['category']}): {item['question']}")
        for rank, chunk_id in enumerate(item["top"], start=1):
            lines.append(f"  {rank}. `{chunk_id}`")
    lines.append("")
    return lines


def _corpus_section(retrieval: dict[str, Any]) -> list[str]:
    corpus = retrieval["corpus"]
    settings = retrieval["settings"]
    lines = ["## Corpus and chunking", ""]
    lines.append(
        f"{corpus['chunks']} chunks from {len(corpus['sources'])} sources. Bundle sha256 "
        f"`{corpus['hash'][:12]}`. The bundle is built by `python -m pokerapi.rag.build` and "
        "checked in CI."
    )
    lines.append("")
    lines += _table(
        ["kind", "sources", "chunks"],
        _corpus_kind_rows(corpus["sources"]),
    )
    lines.append("")
    lines += [
        f"- Sections: a Markdown file splits at headings (levels 1 to 4). A section under "
        f"{settings['min_words']} words joins the next one; a section over "
        f"{settings['max_words']} words splits at paragraph boundaries with "
        f"{settings['overlap_words']} words of overlap. Code and tables are never split. The "
        "glossary is one chunk per term.",
        "- Indexed text: the document title and section, then the chunk text (BM25 and the "
        "embeddings read the same text).",
        f"- BM25: Okapi, k1 {settings['bm25']['k1']}, b {settings['bm25']['b']}.",
        f"- Vectors: `{settings['embedding']['model']}`, a static model "
        f"({settings['embedding']['dimensions']} dimensions) bundled in the package; no network at "
        "run time.",
        f"- Hybrid: reciprocal rank fusion, k = {settings['rrf_k']}, over the top "
        f"{settings['fusion_depth']} from each side.",
        "",
    ]
    return lines


def _corpus_kind_rows(sources: list[dict[str, Any]]) -> list[list[str]]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for src in sources:
        path = src["path"]
        if src["kind"] == "glossary":
            name = "glossary"
        elif path.startswith("docs/knowledge/"):
            name = "knowledge articles"
        elif path.startswith("docs/BENCHMARKS"):
            name = "benchmark reports"
        else:
            name = "tables reference"
        groups.setdefault(name, []).append(src)
    rows = []
    for name, group in groups.items():
        rows.append([name, str(len(group)), str(sum(s["chunks"] for s in group))])
    return rows


def _coach_section(summaries: list[tuple[str, dict[str, Any]]]) -> list[str]:
    lines = ["## Coach answers with document search", ""]
    if not summaries:
        lines += [
            "Not recorded yet. The live run is `python -m evals.run_eval --categories "
            "concept_question` (it needs a key and costs money); its summary is passed to this "
            "report as an extra argument.",
            "",
        ]
        return lines
    lines += [
        "Concept questions only, answered by the coach with `search_docs` on. A citation is kept "
        "when its ref was returned by a search in that run; any other marker is dropped and "
        "counted. A retrieval hit means one of the answer's searches returned a chunk the question "
        "is labelled with. Support is the citation judge's verdict on each citation (the sentence "
        "that carries it against the full chunk text).",
        "",
    ]
    rows = []
    support_rows = []
    for name, summary in summaries:
        header = summary["header"]
        for label, cfg in summary["configs"].items():
            use = cfg.get("citations") or {}
            sup = cfg.get("citation_support") or {}
            rows.append(
                [
                    f"`{label}`",
                    str(use.get("n", 0)),
                    _pct(use.get("share_with_citation")),
                    _num(use.get("mean_citations")),
                    _pct(use.get("dropped_rate")),
                    _pct(use.get("retrieval_hit_rate")),
                    _pct(use.get("cited_relevant_rate")),
                ]
            )
            counts = sup.get("counts") or {}
            support_rows.append(
                [
                    f"`{label}`",
                    str(sup.get("judged", 0)),
                    str(counts.get("supported", 0)),
                    str(counts.get("partial", 0)),
                    str(counts.get("unsupported", 0)),
                    _pct(sup.get("supported_rate")),
                    _pct(sup.get("all_supported_rate")),
                    str(sup.get("errors", 0)),
                ]
            )
        scripted = header.get("args", {}).get("client") == "scripted"
        lines.append(
            f"- `{name}`{' (scripted client, not a model result)' if scripted else ''}: "
            f"{header['created_at']}, dataset `{header['dataset_sha256'][:12]}`, "
            f"prompt `{header['prompt_hash']}`, coach `{header['coach_version']['git_head']}`"
            + (", judge " + header["judge"]["model"] if header.get("judge") else ", no judge")
        )
    lines.append("")
    lines += ["### Citations", ""]
    lines += _table(
        [
            "configuration",
            "concept answers",
            "with a citation",
            "citations per answer",
            "dropped markers",
            "retrieval hit",
            "cited chunk is relevant",
        ],
        rows,
    )
    lines += ["", "### Citation support", ""]
    lines += _table(
        [
            "configuration",
            "judged citations",
            "supported",
            "partial",
            "unsupported",
            "supported rate",
            "answers fully supported",
            "judge errors",
        ],
        support_rows,
    )
    lines.append("")
    return lines


def _num(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.2f}"


def build_document(
    retrieval: dict[str, Any],
    summaries: list[tuple[str, dict[str, Any]]],
    notes: str | None = None,
) -> str:
    env = retrieval["environment"]
    questions = retrieval["questions"]
    lines = [
        "# Document search benchmarks",
        "",
        "Generated by `api/evals/rag_report.py` from the retrieval results and coach summaries "
        "listed below; numbers in this document are from those runs, not hand-edited.",
        "",
        f"- Machine: {env['cpus']} logical CPUs, Python {env['python']}, {env['platform']}",
        f"- Retrieval run: {retrieval['created_at']}, questions `{questions['path']}` "
        f"(sha256 `{questions['sha256'][:12]}`, {questions['count']} questions in "
        f"{len(CATEGORIES)} categories)",
        f"- Embedding model: `{retrieval['settings']['embedding']['model']}`",
        f"- {GATE_NOTE}",
        "",
    ]
    lines += _corpus_section(retrieval)
    lines += _retrieval_sections(retrieval)
    lines += _coach_section(summaries)
    lines += ["## Findings (written by hand, not generated)", ""]
    lines.append(notes.strip() if notes else "No findings written yet.")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write docs/BENCHMARKS_RAG.md from results.")
    parser.add_argument("retrieval", type=Path, help="retrieval results JSON")
    parser.add_argument("coach", nargs="*", type=Path, help="coach summary JSON files")
    parser.add_argument("--out", type=Path, default=DOC)
    parser.add_argument("--notes", type=Path, help="Markdown file with hand-written findings")
    args = parser.parse_args(argv)
    retrieval = json.loads(args.retrieval.read_text(encoding="utf-8"))
    summaries = [(p.name, json.loads(p.read_text(encoding="utf-8"))) for p in args.coach]
    notes = args.notes.read_text(encoding="utf-8") if args.notes else None
    text = build_document(retrieval, summaries, notes)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text, encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
