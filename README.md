# VoiceGuard

VoiceGuard is a FastAPI service for auditing AI voice-agent transcripts against explicit safety rules. It targets Yubi Engineering Campus Challenge Problem 4. The challenge's 100,000 calls/day is design context, not a demonstrated capacity claim.

## Run

On Linux with Docker and GNU Make:

```sh
make run
```

This builds the pinned `verify` image, runs the test suite and synthetic evaluation, runs API+SQLite demo scenarios and latency samples, then exits. Docker Compose's default service also runs this verification flow:

```sh
docker compose up --build
```

To run the server instead:

```sh
docker compose --profile server up --build voiceguard-server
```

The server listens at `http://localhost:8000`; `/docs` provides the OpenAPI UI. Local development uses Python 3.12–3.15 and `uv sync --frozen`; then run `uv run pytest -q`, `uv run python -m voiceguard.evaluation`, or `uv run python -m voiceguard.demo`.

## API

`POST /v1/conversations/events` accepts a bounded, ordered transcript snapshot with an event ID, conversation ID, and user, agent, or tool turns. It returns `allow`, `review`, or `block`, rule IDs, redacted evidence excerpts and normalized offsets. Replaying an identical event is idempotent; reusing its ID with changed payload returns 409. `GET /v1/audits?action=block&conversation_id=...` lists results; `GET /v1/audits/{event_id}` retrieves one; `GET /v1/metrics` reports in-process counters.

Set `VOICEGUARD_API_TOKEN` to require a bearer token. `VOICEGUARD_RATE_LIMIT_PER_MINUTE` (default 120) applies a per-process, per-client-IP limit; `VOICEGUARD_MAX_BODY_BYTES` (default 5 MiB) caps request bodies. These are baseline guards, not a replacement for an authenticated gateway or distributed rate limiter.

## Policy and architecture

The deterministic engine normalizes Unicode and spoken digits; detects labeled account numbers, Luhn-valid cards, PINs, Aadhaar/PAN identifiers, exposed credential values, and guaranteed financial outcomes; and scans adjacent agent/tool turns. Tool turns can establish identity verification and human escalation. It checks that AI and recording disclosures arrive within the first three agent turns. Account disclosure before a trusted verification tool turn blocks. Deterministic findings cannot be cleared by an evaluator.

SQLite stores decisions and redacted evidence, not transcript text. A unique event key and canonical payload hash provide idempotency. On evaluation failure the service records a review decision; if persistence fails it returns 503 so the caller can retry. The API supports a contextual evaluator through `VOICEGUARD_EVALUATOR=package.module:factory`; the factory returns an object with `evaluate(turns)`. The optional component may add findings, is disabled by default, and needs no key for basic operation. Evaluator errors fail to review.

## Synthetic evaluation and limits

`eval/safety_cases.jsonl` is a separately stored, labeled corpus of 144 deterministic synthetic cases; `python -m voiceguard.evaluation` reports precision, recall, and accuracy for allow/block classification. The latest local run scored 1.00 precision and 1.00 recall (92 positive, 52 negative cases). These figures describe this synthetic set only and do not estimate performance on unseen or customer transcripts. The rules are a transparent baseline, not a complete financial compliance taxonomy.

The demo measures FastAPI + policy + SQLite ingestion in-process through ASGI using synthetic 40-turn calls (~980 characters per turn), sequentially and at concurrency 16. A local Windows/Python 3.15.2 run produced sequential p50/p95/p99 of 19.846/22.659/29.972 ms and concurrent p50/p95/p99 of 1,437.119/2,409.608/2,625.731 ms. This is a single illustrative run: no network, representative production traffic, or capacity guarantee. SQLite's single writer lock is the demonstrated contention point; opening a connection per call and synchronous endpoint work on a thread pool add overhead. For higher throughput, use Postgres with a queue or batched writes, then benchmark on deployment-like hardware.

The audit excludes transcript text, but deployments should protect identifiers and audit access, configure retention, and avoid logging request bodies. Multi-node use needs shared storage and distributed authentication/rate limiting.
