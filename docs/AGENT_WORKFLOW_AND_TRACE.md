# InsuraLife V8 — Durable Agent Workflow Graph & Sample Execution Trace

## 1. Document Intake & Verification State Graph

```mermaid
flowchart LR
    U["UPLOADED"] --> P["PARSED (PyMuPDF + OCR Fallback)"]
    P --> E["STRUCTURED_EXTRACTION (CBC Unit Reconciler + Prompt-Injection Sanitizer)"]
    E --> C["CLAIMED_ISSUER_IDENTIFIED (Text Header / Allowlisted QR Domain)"]
    C --> V["SOURCE_CHECKS_COMPLETED (PKI / QR / Metropolis API / Generic API / ABDM / NABL)"]
    V -->|"Authoritative Proof"| SV["SOURCE_VERIFIED (AUTHENTICATED_ISSUER) -> VERIFIED_BASELINE_ELIGIBLE"]
    V -->|"No Live Proof"| VU["SOURCE_UNVERIFIED / VERIFICATION_UNAVAILABLE (Terminal) -> PRELIMINARY_ONLY"]
    V -->|"Tampered / Mismatch"| SC["SUSPICIOUS / SOURCE_CONTRADICTED -> REVIEW_REQUIRED"]
```

## 2. Redacted Real Executed Agent Run (7-Page Metropolis PDF)
Captured directly from `inspect_document` + `DocumentAgent.run(...)` (`workflow_runs` & `workflow_steps` persisted in SQLite):

```json
{
  "workflow_type": "DOCUMENT_AGENT",
  "state": "COMPLETED",
  "extraction_status": "EXTRACTED",
  "issuer_proof_level": "CLAIMED_ISSUER",
  "claimed_issuer": "Metropolis Healthcare",
  "status": "SOURCE_UNVERIFIED",
  "provenance_status": "VERIFICATION_UNAVAILABLE",
  "verification_terminal": true,
  "assessment_scope": "PRELIMINARY",
  "dti_score": 65,
  "readability_score": 96,
  "extracted_count": 47,
  "qr_decoded_ids": ["MTR-2026-0098412"],
  "steps": [
    {"step": 1, "agent": "Medical Document Agent", "tool": "extract_and_normalize_medical_document", "status": "COMPLETED", "observations": 47},
    {"step": 2, "agent": "Provenance & Trust Agent", "tool": "verify_document_provenance", "status": "UNAVAILABLE", "checks": [
      {"method": "pdf_cryptographic_signature", "adapter": "pymupdf_pkcs7_x509", "outcome": "UNAVAILABLE", "duration_ms": 0},
      {"method": "qr_code_decode_and_allowlist", "adapter": "zxing_cpp_local_offline", "outcome": "DECODED_OFFICIAL_ISSUER", "duration_ms": 22},
      {"method": "metropolis_authorized_api", "adapter": "MetropolisIssuerAdapter", "outcome": "UNAVAILABLE", "duration_ms": 0},
      {"method": "generic_external_lab_api", "adapter": "GenericExternalLabAdapter", "outcome": "UNAVAILABLE", "duration_ms": 0},
      {"method": "abdm_hiu_consent_exchange", "adapter": "ABDMHIUAdapter", "outcome": "UNAVAILABLE", "duration_ms": 0},
      {"method": "nabl_accreditation_scope", "adapter": "NABLDirectoryAdapter", "outcome": "DISCOVERY_ONLY", "duration_ms": 0}
    ]},
    {"step": 3, "agent": "Compliance & Quality Agent", "tool": "finalize_audited_workflow", "status": "COMPLETED", "baseline_locked": false}
  ]
}
```
