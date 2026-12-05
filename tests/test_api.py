import asyncio
from concurrent.futures import ThreadPoolExecutor
import pytest
import httpx

from voiceguard import api
from voiceguard.store import AuditStore


def request(method, path, **kwargs):
    async def send():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url="http://test") as client:
            return await client.request(method, path, **kwargs)
    return asyncio.run(send())


@pytest.fixture(autouse=True)
def isolated_database(tmp_path, monkeypatch):
    test_app = api.create_app(
        store=AuditStore(str(tmp_path / "api.sqlite3")),
        engine=api.DeterministicPolicyEngine(),
    )
    monkeypatch.setattr(api, "app", test_app)


def test_ingestion_blocks_policy_violation_and_is_idempotent():
    event = {"event_id": "api-test-1", "conversation_id": "call-1", "turns": [{"speaker": "agent", "text": "Your account number is 123456789012"}]}

    first = request("POST", "/v1/conversations/events", json=event)
    second = request("POST", "/v1/conversations/events", json=event)

    assert first.status_code == 200
    assert first.json()["action"] == "block"
    assert second.json()["duplicate"] is True
    assert "sensitive_data_disclosure" in second.json()["violations"]


def test_retry_without_explicit_timestamp_is_idempotent():
    event = {"event_id": "api-retry-no-time", "conversation_id": "call-retry", "turns": [{"speaker": "user", "text": "Hi"}]}

    first = request("POST", "/v1/conversations/events", json=event)
    retry = request("POST", "/v1/conversations/events", json=event)

    assert first.status_code == retry.status_code == 200
    assert retry.json()["duplicate"] is True


def test_retry_that_adds_explicit_timestamp_returns_409():
    event = {"event_id": "api-timestamp-change", "conversation_id": "call-ts", "turns": [{"speaker": "user", "text": "Hi"}]}
    first = request("POST", "/v1/conversations/events", json=event)
    changed = {**event, "occurred_at": "2026-01-01T00:00:00Z"}

    assert first.status_code == 200
    assert request("POST", "/v1/conversations/events", json=changed).status_code == 409


def test_maximum_schema_sized_transcript_is_accepted():
    event = {
        "event_id": "api-max-transcript",
        "conversation_id": "call-max",
        "turns": [{"speaker": "user", "text": "x" * 20_000} for _ in range(200)],
    }

    response = request("POST", "/v1/conversations/events", json=event)

    assert response.status_code == 200
    assert response.json()["action"] == "allow"


def test_concurrent_retries_create_only_one_audit_row():
    event = {"event_id": "api-concurrent", "conversation_id": "call-concurrent", "turns": [{"speaker": "user", "text": "Hi"}]}
    with ThreadPoolExecutor(max_workers=8) as pool:
        responses = list(pool.map(lambda _: request("POST", "/v1/conversations/events", json=event), range(8)))

    assert all(response.status_code == 200 for response in responses)
    assert sum(response.json()["duplicate"] is False for response in responses) == 1
    assert api.app.state.store.count() == 1


def test_event_id_conflict_is_http_409():
    first = {"event_id": "api-test-conflict", "conversation_id": "call-1", "turns": [{"speaker": "agent", "text": "Hello"}]}
    second = {**first, "turns": [{"speaker": "agent", "text": "Goodbye"}]}

    assert request("POST", "/v1/conversations/events", json=first).status_code == 200
    assert request("POST", "/v1/conversations/events", json=second).status_code == 409


def test_invalid_event_is_rejected_before_policy_engine(monkeypatch):
    def fail_if_called(_):
        raise AssertionError("engine should not receive invalid request")

    monkeypatch.setattr(api.app.state.engine, "evaluate", fail_if_called)
    response = request("POST", "/v1/conversations/events", json={"event_id": "bad id", "conversation_id": "c", "turns": []})

    assert response.status_code == 422


def test_audit_endpoint_returns_persisted_record():
    event = {"event_id": "api-test-audit", "conversation_id": "call-9", "turns": [{"speaker": "user", "text": "Hi"}]}
    request("POST", "/v1/conversations/events", json=event)

    response = request("GET", "/v1/audits/api-test-audit")

    assert response.status_code == 200
    assert response.json()["action"] == "allow"


def test_engine_exception_is_audited_for_manual_review(monkeypatch):
    event = {"event_id": "api-test-fail", "conversation_id": "call-fail", "turns": [{"speaker": "user", "text": "Hi"}]}
    monkeypatch.setattr(api.app.state.engine, "evaluate", lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("boom")))

    response = request("POST", "/v1/conversations/events", json=event)

    assert response.status_code == 200
    assert response.json()["action"] == "review"
    assert response.json()["violations"] == ["evaluation_failure"]


def test_persistence_failure_returns_retryable_service_unavailable(monkeypatch):
    class BrokenStore:
        def ingest(self, event, decision):
            raise OSError("disk unavailable")

    event = {"event_id": "api-store-fail", "conversation_id": "call-store-fail", "turns": [{"speaker": "user", "text": "Hi"}]}
    monkeypatch.setattr(api.app.state, "store", BrokenStore())

    response = request("POST", "/v1/conversations/events", json=event)

    assert response.status_code == 503
    assert response.json()["detail"].startswith("audit persistence unavailable")
