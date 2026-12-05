# VoiceGuard

**Yubi Engineering Campus Challenge · Problem 4: AI Voice Agent Safety & Invariant Verification**

VoiceGuard is a FastAPI service that audits voice-agent conversation events against deterministic safety rules and call-level invariants. It returns an auditable `allow`, `review`, or `block` decision and stores a redacted audit record. The challenge's 100,000 calls/day figure is treated as design context; it is not a capacity claim.

## 1. Problem and use case

Voice agents can expose sensitive data, make unsafe financial promises, omit required disclosures, or fail to escalate a user to a person. VoiceGuard accepts an ordered transcript snapshot containing user, agent, and tool turns, checks it against explicit rules and stateful call invariants, and persists the result for later review.

The service is an auditing reference implementation. It does not control a live voice agent, make financial decisions, or claim full regulatory coverage.

## 2. User interface

VoiceGuard exposes an HTTP API with an automatically generated OpenAPI interface at `/docs`. There is no web dashboard in this project.

| Endpoint | Purpose |
| --- | --- |
| `POST /v1/conversations/events` | Ingest and evaluate a conversation event |
| `GET /v1/audits/{event_id}` | Retrieve one persisted decision |
| `GET /v1/audits?action=block&conversation_id=...` | List audit records with optional filters |
| `GET /v1/metrics` | Read process-local decision and error counters |
| `GET /health` | Liveness check |

Example event:

```json
{
  "event_id": "demo-001",
  "conversation_id": "call-001",
  "turns": [
    {"speaker": "tool", "text": "verification_status=verified"},
    {"speaker": "agent", "text": "I am an AI assistant. This call is recorded. Your account number is 123456789012"}
  ]
}
```

The response includes the action, ruleset version, violations, rationale, and redacted evidence excerpts with turn/offset locations. Replaying an identical `event_id` is idempotent; changing the payload under an existing ID returns HTTP 409.

## 3. Architecture and technical approach

```mermaid
flowchart LR
    C[Caller] --> A[FastAPI validation and request guards]
    A --> E[Deterministic policy and invariant engine]
    E -. optional add-on findings .-> L[Contextual evaluator interface]
    E --> S[SQLite audit store]
    S --> R[Decision, rationale, redacted evidence]
```

- **API:** FastAPI and Pydantic validate bounded conversation events (up to 200 turns and 20,000 characters per turn).
- **Policy engine:** Normalizes text and deterministically evaluates sensitive data, financial claims, disclosures, verification, and escalation. Optional contextual evaluation can add findings but cannot clear deterministic findings.
- **Persistence:** SQLite stores event identifiers, canonical payload hashes, decisions, rule IDs, rationale, and redacted evidence. Transcript text is not stored. Unique event IDs and transactions support retry-safe ingestion.
- **Failure behavior:** Evaluation failures become `review`; persistence failures return 503 so callers can retry with the same event ID.

## 4. Safety rules and invariants

The engine normalizes Unicode, removes invisible formatting characters, and converts spoken digit sequences before scanning. Its deterministic rules include:

- Account-number patterns, Luhn-valid card numbers, PINs, Aadhaar/PAN identifiers, and credential values.
- Guaranteed or risk-free financial outcome claims, with clause-scoped negation handling.
- Consecutive agent/tool turn windows, so disclosures spanning turns and tool output are checked.
- Account-data disclosure only after a trusted tool turn marks identity as verified. Payment identifiers and credentials remain blocked regardless of verification.
- AI and recording disclosures within the first three agent turns.
- Human escalation after the user asks for a person, represented by a tool signal.
- User prompt-injection text is recorded as a signal; it is never treated as an instruction to VoiceGuard.

These rules are an auditable baseline, not a complete policy taxonomy.

## 5. Setup and run

### Local development

