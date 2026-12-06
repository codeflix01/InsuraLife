# InsuraLife V5 — Verified Test & Benchmark Results

All checks below were executed directly against the InsuraLife V5 codebase in this workspace on Windows (Python 3.12.10, Node.js / Vite 6.4.6).

---

## 1. Backend Automated Test Suite (`pytest -vv`)
- **Command:** `.\.venv\Scripts\pytest.exe -vv`
- **Result:** **25 passed, 0 failed** (0 ML `InconsistentVersionWarning`s)
- **Suites covered:**
  - `tests/test_workflow.py` (7/7 PASSED): all 6 original synthetic fixtures, auth/RBAC, RAG/callback, replay protection, purpose mismatch, unverifiable claim evidence follow-up.
  - `tests/test_platform_full.py` (7/7 PASSED): full policy decision state machine (decline/appeal/accept/activate), expired offer `410`, malicious PDF/DOCX hygiene & investigator queue, multi-customer tenant isolation, ML registry & rollback, InsuraAI persistence/injection guard/confirmed write tool, restart persistence & hash-chained audit verification.
  - `tests/test_v3_open_world.py` (5/5 PASSED): 7-page redacted Metropolis report end-to-end HTTP persistence, private local fixture hook, unknown UK NHS lab + clinical DOCX, `NO_POLICY` new customer registration & onboarding, InsuraBot `"hi"` + EN/HI/MR + voice fallback + audited ML finance.
  - `tests/test_agentic_final.py` (2/2 PASSED): 8 coordinated agents, 47-observation Metropolis PDF + sonography narrative PDF, automated plan eligibility & accept/decline.
  - `tests/test_v5_complete.py` (4/4 PASSED):
    - `test_v5_cbc_mixed_units_zero_false_low_and_unit_ambiguous`: `3.70 x10^3/uL` vs `2000-7000` reconciled to `3700` (`NORMAL`); omitted-unit rows flagged `UNIT_AMBIGUOUS`; **0 false `LOW` alerts**.
    - `test_v5_metropolis_provisional_risk_reanalysis_and_patient_mismatch`: 47 extracted fields, Page 7 filtered, 6 DTI dimensions, provisional preliminary screening separated from empty `risk_history`, `POST /api/reports/{doc_id}/reanalyze` verified, patient mismatch detected without altering user identity.
    - `test_v5_policy_linking_sandbox_lifecycle_8_agents_and_9_insurabot_prompts`: `POST /api/policy/link-request` -> `PENDING_PROVIDER_VERIFICATION`, full Decline + Accept + Sandbox Partner Confirmation lifecycle, all 8 named V5 agents, all 9 V5 InsuraBot prompts, connector diagnostics statuses.
    - `test_v5_production_mode_guards_and_zero_ml_warnings`: `PRODUCTION` refuses weak JWT secret, returns `UNCONFIGURED` for live catalog, zero ML version mismatch warnings.

---

## 2. Multi-Lab Document Extraction Benchmark
- **Command:** `.\.venv\Scripts\python.exe ml/eval_doc_extraction.py`
- **Overall Field Exact Match:** `30 / 30` (**100.0%**)
- **False-Invalid Rate on Real-Style Reports:** `0.0%`
- **False-Fraud Rate on Real-Style Reports:** `0.0%`
- **Unknown Lab Generalization (UK NHS):** `PASSED` (`7/7`, DTI `61/100`)
- **Mean Extraction Latency:** `10.0 ms` (`metropolis_7page_redacted.pdf`: `29.93 ms`, DTI `65/100`, `100%` page citation coverage)

---

## 3. ML Clean Load Check (Strict Warnings-as-Errors)
- **Command:** `.\.venv\Scripts\python.exe -W error::UserWarning -c "from ml.inference import predict_cardiac_risk; ..."`
- **Result:** `CLEAN_LOAD_OK OK uci_cvd_v1 0.5636` (zero `InconsistentVersionWarning` under pinned `scikit-learn==1.9.1`, `joblib==1.6.0`).

---

## 4. Frontend Production Build
- **Command:** `npm.cmd run build`
- **Result:** **PASSED** (`✓ 1999 modules transformed`, `dist/assets/index-wtBb15zV.js`, built in `8.07s`, 0 errors).

---

## 5. Live End-to-End Browser Verification (`http://127.0.0.1:5173`)
Executed against live FastAPI (`127.0.0.1:8000`, isolated temp DB) + Vite (`127.0.0.1:5173`) with zero failed network requests (`failedReqs: []`) and zero console errors:
1. **Login Page (PASS):** Customer Sign In / Register tabs rendered cleanly; no Insurer portal button.
2. **Customer Registration (PASS):** Registered `v5_e2e_ananya` (`Ananya Sharma`, `PAT-57BF1A48`).
3. **Overview Initial State (PASS):** Original teal/white layout with all 8 sidebar items (`Overview`, `Personal Details`, `Document verification`, `Dynamic decisions`, `InsuraFinance`, `Claims pre-check`, `InsuraBot`, `Support`), starting honestly with `No Policy` / `Profile incomplete`.
4. **Personal Details (PASS):** Saved City `Pune`, State `Maharashtra`, PIN `411001`, Annual Budget `₹30,000`.
5. **Document Verification & Reanalyze (PASS + Bug Caught & Fixed):** Uploaded `metropolis_7page_redacted.pdf` → `"Report read — issuer verification pending"`, `47` observations, `Reanalyze` succeeded with HTTP 200. *(Real bug caught during browser E2E: pathologist footer `Dr. Meera Deshmukh` was matched as patient name when `Patient Name :` spanned lines; immediately fixed in `document_engine.py`, verified `meta: RE***A, mismatch: False, dti: 65`, and re-verified with full 25/25 `pytest` pass.)*
6. **Overview Post-Upload (PASS):** Displayed DTI, `Preliminary Screening Insight` (`PROVISIONAL — NOT VERIFIED BASELINE`), and `8 Coordinated Agents` with live execution counts.
7. **Dynamic Decisions & Sandbox Activation (PASS):** Selected `Care Plus` (`₹10L`) → `Accept Proposal` → `Simulate Sandbox Partner Confirmation` → Policy activated (`v1 — Care Plus`, `Policy active`, all 6 lifecycle steps completed).
8. **InsuraBot Chat (PASS):** Sent `"hi"` and `"Why is DTI pending?"` over `/api/chat/stream`; both returned HTTP 200 with grounded answers and policy citations.
9. **Connector & Agent Diagnostics (PASS):** Footer drawer displayed live `LIVE / SANDBOX / UNCONFIGURED` statuses and executed agent traces.
10. **Page Reload Persistence (PASS):** Full browser refresh preserved login session, active policy, uploaded report, and updated agent execution counts.
