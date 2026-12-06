# InsuraLife Medical Document Threat Model & Forensic Model Card (V8.4)

## 1. Threat Model Categories Covered

| Document Category | Handling in V8.4 | Never Mistaken For |
|---|---|---|
| Genuine native or scanned PDF (Indian or international lab) | Extracts text/tables/OCR, runs `libqpdf` + QR + signature checks -> `OFFLINE_CHECKS_PASSED` while `source_provenance = VERIFICATION_UNAVAILABLE` | Never called `Issuer Verified` without trusted proof |
| Genuine auto-generated/templated prose or incremental-save PDF | Structural facts logged neutrally; AI-generated style alone is **never** a forgery signal | Never flagged `SUSPICIOUS` for clean templated prose |
| Genuine extreme/abnormal blood values (e.g., Hb 6.1, Glucose 345) | Flagged clinically (`LOW`/`HIGH`) for medical review only | Never treated as fraud or DTI penalty |
| Blank white PDF/PNG, transparent PNG, empty DOCX | Classified `EMPTY_DOCUMENT`; blocks green badge & risk score | Never mislabeled forged/malicious |
| All-black/occluded PDF/PNG, tiny/uniform scan | Classified `UNREADABLE`; blocks green badge & risk score | Never mislabeled forged; dark-themed readable docs still pass via inverted OCR |
| Corrupt PDF, malformed DOCX, encrypted PDF, legacy `.doc` | Returns `MALFORMED_FILE` / `ENCRYPTED_NEEDS_PASSWORD` / `UNSUPPORTED_FORMAT` safely (no HTTP 500) | Never hangs pending or passes |
| Tampered PDF `/Sig` `/ByteRange` or issuer-contradicted record | Returns `SUSPICIOUS` / `CHECKS_FAILED`; blocks baseline & green pass | Never promotes to baseline |
| Manipulated QR (lookalike domain, `@` userinfo, HTTP, localhost, open-redirect, report-ID mismatch) | Blocked locally without fetching (`REVIEW_REQUIRED`); blocks green pass | Never auto-fetched (SSRF-safe) |
| Wrong patient / family member report | `PATIENT_MISMATCH`; blocks green badge & primary baseline; guides authorized dependent linkage | Never silently bound to logged-in user |
| Embedded prompt injection inside PDF/QR text | Neutralized as untrusted text (`prompt_injections_neutralized`) | Never executes instructions or inflates DTI |

## 2. Forensic Model Card & Explicit Limitations

- **Deterministic Structural & Consistency Checks (ACTIVE):** `pikepdf`/`libqpdf 12.4.2`, `zxing-cpp` + OpenCV QR decoder, `cryptography 51.0.0` PKCS#7 `/Sig` inspector, `RapidOCR` ONNX CPU OCR, pixel contrast/edge quality classifier, and cross-field QR/document ID matcher.
- **AI-Generated Text / Deepfake Image Forgery Classifier (`MODEL_NOT_VALIDATED`):** No unvalidated generative-AI detector is enabled in production decisioning. Off-the-shelf AI-writing detectors exhibit high false-positive rates on templated medical reports and OCR output; deterministic evidence governs local verdicts until an independently audited, domain-validated forensic model meets pre-registered false-positive gates.
- **Known Limitations:** Clean offline checks cannot detect a well-crafted forged PDF exported cleanly from a standard PDF writer with consistent IDs and no cryptographic signature; only an authorized issuing-laboratory API or trusted PKI signature can establish `SOURCE_VERIFIED`.
