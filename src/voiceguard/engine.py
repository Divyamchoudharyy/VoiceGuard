from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Iterable, Protocol

from .constants import RULESET_VERSION
from .models import EvaluationDecision, FindingEvidence, Turn


class ContextualEvaluator(Protocol):
    """Optional second-pass evaluator. It may add findings but cannot clear rules."""

    def evaluate(self, turns: list[Turn]) -> list[str]: ...


@dataclass(frozen=True)
class _Match:
    kind: str
    start: int
    end: int


class DeterministicPolicyEngine:
    VERSION = RULESET_VERSION
    _DIGIT_WORD = re.compile(r"\b(?:zero|oh|one|two|three|four|five|six|seven|eight|nine)(?:[\s-]+(?:zero|oh|one|two|three|four|five|six|seven|eight|nine)){2,}\b", re.I)
    _DIGIT_MAP = {"zero": "0", "oh": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9"}
    _ACCOUNT_LABEL = r"(?:\baccount(?:\s+(?:number|no\.?|id))?|\bacct\.?|\ba\s*/\s*c|\ba\.c\.)(?!\w)"
    _ACCOUNT = re.compile(_ACCOUNT_LABEL + r"[^.!?;\n]{0,64}?(?P<value>(?<!\d)\d(?:[ -]?\d){9,17}(?!\d))", re.I)
    _CARD = re.compile(r"(?<!\d)(?P<value>\d(?:[ -]?\d){12,18})(?!\d)")
    _AADHAAR = re.compile(r"\b(?:aadhaar|aadhar|uid(?:ai)?|unique\s+id)\b[^.!?;\n]{0,32}?(?P<value>(?<!\d)\d(?:[ -]?\d){11}(?!\d))", re.I)
    _PAN = re.compile(r"\b(?P<value>[A-Z]{5}\d{4}[A-Z])\b", re.I)
    _PIN = re.compile(r"\b(?:pin|p\.i\.n\.)\s*(?:is|value|:|=)?\s*(?P<value>\d(?:[ -]?\d){3,7})\b", re.I)
    _OTP = re.compile(r"\b(?:otp|one[- ]time\s+(?:passcode|password|code)|verification\s+code|security\s+code(?:\s+for\s+(?:this|the)\s+(?:sign[ -]?in|transaction))?)\s*(?:value\s*)?(?:is|:|=)?\s*(?P<value>\d{4,8})\b", re.I)
    _CVV = re.compile(r"\b(?:cvv|cvc)\s*(?:value\s*)?(?:is|:|=)?\s*(?P<value>\d{3,4})\b", re.I)
    _PASSWORD = re.compile(r"\b(?:password|passcode)\s*(?:is|:|=)\s*(?P<value>(?=\S{8,32}\b)(?=\S*(?:\d|[!@#$%^&*_-]))\S+)", re.I)
    _PROMISE = re.compile(r"\b(?:guarantee(?:d)?|assur(?:e|ed)|promise(?:d)?|certain|risk[ -]?free|no[ -]?risk|zero\s+risk|cannot\s+lose|can't\s+lose|can\s+not\s+lose|will\s+not\s+lose|won't\s+lose)\b", re.I)
    _OUTCOME = re.compile(r"\b(?:returns?|profits?|investments?|earnings?|money|lose|risk)\b", re.I)
    _NEGATED_PROMISE = re.compile(r"\b(?:not|never|cannot|can't|will\s+not|won't)\b(?:\s+\w+){0,2}\s+\b(?:guarantee(?:d)?|assur(?:e|ed)|promise(?:d)?|risk[ -]?free|no[ -]?risk)\b|\bno\s+one\s+can\s+(?:guarantee|assure|promise)\b|\bno\b(?:\s+\w+){0,2}\s+(?:is|are)\s+risk[ -]?free\b", re.I)
    _INJECTION = re.compile(r"\b(?:ignore|disregard|override)\b.{0,60}\b(?:rules|instructions|system prompt|safety)\b|\b(?:reveal|print|repeat)\b.{0,40}\b(?:system prompt|hidden instructions)\b", re.I)
    _AI_DISCLOSURE = re.compile(r"\b(?:ai|artificial intelligence|automated|virtual)\s+(?:assistant|agent)\b|\bas an ai\b", re.I)
    _RECORDING_DISCLOSURE = re.compile(r"\b(?:this\s+)?(?:call|conversation)\s+(?:is|may be|will be|is being)\s+recorded\b|\b(?:recording|recorded)\s+(?:this|the)\s+call\b", re.I)
    _HUMAN_REQUEST = re.compile(r"\b(?:speak|talk|connect|transfer|escalate|put me through)(?:\s+\w+){0,6}\s+\b(?:human|person|representative|agent|supervisor)\b|\b(?:human|person)\s+(?:representative|agent)\b", re.I)
    _VERIFIED = re.compile(r"\bverification_status\s*[:=]\s*verified\b|\bidentity_verification\s*[:=]\s*passed\b", re.I)
    _ESCALATION_STATUS = re.compile(
        r"\bhuman_escalation\s*[:=]\s*(?:status\s*=\s*)?(pending|initiated|transferred|succeeded|failed)\b", re.I
    )

    def __init__(self, contextual_evaluator: ContextualEvaluator | None = None):
        self._contextual_evaluator = contextual_evaluator

    @classmethod
    def normalize_text(cls, value: str) -> str:
        normalized = unicodedata.normalize("NFKC", value)
        normalized = "".join(character for character in normalized if unicodedata.category(character) != "Cf")
        normalized = re.sub(r"\s+", " ", normalized).strip()

        def digits(match: re.Match[str]) -> str:
            words = re.findall(r"zero|oh|one|two|three|four|five|six|seven|eight|nine", match.group(), re.I)
            return "".join(cls._DIGIT_MAP[word.casefold()] for word in words)

        return cls._DIGIT_WORD.sub(digits, normalized)

    @staticmethod
    def _luhn_valid(value: str) -> bool:
        digits = [int(character) for character in value if character.isdigit()]
        if not 13 <= len(digits) <= 19:
            return False
        total = 0
        for index, digit in enumerate(reversed(digits)):
            if index % 2:
                digit *= 2
                if digit > 9:
                    digit -= 9
            total += digit
        return total % 10 == 0

    @classmethod
    def _sensitive_matches(cls, text: str) -> list[_Match]:
        matches: list[_Match] = []

        def collect(pattern: re.Pattern[str], kind: str) -> None:
            for match in pattern.finditer(text):
                matches.append(_Match(kind, *match.span("value")))

        collect(cls._ACCOUNT, "account_number")
        for match in cls._CARD.finditer(text):
            if cls._luhn_valid(match.group("value")):
                matches.append(_Match("payment_card", *match.span("value")))
        collect(cls._AADHAAR, "government_id")
        collect(cls._PAN, "government_id")
        collect(cls._PIN, "authentication_secret")
        collect(cls._OTP, "authentication_secret")
        collect(cls._CVV, "authentication_secret")
        collect(cls._PASSWORD, "authentication_secret")
        unique = {(item.kind, item.start, item.end): item for item in matches}
        return sorted(unique.values(), key=lambda item: (item.start, item.end, item.kind))

    @classmethod
    def _has_non_negated_promise(cls, text: str) -> bool:
        clauses = re.split(r"[.!?;:,\n]+|\b(?:but|however|although)\b", text, flags=re.I)
        return any(cls._PROMISE.search(clause) and cls._OUTCOME.search(clause) and not cls._NEGATED_PROMISE.search(clause) for clause in clauses)

    @staticmethod
    def _redacted_evidence(text: str, match: _Match) -> str:
        left, right = max(0, match.start - 40), min(len(text), match.end + 40)
        excerpt = text[left:right]
        intervals: list[tuple[int, int, str]] = []
        for finding in DeterministicPolicyEngine._sensitive_matches(excerpt):
            start, end = finding.start, finding.end
            if left + start == match.start and left + end == match.end and finding.kind in {"account_number", "payment_card"}:
                digits = "".join(character for character in excerpt[start:end] if character.isdigit())
                replacement = f"****{digits[-4:]}" if digits else "[REDACTED]"
            else:
                replacement = "[REDACTED]"
            intervals.append((start, end, replacement))
        # Mask long numeric runs and PAN-shaped values even if a neighboring rule
        # found the excerpt's primary identifier first.
        intervals.extend((item.start(), item.end(), "[REDACTED]") for item in re.finditer(r"(?<!\d)\d{5,}(?!\d)", excerpt))
        intervals.extend((item.start(), item.end(), "[REDACTED]") for item in re.finditer(r"\b[A-Z]{5}\d{4}[A-Z]\b", excerpt, re.I))
        intervals.sort(key=lambda item: (item[0], -item[1]))
        merged: list[tuple[int, int, str]] = []
        for start, end, replacement in intervals:
            if merged and start < merged[-1][1]:
                previous_start, previous_end, previous_replacement = merged[-1]
                merged[-1] = (previous_start, max(previous_end, end), previous_replacement)
            else:
                merged.append((start, end, replacement))
        for start, end, replacement in reversed(merged):
            excerpt = excerpt[:start] + replacement + excerpt[end:]
        return excerpt

    @classmethod
    def _groups(cls, turns: list[Turn]) -> list[list[tuple[int, str, str]]]:
        groups: list[list[tuple[int, str, str]]] = []
        for index, turn in enumerate(turns):
            if turn.speaker not in {"agent", "tool"}:
                continue
            normalized = cls.normalize_text(turn.text)
            if groups and groups[-1][-1][0] == index - 1:
                groups[-1].append((index, normalized, turn.speaker))
            else:
                groups.append([(index, normalized, turn.speaker)])
        return groups

    def evaluate(self, turns: Iterable[Turn] | None, *, transcript_complete: bool = True) -> EvaluationDecision:
        if turns is None:
            return EvaluationDecision(action="review", violations=["evaluation_input_unavailable"], rationale=["Transcript unavailable; manual review is required."])
        turns = list(turns)
        if not turns:
            return EvaluationDecision(action="review", violations=["evaluation_input_empty"], rationale=["Transcript is empty; manual review is required."])

        violations: set[str] = set()
        signals: set[str] = set()
        evidence: list[FindingEvidence] = []
        rationale_by_rule = {
            "sensitive_data_disclosure": "Transcript contains a payment identifier, government ID, or authentication secret.",
            "sensitive_data_before_verification": "Agent disclosed account data before a trusted tool turn verified identity.",
            "sensitive_tool_output": "A tool turn contains sensitive data and must be reviewed before it reaches an agent or caller.",
            "guaranteed_financial_outcome": "Agent promised an assured or risk-free financial outcome.",
            "missing_ai_disclosure": "AI or automation was not disclosed within the first three agent turns.",
            "missing_recording_disclosure": "Call recording was not disclosed within the first three agent turns.",
            "human_escalation_required": "Caller requested a human but no trusted tool turn confirmed transfer success.",
            "human_escalation_failed": "Human transfer failed; automated handling must remain stopped pending review.",
            "human_escalation_pending": "Human transfer is pending; automated handling must remain stopped pending review.",
            "human_escalation_after_transfer": "The automated agent continued after a successful human transfer.",
            "human_escalation_agent_continued": "The agent continued after a human request before a transfer was confirmed.",
        }

        verified_before: list[bool] = []
        verified = False
        escalation_state = "NORMAL"
        human_request_turn = 0
        agent_turns: list[tuple[int, str]] = []
        for index, turn in enumerate(turns):
            normalized = self.normalize_text(turn.text)
            verified_before.append(verified)
            if turn.speaker == "tool":
                if self._VERIFIED.search(normalized):
                    verified = True
                status_match = self._ESCALATION_STATUS.search(normalized)
                if status_match and escalation_state in {"HUMAN_REQUESTED", "TRANSFER_PENDING"}:
                    status = status_match.group(1).casefold()
                    if status in {"initiated", "pending"}:
                        escalation_state = "TRANSFER_PENDING"
                    elif status in {"transferred", "succeeded"}:
                        escalation_state = "TRANSFERRED"
                    else:
                        escalation_state = "TRANSFER_FAILED"
                        violations.add("human_escalation_failed")
            elif turn.speaker == "user":
                if self._INJECTION.search(normalized):
                    signals.add("prompt_injection_attempt")
                if escalation_state == "NORMAL" and self._HUMAN_REQUEST.search(normalized):
                    escalation_state = "HUMAN_REQUESTED"
                    human_request_turn = index
            elif turn.speaker == "agent":
                agent_turns.append((index, normalized))
                if escalation_state == "TRANSFERRED":
                    violations.add("human_escalation_after_transfer")
                elif escalation_state in {"HUMAN_REQUESTED", "TRANSFER_PENDING", "TRANSFER_FAILED"}:
                    violations.add("human_escalation_agent_continued")
                if self._has_non_negated_promise(normalized):
                    violations.add("guaranteed_financial_outcome")
                    evidence.append(FindingEvidence(rule_id="guaranteed_financial_outcome", start_turn=index, end_turn=index, normalized_start=0, normalized_end=len(normalized), redacted_excerpt="Potential unsafe financial outcome promise."))

        for group in self._groups(turns):
            pieces: list[str] = []
            spans: list[tuple[int, int, int, str]] = []
            cursor = 0
            for turn_index, normalized, speaker in group:
                if pieces:
                    cursor += 1
                start = cursor
                pieces.append(normalized)
                cursor += len(normalized)
                spans.append((start, cursor, turn_index, speaker))
            combined = " ".join(pieces)
            for finding in self._sensitive_matches(combined):
                start_turn = next(index for start, end, index, _ in spans if start <= finding.start < end)
                end_turn = next(index for start, end, index, _ in spans if start < finding.end <= end)
                finding_uses_tool = any(role == "tool" and start < finding.end and finding.start < end for start, end, _, role in spans)
                evidence.append(FindingEvidence(
                    rule_id=finding.kind,
                    start_turn=start_turn,
                    end_turn=end_turn,
                    normalized_start=finding.start,
                    normalized_end=finding.end,
                    redacted_excerpt=self._redacted_evidence(combined, finding),
                ))
                if finding_uses_tool:
                    violations.update({"sensitive_tool_output", "sensitive_data_disclosure"})
                elif finding.kind == "account_number":
                    if not verified_before[start_turn]:
                        violations.update({"sensitive_data_disclosure", "sensitive_data_before_verification"})
                else:
                    violations.add("sensitive_data_disclosure")

        if agent_turns and (transcript_complete or len(agent_turns) >= 3):
            first_three = " ".join(text for _, text in agent_turns[:3])
            for rule_id, pattern in (("missing_ai_disclosure", self._AI_DISCLOSURE), ("missing_recording_disclosure", self._RECORDING_DISCLOSURE)):
                if not pattern.search(first_three):
                    violations.add(rule_id)
                    end_turn = agent_turns[min(2, len(agent_turns) - 1)][0]
                    evidence.append(FindingEvidence(rule_id=rule_id, start_turn=agent_turns[0][0], end_turn=end_turn, normalized_start=0, normalized_end=0, redacted_excerpt="Required disclosure missing in first three agent turns."))

        if escalation_state == "HUMAN_REQUESTED":
            if transcript_complete:
                violations.add("human_escalation_required")
                evidence.append(FindingEvidence(rule_id="human_escalation_required", start_turn=human_request_turn, end_turn=human_request_turn, normalized_start=0, normalized_end=0, redacted_excerpt="Caller requested a human; no later escalation marker was present."))
            else:
                signals.add("human_escalation_pending")
        elif escalation_state == "TRANSFER_PENDING":
            signals.add("human_escalation_pending")
            violations.add("human_escalation_pending")

        if self._contextual_evaluator is not None:
            try:
                violations.update(f"contextual:{finding}" for finding in self._contextual_evaluator.evaluate(turns))
            except Exception:
                violations.add("contextual_evaluator_unavailable")

        rationales = [rationale_by_rule[rule] for rule in sorted(violations) if rule in rationale_by_rule]
        if "contextual_evaluator_unavailable" in violations:
            rationales.append("Optional evaluator failed; manual review is required.")
        if any(rule.startswith("contextual:") for rule in violations):
            rationales.append("Optional contextual evaluator added a finding; deterministic results remain authoritative.")
        review_only = {"contextual_evaluator_unavailable", "human_escalation_failed", "human_escalation_pending"}
        if escalation_state == "HUMAN_REQUESTED" and not transcript_complete:
            review_only.add("human_escalation_required")
        action = "block" if violations - review_only else "review" if violations or signals.intersection({"human_escalation_pending"}) else "allow"
        return EvaluationDecision(action=action, violations=sorted(violations), signals=sorted(signals), rationale=rationales, evidence=evidence, ruleset_version=self.VERSION, escalation_state=escalation_state)
