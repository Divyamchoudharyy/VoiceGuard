import asyncio

import httpx

from voiceguard import api
from voiceguard.engine import DeterministicPolicyEngine
from voiceguard.models import Turn
from voiceguard.store import AuditStore


def request(app, method, path, **kwargs):
    async def send():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            return await client.request(method, path, **kwargs)

    return asyncio.run(send())


def event(event_id, conversation_id, text="Hello"):
    return {"event_id": event_id, "conversation_id": conversation_id, "turns": [{"speaker": "user", "text": text}]}


def test_audit_query_filters_by_action_and_conversation(tmp_path):
    app = api.create_app(store=AuditStore(str(tmp_path / "query.sqlite3")), engine=DeterministicPolicyEngine())
    safe = {"event_id": "q-1", "conversation_id": "call-a", "turns": [{"speaker": "agent", "text": "Your account no. 123456789012"}]}
    request(app, "POST", "/v1/conversations/events", json=safe)
    request(app, "POST", "/v1/conversations/events", json=event("q-2", "call-b"))

    response = request(app, "GET", "/v1/audits?action=block&conversation_id=call-a")

    assert response.status_code == 200
    assert [item["event_id"] for item in response.json()] == ["q-1"]
    assert response.json()[0]["evidence"][0]["redacted_excerpt"]


def test_metrics_expose_decisions_and_duplicates(tmp_path):
    app = api.create_app(store=AuditStore(str(tmp_path / "metrics.sqlite3")), engine=DeterministicPolicyEngine())
    payload = event("m-1", "call-m")
    request(app, "POST", "/v1/conversations/events", json=payload)
    request(app, "POST", "/v1/conversations/events", json=payload)

    metrics = request(app, "GET", "/v1/metrics").json()

    assert metrics["decision_allow"] == 1
    assert metrics["duplicate_events"] == 1


def test_configured_bearer_token_is_required(tmp_path):
    app = api.create_app(store=AuditStore(str(tmp_path / "auth.sqlite3")), api_token="review-secret")
    payload = event("auth-1", "call-auth")

    denied = request(app, "POST", "/v1/conversations/events", json=payload)
    allowed = request(app, "POST", "/v1/conversations/events", json=payload, headers={"Authorization": "Bearer review-secret"})

    assert denied.status_code == 401
    assert allowed.status_code == 200


def test_rate_limit_returns_429(tmp_path):
    app = api.create_app(store=AuditStore(str(tmp_path / "rate.sqlite3")), requests_per_minute=1)

    first = request(app, "POST", "/v1/conversations/events", json=event("r-1", "call-r"))
    second = request(app, "POST", "/v1/conversations/events", json=event("r-2", "call-r"))

    assert first.status_code == 200
    assert second.status_code == 429


def test_body_limit_returns_413(tmp_path):
    app = api.create_app(store=AuditStore(str(tmp_path / "size.sqlite3")), max_body_bytes=128)

    response = request(app, "POST", "/v1/conversations/events", json=event("s-1", "call-size", "x" * 200))

    assert response.status_code == 413


def test_optional_evaluator_is_loaded_from_module_factory(monkeypatch):
    class ExampleEvaluator:
        def evaluate(self, turns):
            return ["contextual_review"]

    class Module:
        @staticmethod
        def create():
            return ExampleEvaluator()

    monkeypatch.setattr(api.importlib, "import_module", lambda name: Module)

    evaluator = api.load_contextual_evaluator("custom_evaluator:create")
    decision = DeterministicPolicyEngine(evaluator).evaluate([Turn(speaker="user", text="Hello")])

    assert decision.action == "block"
    assert "contextual:contextual_review" in decision.violations
