"""Label answers by hand, to measure how well the LLM judge agrees with a person.

From ``api/``::

    python -m evals.label --record evals/runs/run-20261202-120000.jsonl

For each answer it shows the question, the hand summary, the tool calls and the answer. The
judge's score is not shown, so the label is not anchored to it. Type a score from 1 to 5, or
``s`` to skip, ``q`` to stop. An optional note follows. Each label is appended to
``data/human_labels.jsonl`` as one JSON line. Only label answers you have actually read.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from evals.build_dataset import DATA_DIR
from evals.runner import read_recording

LABELS = DATA_DIR / "human_labels.jsonl"


def _labelled_keys(labels_path: Path) -> set[tuple[str, str]]:
    if not labels_path.exists():
        return set()
    keys = set()
    for line in labels_path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            keys.add((row["id"], row["label"]))
    return keys


def show(record: dict[str, Any], print_fn: Callable[[str], None]) -> None:
    print_fn("")
    print_fn(f"[{record['id']}] {record['label']}")
    print_fn(f"Question: {record['question']}")
    print_fn("Hand summary:")
    print_fn(record["hand_summary"])
    print_fn("Tool calls:")
    if not record["tool_calls"]:
        print_fn("  (none)")
    for tc in record["tool_calls"]:
        print_fn(f"  {tc['name']}({json.dumps(tc['input'], sort_keys=True)})")
    print_fn("Answer:")
    print_fn(record.get("answer") or "(no answer)")


def run_session(
    records: list[dict[str, Any]],
    labels_path: Path,
    source: str,
    *,
    input_fn: Callable[[str], str] = input,
    print_fn: Callable[[str], None] = print,
    only_unlabelled: bool = True,
) -> int:
    """Ask for a score per answer and append it. Returns how many labels were written."""
    done = _labelled_keys(labels_path) if only_unlabelled else set()
    written = 0
    for record in records:
        if record.get("type") != "result" or record.get("error") is not None:
            continue
        if (record["id"], record["label"]) in done:
            continue
        show(record, print_fn)
        while True:
            reply = input_fn("score 1-5, s to skip, q to quit: ").strip().lower()
            if reply == "q":
                return written
            if reply == "s":
                break
            if reply in {"1", "2", "3", "4", "5"}:
                break
            print_fn("enter a whole number from 1 to 5, s or q")
        if reply == "s":
            continue
        note = input_fn("note (optional): ").strip()
        row = {
            "id": record["id"],
            "label": record["label"],
            "human_score": int(reply),
            "note": note,
            "source": source,
            "labelled_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        labels_path.parent.mkdir(parents=True, exist_ok=True)
        with labels_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, sort_keys=True) + "\n")
        done.add((record["id"], record["label"]))
        written += 1
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Hand-label recorded answers for calibration.")
    parser.add_argument("--record", type=Path, required=True)
    parser.add_argument("--labels", type=Path, default=LABELS)
    parser.add_argument("--all", action="store_true", help="show answers that already have a label")
    args = parser.parse_args(argv)
    _, records = read_recording(args.record)
    try:
        written = run_session(
            records,
            args.labels,
            args.record.name,
            only_unlabelled=not args.all,
        )
    except (KeyboardInterrupt, EOFError):
        print("\nstopped; labels so far are saved")
        return 130
    print(f"saved {written} label(s) to {args.labels}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
