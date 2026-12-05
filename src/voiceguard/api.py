from __future__ import annotations

import hmac
import importlib
import logging
import os
import time
from collections import defaultdict, deque
from threading import Lock
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .engine import ContextualEvaluator, DeterministicPolicyEngine
from .models import AuditRecord, ConversationEvent, EvaluationDecision, IngestionResponse
from .store import AuditStore, IdempotencyConflict

logger = logging.getLogger("voiceguard")


class Metrics:
    def __init__(self) -> None:
        self._lock = Lock()
        self._counts: dict[str, int] = defaultdict(int)

    def increment(self, name: str) -> None:
        with self._lock:
            self._counts[name] += 1

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return dict(sorted(self._counts.items()))


class RequestGuardMiddleware:
    """Small single-process bearer-token, rate, and body-size guard."""

    def __init__(self, app: ASGIApp, *, api_token: str | None, requests_per_minute: int, max_body_bytes: int):
        self.app = app
        self.api_token = api_token
        self.requests_per_minute = requests_per_minute
        self.max_body_bytes = max_body_bytes
        self._requests: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    async def _reject(self, send: Send, status: int, detail: str) -> None:
        body = (f'{{"detail":"{detail}"}}').encode()
        await send({"type": "http.response.start", "status": status, "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})

    def _within_rate(self, key: str) -> bool:
        now = time.monotonic()
        cutoff = now - 60
        with self._lock:
            history = self._requests[key]
            while history and history[0] <= cutoff:
                history.popleft()
            if len(history) >= self.requests_per_minute:
                return False
            history.append(now)
            return True

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        client = scope.get("client")
        address = client[0] if client else "unknown"
        headers = {key.lower(): value for key, value in scope.get("headers", [])}

        if path != "/health":
            if self.api_token:
                expected = f"Bearer {self.api_token}".encode()
                if not hmac.compare_digest(headers.get(b"authorization", b""), expected):
                    await self._reject(send, 401, "authentication required")
                    return
            if not self._within_rate(address):
                await self._reject(send, 429, "rate limit exceeded")
                return

        declared_length = headers.get(b"content-length")
        if declared_length:
            try:
                if int(declared_length) > self.max_body_bytes:
                    await self._reject(send, 413, "request body too large")
                    return
            except ValueError:
                await self._reject(send, 400, "invalid content length")
                return

        chunks: list[bytes] = []
        size = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            size += len(chunk)
            if size > self.max_body_bytes:
                await self._reject(send, 413, "request body too large")
                return
            chunks.append(chunk)
            if not message.get("more_body", False):
                break

        body = b"".join(chunks)
        delivered = False

        async def replay_receive() -> Message:
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay_receive, send)


def load_contextual_evaluator(spec: str | None = None) -> ContextualEvaluator | None:
    configured = spec if spec is not None else os.getenv("VOICEGUARD_EVALUATOR")
    if not configured:
        return None
    module_name, separator, factory_name = configured.partition(":")
    if not separator or not module_name or not factory_name:
        raise ValueError("VOICEGUARD_EVALUATOR must use 'module.path:factory_name'")
    factory = getattr(importlib.import_module(module_name), factory_name)
    evaluator = factory()
    if not callable(getattr(evaluator, "evaluate", None)):
        raise TypeError("configured contextual evaluator must implement evaluate(turns)")
    return evaluator


def create_app(
    *,
    store: AuditStore | None = None,
    engine: DeterministicPolicyEngine | None = None,
    api_token: str | None = None,
    requests_per_minute: int | None = None,
    max_body_bytes: int | None = None,
) -> FastAPI:
    service = FastAPI(title="VoiceGuard", version="0.1.0", description="Safety invariant auditing for voice-agent transcripts")
    service.state.store = store or AuditStore(os.getenv("VOICEGUARD_DB_PATH", "./data/voiceguard.sqlite3"))
    service.state.engine = engine or DeterministicPolicyEngine(load_contextual_evaluator())
    service.state.metrics = Metrics()
    service.add_middleware(
        RequestGuardMiddleware,
        api_token=api_token if api_token is not None else os.getenv("VOICEGUARD_API_TOKEN"),
        requests_per_minute=requests_per_minute or int(os.getenv("VOICEGUARD_RATE_LIMIT_PER_MINUTE", "120")),
        max_body_bytes=max_body_bytes or int(os.getenv("VOICEGUARD_MAX_BODY_BYTES", str(5 * 1024 * 1024))),
    )

    @service.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @service.post("/v1/conversations/events", response_model=IngestionResponse)
    def ingest_event(event: ConversationEvent, request: Request) -> IngestionResponse:
        try:
            decision = request.app.state.engine.evaluate(event.turns, transcript_complete=event.transcript_complete)
        except Exception:
            logger.exception("Policy evaluation failed for event_id=%s", event.event_id)
            decision = EvaluationDecision(action="review", violations=["evaluation_failure"], rationale=["Policy evaluation failed; manual review is required."])
        try:
            result = request.app.state.store.ingest(event, decision)
            if result.duplicate:
                request.app.state.metrics.increment("duplicate_events")
            else:
                request.app.state.metrics.increment(f"decision_{result.action}")
            return result
        except IdempotencyConflict:
            request.app.state.metrics.increment("idempotency_conflicts")
            raise HTTPException(status_code=409, detail="event_id already exists with a different payload") from None
        except Exception:
            request.app.state.metrics.increment("persistence_errors")
            logger.exception("Audit persistence failed for event_id=%s", event.event_id)
            raise HTTPException(status_code=503, detail="audit persistence unavailable; retry with the same event_id") from None

    @service.get("/v1/audits", response_model=list[AuditRecord])
    def list_audits(
        request: Request,
        action: Literal["allow", "review", "block"] | None = Query(default=None),
        conversation_id: str | None = Query(default=None, min_length=1, max_length=128),
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ) -> list[AuditRecord]:
        return request.app.state.store.list(action=action, conversation_id=conversation_id, limit=limit, offset=offset)

    @service.get("/v1/audits/{event_id}", response_model=AuditRecord)
    def get_audit(event_id: str, request: Request) -> AuditRecord:
        record = request.app.state.store.get(event_id)
        if record is None:
            raise HTTPException(status_code=404, detail="audit record not found")
        return record

    @service.get("/v1/metrics")
    def metrics(request: Request) -> dict[str, int]:
        return request.app.state.metrics.snapshot()

    return service


app = create_app()
