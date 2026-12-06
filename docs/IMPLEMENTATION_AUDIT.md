# InsuraLife — Pre-V6 Implementation Audit (`0b51a9e`)

**Audit Date:** 2026-12-02  
**Repository Root:** `C:\Users\Prasheeta Bang\.gemini\antigravity\scratch\InsuraLife_Autonomous_Demo`  
**Starting Git Commit:** `0b51a9e` (V5 baseline — 25/25 `pytest` passed, Vite production build passed, 10-step live browser E2E passed)

---

## 1. Audited Module Inventory

| Module | Current State (V5) | V6 Upgrade Action |
|---|---|---|
| `backend/main.py` | FastAPI API with JWT auth, rate-limiting, security headers, 30+ routes, report upload/reanalysis, policy state machine, InsuraBot SSE, claims, support, audit chain | Wire `agent_runtime` (`DocumentAgent`, `activate_policy`, startup orphaned-job recovery), `POST /api/policy/extract-document`, `POST /api/claims/extract-packet`, `GET /api/workflows/runs`, `POST /api/jobs/recover` |
| `backend/document_engine.py` | Open-world multi-page PDF/DOCX/OCR extraction, Page 7 filtering, CBC mixed-unit reconciliation (`x10^3/uL` vs `cells/cu.mm` + `UNIT_AMBIGUOUS`), pathologist footer guard, patient-mismatch detection | Add prompt-injection sanitization helper (`sanitize_untrusted_text`), document layout quality diagnostics & multi-field confidence preservation |
| `backend/verification.py` | 6-dimension DTI, magic-byte/PDF/DOCX hygiene, synthetic ledger for fixtures, `CONTENT_RECOGNIZED_AUTHENTICITY_PENDING` for real reports | Connect to `integrations/lab_issuer.py` & `integrations/nabl.py` so automated verification chain reports exact checked/unavailable methods |
| `backend/orchestrator.py` & `backend/agents.py` | Deterministic step runner + circuit breaker + 8 named specialist agents | Upgrade with typed durable `backend/agent_runtime/` (`context.py`, `state.py`, `tools.py`, `document_workflow.py`, `jobs.py`) backed by SQLite migration `v5` (`workflow_runs`, `workflow_steps`, `background_jobs`, `extracted_policies`) and all 9 specialist agent roles + Compliance/Quality gate |
| `backend/policy_workflow.py` & `backend/policy_providers.py` | Versioned policy state machine + `PUBLIC_DEMO`/`SANDBOX`/`PRODUCTION` provider adapter | Enforce V6 `activate_policy` signature & consent invariant (`backend/agent_runtime/policy_activation.py`), add AI existing-policy PDF extractor (`backend/policy_document_extractor.py`) |
| `backend/finance.py` | Illustrative policy comparison & OOP scenarios using float `round()` | Upgrade all financial calculations to exact `decimal.Decimal` (`ROUND_HALF_UP`) rupee arithmetic |
| `backend/connectors.py` | 8 connector health checks (`LIVE`/`SANDBOX`/`UNCONFIGURED`/`ERROR`) | Back with concrete modular adapters in `backend/integrations/` (`digilocker.py`, `abdm.py`, `nabl.py`, `lab_issuer.py`, `insurer_provider.py`, `claims_tpa.py`) with timeouts, retries, webhook HMAC verification & honest `UNAVAILABLE` states |
| `backend/ml/` | Calibrated UCI Heart Disease (`uci_cvd_v1` + `uci_cvd_logreg_v1`, pinned `scikit-learn==1.9.1`, `joblib==1.6.0`), `eval_doc_extraction.py` | Add unified `backend/evaluation/run_full_eval.py`, `dataset_manifest.json`, calibrated ECE/Brier/subgroup/OOD audit (`risk_eval_v6.json`) & unseen-lab/adversarial extraction report (`document_eval_v6.json`) |
| `frontend/src/App.jsx` & `components/` | Original pre-Antigravity teal/white UI preserved, Insurer portal removed, explicit `Personal Details`, `DiagnosticsModal` | Add AI Existing Policy PDF Auto-Extract default in `PersonalDetails.jsx`, Hospital Bill/Discharge packet auto-analyzer in `Claims`, `Your AI-Recommended Plans` with explicit consent checkbox & source/timestamp badges in `DynamicDecisions`, and persisted Workflow Runs trace table in `DiagnosticsModal.jsx` |

---

## 2. Known Gaps Addressed in V6
1. **Manual Existing Policy Entry → AI Policy PDF Extraction First:** `PersonalDetails.jsx` previously required typing insurer/policy/renewal manually; V6 makes uploading an existing policy PDF/DOCX the primary path (`POST /api/policy/extract-document`) with `"Details extracted — issuer confirmation pending"` (`DECLARED_POLICY_NOT_PROVIDER_VERIFIED`).
2. **Typed Permissioned Agent Runtime & Crash Recovery:** V5 logged summary traces to `agent_traces`; V6 implements the exact typed `DocumentAgent` + `AuthContext` + `activate_policy` contract with durable SQLite `workflow_runs`, `workflow_steps`, and `background_jobs` crash recovery.
3. **Claims Packet Extraction:** V5 claims pre-check required manual amount entry; V6 adds `POST /api/claims/extract-packet` to extract hospital name, documented bill totals, discharge items, and missing-document checklists automatically.
4. **Decimal-Exact Financial Arithmetic:** Upgrades `finance.py` from floating-point division to exact `Decimal` arithmetic.
5. **Untrusted PDF Prompt-Injection Defense & Red-Team Suite:** Explicitly tests and neutralizes prompt-injection payloads embedded inside uploaded medical PDFs.
