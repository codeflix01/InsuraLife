# InsuraLife V8 — Known Limitations & Production Release Gates

## Hard Engineering Invariants Enforced Today
- **Zero fabricated issuer verification:** Printed branding, visual `"Electronically signed"` text, or official QR domains set `CLAIMED_ISSUER` only (`0/32` provenance points), never `SOURCE_VERIFIED`.
- **Zero unauthorized policy activations:** `activate_policy()` requires exact-offer customer consent AND a signature-verified `ISSUED` provider reply; sandbox simulation confirmation returns HTTP `403` in `INSURALIFE_MODE=PRODUCTION`.
- **Zero cross-tenant leakage or PDF prompt-injection execution:** Server-derived `AuthContext` checks ownership & consent scopes; untrusted PDF text is sanitized before any agent/LLM layer.
- **Zero unverified mutations to immutable baseline:** `VERIFICATION_UNAVAILABLE` reports produce clearly badged preliminary insights only; third-party reports require an authorized dependent profile.

## External Blockers Before Regulated Production Launch
1. **Licensed Insurer & Aggregator APIs + IRDAI Authorization:** Required to replace sandbox catalogue pricing with live binding quotes and authoritative policy issuance.
2. **Authorized Lab Verification Partnerships / Trusted PKI Anchors / ABDM HIU / DigiLocker Credentials:** Required to authenticate real-world customer lab PDFs and policies automatically.
3. **Clinical & Actuarial Validation:** `uci_cvd_v1` is a public UCI research benchmark—not clinically validated for diagnosis or actuarially approved for underwriting. Raw radiology/ultrasound pixel interpretation is unvalidated (written narratives only).
4. **Enterprise Infrastructure Hardening:** Migrate SQLite WAL to encrypted managed PostgreSQL + Alembic, KMS-encrypted object storage, TLS reverse proxy, Redis/Celery workers, external ClamAV (`MALWARE_SCAN_CMD`), and DPDP/IRDAI legal compliance sign-off.
