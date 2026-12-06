# Real Test & Build Results (InsuraLife V8.4 — Windows Verification)

**Date Executed:** 2026-12-03 (local Windows workspace)  
**Project Root:** `C:\Users\Prasheeta Bang\.gemini\antigravity\scratch\InsuraLife_Autonomous_Demo`

## 1. Verified Runtime & Pinned Dependency Versions

- **Python:** `3.12.10` (`backend\.venv\Scripts\python.exe`)
- **Node / npm:** `node.exe`, `npm.cmd` (`Vite 6.4.6`)
- **Key Verified Packages:** `fastapi 0.165.0`, `pydantic 2.14.4`, `PyMuPDF 1.28.2`, `pikepdf 10.18.3` (`libqpdf 12.4.2`), `rapidocr-onnxruntime 1.4.4`, `onnxruntime 1.32.0`, `opencv-python-headless 5.1.0.95`, `zxing-cpp`, `cryptography 51.0.0`, `python-docx 1.2.0`, `Pillow 12.3.0`, `scikit-learn 1.9.1`, `joblib 1.6.0`, `pytest 9.2.0`, `httpx 0.29.0`.

## 2. Backend Test Suite (`pytest tests -q`)

- **Result:** **`56 passed, 0 failed`** in `39.74s` (`1` unrelated Starlette/httpx deprecation warning; **`0` scikit-learn `InconsistentVersionWarning`s**).
- **Suites Passed:**
  - `tests/test_v8_baseline_unlock_workflow.py` (`2/2` passed — exact 3/4-category missing Lipid Profile baseline unlock, InsuraFinance, InsuraBot, new health-event reassessment preserving original baseline, matched biomarker deltas, preliminary Claims pre-check, relogin + subprocess cold-start SQLite persistence, and 7 negative-file blocking assertions).
  - `tests/test_v8_4_all_labs_offline.py` (`13/13` passed — unknown Zurich international lab, Metropolis raster logo + basophil `UNIT_AMBIGUOUS`, Thyrocare QR, DOCX table, image-only scanned DOCX OCR, dark-theme PDF & PNG OCR, extreme clinical values, blank white PDF/PNG, all-black PDF/PNG, transparent PNG, empty DOCX, title-only DOCX, corrupt PDF, malformed DOCX, encrypted PDF, legacy `.doc`, 5 malicious QR URL vectors, QR report-ID mismatch, patient mismatch, mixed unreadable page, prompt injection, and identical-filename byte-mutation receipt persistence).
  - `tests/test_v8_complete.py` (`5/5` passed)
  - `tests/test_metropolis_identity_patch.py` (`2/2` passed)
  - `tests/test_issuer_verification_fix.py` (`5/5` passed)
  - `tests/test_v6_agentic_enterprise.py` (`4/4` passed)
  - `tests/test_v5_complete.py` (`4/4` passed)
  - `tests/test_v3_open_world.py` (`5/5` passed)
  - `tests/test_agentic_final.py` (`2/2` passed)
  - `tests/test_platform_full.py` (`7/7` passed)
  - `tests/test_workflow.py` (`7/7` passed)

## 3. Forensic & ML Evaluation Scripts

- **`evaluation/document_forensics/eval_forensics.py`:**
  - `total_cases: 17` (`7` positive all-lab/format cases, `10` negative/adversarial cases)
  - `true_positives: 7`, `true_negatives: 10`, `false_positives: 0` (`0.0%`), `false_negatives: 0` (`0.0%`)
  - `fabricated_issuer_auth_count: 0`, `safety_gates_passed: true`
- **`python -m evaluation.run_full_eval`:**
  - `document_eval: true`, `false_low_cbc: 0`, `ml_warnings: 0`
  - `risk_safety_gates`: `full_13_inference_ok: true`, `partial_4_lab_inference_ok: true`, `insufficient_evidence_abstention_ok: true`, `ood_physiological_warning_triggered: true`

## 4. Frontend Production Build (`npm.cmd run build`)

- **Result:** **PASSED** (`1999 modules transformed`, `0` TypeScript/Vite build errors).

## 5. Live Browser E2E Verification (`http://127.0.0.1:5173`)

