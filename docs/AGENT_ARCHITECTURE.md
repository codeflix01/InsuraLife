# InsuraLife V6 — Enterprise Agentic Architecture

## 1. Typed, Permissioned, Durable Agent Runtime (`backend/agent_runtime/`)

InsuraLife V6 replaces static dashboard labels with a server-enforced, SQLite-persisted multi-agent execution runtime:

```mermaid
flowchart LR
    UP["Upload / Customer Action"] --> AUTH["Server AuthContext (JWT + Consent Scopes)"]
    AUTH --> AGENT["DocumentAgent / PolicyAgent / ClaimsAgent"]
    AGENT --> SAN["Prompt-Injection Sanitizer (Untrusted Data Fence)"]
    SAN --> TOOLS["Least-Privilege ToolRegistry"]
    TOOLS --> DB[("SQLite WAL: workflow_runs, workflow_steps, background_jobs, audit hash-chain")]
    TOOLS --> GATE{"Authority Boundary"}
    GATE -->|"AUTO_INTERNAL"| INT["Extraction, DTI, Provisional Risk, Decimal Finance"]
    GATE -->|"CUSTOMER_CONSENT_REQUIRED"| CONS["Offer Consent, Policy/Claim Submit, Callback Ticket"]
    GATE -->|"EXTERNAL_AUTHORITY_REQUIRED"| EXT["DigiLocker / ABDM / Lab API / Licensed Insurer / TPA"]
```

## 2. Four Enforced Authority Levels
- **`AUTO_INTERNAL`**: Open-world medical extraction, CBC mixed-unit reconciliation, 6-dimension DTI, provisional screening insight, Decimal financial modeling, claim packet extraction, notifications.
- **`CUSTOMER_CONSENT_REQUIRED`**: Processing PHI (`medical:process`), submitting applications/claims, accepting exact offer versions (`OfferConsentRecord.covers_exact_offer`), callback requests.
- **`EXTERNAL_AUTHORITY_REQUIRED`**: Authoritative lab provenance, live insurer quotes, binding policy issuance (`activate_policy` requiring signature-verified `ISSUED` reply), claim settlement.
- **`REGULATED_EXCEPTION`**: Contested underwriting/claim appeals routed externally with immutable audit records.

## 3. Crash Recovery & Idempotency
- Every `DocumentAgent.run(auth, document_id, idempotency_key)` persists checkpoints in `workflow_runs` and per-step records in `workflow_steps` (with `UNIQUE(user_id, workflow_type, idempotency_key)`).
- `BackgroundJobQueue.recover_orphaned_jobs()` runs automatically on FastAPI startup and via `POST /api/jobs/recover`:
  - Orphaned internal jobs (`is_external_write=0`) transition safely to `RECOVERED_PENDING`.
  - Orphaned external provider writes (`is_external_write=1`) NEVER duplicate external submissions — they transition to `NEEDS_RECONCILIATION` so provider status is polled instead.
