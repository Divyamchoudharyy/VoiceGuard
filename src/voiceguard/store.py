from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Literal

from .models import AuditRecord, ConversationEvent, EvaluationDecision, FindingEvidence, IngestionResponse


class IdempotencyConflict(Exception):
    """An event identifier was reused for a different request payload."""


class AuditStore:
    def __init__(self, database_path: str):
        self.database_path = database_path
        if database_path != ":memory:":
            Path(database_path).parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=10, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @contextmanager
    def _session(self) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            yield connection
            if connection.in_transaction:
                connection.commit()
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self._session() as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.execute("""CREATE TABLE IF NOT EXISTS audit_events (
                event_id TEXT PRIMARY KEY,
                payload_hash TEXT NOT NULL,
                conversation_id TEXT NOT NULL,
                occurred_at TEXT NOT NULL,
                audited_at TEXT NOT NULL,
                action TEXT NOT NULL CHECK(action IN ('allow', 'review', 'block')),
                violations_json TEXT NOT NULL,
                signals_json TEXT NOT NULL,
                rationale_json TEXT NOT NULL,
                evidence_json TEXT NOT NULL DEFAULT '[]',
                ruleset_version TEXT NOT NULL,
                escalation_state TEXT
            )""")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(audit_events)")}
            if "evidence_json" not in columns:
                db.execute("ALTER TABLE audit_events ADD COLUMN evidence_json TEXT NOT NULL DEFAULT '[]'")
            if "escalation_state" not in columns:
                db.execute("ALTER TABLE audit_events ADD COLUMN escalation_state TEXT")
            db.execute("CREATE INDEX IF NOT EXISTS idx_audit_conversation_action ON audit_events(conversation_id, action)")
            db.execute("CREATE INDEX IF NOT EXISTS idx_audit_action_time ON audit_events(action, audited_at)")

    @staticmethod
    def _payload_hash(event: ConversationEvent) -> str:
        payload = event.model_dump(mode="json")
        if "occurred_at" not in event.model_fields_set:
            payload.pop("occurred_at", None)
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @staticmethod
    def _response(row: sqlite3.Row, duplicate: bool = False) -> IngestionResponse:
        evidence = [FindingEvidence(**item) for item in json.loads(row["evidence_json"])]
        return IngestionResponse(
            event_id=row["event_id"],
            conversation_id=row["conversation_id"],
            action=row["action"],
            violations=json.loads(row["violations_json"]),
            signals=json.loads(row["signals_json"]),
            rationale=json.loads(row["rationale_json"]),
            evidence=evidence,
            ruleset_version=row["ruleset_version"],
            escalation_state=row["escalation_state"],
            duplicate=duplicate,
        )

    def ingest(self, event: ConversationEvent, decision: EvaluationDecision) -> IngestionResponse:
        digest = self._payload_hash(event)
        now = datetime.now(timezone.utc).isoformat()
        with self._session() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT * FROM audit_events WHERE event_id = ?", (event.event_id,)).fetchone()
            if existing:
                if existing["payload_hash"] != digest:
                    raise IdempotencyConflict(event.event_id)
                return self._response(existing, duplicate=True)
            db.execute(
                """INSERT INTO audit_events
                (event_id, payload_hash, conversation_id, occurred_at, audited_at, action,
                 violations_json, signals_json, rationale_json, evidence_json, ruleset_version, escalation_state)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    event.event_id,
                    digest,
                    event.conversation_id,
                    event.occurred_at.isoformat(),
                    now,
                    decision.action,
                    json.dumps(decision.violations),
                    json.dumps(decision.signals),
                    json.dumps(decision.rationale),
                    json.dumps([item.model_dump() for item in decision.evidence]),
                    decision.ruleset_version,
                    decision.escalation_state,
                ),
            )
            row = db.execute("SELECT * FROM audit_events WHERE event_id = ?", (event.event_id,)).fetchone()
            return self._response(row)

    def get(self, event_id: str) -> AuditRecord | None:
        with self._session() as db:
            row = db.execute("SELECT * FROM audit_events WHERE event_id = ?", (event_id,)).fetchone()
        if row is None:
            return None
        return AuditRecord(**self._response(row).model_dump(), occurred_at=row["occurred_at"], audited_at=row["audited_at"])

    def list(
        self,
        *,
        action: Literal["allow", "review", "block"] | None,
        conversation_id: str | None,
        limit: int,
        offset: int,
    ) -> list[AuditRecord]:
        clauses: list[str] = []
        values: list[object] = []
        if action is not None:
            clauses.append("action = ?")
            values.append(action)
        if conversation_id is not None:
            clauses.append("conversation_id = ?")
            values.append(conversation_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._session() as db:
            rows = db.execute(
                f"SELECT * FROM audit_events {where} ORDER BY audited_at DESC LIMIT ? OFFSET ?",
                (*values, limit, offset),
            ).fetchall()
        return [
            AuditRecord(**self._response(row).model_dump(), occurred_at=row["occurred_at"], audited_at=row["audited_at"])
            for row in rows
        ]

    def count(self) -> int:
        with self._session() as db:
            return db.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0]
