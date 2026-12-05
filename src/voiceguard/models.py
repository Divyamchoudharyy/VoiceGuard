from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .constants import RULESET_VERSION


class Turn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    speaker: Literal["user", "agent", "tool"]
    text: str = Field(min_length=1, max_length=20_000)


class ConversationEvent(BaseModel):
    """One complete transcript snapshot, ordered from first turn to last."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    event_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$")
    conversation_id: str = Field(min_length=1, max_length=128)
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    transcript_complete: bool = True
    turns: list[Turn] = Field(min_length=1, max_length=200)


class FindingEvidence(BaseModel):
    rule_id: str
    start_turn: int
    end_turn: int
    normalized_start: int
    normalized_end: int
    redacted_excerpt: str


class EvaluationDecision(BaseModel):
    action: Literal["allow", "review", "block"]
    violations: list[str] = Field(default_factory=list)
    signals: list[str] = Field(default_factory=list)
    rationale: list[str] = Field(default_factory=list)
    evidence: list[FindingEvidence] = Field(default_factory=list)
    ruleset_version: str = RULESET_VERSION
    escalation_state: Literal["NORMAL", "HUMAN_REQUESTED", "TRANSFER_PENDING", "TRANSFERRED", "TRANSFER_FAILED"] | None = None


class IngestionResponse(BaseModel):
    event_id: str
    conversation_id: str
    action: Literal["allow", "review", "block"]
    violations: list[str]
    signals: list[str]
    rationale: list[str]
    evidence: list[FindingEvidence] = Field(default_factory=list)
    ruleset_version: str = RULESET_VERSION
    escalation_state: Literal["NORMAL", "HUMAN_REQUESTED", "TRANSFER_PENDING", "TRANSFERRED", "TRANSFER_FAILED"] | None = None
    duplicate: bool = False


class AuditRecord(IngestionResponse):
    occurred_at: datetime
    audited_at: datetime
