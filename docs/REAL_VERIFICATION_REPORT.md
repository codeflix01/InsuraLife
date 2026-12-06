# InsuraLife V6 — Real Verification & Test Execution Report

**Execution Date:** 2026-12-02 · **Environment:** Windows 11, Python 3.12.10 (`.venv`), Node.js / Vite 6.4.6

---

## 1. Backend Test Suite (`pytest -vv`)
- **Command:** `cd backend && .\.venv\Scripts\pytest.exe -vv`
- **Outcome:** **`29 passed, 0 failed` in `45.89s`** (`0` ML `InconsistentVersionWarning`s)
- **Suites Verified:**
  - `test_workflow.py` (7/7 PASSED)
  - `test_platform_full.py` (7/7 PASSED — includes server-restart SQLite persistence & SHA-256 audit chain integrity)
  - `test_v3_open_world.py` (5/5 PASSED)
  - `test_agentic_final.py` (2/2 PASSED)
  - `test_v5_complete.py` (4/4 PASSED — CBC mixed units, reanalysis, patient mismatch, 9 InsuraBot prompts, PRODUCTION guards)
  - `test_v6_agentic_enterprise.py` (4/4 PASSED — typed `DocumentAgent` consent/ownership guards, `activate_policy` mandatory consent + HMAC signature invariant, existing policy PDF auto-extraction, hospital bill/discharge claim packet extraction, embedded PDF prompt-injection defense, durable job crash recovery, Decimal finance arithmetic, external integration adapters)

## 2. Unified Evaluation Harness (`evaluation/run_full_eval.py`)
- **Command:** `cd backend && .\.venv\Scripts\python.exe evaluation/run_full_eval.py`
- **Outcome:** `document_eval: true`, `false_low_cbc: 0`, `ml_warnings: 0`, all 4 ML runtime safety gates (`full_13_inference_ok`, `partial_4_lab_inference_ok`, `insufficient_evidence_abstention_ok`, `ood_physiological_warning_triggered`) = `true`.

## 3. Frontend Production Build (`npm.cmd run build`)
- **Command:** `cd frontend && npm.cmd run build`
- **Outcome:** **PASSED** (`✓ 1999 modules transformed`, `dist/assets/index-CuVR9Azf.js`, `10.72s`, 0 errors).

## 4. Live End-to-End Browser Verification (`http://127.0.0.1:5173`)
Executed against live FastAPI (`127.0.0.1:8000`, isolated temp DB) + Vite (`127.0.0.1:5173`) with **zero console errors and zero failed network requests**:
1. **Registration & Clean Start (PASS):** Registered `v6_e2e_kavya` (`Kavya Deshmukh`, `PAT-8BFF615C`); landed on original teal/white Overview with `No Policy` and no insurer portal.
2. **Existing Policy PDF Auto-Extraction (PASS):** Uploaded `sample_existing_policy.pdf` on **Personal Details** → extracted `HDFC ERGO General Insurance Company Ltd`, `HDFC-2026-884210`, `₹10,00,000`, badge `ISSUER CONFIRMATION PENDING`; topbar honestly remained without an active policy.
3. **Metropolis 7-Page PDF Verification (PASS):** Uploaded `metropolis_7page_redacted.pdf` on **Document verification** → `Report read — issuer verification pending`, **`DTI: 65/100` (`Readability: 96%`)**, **`47 observations`**, zero false patient mismatch warning.
4. **AI-Recommended Plans, Consent Gate & Sandbox Activation (PASS):** Confirmed `Your AI-Recommended Plans`, selected `Care Plus`, verified `Accept Proposal` was disabled (`disabled=true`) until explicit offer consent checkbox was checked, accepted offer → `Activation pending` → `Simulate Sandbox Partner Confirmation` → `Policy active` (`v1 — Care Plus`).
5. **Connector & Agent Diagnostics (PASS):** Confirmed `Persisted V6 Durable DocumentAgent Runs (1)` (`Medical Document Agent (COMPLETED) → Provenance & Trust Agent (UNAVAILABLE) → Compliance & Quality Agent (COMPLETED)`) and live `LIVE / SANDBOX / UNCONFIGURED` statuses for DigiLocker, ABDM, NABL, Licensed Insurer, and Claims/TPA adapters.
6. **Page Reload Persistence (PASS):** Full browser refresh preserved login, active policy, uploaded Metropolis report (`DTI 65/100`, `47` fields), and extracted HDFC ERGO policy record with HTTP 200 across all requests.
