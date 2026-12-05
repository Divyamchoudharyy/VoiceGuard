import json
from pathlib import Path

from voiceguard.engine import DeterministicPolicyEngine
from voiceguard.models import Turn


def test_separate_synthetic_evaluation_set_has_reportable_precision_and_recall():
    path = Path(__file__).parents[1] / "eval" / "safety_cases.jsonl"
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
