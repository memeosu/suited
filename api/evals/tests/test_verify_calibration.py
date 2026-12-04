"""The verifier's constants are the ones the calibration report chose (offline, no model calls)."""

from __future__ import annotations

import json

from evals import calibrate_verifier
from evals.coach_api import verify

REPORT = calibrate_verifier.DEFAULT_OUT


def test_the_verifier_constants_are_the_calibrated_choice():
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    chosen = report["chosen"]
    assert chosen["coverage_weight"] == verify.COVERAGE_WEIGHT
    assert chosen["threshold"] == verify.SUPPORT_THRESHOLD
    assert chosen["margin"] == verify.MOVE_MARGIN


def test_the_chosen_threshold_keeps_the_supported_cap():
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    supported = report["chosen_threshold_by_verdict"]["supported"]
    assert supported["n"] == report["verdicts"]["supported"] == 181
    assert supported["removed_or_moved_share"] <= calibrate_verifier.SUPPORTED_CAP
    assert report["judged_citations"] == 260


def test_auc_reads_the_rank_of_positives_over_negatives():
    assert calibrate_verifier.auc([0.9, 0.8], [0.1, 0.2]) == 1.0
    assert calibrate_verifier.auc([0.1], [0.9]) == 0.0
    assert calibrate_verifier.auc([0.5], [0.5]) == 0.5
    assert calibrate_verifier.auc([], [0.5]) is None
