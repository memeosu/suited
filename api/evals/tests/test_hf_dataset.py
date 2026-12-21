"""The Hugging Face copy of the dataset (``evals/hf_dataset.py``). Nothing here uses the network:
the Hub download is replaced by a stand-in that returns the local file."""

from __future__ import annotations

import json
import sys
import types
from pathlib import Path

import pytest

from evals import hf_dataset, run_eval
from evals.build_dataset import DATASET
from evals.scripted import FIXTURE


@pytest.fixture
def hub(monkeypatch):
    calls: list[dict] = []

    def hf_hub_download(repo_id, filename, **kwargs):
        calls.append({"repo_id": repo_id, "filename": filename, **kwargs})
        return str(DATASET)

    fake = types.ModuleType("huggingface_hub")
    fake.hf_hub_download = hf_hub_download
    monkeypatch.setitem(sys.modules, "huggingface_hub", fake)
    return calls


def test_a_plain_path_is_left_alone(hub):
    assert hf_dataset.resolve("evals/data/questions.jsonl") == Path("evals/data/questions.jsonl")
    assert hub == []


def test_an_hf_address_downloads_the_data_file_at_a_revision(hub):
    assert hf_dataset.resolve("hf:me/evals") == DATASET
    assert hf_dataset.resolve("hf:me/evals@v1") == DATASET
    assert hub == [
        {
            "repo_id": "me/evals",
            "filename": "data/questions.jsonl",
            "repo_type": "dataset",
            "revision": None,
        },
        {
            "repo_id": "me/evals",
            "filename": "data/questions.jsonl",
            "repo_type": "dataset",
            "revision": "v1",
        },
    ]


def test_a_replay_can_name_the_hub_copy(hub, tmp_path):
    out = tmp_path / "s.json"
    args = ["--replay", str(FIXTURE), "--summary", str(out), "--dataset", "hf:me/evals"]
    assert run_eval.main(args) == 0
    assert hub[0]["repo_id"] == "me/evals"


def test_stage_copies_the_data_unchanged_and_writes_a_card(tmp_path):
    out = hf_dataset.stage("me/evals", tmp_path / "up")

    assert (out / "data" / "questions.jsonl").read_bytes() == DATASET.read_bytes()
    text = (out / "README.md").read_text(encoding="utf-8")
    assert "\r" not in text
    front = text.split("---\n")[1]
    assert "license: cc-by-4.0" in front
    assert "path: data/questions.jsonl" in front
    assert 'load_dataset("me/evals", split="test")' in text
    assert hf_dataset.sha256(DATASET) in text
    rows = [json.loads(line) for line in DATASET.read_text(encoding="utf-8").splitlines()]
    assert f"{len(rows)} test questions" in text
    for category in {r["category"] for r in rows}:
        assert f"| `{category}` |" in text
        assert hf_dataset.CATEGORIES[category]  # every category is described
