# Local Verification Matrix (All-Labs Offline-First — V8.4)

## 1. Supported File Types & Executed Local Checks

| Format | Magic Bytes Sniffed | Local Structural Check | Content / OCR Check | QR & Signature Checks |
|---|---|---|---|---|
| **PDF (`.pdf`)** | `%PDF-` | `pikepdf` (`libqpdf 12.4.2`) `check_pdf_syntax()` + `get_warnings()`, active JS/action hygiene, encryption check | Native text layer per page; pixel quality (`white_ratio`, `black_ratio`, `contrast_span`, `edge_density`) + local `RapidOCR` ONNX (with dark-theme inversion) on sparse pages | Real `/Type /Sig` + `/ByteRange` + PKCS#7 X.509 inspection; `zxing-cpp` + OpenCV QR decode across up to 10 pages |
| **Word (`.docx`)** | `PK\x03\x04` + `word/document.xml` | ZIP integrity, zip-bomb ratio (`<= 120x`, `<= 50MB`), `vbaProject.bin` macro block, dangerous external `.rels` block | Paragraphs, tables, `w:txbxContent` text boxes, AND embedded `word/media/*` image OCR | `zxing-cpp` + OpenCV QR decode on embedded `word/media/*`; PDF `/Sig` marked `NOT_APPLICABLE` |
| **Image (`.png`, `.jpg`, `.jpeg`, `.tif`, `.tiff`)** | PNG / JPEG / TIFF headers | Pillow header & pixel-count guard (`<= 16MP`), EXIF metadata | Pixel quality classifier first (blank white, all-black, transparent, uniform, tiny, dark-theme readable) + local `RapidOCR` ONNX | `zxing-cpp` + OpenCV QR decode; PDF `/Sig` marked `NOT_APPLICABLE` |
| **Legacy Word (`.doc`)** | `\xd0\xcf\x11\xe0` | Rejected safely (`HTTP 400`, `UNSUPPORTED_FORMAT`) | Instructs customer to export as PDF or `.docx` | Not applicable |

## 2. Independent 8-Axis Status Architecture

| Axis | Possible Values | Notes |
|---|---|---|
| `ingestion_status` | `ACCEPTED \| UNSUPPORTED_FORMAT \| SECURITY_BLOCKED \| MALFORMED_FILE \| ENCRYPTED_NEEDS_PASSWORD` | Magic-byte, security hygiene & container validation |
| `content_usability` | `READABLE \| PARTIAL_EXTRACTION \| EMPTY_DOCUMENT \| UNREADABLE \| NO_MEDICAL_EVIDENCE` | Page-by-page legibility & clinical observation presence |
| `local_checks_status` | `OFFLINE_CHECKS_PASSED \| PARTIAL_CHECKS \| REVIEW_REQUIRED \| CHECKS_FAILED \| NOT_APPLICABLE` | Green **`Offline Verification Passed`** ONLY when `OFFLINE_CHECKS_PASSED` |
| `source_provenance` | `SOURCE_VERIFIED \| SOURCE_UNVERIFIED \| VERIFICATION_UNAVAILABLE \| CONTRADICTED \| ERROR_RETRYABLE` | STRICTLY independent of local checks; never inferred from offline pass |
| `patient_binding` | `PATIENT_MATCHED \| DEPENDENT_AUTHORIZED \| PATIENT_MISMATCH \| PATIENT_UNRESOLVED` | Mismatch blocks green badge and protects primary baseline |
| `medical_analysis` | `ANALYZED \| PRELIMINARY \| LIMITED \| NOT_POSSIBLE` | Blank/black/corrupt/empty files always `NOT_POSSIBLE` |
| `baseline_eligibility` | `VERIFIED_BASELINE_READY \| PROVISIONAL_ONLY \| BLOCKED` | Verified baseline lock requires `SOURCE_VERIFIED` + authorized patient |
| `workflow_lifecycle` | `QUEUED \| RUNNING \| COMPLETED \| COMPLETED_WITH_LIMITATIONS \| FAILED \| TIMED_OUT` | Always terminates cleanly; never stuck `PENDING` forever |

## 3. What Offline Verification Proves vs. Does NOT Prove

- **What `Offline Verification Passed` proves:**
  - The file passed local format, hygiene, and structural validation (`libqpdf` / OOXML / Pillow).
  - Genuine legible medical content was extracted across all pages with unit-scale safety checks.
  - Any present QR/barcode passed local SSRF/lookalike security and report-ID consistency checks, any present PDF `/Sig` was not tampered, and patient identity did not contradict the account.
  - Exact uploaded bytes are hashed (`SHA-256`) into a persisted **Local Verification Receipt**.
- **What `Offline Verification Passed` does NOT prove:**
  - It does **NOT** prove the named laboratory issued the document (`Issuer Not Independently Verified`).
  - It does **NOT** prove absence of sophisticated pixel/text forgery before export.
  - It does **NOT** unlock a `VERIFIED_BASELINE_READY` lock or award the 32 DTI provenance points.
  - Private lab APIs (Metropolis, Dr Lal, Thyrocare, Agilus, Apollo), ABDM HIU, DigiLocker, and licensed insurer APIs remain deferred cleanly until authorized credentials exist.
