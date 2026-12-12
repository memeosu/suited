"""Label citations by hand, to measure how well the citation judge agrees with a person.

From ``api/``::

    python -m evals.label_citations evals/results/rag-v3c-concept-2026-12-04.jsonl.gz

For each sampled citation it shows the claim and the passage the coach was shown. The judge's
verdict and reason are not shown. The sample takes up to ``--per-verdict`` citations from each of
the judge's three verdicts, shuffled, so the rare verdicts are covered. Labels are appended to
``data/human_citation_labels.jsonl``; run the command again to resume. ``--report`` prints the
agreement without asking for labels.
"""

from __future__ import annotations

import argparse
import gzip
import json
import random
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from evals.build_dataset import DATA_DIR
from evals.citation_judge import VERDICTS, marked_sentences

LABELS = DATA_DIR / "human_citation_labels.jsonl"
KEYS = {"s": "supported", "p": "partial", "u": "unsupported"}


def load_citations(path: Path) -> list[dict[str, Any]]:
    """Every judged citation of a recording (plain or gzipped), with its claim and passage."""
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as fh:
        records = [json.loads(line) for line in fh if line.strip()]
    items = []
    for record in records:
        if record.get("type") != "result":
            continue
        passages = {}
        for call in record.get("tool_calls") or []:
            if call["name"] == "search_docs" and not call["is_error"]:
                for hit in call["output"].get("results", []):
                    passages[hit["ref"]] = f"{hit['title']} > {hit['section']}\n{hit['text']}"
        for judged in record.get("citation_judgements") or []:
            ref = judged["ref"]
            if judged.get("verdict") not in VERDICTS or ref not in passages:
                continue
            items.append(
                {
                    "id": record["id"],
                    "ref": ref,
                    "run": path.name,
                    "claim": marked_sentences(record["answer"], ref),
                    "passage": passages[ref],
                    "judge": judged["verdict"],
                }
            )
    return items


def sample(items: list[dict[str, Any]], per_verdict: int, seed: int) -> list[dict[str, Any]]:
    """Up to ``per_verdict`` citations of each judge verdict, in a fixed shuffled order."""
    rng = random.Random(seed)
    chosen = []
    for verdict in VERDICTS:
        group = [item for item in items if item["judge"] == verdict]
        chosen += rng.sample(group, min(per_verdict, len(group)))
    rng.shuffle(chosen)
    return chosen


def read_labels(path: Path, run: str) -> dict[tuple[str, str], str]:
    """The latest label per (question id, ref) for one recording."""
    if not path.exists():
        return {}
    rows = [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    return {(r["id"], r["ref"]): r["human_verdict"] for r in rows if r["run"] == run}


def run_session(
    chosen: list[dict[str, Any]],
    labels_path: Path,
    *,
    input_fn: Callable[[str], str] = input,
    print_fn: Callable[[str], None] = print,
) -> int:
    """Ask for a verdict per unlabelled citation. Returns how many labels were written."""
    todo = [c for c in chosen if (c["id"], c["ref"]) not in read_labels(labels_path, c["run"])]
    written = 0
    for number, item in enumerate(todo, 1):
        print_fn(f"\n--- {number} of {len(todo)} ---")
        print_fn(f"CLAIM:\n{item['claim']}\n\nPASSAGE:\n{item['passage']}\n")
        while True:
            reply = input_fn("s supported, p partial, u unsupported, q quit: ").strip().lower()
            if reply == "q":
                return written
            if reply in KEYS:
                break
        row = {
            "id": item["id"],
            "ref": item["ref"],
            "run": item["run"],
            "human_verdict": KEYS[reply],
            "labelled_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        labels_path.parent.mkdir(parents=True, exist_ok=True)
        with labels_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, sort_keys=True) + "\n")
        written += 1
    return written


def report(items: list[dict[str, Any]], labels: dict[tuple[str, str], str]) -> str:
    """Agreement by judge verdict, and the run's supported rate corrected by the labels.

    The sample over-weights rare verdicts, so the corrected rate weights each verdict's share of
    human "supported" labels by that verdict's share of the whole run.
    """
    totals = Counter(item["judge"] for item in items)
    pairs = [
        (item["judge"], labels[(item["id"], item["ref"])])
        for item in items
        if (item["id"], item["ref"]) in labels
    ]
    lines = [f"labelled {len(pairs)} of {len(items)} judged citations", ""]
    corrected, complete = 0.0, True
    for verdict in VERDICTS:
        humans = [human for judge, human in pairs if judge == verdict]
        if not totals[verdict]:
            continue
        if not humans:
            complete = False
            lines.append(f"judge said {verdict}: no labels yet")
            continue
        agreed = humans.count(verdict)
        lines.append(f"judge said {verdict}: you agreed on {agreed} of {len(humans)}")
        corrected += totals[verdict] / len(items) * humans.count("supported") / len(humans)
    if complete and items:
        lines += [
            "",
            f"supported rate, judge: {totals['supported'] / len(items):.1%}",
            f"supported rate, estimated from your labels: {corrected:.1%}",
        ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Hand-label citations to check the judge.")
    parser.add_argument("record", type=Path)
    parser.add_argument("--labels", type=Path, default=LABELS)
    parser.add_argument("--per-verdict", type=int, default=20)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--report", action="store_true", help="only print the agreement")
    args = parser.parse_args(argv)
    items = load_citations(args.record)
    if not args.report:
        try:
            run_session(sample(items, args.per_verdict, args.seed), args.labels)
        except (KeyboardInterrupt, EOFError):
            print("\nstopped; labels so far are saved")
    print(report(items, read_labels(args.labels, args.record.name)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