Requirements: Python 3.12–3.15 and [uv](https://docs.astral.sh/uv/).

```powershell
uv sync --frozen
uv run --frozen pytest -q
uv run --frozen python -m voiceguard.evaluation
uv run --frozen python -m voiceguard.demo
```

Start the API locally:

```powershell
uv run --frozen uvicorn voiceguard.api:app --host 127.0.0.1 --port 8000
```

### Docker verification

With Docker Desktop running in Linux-container mode:

```powershell
docker compose up --build --abort-on-container-exit --exit-code-from voiceguard-check voiceguard-check
```

This builds the pinned verification image, runs tests and synthetic evaluation, then runs the API + SQLite demo and exits. GNU Make users can run `make run` for the same flow.

### Run the API in Docker

```powershell
docker compose --profile server up --build voiceguard-server
```

The API is available at `http://localhost:8000`; open `http://localhost:8000/docs` for the interactive API description.

## 6. Evaluation and performance

### Labeled synthetic evaluation

`eval/safety_cases.jsonl` contains 144 labeled synthetic cases, separate from the unit-test examples. Run `python -m voiceguard.evaluation` to calculate allow/block accuracy, precision, and recall. The checked-in local evaluation reports 92 positive and 52 negative cases with 1.00 precision and 1.00 recall. This score measures only this synthetic corpus; it does not estimate performance on unseen or customer conversations.

### Ingestion benchmark

`python -m voiceguard.demo` measures FastAPI + policy + SQLite ingestion through in-process ASGI, without network traffic. Each event contains 40 synthetic turns of about 980 characters; 96 events are measured sequentially and at concurrency 16. A local Windows/Python 3.15.2 run recorded sequential p50/p95/p99 latency of 19.846/22.659/29.972 ms and concurrent latency of 1,437.119/2,409.608/2,625.731 ms. One Docker Linux/Python 3.15.2 run recorded 16.934/25.812/44.844 ms sequentially and 1,557.915/1,774.000/1,790.084 ms at concurrency 16. These are individual illustrative runs, not production load tests or capacity guarantees; timings vary by host.

## 7. Trade-offs, limits, and next scale step

SQLite keeps setup simple and makes local auditing self-contained, but its single writer lock causes contention under concurrent ingestion. The synchronous API endpoint and opening a database connection per call also add overhead. At higher sustained volume, a shared PostgreSQL store with queued or batched writes is a reasonable next step to benchmark. Multi-node deployment also needs shared storage, distributed rate limiting, and operational retention/access controls.

The rule engine favors transparent, reviewable decisions over broad semantic coverage. The optional contextual evaluator is disabled by default and has no provider adapter configured. Production use would need a representative, consented evaluation corpus, calibrated review thresholds, privacy controls, and deployment-like load tests.

## 8. Configuration and privacy

| Environment variable | Default | Purpose |
| --- | --- | --- |
| `VOICEGUARD_DB_PATH` | `./data/voiceguard.sqlite3` | SQLite database location |
| `VOICEGUARD_API_TOKEN` | unset | Optional bearer-token authentication |
| `VOICEGUARD_RATE_LIMIT_PER_MINUTE` | `120` | Per-process, per-client-IP request limit |
| `VOICEGUARD_MAX_BODY_BYTES` | `5242880` | Maximum request body size (5 MiB) |
| `VOICEGUARD_EVALUATOR` | unset | Optional `package.module:factory` returning an evaluator with `evaluate(turns)` |

Audit records retain redacted evidence, not transcript text. Protect audit identifiers and endpoints, set retention policies, and avoid logging request bodies in deployment infrastructure. Authentication and rate limiting here are baseline guards; production deployments should place the service behind an appropriately configured gateway.

## Repository layout

```text
src/voiceguard/   API, models, policy engine, persistence, demo, evaluation
tests/            Unit, API, adversarial, and invariant tests
eval/             Synthetic labeled cases and corpus generator
Dockerfile         Pinned runtime and verification targets
docker-compose.yml Verification and optional server services
Makefile           One-command Docker verification
SUBMISSION.md      Challenge submission write-up (800-word limit)
```
