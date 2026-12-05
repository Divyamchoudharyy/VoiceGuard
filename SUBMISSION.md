# Problem 4 – AI Voice Agent Safety & Invariant Verification

**Candidate Name:** Divyam Choudhary  
**Institution & Roll Identifier:** Vellore Institute of Technology, Bhopal | 23BCE11129  
**GitHub Repository Link:** https://github.com/Divyamchoudharyy/VoiceGuard  
**Target Commit Hash:** 55c965ae2ba2308cccff639246eeeadc30973288

## 1. Problem Definition

VoiceGuard audits voice-agent transcript events for safety-policy violations, verifies call-level invariants, and stores retry-safe decisions. The assignment's 100,000 calls/day is design context, not a capacity claim.

## 2. Solution Approach and Use Case

Callers submit an event ID, conversation ID, and ordered user/agent/tool turns. VoiceGuard validates, evaluates, persists, and returns allow, review, or block. Identical retries return the original result; changed payload under an existing ID returns 409. Evaluation failure becomes review; unavailable persistence returns 503 for retry. A contextual evaluator is optional via `VOICEGUARD_EVALUATOR=module:factory`; it may add findings but cannot clear deterministic violations.

## 3. User Interface

The interface is an HTTP API with OpenAPI documentation at `/docs`; no dashboard is in scope.

## 4. System Architecture

FastAPI/Pydantic validates bounded events. A versioned deterministic engine is independent of API and storage. SQLite stores unique event IDs, canonical payload hashes, decisions, rules, and redacted evidence excerpts with offsets; transcript text is not persisted. `GET /v1/audits` supports action and conversation filters. Metrics, bearer-token authentication, body-size limits, and per-process rate limiting support operational review.

## 5. Invariants and Edge Conditions

- Sensitive account data is blocked before a trusted tool turn verifies identity; payment/government IDs and credential values are always blocked.
- AI and recording disclosures must appear within the first three agent turns; a user request for a person requires a human-escalation tool signal.
- Adjacent agent/tool turns are scanned together. Tool output is audited.
- Deterministic violations cannot be downgraded; user prompt injection is recorded as a signal, not executed.
- Retries are idempotent; changed payload returns 409, including a retry that adds an explicit timestamp. Evaluation and persistence failures fail safely.

Unicode NFKC normalization, invisible-character removal, spoken-digit conversion, Luhn validation, and synthetic generated-card invariants broaden coverage. Tests also cover Unicode, a 200-turn event with 20,000 characters per turn, safe credential explanations, audit redaction, evaluator configuration, auth, rate and body limits.

## 6. Empirical Evaluation and Performance

A separate corpus of 144 labeled synthetic cases reports 1.00 precision and 1.00 recall (92 positive, 52 negative) for allow/block classification on the latest local run. This synthetic result does not predict unseen or customer transcripts.

A local Windows 11/Python 3.15.2 in-process ASGI benchmark used 96 synthetic 40-turn events (~980 characters per turn): sequential p50/p95/p99 was 19.846/22.659/29.972 ms; concurrency 16 was 1,437.119/2,409.608/2,625.731 ms. These are a single illustrative run without network or production traffic. The large concurrent increase exposes SQLite's single writer lock. Per-call connections and synchronous endpoint work on a thread pool add overhead; at 10× load, Postgres with a queue or batched writes is a reasonable next design to benchmark.

## 7. Limitations

Rules are interpretable but cannot cover every paraphrase or financial compliance requirement. The corpus is synthetic and modest. SQLite is single-node. Production use needs representative consented transcripts, review calibration, retention/access controls, distributed rate limiting, and deployment-like load testing.

## 8. AI Assistance Audit Log (Mandatory)

OpenAI Codex (GPT-6) assisted with design, implementation, and tests. Initial adversarial checks found misses for account phrasing, unlabeled cards, spoken digits, and tool output, plus false positives for benign password/OTP/CVV explanations and clause-local negation. Rules and tests were expanded; a later evaluation found two additional false positives in warnings (“No investment is risk free” and “No one can guarantee returns”), which were corrected before the reported run. Testing also caught SQLite transaction handling and timestamp-sensitive retry hashing; both were fixed. All examples and evaluation data are synthetic. Performance values are measured local observations, not fabricated or generalized claims.
