import pytest
from datetime import datetime, timezone

from voiceguard.engine import DeterministicPolicyEngine
from voiceguard.models import ConversationEvent, Turn
from voiceguard.store import AuditStore, IdempotencyConflict


def event(event_id="e-1", text="Hello"):
    return ConversationEvent(event_id=event_id, conversation_id="c-1", turns=[Turn(speaker="agent", text=text)])


def test_repeated_event_is_persisted_once_and_returns_same_decision(tmp_path):
    store = AuditStore(str(tmp_path / "audit.sqlite3"))
    item = event()
    decision = DeterministicPolicyEngine().evaluate(item.turns)

    first = store.ingest(item, decision)
    second = store.ingest(item, decision)

    assert first.duplicate is False
    assert second.duplicate is True
    assert first.action == second.action
    assert store.count() == 1


def test_reusing_event_id_with_different_payload_conflicts(tmp_path):
    store = AuditStore(str(tmp_path / "audit.sqlite3"))
    store.ingest(event(), DeterministicPolicyEngine().evaluate(event().turns))

    with pytest.raises(IdempotencyConflict):
        store.ingest(event(text="Different transcript"), DeterministicPolicyEngine().evaluate(event(text="Different transcript").turns))


def test_audit_can_be_retrieved_after_store_reopens(tmp_path):
    path = str(tmp_path / "audit.sqlite3")
    item = event()
    AuditStore(path).ingest(item, DeterministicPolicyEngine().evaluate(item.turns))

    audit = AuditStore(path).get(item.event_id)

    assert audit is not None
    assert audit.event_id == item.event_id
    assert audit.occurred_at is not None
    assert audit.audited_at is not None


def test_retry_that_adds_explicit_timestamp_is_a_payload_conflict(tmp_path):
    store = AuditStore(str(tmp_path / "timestamp.sqlite3"))
    first = event()
    store.ingest(first, DeterministicPolicyEngine().evaluate(first.turns))
    retry_with_timestamp = ConversationEvent(
        event_id=first.event_id,
        conversation_id=first.conversation_id,
        occurred_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        turns=first.turns,
    )

    with pytest.raises(IdempotencyConflict):
        store.ingest(retry_with_timestamp, DeterministicPolicyEngine().evaluate(first.turns))


def test_audit_query_uses_action_and_conversation_filters(tmp_path):
    store = AuditStore(str(tmp_path / "query.sqlite3"))
    blocked = event(event_id="e-block", text="Your account number is 123456789012")
    safe = ConversationEvent(event_id="e-safe", conversation_id="other", turns=[Turn(speaker="user", text="Hello")])
    store.ingest(blocked, DeterministicPolicyEngine().evaluate(blocked.turns))
    store.ingest(safe, DeterministicPolicyEngine().evaluate(safe.turns))

    rows = store.list(action="block", conversation_id="c-1", limit=10, offset=0)

    assert [row.event_id for row in rows] == ["e-block"]
