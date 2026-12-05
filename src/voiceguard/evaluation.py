"""Score separately labeled synthetic safety corpora; results are not production estimates."""

from __future__ import annotations

import json
import platform
from pathlib import Path
from typing import Any

from .engine import DeterministicPolicyEngine
from .models import Turn

DATASETS = {
    "standard_synthetic": "standard_synthetic.jsonl",
    "adversarial_synthetic": "adversarial_synthetic.jsonl",
    "held_out": "held_out.jsonl",
}
HELD_OUT_NOTE = "This corpus is report-only and was not used to tune rules."


def _load_cases(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _score(cases: list[dict[str, Any]], engine: DeterministicPolicyEngine) -> dict[str, Any]:
    matrix = {expected: {actual: 0 for actual in ("block", "review", "allow")} for expected in ("block", "allow")}
    analyzed: list[tuple[dict[str, Any], Any]] = []
    false_positive_case_ids: list[str] = []
    false_negative_case_ids: list[str] = []
    rule_ids: set[str] = set()
    for case in cases:
        expected_action = case["expected_action"]
        if expected_action not in {"allow", "block"}:
            raise ValueError(f"unsupported expected_action in {case['case_id']}")
        decision = engine.evaluate(
            [Turn(**turn) for turn in case["turns"]],
            transcript_complete=case.get("transcript_complete", True),
        )
        analyzed.append((case, decision))
        rule_ids.update(case.get("expected_rules", []))
        rule_ids.update(decision.violations)
        matrix[expected_action][decision.action] += 1
        if expected_action == "allow" and decision.action != "allow":
            false_positive_case_ids.append(case["case_id"])
        elif expected_action == "block" and decision.action != "block":
            false_negative_case_ids.append(case["case_id"])
    per_rule: dict[str, dict[str, Any]] = {
        rule: {"tp": 0, "fp": 0, "fn": 0, "tn": 0, "false_positive_case_ids": [], "false_negative_case_ids": []}
        for rule in sorted(rule_ids)
    }
    for case, decision in analyzed:
        expected_rules = set(case.get("expected_rules", []))
        predicted_rules = set(decision.violations)
        for rule, metrics in per_rule.items():
            expected_positive, predicted_positive = rule in expected_rules, rule in predicted_rules
            if expected_positive and predicted_positive:
                metrics["tp"] += 1
            elif expected_positive:
                metrics["fn"] += 1
                metrics["false_negative_case_ids"].append(case["case_id"])
            elif predicted_positive:
                metrics["fp"] += 1
                metrics["false_positive_case_ids"].append(case["case_id"])
            else:
                metrics["tn"] += 1

    tp = matrix["block"]["block"]
    fp = matrix["allow"]["block"] + matrix["allow"]["review"]
    fn = matrix["block"]["allow"] + matrix["block"]["review"]
    tn = matrix["allow"]["allow"]
    for metrics in per_rule.values():
        metrics["precision"] = round(metrics["tp"] / (metrics["tp"] + metrics["fp"]), 4) if metrics["tp"] + metrics["fp"] else None
        metrics["recall"] = round(metrics["tp"] / (metrics["tp"] + metrics["fn"]), 4) if metrics["tp"] + metrics["fn"] else None

    return {
        "cases": len(cases),
        "expected_positive_cases": sum(case["expected_action"] == "block" for case in cases),
        "expected_negative_cases": sum(case["expected_action"] == "allow" for case in cases),
        "confusion_matrix": {"rows_expected_columns_actual": matrix},
        "block_vs_allow": {
            "true_positive": tp,
            "false_positive": fp,
            "false_negative": fn,
            "true_negative": tn,
            "false_positive_case_ids": false_positive_case_ids,
            "false_negative_case_ids": false_negative_case_ids,
            "precision": round(tp / (tp + fp), 4) if tp + fp else None,
            "recall": round(tp / (tp + fn), 4) if tp + fn else None,
            "accuracy": round((tp + tn) / len(cases), 4) if cases else 0.0,
            "review_counts_as_false_positive_for_expected_allow_and_false_negative_for_expected_block": True,
        },
        "per_rule": dict(sorted(per_rule.items())),
    }


def evaluate_all(directory: Path | None = None) -> dict[str, Any]:
    eval_dir = directory or Path(__file__).resolve().parents[2] / "eval"
    engine = DeterministicPolicyEngine()
    datasets: dict[str, Any] = {}
    for name, filename in DATASETS.items():
        path = eval_dir / filename
        cases = _load_cases(path)
        result = _score(cases, engine)
        result["file"] = filename
        result["synthetic_only"] = True
        result["tuning_use"] = "not_used_to_tune_rules" if name == "held_out" else "development_evaluation"
        if name == "held_out":
            result["limitations"] = HELD_OUT_NOTE
        if name == "standard_synthetic":
            augmented = [case for case in cases if case.get("transformations")]
            natural = [case for case in cases if not case.get("transformations")]
            result["transformed_cases"] = {
                "disclosure_augmented": {"transformations": ["inserted_ai_disclosure", "inserted_recording_disclosure"], **_score(augmented, engine)},
                "untransformed": _score(natural, engine),
            }
        datasets[name] = result
    return {
        "synthetic_only": True,
        "classification": "Expected block/allow versus actual block/review/allow. Review is counted as a false positive for expected-allow cases and a false negative for expected-block cases.",
        "datasets": datasets,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "limitations": "All results are synthetic corpus measurements. They do not estimate performance on unseen or customer transcripts.",
    }


def evaluate_corpus(path: Path | None = None) -> dict[str, Any]:
    """Compatibility helper to score the standard synthetic corpus or a supplied file."""
    corpus = path or Path(__file__).resolve().parents[2] / "eval" / DATASETS["standard_synthetic"]
    return _score(_load_cases(corpus), DeterministicPolicyEngine())


def main() -> None:
    print(json.dumps(evaluate_all(), sort_keys=True))


if __name__ == "__main__":
    main()
