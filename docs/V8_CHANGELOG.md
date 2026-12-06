# InsuraLife V8 Changelog & Before/After Metropolis Regression Results

## Before vs. After — Real-World 7-Page Metropolis Report

| Dimension | V7 Screenshot (Before V8) | V8 Fixed Behavior (Verified) |
|---|---|---|
| **Laboratory Identity (when logo is raster artwork)** | `LABORATORY NOT IDENTIFIED (15%)` despite decoded `lims.metropolisindia.com` QR — or mis-parsed `"Lab ID : MTR-V8-0042"` | **`Metropolis Healthcare (displayed on document — not independently authenticated)`** via generalized allowlisted QR domain claim (`QR_DOMAIN_CLAIM_ONLY_UNVERIFIED`, `proof_level = CLAIMED_ISSUER`). Lookalike domains like `lims.metropolisindia.com.evil.example` strictly rejected. |
| **Absolute WBC Differential Units (`0.03` basophils vs `20–100`)** | 4 rows `UNIT_AMBIGUOUS`, 5th absolute basophil row (`0.03` vs `20–100`) falsely flagged **`LOW`** | **ZERO false `LOW` flags** across all 5 absolute WBC rows (`ABS_NEUTROPHILS`, `ABS_LYMPHOCYTES`, `ABS_MONOCYTES`, `ABS_EOSINOPHILS`, `ABS_BASOPHILS`). Reconciles explicit `10³/µL` / `10⁹/L` to `NORMAL`; flags inconsistent `cells/cu.mm` scale as **`UNIT_AMBIGUOUS`**. |
| **Source Verification Lifecycle** | Stuck in `"Pending issuer confirmation"` / `AUTHENTICITY_PENDING` indefinitely | Terminates cleanly as **`SOURCE_UNVERIFIED / VERIFICATION_UNAVAILABLE`** (`verification_terminal = True`) with full 6-method audit log (`pdf_cryptographic_signature`, `qr_code_decode_and_allowlist`, `metropolis_authorized_api`, `generic_external_lab_api`, `abdm_hiu_consent_exchange`, `nabl_accreditation_scope`). Promotes to **`SOURCE_VERIFIED`** and organically recalculates DTI (`65 → 97/100`) ONLY when trusted PKI or authenticated issuer API confirms. |
| **Patient Matching & Dependents** | Risk of false `PATIENT MATCHED` or mixing another person's report into policyholder baseline | Strict normalized full-token matching; unrelated person triggers `PATIENT_MISMATCH / DEPENDENT_PROFILE_REQUIRED` with inline authorized dependent profile creation (`POST /api/dependents` + `assign-dependent`), keeping primary baseline untouched. |
| **DTI Honesty** | Risk of confusion between readability and authenticity | `issuer_provenance` stays strictly `0/32` when unverified (`DTI 61–65/100`, Readability `90–96%`). Never artificially inflated to `>=70`. |

---

## Exact Files Added / Modified in V8
- **Merged V7 Metropolis Hotfix & Generalized:**
  - `backend/issuer_verification.py`: Added `lims.metropolisindia.com`, `OFFICIAL_DOMAIN_TO_BRAND`, and `resolve_claimed_issuer_from_qr()`.
  - `backend/document_engine.py`: Added Unicode superscript units (`10³/µL`, `10⁹/L`), fixed absolute basophil threshold (`ref_scale_lower >= 10`), tightened patient token matching, and excluded `Lab ID : ...` key-value lines from issuer-header detection.
  - `backend/verification.py`: Added typed `issuer_identity_evidence`, `proof_level` (`EXTRACTED | CLAIMED_ISSUER | AUTHENTICATED_ISSUER`), and QR-domain claimed-issuer resolution.
  - `backend/tests/test_metropolis_identity_patch.py` & `docs/METROPOLIS_V7_IDENTITY_UNIT_HOTFIX.md`.
- **Durable V8 Contracts & Datasets:**
  - `backend/agent_runtime/state.py`, `backend/agent_runtime/document_workflow.py`, `backend/agent_runtime/__init__.py`: Added `ProofLevel`, `VerificationStatus`, `IssuerIdentityEvidence`, `Evidence`, `AgentContext`, and `finish_document_workflow()`.
  - `datasets/manifest.yaml` & `scripts/setup_data.py`: Reproducible license & SHA-256 verification CLI (`--verify-licenses --verify-hashes --skip-gated`).
  - `backend/tests/test_v8_complete.py`: 5 new V8 security, unit, ProofLevel, manifest, and raster-logo Metropolis regression tests (total **41 passed, 0 failed**).
- **Original UI Polish:**
  - `frontend/src/App.jsx`: Shows `Issuer on Document` (`display_label`), collapses the 6-method verification table by default via progressive disclosure, and wraps long filenames cleanly on Overview.
- **V8 Documentation Suite:**
  - `README.md`, `docs/V8_CHANGELOG.md`, `docs/PROVIDER_INTEGRATION_MATRIX.md`, `docs/DATASET_AND_MODEL_PROVENANCE.md`, `docs/AGENT_WORKFLOW_AND_TRACE.md`, `docs/KNOWN_LIMITATIONS_AND_PRODUCTION_GATES.md`.
