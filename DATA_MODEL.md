# InsuraLife V5 — Data Model & Persistence Architecture

InsuraLife persists all state in SQLite (`WAL` mode + `PRAGMA foreign_keys = ON`) managed via incremental idempotent migrations (`schema_migrations` versions `1` through `4`) in [db.py](file:///backend/db.py).

## Core Tables & Invariants

| Table | Migration | Purpose | Key Invariants |
|---|---|---|---|
| `users` | Base + v1 | Customer & partner accounts, PBKDF2-HMAC-SHA256 salted password hashes, PHI consent | Strict tenant scoping (`user_id`); real customer registration sets `is_demo=0` |
| `customer_profiles` | v3 | Personal details, demographics, budget, insurance intent, onboarding state | Initialized cleanly on registration; never auto-creates a fake policy |
| `documents` | Base | Uploaded report metadata, private disk path, immutable JSON verification & extracted fields | Raw uploaded bytes stored outside public webroot (`private_uploads/`); reanalyzable via `POST /api/reports/{id}/reanalyze` |
| `extracted_field_corrections` | v3 | Customer-reported extraction issue notes | Append-only; never mutates original extracted document evidence |
| `evidence_reviews` | v2 | Investigator queue for `INVALID_DOCUMENT`, `UNVERIFIABLE`, or `SUSPICIOUS` uploads | Separates manual review outcomes from automated extraction |
| `risks` | Base + v1 | Immutable original baseline (`is_baseline=1`) + subsequent verified longitudinal risk snapshots | **Hard gate:** ONLY `SOURCE_VERIFIED` reports insert rows here; provisional open-world insights are computed dynamically and NEVER inserted into `risks` |
| `decisions` | Base | Nonbinding explainable coverage adequacy recommendations | Never modifies `policies` automatically |
| `policy_terms` | v2 | Versioned product catalogue (`CARE_BASIC_V1` .. `CARE_MAX_V1`) | Includes deductible, co-pay, waiting period, exclusions, sublimits |
| `policies` | v2 | Versioned policy records (`version`, `status`: `ACTIVE` / `SUPERSEDED`) | Preserves inception date (`starts_on`) across upgrades; new customers start with 0 rows (`NO_POLICY`) |
| `policy_link_requests` | v4 | Customer-submitted existing policy link requests | Always recorded as `PENDING_PROVIDER_VERIFICATION`; never falsely creates an `ACTIVE` policy row |
| `insurance_applications` | v2 | Full policy decision state machine (`DRAFT` → `UNDERWRITER_REVIEW` → `OFFERED` → `ACTIVATION_PENDING` → `ACTIVE` / `CUSTOMER_DECLINED`) | Optimistic locking (`version`) + idempotency keys prevent duplicate writes or lost updates |
| `underwriting_reviews` | v2 | Explicit review decisions with document & model signal snapshots | Mandatory reasons list |
| `offers` | v2 | Versioned, time-bound offers (`offer_version`, `expires_at`, `status`) | Expired offers rejected with HTTP `410`; declining never touches existing active policy |
| `customer_decisions` | v2 | Immutable record of customer `ACCEPTED` / `DECLINED` choices | Auditable consent trail |
| `appeals` | v2 | Post-denial / post-decline customer appeals & resolutions | Linked to `application_id` |
| `claims` | Base | Claim packet document/term pre-check records | Always records `claim_paid: false` (pre-check only) |
| `chat_conversations` & `chat_messages` | v2 | Persisted InsuraBot threads with citations, tool calls & model metadata | Survives browser reload & server restart |
| `support` & `support_messages` | Base + v1/v2 | Callback & support tickets with threaded replies | Explicitly tracks `telephony_status` (`NOT_CONFIGURED` unless provider configured) |
| `notifications` | v2 | Persistent customer notifications with read/unread state | Driven by workflow transitions |
| `agent_traces` | v2 | Deterministic orchestrator execution logs for all 8 agents | Real step counts surfaced in `/api/agent/status` and Diagnostics drawer |
| `audit` | Base + v1 | Append-only SHA-256 hash-chained audit trail (`prev_hash`, `entry_hash`) | Verifiable via `GET /api/audit/verify` |
| `idempotency_keys` | v2 | Deduplication table for write actions | Prevents double-click duplicate applications or offer decisions |
| `password_reset_requests` | v2 | SHA-256 hashed time-limited reset tokens | Delivery requires configured email/SMS provider |