- **Viewports Tested:** Desktop `1440x900` and Mobile `390x844`.
- **Console Errors:** `0`. **Failed Network Requests (4xx/5xx):** `0 / 50`.
- **Verified Live Flows:**
  1. New customer registration (`Ananya Sharma`) and original 8-item EDI sidebar (no insurer portal).
  2. `zurich_unknown_lab.pdf` -> green **`OFFLINE VERIFICATION PASSED`**, neutral **`ISSUER NOT INDEPENDENTLY VERIFIED`**, amber **`MEDICAL INSIGHTS: PRELIMINARY`**, **Local Verification Receipt** + `Receipt JSON` button.
  3. `metropolis_raster_qr.pdf` -> green **`OFFLINE VERIFICATION PASSED`**, `Issuer on Document: Metropolis Healthcare (displayed on document — not independently authenticated)`, `Absolute Basophil Count: 0.03` flagged **`UNIT_AMBIGUOUS`** (not `LOW`).
  4. `empty_word.docx` & `all_black_scan.pdf` -> red **`EMPTY DOCUMENT`** / **`UNREADABLE SCAN`** (`0` fields, no green badge, no risk score).
  5. `bad_qr_and_patient_mismatch.pdf` -> amber **`REVIEW REQUIRED — PATIENT MISMATCH`**, dependent profile prompt, lookalike QR domain & report-ID mismatch alerts, primary baseline untouched.
  6. Reload persistence confirmed across all 5 reports, Overview DTI/provisional card, and 8 Coordinated Agents.


---

## Final Complete India Platform Verification (V8 Complete — 2026-12-03)

- **Backend Test Suite (`pytest backend/tests -q`)**: **68 passed, 0 failed** (56 existing V5/V6/V7/V8/V8.4/baseline tests + 12 new tests in `backend/tests/test_v8_complete_india_platform.py` covering effective-date India GST, 8-case Decimal Hospital Bill OOP conservation, 3/5/10-yr projections, low-budget InsuraFinance recovery, 8 Indian insurers & shortlist persistence, `NO_POLICY` claim packet + duplicate SHA-256 + untrusted document review + tenant isolation, InsuraBot memory CRUD + ₹12L/GST/insurer tools, and Talk to InsuraLife Demo Call Simulation + escalation ticket).
- **Frontend Production Build (`npm.cmd run build`)**: **PASS** (`vite build`, 1,999 modules transformed, 5.21s, 0 errors).
- **Live Browser End-to-End Verification**: **PASS** (0 console errors, 0 failed network requests across InsuraFinance, Dynamic Decisions Indian Insurer catalog & shortlist, Claims Pre-Check with `NO_POLICY`, InsuraBot Memory + OOP calculation, Talk to InsuraLife Demo Call Simulation banner & persistence, and page reload).


---

## Policy Discovery, Real Purchase Handoff & InsuraBot Readability Upgrade (2026-12-04)

- **Backend Test Suite (`pytest backend/tests -q`)**: **72 passed, 0 failed** (68 prior tests + 4 comprehensive regression test suites in `backend/tests/test_policy_purchase_and_readability.py` verifying zero raw RAG `[file#id]` leaks, structured `sources` metadata, schema-validated `data/insurer_products.json`, Aditya Birla Activ One card & UIN, strict HTTPS/domain-allowlist/anti-PHI quote URL validation, `QUOTE_HANDOFF_STARTED` audit-only behavior, `CUSTOMER_PROVIDED_UNVERIFIED` + policyholder matching on uploaded policies, stale/unavailable disclosure, `"How can I buy a new health insurance policy?"` & `"Get this policy for me"` guidance, and registry consistency between InsuraFinance and Dynamic Decisions).
- **Frontend Production Build (`npm.cmd run build`)**: **PASS** (`vite build`, 2,000 modules transformed, 6.63s, 0 errors).
- **Official Insurer Quote URL Live Check (2026-12-04)**: 5/8 returned `HTTP 200` on allowlisted official domains (HDFC ERGO, Niva Bupa, Aditya Birla, Tata AIG, ManipalCigna); 2/8 returned `HTTP 403` WAF/JS-protected (Care Health, ICICI Lombard — recorded honestly without bypassing); 1/8 timed out (Star Health — marked `Confirm current offering on insurer website`).


