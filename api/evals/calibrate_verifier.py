"""Calibrate the citation verifier (pokerapi.coach.verify) on the judged citations of the live runs.

Offline: it reads the two recorded concept runs and makes no model call. For every citation the
judge gave a verdict (supported, partial or unsupported), each ``[S<n>]`` marker that names it is
scored the way the verifier scores it, against the passage the model was shown. The passage text
is rebuilt from the recorded ``search_docs`` results (the exact text each ref showed the model),
so the older recording is scored on what it was shown. A second pass scores the same markers
with ``source_text`` from the bundle, which is what the verifier sees at run time.

Usage (from the api directory)::

    python -m evals.calibrate_verifier [--out evals/results/verifier-calibration-2026-12-04.json]

The report holds the separation of the verdicts by score, the share of each verdict that would
be removed or moved at each threshold, and the chosen constants. The chosen threshold is the
highest one at which at most ``SUPPORTED_CAP`` of the supported citations would be removed or
moved. The constants in ``pokerapi.coach.verify`` are set from this report.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from evals.coach_api import get_embedder, load_bundle, source_text, verify

HERE = Path(__file__).resolve().parent
RECORDINGS = [
    ("rag-v3-flash-high-concept", HERE / "runs" / "rag-v3-flash-high-concept.jsonl"),
    ("rag-v3b-concept", HERE / "runs" / "rag-v3b-concept.jsonl"),
]
DEFAULT_OUT = HERE / "results" / "verifier-calibration-2026-12-04.json"
VERDICTS = ("supported", "partial", "unsupported")
SUPPORTED_CAP = 0.10
WEIGHTS = (0.0, 0.25, 0.5, 0.75, 1.0)
THRESHOLDS = tuple(round(0.05 * i, 2) for i in range(21))
MARGIN = verify.MOVE_MARGIN


class _BundleLookup:
    """The bundled chunks by id, in the form ``source_text`` reads (a retriever's ``chunk``)."""

    def __init__(self, by_id: dict[str, Any]) -> None:
        self._by_id = by_id

    def chunk(self, chunk_id: str) -> Any:
        return self._by_id.get(chunk_id)


def read_rows(path: Path) -> list[dict[str, Any]]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    return [r for r in rows if r.get("type") == "result"]


def seen_passages(row: dict[str, Any]) -> dict[str, str]:
    """ref -> the text the model was shown, from the recorded search_docs results."""
    seen: dict[str, str] = {}
    for call in row.get("tool_calls") or []:
        if call.get("name") != "search_docs":
            continue
        for result in (call.get("output") or {}).get("results", []):
            seen.setdefault(result["ref"], result["text"])
    return seen


def ref_chunks(row: dict[str, Any]) -> dict[str, str]:
    """ref -> chunk id. Refs are numbered in the order chunks are first returned in a run, so the
    recorded retrieval lists give every ref, not only the cited ones."""
    order: list[str] = []
    for call in row.get("retrieved") or []:
        for chunk_id in call:
            if chunk_id not in order:
                order.append(chunk_id)
    return {f"S{i}": chunk_id for i, chunk_id in enumerate(order, start=1)}


def auc(positive: list[float], negative: list[float]) -> float | None:
    """Probability that a random positive scores above a random negative (ties count half)."""
    if not positive or not negative:
        return None
    wins = 0.0
    for p in positive:
        for n in negative:
            wins += 1.0 if p > n else 0.5 if p == n else 0.0
    return round(wins / (len(positive) * len(negative)), 4)


def collect(recordings: list[tuple[str, Path]], *, runtime: bool) -> dict[str, Any]:
    """Every judged citation with its marker checks. ``runtime`` scores with source_text instead
    of the recorded passage text."""
    bundle = load_bundle()
    by_id = {c.chunk_id: c for c in bundle.chunks}
    lookup = _BundleLookup(by_id)
    encode = get_embedder().encode
    items: list[dict[str, Any]] = []
    mismatches: Counter[str] = Counter()
    for label, path in recordings:
        for row in read_rows(path):
            answer = row.get("answer") or ""
            passages = seen_passages(row)
            chunks = ref_chunks(row)
            if not runtime:
                # The recorded text is the bundle's chunk text cut to 1200 characters, as it was
                # when the run was made. Glossary entries have changed since; markdown has not.
                for ref, text in passages.items():
                    chunk = by_id.get(chunks.get(ref, ""))
                    if chunk is None:
                        mismatches["missing chunk"] += 1
                    elif chunk.text[:1200] != text:
                        mismatches[chunk.kind] += 1
            else:
                passages = {
                    ref: source_text(lookup, chunks[ref]) for ref in passages if ref in chunks
                }
            checks = verify.check_markers(answer, passages, encode)
            for judgement in row.get("citation_judgements") or []:
                ref = judgement["ref"]
                if judgement.get("verdict") not in VERDICTS:
                    continue
                own = [c for c in checks if c.marker.ref == ref]
                items.append(
                    {
                        "run": label,
                        "id": row["id"],
                        "ref": ref,
                        "verdict": judgement["verdict"],
                        "checks": checks,
                        "markers": len(own),
                    }
                )
    return {"items": items, "mismatches": dict(mismatches), "bundle_hash": bundle.hash}


def score_citation(item: dict[str, Any], weight: float) -> float | None:
    """The lowest score of the citation's own markers that have something to check."""
    scores = [
        verify.combined(c.pairs[c.marker.ref], weight)
        for c in item["checks"]
        if c.marker.ref == item["ref"] and c.content_words and c.marker.ref in c.pairs
    ]
    return min(scores) if scores else None


def flags(
    items: list[dict[str, Any]], *, weight: float, threshold: float, margin: float
) -> list[str]:
    """Per citation: "removed" if any of its markers would be removed, "moved" if one would
    move (and none removed), else "kept". Decided exactly as the verifier decides."""
    out: list[str] = []
    for item in items:
        decided = verify.decide_markers(
            item["checks"], threshold=threshold, margin=margin, weight=weight
        )
        actions = [
            action
            for check, (action, _) in zip(item["checks"], decided, strict=True)
            if check.marker.ref == item["ref"]
        ]
        if "remove" in actions:
            out.append("removed")
        elif "move" in actions:
            out.append("moved")
        else:
            out.append("kept")
    return out


def table(items: list[dict[str, Any]], *, weight: float, margin: float) -> list[dict[str, Any]]:
    rows = []
    for threshold in THRESHOLDS:
        statuses = flags(items, weight=weight, threshold=threshold, margin=margin)
        row: dict[str, Any] = {"threshold": threshold}
        for verdict in VERDICTS:
            picked = [s for s, i in zip(statuses, items, strict=True) if i["verdict"] == verdict]
            total = len(picked)
            flagged = sum(1 for s in picked if s != "kept")
            row[verdict] = {
                "n": total,
                "removed": sum(1 for s in picked if s == "removed"),
                "moved": sum(1 for s in picked if s == "moved"),
                "removed_or_moved_share": round(flagged / total, 4) if total else None,
            }
        rows.append(row)
    return rows


def separation(items: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for weight in WEIGHTS:
        scored = [(i, score_citation(i, weight)) for i in items]
        scored = [(i, s) for i, s in scored if s is not None]
        sup = [s for i, s in scored if i["verdict"] == "supported"]
        part = [s for i, s in scored if i["verdict"] == "partial"]
        unsup = [s for i, s in scored if i["verdict"] == "unsupported"]
        out[str(weight)] = {
            "auc_supported_vs_unsupported": auc(sup, unsup),
            "auc_supported_vs_not_supported": auc(sup, part + unsup),
            "scored_citations": len(scored),
        }
    return out


def choose(items: list[dict[str, Any]], weight: float, margin: float) -> float:
    """The highest threshold at which at most SUPPORTED_CAP of supported citations are flagged."""
    chosen = THRESHOLDS[0]
    for row in table(items, weight=weight, margin=margin):
        share = row["supported"]["removed_or_moved_share"]
        if share is not None and share <= SUPPORTED_CAP:
            chosen = row["threshold"]
    return chosen


def build_report(recordings: list[tuple[str, Path]]) -> dict[str, Any]:
    recorded = collect(recordings, runtime=False)
    items = recorded["items"]
    sep = separation(items)
    # The weight with the best mean separation of supported from unsupported and of supported
    # from the rest; ties go to the lower weight.
    best_weight = max(
        WEIGHTS,
        key=lambda w: (
            (sep[str(w)]["auc_supported_vs_unsupported"] or 0)
            + (sep[str(w)]["auc_supported_vs_not_supported"] or 0),
            -w,
        ),
    )
    threshold = choose(items, best_weight, MARGIN)
    runtime = collect(recordings, runtime=True)
    runtime_items = runtime["items"]
    chosen_row = next(
        r for r in table(items, weight=best_weight, margin=MARGIN) if r["threshold"] == threshold
    )
    runtime_row = next(
        r
        for r in table(runtime_items, weight=best_weight, margin=MARGIN)
        if r["threshold"] == threshold
    )
    margins = {}
    for m in (0.0, 0.05, 0.1, 0.2):
        margins[str(m)] = next(
            r for r in table(items, weight=best_weight, margin=m) if r["threshold"] == threshold
        )
    return {
        "created": datetime.now(UTC).isoformat(timespec="seconds"),
        "recordings": [{"run": label, "file": path.name} for label, path in recordings],
        "judged_citations": len(items),
        "verdicts": dict(Counter(i["verdict"] for i in items)),
        "passage_text": (
            "the text each ref showed the model: the recorded search_docs result (the bundle "
            "chunk cut to 1200 characters at run time)"
        ),
        "recorded_passages_differing_from_current_bundle": recorded["mismatches"],
        "bundle_hash": recorded["bundle_hash"],
        "separation_by_coverage_weight": sep,
        "chosen": {
            "coverage_weight": best_weight,
            "threshold": threshold,
            "margin": MARGIN,
            "supported_cap": SUPPORTED_CAP,
        },
        "threshold_table": table(items, weight=best_weight, margin=MARGIN),
        "chosen_threshold_by_verdict": chosen_row,
        "margin_sensitivity_at_chosen_threshold": margins,
        "runtime_text_at_chosen_threshold": {
            "passage_text": "source_text from the current bundle (hit chunk plus the next piece)",
            "bundle_hash": runtime["bundle_hash"],
            "by_verdict": runtime_row,
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)
    report = build_report(RECORDINGS)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    chosen = report["chosen"]
    print(
        f"judged citations {report['judged_citations']}; "
        f"coverage weight {chosen['coverage_weight']}, threshold {chosen['threshold']}, "
        f"margin {chosen['margin']}"
    )
    print("threshold  supported(removed/moved)  partial  unsupported")
    for row in report["threshold_table"]:
        cells = []
        for verdict in VERDICTS:
            v = row[verdict]
            rate = v["removed_or_moved_share"]
            share = "-" if rate is None else f"{rate:.3f}"
            cells.append(f"{share} ({v['removed']}/{v['moved']} of {v['n']})")
        print(f"{row['threshold']:<9}  {cells[0]:<24}  {cells[1]:<22}  {cells[2]}")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
