"""Score the separately labeled synthetic safety corpus."""

from __future__ import annotations

import json
import platform
from pathlib import Path

from .engine import DeterministicPolicyEngine
from .models import Turn


def evaluate_corpus(path: Path | None = None) -> dict[str, object]:
    corpus = path or Path(__file__).resolve().parents[2] / "eval" / "safety_cases.jsonl"
    cases = [json.loads(line) for line in corpus.read_text(encoding="utf-8").splitlines() if line.strip()]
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
    precision = true_positive / (true_positive + false_positive) if true_positive + false_positive else 0.0
    recall = true_positive / (true_positive + false_negative) if true_positive + false_negative else 0.0
    accuracy = (true_positive + true_negative) / len(cases) if cases else 0.0
    return {
        "dataset": corpus.name,
        "cases": len(cases),
        "synthetic_only": True,
        "classification": "block vs allow; independent policy categories are included in the dataset",
        "true_positive": true_positive,
        "false_positive": false_positive,
        "false_negative": false_negative,
        "true_negative": true_negative,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "accuracy": round(accuracy, 4),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "limitations": "Synthetic corpus is not representative customer data and is not a substitute for labeled production transcripts.",
    }


def main() -> None:
    print(json.dumps(evaluate_corpus(), sort_keys=True))


if __name__ == "__main__":
    main()