---

## Final Audit Bug Fixes & Complete Verification (2026-12-04)

- **Claims Agent (`backend/policy_document_extractor.py`, `backend/main.py`, `frontend/src/App.jsx`)**:
  - Fixed ₹60,300 hospital bill extraction across single-line, multi-column tabular, multi-line PDF cells, and scanned image/PDF OCR fallback.
  - Added explicit extraction & UI display of `itemized_charges`, `gross_total` / `documented_bill_total`, `advance_paid`, `discount_amount`, `outstanding_balance`, and `patient_match_status`.
  - Mismatched patient bills are forced to `UNTRUSTED_REVIEW_REQUIRED` (`verified_customer_evidence=False`) and blocked from being treated as verified customer evidence.
- **InsuraBot (`backend/retrieval.py`)**:
  - Fixed intent routing so conceptual questions (`"What is a deductible?"`, `"Explain co-pay"`, `"waiting period"`, `"room rent"`, `"restoration"`, `"super top-up"`, `"cashless vs reimbursement"`, `"what is DTI"`) are answered directly in plain English (plus HI/MR) before generic retrieval fallback, never drifting into policy-application boilerplate or leaking raw `[file#id]` markers.
- **ML & Dependencies (`backend/ml/registry.py`, `backend/ml/train.py`, `backend/requirements.txt`)**:
  - Tagged `.joblib` artifacts & `registry.json` with `sklearn_version` and added version-resilient auto-rebuild on `InconsistentVersionWarning` / unpickle mismatch.
  - Confirmed `pikepdf==10.18.3`, `scikit-learn==1.9.1`, `joblib==1.6.0`, `rapidocr-onnxruntime==1.4.4`, `opencv-python-headless==5.1.0.95`, `zxing-cpp` installed and tested.
- **Full Backend Test Suite (`pytest backend/tests -q`)**: **77 passed, 0 failed, 0 skipped, 0 ML warnings**.
- **Frontend Production Build (`npm.cmd run build`)**: **PASS** (`vite build`, 2,000 modules transformed, 0 errors).


---

## Existing Health Insurance Policy Upload, Confirmation & Activation Fix (2026-12-04)

- **Upgraded Policy Extractor (`backend/policy_document_extractor.py`)**: Extracts insurer, plan, policy number, UIN, policyholder & insured members, sum insured, annual premium, payment frequency, deductible, co-pay, start/expiry dates (`Policy Period` ranges + separate fields), waiting periods (initial/specific/PED), exclusions, nominee, and `is_sample_test_document` tagging across single-line and multi-line PDF tables (including ReportLab `I10,00,000`/`I14,300` rupee glyph encoding).
- **Shared Backend Coverage Resolver (`backend/coverage_resolver.py`, DB Migration `v9` `customer_imported_policies`)**: Single source of truth cleanly separating `NO_POLICY`, `CUSTOMER_REPORTED_ACTIVE`, `INSURER_VERIFIED_ACTIVE`, `EXPIRED`, and `NEEDS_REVIEW` across Overview, Current Policy, Dynamic Decisions, InsuraFinance, Claims Pre-Check, and InsuraBot.
- **Customer Review & Confirmation Flow (`POST /api/policy/confirm-import`, `frontend/src/components/PersonalDetails.jsx`)**: Requires explicit customer review and confirmation before activating `CUSTOMER_REPORTED_ACTIVE`, preserves `issuer_authenticated=False` and `SAMPLE TEST DOCUMENT` badges, and enforces policyholder matching, expiry checks, missing-field review, and cross-user authorization (403).
- **Full Backend Test Suite (`pytest backend/tests -q`)**: **80 passed, 0 failed, 0 skipped** (including `backend/tests/test_existing_policy_activation.py` verified against both synthetic fixtures and the actual `InsuraLife_Sample_Aditya_Birla_Policy_Brochure_TEST_ONLY.pdf` sample PDF).
- **Frontend Production Build (`npm.cmd run build`)**: **PASS** (`vite build`, `2,000` modules transformed in `5.33s`, `0` errors).


