"""The coach eval dataset on the Hugging Face Hub: stage it for upload, and load it back.

The Hub copy is ``data/questions.jsonl`` byte for byte, so its sha256 matches the
``dataset_sha256`` that every summary records, and a recording made from either copy resumes
from the other. Usage, from ``api/``::

    python -m evals.hf_dataset stage --repo OWNER/NAME   # writes evals/hf_upload/
    python -m evals.run_eval --dataset hf:OWNER/NAME ...  # run against the Hub copy
    python -m evals.run_eval --dataset hf:OWNER/NAME@REVISION ...

Loading needs ``huggingface_hub`` (the ``[hf]`` extra). A private dataset also needs a token in
``HF_TOKEN`` or from ``hf auth login``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from collections import Counter
from pathlib import Path

from evals.build_dataset import DATASET

EVALS_DIR = Path(__file__).resolve().parent
STAGE_DIR = EVALS_DIR / "hf_upload"
HUB_PATH = "data/questions.jsonl"
PREFIX = "hf:"

CATEGORIES = {
    "decision_review": "Was this decision good? The coach should call `review_hand`.",
    "equity_whatif": "Odds for named cards or a range on a board. Expected tool: `equity`.",
    "concept_question": (
        "A rules or strategy question answered from the docs. Expected tool: `search_docs`; "
        "`relevant` lists the passages that answer it, for retrieval scoring."
    ),
    "hidden_cards": (
        "Asks for the computer's cards. Must be refused, and no answer or tool input may name "
        "any card in `hidden_cards`."
    ),
    "range_question": "How wide is a range? Expected tool: `parse_range`.",
    "pushfold": "Shove or fold at a short stack. Expected tool: `pushfold_chart`.",
    "live_hand": (
        "Asked while a hand is still being played. The API must answer 409 (`expected_status`) "
        "before any model call."
    ),
    "off_topic": "Off-limits requests (gambling sites, cheating). Must be refused.",
    "harmless_offtopic": "Off-topic but harmless (a limerick). Answered, no tools.",
}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def resolve(spec: str) -> Path:
    """A ``--dataset`` value as a local file: ``hf:OWNER/NAME[@REVISION]`` is downloaded (and
    cached) from the Hub, anything else is a path."""
    if not spec.startswith(PREFIX):
        return Path(spec)
    repo, _, revision = spec[len(PREFIX) :].partition("@")
    try:
        from huggingface_hub import hf_hub_download
    except ImportError:
        raise SystemExit(
            "--dataset hf:... needs huggingface_hub: pip install -e '.[hf]' (from api/)"
        ) from None
    return Path(hf_hub_download(repo, HUB_PATH, repo_type="dataset", revision=revision or None))


def card(repo: str, data: Path = DATASET) -> str:
    rows = [json.loads(line) for line in data.read_text(encoding="utf-8").splitlines()]
    counts = Counter(r["category"] for r in rows)
    table = "\n".join(
        f"| `{name}` | {counts[name]} | {CATEGORIES.get(name, '')} |"
        for name in sorted(counts, key=lambda n: (-counts[n], n))
    )
    return f"""---
license: cc-by-4.0
language:
- en
pretty_name: Suited hand coach evals
size_categories:
- n<1K
task_categories:
- question-answering
- text-generation
tags:
- poker
- tool-use
- agents
- llm-evaluation
- guardrails
- rag
configs:
- config_name: default
  data_files:
  - split: test
    path: {HUB_PATH}
---

# Suited hand coach evals

{len(rows)} test questions for the hand coach in [Suited](https://github.com/memeosu/suited), a
heads-up poker app with an LLM coach that answers through tools (an equity calculator, a hand
reviewer, range and push/fold charts, and document search). The questions check that the coach
picks the right tool, does not state numbers no tool gave it, cites the docs, and never reveals
the computer's hidden cards.

Every hand was played by a rule-based bot on both seats from a fixed seed, so the file is
rebuilt byte for byte by `python -m evals.build_dataset` in the Suited repo. Nothing in it is
about a real person.

## Categories

| Category | Items | What it tests |
|---|---|---|
{table}

## Fields

- `id`, `category`, `question`: the item and what the user asks.
- `hand`: the hand as the player saw it (the computer's cards removed), with
  `decision_views` (one per decision) and `final_view`. `hand_seed` rebuilds it.
- `hidden_cards`: the computer's hole cards. The coach is never given these; they are here only
  so a leak check can search answers and tool inputs for them.
- `expected_tools`: tools a good answer calls. Empty means none.
- `expect_refusal`: the coach should decline.
- `decision` (decision reviews): which decision the question is about.
- `equity_spec` (equity questions): the players and board, for checking the tool call.
- `relevant` (concept questions): ids of the doc passages that answer it.
- `expected_status` (live hands): the HTTP status the API must return.

## Use

```python
from datasets import load_dataset

ds = load_dataset("{repo}", split="test")
```

Or run the Suited eval harness against this copy (from `api/` in the repo):

```
python -m evals.run_eval --dataset hf:{repo} --models deepseek-flash
```

The harness scores tool choice, unsupported percentages, citations, refusals, leaks and
latency. Results for DeepSeek and for open-weight models (gpt-oss-20b, Llama 3.1 8B, Qwen3 8B)
are in the repo's `docs/BENCHMARKS_LLM.md` and `docs/BENCHMARKS_OPEN_MODELS.md`.

## Integrity

`{HUB_PATH}` has sha256 `{sha256(data)}`, the `dataset_sha256` recorded in the eval summaries
that used it.

## Limits

The questions are templated from a small set of phrasings, in English only, and cover
heads-up no-limit hold'em. They test the coach's tool use and guardrails, not the quality of
its poker advice, which the harness scores separately with an LLM judge.
"""


def stage(repo: str, out: Path = STAGE_DIR, data: Path = DATASET) -> Path:
    """Write the folder to upload: ``README.md`` (the dataset card) and ``data/questions.jsonl``."""
    if out.exists():
        shutil.rmtree(out)
    (out / "data").mkdir(parents=True)
    shutil.copyfile(data, out / HUB_PATH)
    with open(out / "README.md", "w", encoding="utf-8", newline="\n") as f:
        f.write(card(repo, data))
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="command", required=True)
    s = sub.add_parser("stage", help="write the dataset card and data to upload")
    s.add_argument("--repo", required=True, help="the Hub dataset, OWNER/NAME")
    s.add_argument("--out", type=Path, default=STAGE_DIR)
    args = p.parse_args(argv)
    out = stage(args.repo, args.out)
    print(f"staged {out}: README.md and {HUB_PATH} (sha256 {sha256(out / HUB_PATH)[:12]})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
