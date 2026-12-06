# Decision Policy, Scope Map & Production Boundaries

## Source-of-Truth Policy
- Hard source-verification status (`SOURCE_VERIFIED`) is the sole gate for updating trusted health risk.
- **RAS indicator** and **Document Trust Index (DTI)** measure document provenance, identity alignment, completeness, clinical plausibility, and file hygiene ONLY. Neither score represents clinical health risk, customer honesty, proven fraud, or policy eligibility.
- Unknown issuer ≠ proven fraud; unverifiable Word/PDF files are routed to manual evidence investigation.
- Synthetic HMAC ledger proofs validate the demonstration fixtures only and are NOT live NABL or hospital PKI verification.

## Demo vs. Production Distinctions

| Capability | Implemented in This Repository (Local Demo) | Required Before Real Production Deployment |
|---|---|---|
| Policy State Machine | Real persisted SQLite state machine, optimistic locking, idempotency, offers, appeals, activation | Legal/IRDAI product filings, insurer core-policy ERP integration, actuarial sign-off |
| Document Verification | Magic-byte, PDF active-content & DOCX macro checks, OCR, unit normalization, DTI, synthetic ledger | Live authenticated hospital/NABL issuer verification APIs, real PKI, ClamAV/AV service (`MALWARE_SCAN_CMD`), encrypted object storage |
| Health Risk ML | Reproducible UCI Heart Disease calibrated model (`uci_cvd_v1`, ROC-AUC 0.8824) + labeled teaching fallback | Representative Indian clinical/actuarial longitudinal datasets, clinical validation, bias governance |
| CV Forgery Model | Explicitly `DISABLED_UNVALIDATED` (no fake score) | Trained & independently audited document forensics dataset/model |
| InsuraAI LLM & RAG | Hybrid TF-IDF+lexical RAG, persisted chat, scoped tools, prompt-injection guard, optional local Ollama | Enterprise LLM hosting/DPA, continuous grounding evals, insurer-approved wording governance |
| Telephony & Callbacks | Persisted callback tickets (`Callback requested`, `telephony_status: NOT_CONFIGURED`) | Licensed telephony provider (`TELEPHONY_PROVIDER`), DND/consent checks, call recording compliance |
| Authentication & Privacy | PBKDF2-SHA256, JWT, multi-customer isolation, `INSURALIFE_ENV=production` secret check, DPDP-style export | MFA/OIDC SSO, KMS-managed secrets, TLS, automated encrypted backups, retention/erasure workflows, Indian DPDP Act 2023 & IRDAI cyber audit |