---

## Claims Pre-Check Packet Connection & ₹3,50,000 Bill Extraction Fix (2026-12-04)

- **Connected Claim Packets to Pre-Check (`backend/main.py`, `frontend/src/App.jsx`, `frontend/src/api.js`)**:
  - Extended `POST /api/claims` (`ClaimBody`) with explicit `evidence_type` (`"claim_packet"` | `"document"`), `claim_packet_id`, and `document_id`, resolving saved `claim_packets` server-side with strict customer ownership checks (`404`/`403`), patient mismatch blocking (`UNTRUSTED_REVIEW_REQUIRED`), policy coverage-state checks (`NO_POLICY`, `CUSTOMER_REPORTED_ACTIVE`, `INSURER_VERIFIED_ACTIVE`, `EXPIRED`, `NEEDS_REVIEW`), and `Idempotency-Key` duplicate-retry prevention.
  - Updated `Claims` in `frontend/src/App.jsx` so extracting a hospital bill returns its real `packet_id`, refreshes & auto-selects the new packet in **Start a Claim Pre-Check**, pre-fills **Claimed amount (₹)** with the extracted grand total (`350000`, never the ₹3,30,000 balance), enables **Run automated checks**, displays fictional sample warnings (`FICTIONAL TEST DOCUMENT`), persists results in **Claim History**, and restores the latest saved pre-check after page reload.
- **Upgraded Hospital Bill Extraction (`backend/policy_document_extractor.py`)**:
  - Added multi-line PDF table parsing, `operating theatre` / `emergency admission` itemized categories, sentence-bounded `_extract_first_amount_in_text()` (preserving `Rs. 20,000.00` without splitting on `Rs. `), and `is_sample_test_document` tagging.
  - Verified against the actual `InsuraLife_Claims_Sample_Hospital_Bill_350000_TEST_ONLY.pdf`: Patient `Pravarchu Thool`, 10 itemized charges summing to `₹3,50,000`, Grand Total `₹3,50,000`, Advance Paid `₹20,000`, Outstanding Balance `₹3,30,000`, `is_sample_test_document=True`.
- **Full Backend Test Suite (`pytest tests -q`)**: **82 passed, 0 failed, 0 skipped** in `59.12s` (including `backend/tests/test_claims_precheck_connection.py`).
- **Live Local HTTP E2E (`uvicorn` + real Downloads PDF)**: **PASS** (`packet_id` returned, `350000.0` total / `20000.0` advance / `330000.0` balance / `10` itemized lines, `POST /api/claims` with `evidence_type="claim_packet"`, `Idempotency-Key` duplicate prevention, and `/api/dashboard` Claim History persistence).
- **Frontend Production Build (`npm.cmd run build`)**: **PASS** (`vite build`, `2,000` modules transformed in `6.74s`, `0` errors).


---

## AI Claim Eligibility, Rejection-Risk Engine, Real Expense Review & InsuraBot Integration (2026-12-04)

- **Policy-Aware 16-Point Claims Rule Engine & Expense Reviewer (`backend/claims_intelligence.py`, `backend/policy_document_extractor.py`, `backend/main.py`)**:
  - Evaluates policy active dates, insured identity, 30-day initial waiting period + documented accident exception (IRDAI `Excl03`, never treating every emergency as an accident), 36-month PED waiting period (triggered ONLY when clinical/chronic history supports it), 24-month specific diseases (`Excl02`), permanent exclusions (`Excl04–Excl18`), room-rent caps, deductibles/co-pay, remaining Sum Insured & sublimits, missing discharge summary/receipts/diagnostics/accident proof, bill arithmetic mismatches, duplicate line items, and fictional/sample provenance.
  - Emits exact 5 customer-facing preliminary screening outcomes (`NO MATERIAL ISSUES IDENTIFIED`, `NEEDS MORE DOCUMENTS`, `POTENTIAL COVERAGE ISSUE`, `POSSIBLE EXCLUSION / WAITING-PERIOD CONFLICT`, `INSUFFICIENT POLICY INFORMATION`) with structured concerns, policy clauses, itemized expense breakdown, and downloadable PDF pre-check report (`GET /api/claims/{claim_id}/report.pdf`).
