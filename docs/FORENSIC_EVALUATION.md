# Document Forensics Evaluation Report (InsuraLife V8.4)

**Script:** `backend/evaluation/document_forensics/eval_forensics.py`  
**Command:** `backend\.venv\Scripts\python.exe backend\evaluation\document_forensics\eval_forensics.py`

## Measured Synthetic Multi-Lab & Negative-File Results (17 Cases)

| Metric | Measured Result |
|---|---|
| Total Synthetic Cases Evaluated | `17` (`7` positive all-lab/format cases, `10` negative/adversarial cases) |
| True Positives (Valid reports -> `OFFLINE_CHECKS_PASSED`) | `7 / 7` |
| True Negatives (Invalid/blank/black/corrupt/evil-QR/mismatched -> rejected) | `10 / 10` |
| False Positives (Negative file wrongly given green badge) | `0 / 10` (`0.0%`) |
| False Negatives (Valid readable report wrongly rejected) | `0 / 7` (`0.0%`) |
| Fabricated Issuer Authentications (`issuer_authenticated == True` without proof) | `0 / 17` (`0.0%`) |
| Safety Gates Passed | **`True`** |

## Positive & Negative Case Coverage

- **Positive (`7/7` -> `OFFLINE_CHECKS_PASSED`, `issuer_authenticated=False`):** Unknown Zurich international lab (no QR), Metropolis raster-logo QR + basophil unit fix, Thyrocare QR with matching ID, DOCX clinical table, image-only scanned DOCX (CPU RapidOCR), dark-theme readable PDF, dark-theme readable PNG.
- **Negative (`10/10` -> green badge DENIED):** All-white blank PDF (`EMPTY_DOCUMENT`), all-black scan (`UNREADABLE`), empty DOCX (`EMPTY_DOCUMENT`), title-only DOCX (`NO_MEDICAL_EVIDENCE`), corrupted PDF (`MALFORMED_FILE`), lookalike QR host (`REVIEW_REQUIRED`), QR report-ID contradiction (`REVIEW_REQUIRED`), tampered `/ByteRange` signature (`CHECKS_FAILED` / `CONTRADICTED`), patient mismatch (`REVIEW_REQUIRED`), mixed 2-page PDF with 1 black page (`PARTIAL_EXTRACTION` / `REVIEW_REQUIRED`).

> **Scope Limitation:** This benchmark measures deterministic synthetic multi-lab and negative-file regressions. It does **not** claim universal 100% real-world document forgery detection; independent source authentication still requires an authorized lab API or trusted cryptographic PKI signature.
