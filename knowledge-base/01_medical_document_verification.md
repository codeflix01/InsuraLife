# Medical document verification — approved educational notes

## What source verification means
A readable PDF, an accurate OCR result, a hospital letterhead, a QR code, and the name of an accredited laboratory do NOT by themselves prove that a particular patient report was genuinely issued by that provider. Check the specific report identifier against a trusted issuer-controlled record or API, or validate a cryptographic signature under an appropriate issuer trust chain. Compare reported patient identifier, issue date, test values and issuer identity. The academic demo does this by cross-checking canonical report fields against a synthetic issuance ledger and an HMAC demonstration token; it is NOT a live NABL or provider integration.

## Document classifications
INVALID_DOCUMENT: blank pages, no recognizable content, unacceptable file type, or insufficient fields.
UNVERIFIABLE: document contains plausible medical information but lacks independent proof of issuance. A Word document, screenshot, or an issuer not found in a configured registry may be unverifiable. These conditions alone are NOT proof of fraud.
SUSPICIOUS: a hard contradiction exists, such as a mismatch with source records, altered signed values, wrong patient identity, or mismatched issuer identity. A suspicious document is flagged; an allegation of fraud requires further investigation.
SOURCE_VERIFIED: specific evidence confirms a matching issuance record and the source proof, within the limits of the trusted issuer service. In this demonstration, only synthetic lab/hospital fixture records can be source verified.

## Lab accreditation versus report origin
NABL accreditation can be checked through authoritative NABL information where access and accreditation status/scope permit it. Being accredited does not establish that a particular report was issued by the lab. Issuer proof should be checked separately. A non-NABL lab must not automatically be labelled fraudulent: many legitimate care settings are outside an accreditation database. The demo therefore uses an explicit synthetic trusted-issuer registry rather than claiming to verify all real Indian laboratories.

## File and OCR limitations
PDF text extraction and OCR can be incomplete or wrong. File extensions are validated against file signatures in this demo. Scanned images require Tesseract. QR content can be copied; signature images are not cryptographic signatures. HMAC used in the test fixture is not a genuine lab digital certificate. Production deployments need issuer-owned services and secure report storage.