- **Customer Scenario Verified (`Pravarchu Thool`, Aditya Birla `Activ One Max` ₹10L, 1 Dec 2026–30 Nov 2027 + real `InsuraLife_Claims_Sample_Hospital_Bill_350000_TEST_ONLY.pdf`)**:
  - Detects Day-2 hospitalization (`2026-12-02`) inside 30-day initial wait with documented accidental injury (`ACCIDENT_EXCEPTION_LIKELY_SUBJECT_TO_VERIFICATION`), PED 36m NOT triggered (`ped_triggered=False`), sample/customer-reported provenance preserved (`issuer_authenticated=False`, `is_sample_test_document=True`), and real expense breakdown (`₹2,68,000` potentially admissible + `₹82,000` requiring policy/sublimit/consumables confirmation → possible out-of-pocket `₹0–₹82,000`).
- **Customer-Facing UI & InsuraBot (`frontend/src/components/ClaimAssessmentPanel.jsx`, `frontend/src/App.jsx`, `backend/retrieval.py`)**:
  - Replaced long technical validation bullet list with structured screening status banner, Download Pre-Check Report (PDF) button, checks passed, severity-tagged concern cards, missing-document checklist, itemized expense review table, policy clauses, suggested actions, and expandable technical evidence.
  - Connected InsuraBot to answer `"Why might my claim be rejected?"`, `"Does my accident qualify during the first 30 days?"`, `"Which documents are missing?"`, and `"How much might I need to pay?"` directly from the customer's actual pre-check assessment.
- **Full Backend Test Suite (`pytest tests -q`)**: **87 passed, 0 failed, 0 skipped** in `82.52s` (including `backend/tests/test_claims_intelligence.py` covering all 14 positive/negative scenarios, PDF export, and InsuraBot Q&A).
- **Frontend Production Build (`npm.cmd run build`)**: **PASS** (`vite build`, `2,001` modules transformed in `7.87s`, `0` errors).


---

## Final Submission Stabilization, 17-Step E2E & Verification Hash Audit (2026-12-04)

- **Medical Document Verification Preserved Byte-for-Byte (Before & After SHA-256 Verified Identical)**:
  - `backend/verification.py`: `7a8796f22f6cad6623073905c684dc7a99a24bd52038ef7f05b0409c366bff2b` (`MATCH=True`)
  - `backend/document_engine.py`: `2cbd03eab6246bf452c260679366d81e98ab9c462237de7ae4b110f2fd48cd0d` (`MATCH=True`)
  - `backend/offline_forensics.py`: `a49e160bb2d513dece5be7fb7350942dae0828c3e0faeb5d1d87e18bcc63f6e1` (`MATCH=True`)
  - `backend/issuer_verification.py`: `852ee517b27f667ad77dfbf39cfa747e2af6f00861c89947f78607fa7a2f9815` (`MATCH=True`)
  - `backend/policy_document_extractor.py`: `7fd45493413bffb1e1e33f32f44e24a21121bf5f36341d49a5969edc6a9eea1d` (`MATCH=True`)
- **Dynamic Health Analysis & Policy Recommendation Refresh**:
  - `upload_report()` now resolves unified customer coverage (including customer-reported policies such as Aditya Birla Activ One Max) and skips duplicate uploads (`find_duplicate_provisional_snapshot`) so duplicate reports never generate fake changes.
  - `build_dashboard()`, `/api/policy/compare`, `/api/india/products`, `DynamicDecisions`, and `InsuraFinance` now recompute & refresh live whenever `provisional_current` or `current_risk` updates — showing "No material health change detected" when unchanged, refreshing coverage-gap explanations & recommended tiers when justified, and never modifying an existing policy automatically.
- **Screening-Concern Score (18/100) Explanation**:
  - Added consistent plain-language explanations across Overview, My Health, Dynamic Decisions, and InsuraBot clarifying that 0–100 is a Preliminary Screening-Concern Index where lower = fewer detected concern signals (never low accuracy, not a clinical diagnosis, not DTI, not official underwriting).
