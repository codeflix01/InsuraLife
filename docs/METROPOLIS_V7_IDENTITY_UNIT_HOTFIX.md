# Metropolis identity/unit correction (merged & generalized in V8)

This hotfix is NOT a claim of live report authenticity verification.

Merged & generalized in V8:
- `backend/issuer_verification.py` & `backend/verification.py`: when rasterized PDF branding is absent from selectable text, locally decoded allowlisted official lab QR domains (`lims.metropolisindia.com`, `metropolisindia.com`, `lalpathlabs.com`, `apollodiagnostics.in`, `thyrocare.com`, `agilusdiagnostics.com`, `srlworld.com`, `questdiagnostics.com`, `labcorp.com`) set a typed **claimed** laboratory identity (`IssuerIdentityEvidence` with `proof_level = CLAIMED_ISSUER`, `issuer_identity_basis = QR_DOMAIN_CLAIM_ONLY_UNVERIFIED`). This is NEVER `SOURCE_VERIFIED` and awards `0/32` provenance score. Lookalike domains (e.g. `lims.metropolisindia.com.evil.example`) are strictly rejected.
- `backend/document_engine.py`: treats absolute basophil (`0.03` vs `20-100`, `cells/cu.mm`) and all 5 absolute WBC differential rows with inconsistent scales as `UNIT_AMBIGUOUS` (never false `LOW`) and supports Unicode superscript units (`10³/µL`, `10⁹/L`).
- Merged `backend/tests/test_metropolis_identity_patch.py` and expanded with V8 security & generalization tests in `backend/tests/test_v8_complete.py`.
