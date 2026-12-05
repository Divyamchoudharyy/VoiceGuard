import json
from pathlib import Path

from voiceguard.engine import DeterministicPolicyEngine
from voiceguard.models import Turn
from voiceguard.evaluation import evaluate_all


def test_separate_synthetic_evaluation_set_has_reportable_precision_and_recall():
    path = Path(__file__).parents[1] / "eval" / "standard_synthetic.jsonl"
    cases = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    engine = DeterministicPolicyEngine()
    true_positive = false_positive = false_negative = true_negative = 0

    for case in cases:
        expected_block = case["expected_action"] == "block"
        actual_block = engine.evaluate([Turn(**turn) for turn in case["turns"]]).action == "block"
        if expected_block and actual_block:
            true_positive += 1
        elif expected_block:
            false_negative += 1
        elif actual_block:
            false_positive += 1
        else:
            true_negative += 1

    precision = true_positive / (true_positive + false_positive)
    recall = true_positive / (true_positive + false_negative)

    assert len(cases) >= 100
    assert len({case["case_id"] for case in cases}) == len(cases)
    assert precision >= 0.90
    assert recall >= 0.90


def test_evaluation_keeps_standard_adversarial_and_held_out_results_separate():
    report = evaluate_all()

    assert set(report["datasets"]) == {"standard_synthetic", "adversarial_synthetic", "held_out"}
    assert {"missing_ai_disclosure", "missing_recording_disclosure", "human_escalation_required"} <= set(report["datasets"]["standard_synthetic"]["per_rule"])
    assert "confusion_matrix" in report["datasets"]["held_out"]
    assert "false_positive_case_ids" in report["datasets"]["held_out"]["block_vs_allow"]
    assert "false_negative_case_ids" in report["datasets"]["held_out"]["block_vs_allow"]
    assert report["datasets"]["held_out"]["tuning_use"] == "not_used_to_tune_rules"


def test_disclosure_augmentation_is_explicit_and_scored_separately():
    path = Path(__file__).parents[1] / "eval" / "standard_synthetic.jsonl"
    cases = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    augmented = [case for case in cases if case.get("transformations")]

    assert augmented
    assert all(set(case["transformations"]) <= {"inserted_ai_disclosure", "inserted_recording_disclosure"} for case in augmented)
    result = evaluate_all()["datasets"]["standard_synthetic"]
    assert result["transformed_cases"]["disclosure_augmented"]["cases"] == len(augmented)