- **Security & Reliability Cleanup**:
  - Explicit PHI consent enforced: `RegisterBody.consent_phi` defaults to `False`, signup form requires an unchecked-by-default explicit consent checkbox, and `POST /api/reports/upload` returns `HTTP 403` without consent.
  - Tightened `match_catalog_product()` in `backend/claims_intelligence.py` to require exact UIN or both insurer + specific plan match (preventing approximate insurer-only guesses from asserting unconfirmed clauses).
  - Removed outdated `72 tests` / `V8.4` claims from `README.md`.
- **Full Backend Test Suite (`pytest tests -q`)**: **89 passed, 0 failed, 0 skipped** in `66.48s` (including `backend/tests/test_final_submission_e2e.py` covering the full 17-step presentation journey + explicit consent, cross-account isolation, patient mismatch, and strict catalog-matching negative tests).
- **Frontend Production Build (`npm.cmd run build`)**: **PASS** (`vite build`, `2,001` modules transformed in `16.57s`, `0` errors).
- **Environmental Blocker Reported Honestly**: The built-in browser subagent returned a host `PERMISSION_DENIED (403)` account verification error in this session, so frontend verification was executed via `vite build` + full 17-step backend/API E2E integration tests rather than automated browser click-through.


---

## Dynamic Health Analysis Bug Fix & Isolated Synthetic Demo Pathway (2026-12-04)

- **Exact Root Causes Identified & Fixed (Zero Changes to Verification Files)**:
  1. `backend/verification.py` (`inspect_document()`, line 498) legitimately rejected `InsuraLife_Second_Medical_Report_New_Health_Event_TEST_ONLY.pdf` with `HTTP 400` because it contains a `/EmbeddedFile` PDF marker (verification was strictly NOT weakened).
  2. Even without `/EmbeddedFile`, the fictional PDF uses a 5-column multi-line ReportLab table with synthetic disclaimers (`SYNTHETIC TEST DATA`, `SYNTHETIC • NOT LAB-ISSUED`), so real production verification marks it ineligible (`BLOCKED`), and Dynamic Decisions previously showed no visible reason or newly-observed-findings table.
  3. Built isolated `backend/synthetic_demo_analysis.py` + `POST /api/demo/synthetic-health-event` (accepts ONLY explicitly marked fictional/synthetic PDFs in demo mode, enforces patient binding, never claims offline verification passed or lab issuance, never writes into authoritative `risks`, clearly displays `SYNTHETIC DEMO ASSESSMENT`).
  4. Upgraded `backend/baseline_eligibility.py` (`compare_provisional_snapshots`) with equivalent UCUM unit matching, clinical direction classification (`IMPROVED` / `DETERIORATED` / `WITHIN_NORMAL_RANGE` / `UNCHANGED`), explicit `improvements` & `newly_observed_concerns` (`Not available in baseline`, never compared to zero), and `unchanged_score_reason`.
  5. Upgraded `frontend/src/App.jsx` (`TrendChart`, `UploadSection`, `DynamicDecisions`) and `backend/retrieval.py` to display dates on multi-point trajectories, Synthetic Demo badges, improvements, newly observed out-of-range findings, ineligible-report reasons, and refreshed recommendations.
- **Verification File SHA-256 Hashes Verified Identical Before & After**:
  - `backend/verification.py`, `backend/document_engine.py`, `backend/offline_forensics.py`, `backend/issuer_verification.py`, `backend/policy_document_extractor.py` — ALL `MATCH=True`.
- **Tests A–H & Full Backend Pytest Suite (`pytest tests -q`)**: **92 passed, 0 failed, 0 skipped** in `71.20s` (including `backend/tests/test_dynamic_health_fix.py`: Baseline `18/100`, Duplicate unchanged `18/100`, Improvement `18→12`, Deterioration `18→59`, Real second fictional PDF `/EmbeddedFile` blocked by real verification + Isolated Synthetic Demo `18→65` / `+47 pts` / ₹10L→₹20L renewal recommendation while Aditya Birla ₹10L remains unchanged / persistence across server restart).
- **Frontend Production Build (`npm.cmd run build`)**: **PASS** (`vite build`, `2,001` modules transformed in `7.21s`, `0` errors).
