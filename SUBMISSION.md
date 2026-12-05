# Problem 4 – AI Voice Agent Safety & Invariant Verification

**Candidate Name:** Divyam Choudhary  
**Institution & Roll Identifier:** Vellore Institute of Technology, Bhopal | 23BCE11129  
**GitHub Repository Link:** https://github.com/Divyamchoudharyy/VoiceGuard  
**Target Commit Hash:** See the delivery summary for the exact local snapshot SHA; it has not been pushed.

## 1. Problem Definition

VoiceGuard audits voice-agent transcript events for safety violations and call-level invariants, then stores retry-safe decisions. The challenge's 100,000 calls/day is design context, not a demonstrated capacity.

## 2. Solution Approach and Use Case

An authenticated upstream submits an event ID, conversation ID, ordered user/agent/tool turns, and completeness status. VoiceGuard normalizes and evaluates the snapshot, then returns allow, review, or block with redacted evidence. Identical retries return the stored result; changed payloads under an existing ID return 409. Evaluation failure returns review; persistence failure returns 503 for retry.

## 3. User Interface

The interface is an HTTP API with OpenAPI documentation at `/docs`; no dashboard is in scope.

## 4. System Architecture

FastAPI/Pydantic validates bounded events. A versioned deterministic engine checks sensitive data, financial claims, disclosures, verification, and escalation. SQLite stores event IDs, canonical payload hashes, decisions, and redacted evidence; transcript text is not persisted. An optional contextual evaluator can add findings but cannot clear deterministic findings.

## 5. Invariants, Concurrency, and Edge Conditions

- Sensitive account data is blocked before trusted verification; payment, government identifiers, and credential values are blocked. Adjacent agent/tool outputs are scanned together. Evidence offsets are Unicode code-point offsets in normalized joined output, not original text offsets.
- Escalation moves through `NORMAL`, `HUMAN_REQUESTED`, `TRANSFER_PENDING`, `TRANSFERRED`, and `TRANSFER_FAILED`. Only an explicit successful tool signal confirms transfer; `initiated` means pending. Pending/failed transfers require review, and agent continuation after a request or unresolved, failed, or completed transfer is blocked. Tool-role provenance must be trusted by the integration; older audit records without this field remain unknown.
- Deterministic findings cannot be downgraded. Request retries are idempotent under SQLite's unique event ID and transaction. Eight concurrent identical API retries produce one row; conflicting concurrent payloads return 409 for the losing payload.
- Evidence excerpts mask multiple identifiers. Unicode normalization, split turns, tool output, credential patterns, and sensitive exception text in logs/responses are covered by tests.

Rate limiting and metrics are process-local. Multi-worker deployment would need shared rate-limit state and shared persistence; these are not claimed or implemented here.

## 6. Empirical Evaluation and Performance

The standard synthetic corpus reports 147 cases (95 block, 52 allow), 1.000 precision and recall; adversarial synthetic reports 9 cases (7 block, 2 allow), also 1.000; held-out reports 6 cases and 0.667 precision/recall. Held-out results were not used to tune rules: `hold-003` misses an `acct_id` tool value, and `hold-006` falsely flags “no guaranteed return.” Standard per-rule precision/recall is 1.000/1.000 for sensitive data disclosure, pre-verification disclosure, financial promises, required AI/recording disclosures, and missing human escalation. Adversarial sensitive-data and tool-output rules also report 1.000/1.000. All corpora are small and synthetic; these scores do not estimate customer-call safety.

The standard generator adds AI/recording disclosures to 27 benign snippets. It labels this transformation and reports augmented and untransformed subsets separately.

A local Windows 11/Python 3.15.2 benchmark (12 logical CPUs) ran three repetitions of 96 synthetic 40-turn events per mode after eight warm-up events per run, using in-process ASGI and a fresh SQLite file per repetition. Nearest-rank p50/p95/p99 was 18.505/22.655/29.353 ms sequentially and 62.900/1,527.733/2,092.519 ms at concurrency 16; measured throughput was 52.12 and 46.54 events/s. These are local observations, not production or capacity claims. PostgreSQL comparison was unavailable because the Docker engine and a local PostgreSQL driver/server were unavailable.

## 7. Trade-Offs and Limits

SQLite keeps setup reproducible but showed substantial concurrent write contention. Ingestion stays synchronous so the caller receives a durable decision or retryable error; no asynchronous delivery guarantee is claimed. Rules are transparent but incomplete, the evaluation data is synthetic, and deployment-scale behavior remains unmeasured.

## 8. AI Assistance Audit Log

OpenAI Codex assisted with design, implementation, and tests. Review-driven tests exposed missing CVV/security-code variants, multiple-identifier evidence leakage, cross-role split identifiers, and a benchmark that submitted more concurrent work than its stated limit. Rules and measurement code were corrected; the held-out misses above remain documented and untuned.
