# InsuraLife V6 — Known Limitations & External Production Blockers

InsuraLife V6 is verified end-to-end as a complete agentic software platform in `PUBLIC_DEMO` / `SANDBOX` mode. The following external blockers and scope boundaries remain transparently documented:

1. **External Partner Credentials Required for Live Mode:**
   - DigiLocker / API Setu Requester OAuth2 credentials
   - NHA ABDM / ABHA Sandbox & Production HIU credentials
   - Licensed insurer / aggregator quoting, underwriting, and policy issuance APIs (and signed webhooks)
   - TPA / insurer claims submission APIs
   - Direct diagnostic laboratory verification APIs or issuer PKI trust chains
2. **Regulatory & Legal Approvals:**
   - Live insurance distribution, quoting, or issuance in India requires IRDAI regulatory authorization and legal review of product wording & DPDP Act compliance.
3. **Clinical & Actuarial Scope Boundaries:**
   - The calibrated `uci_cvd_v1` ML model is trained on public historical UCI Heart Disease cohorts (CC BY 4.0) and serves strictly as an audited research reference—never an actuarial underwriting model or clinical diagnosis.
   - Raw medical imaging interpretation (ultrasound/CT/MRI/X-ray pixels) is not validated; only accompanying written radiology narratives are extracted.
4. **Production Infrastructure Scaling:**
   - Local development uses SQLite WAL + private local file storage; production multi-node deployment should migrate to encrypted managed PostgreSQL, KMS-encrypted object storage (S3/GCS), Redis/Celery workers, TLS termination, and an external ClamAV scanner (`MALWARE_SCAN_CMD`).
5. **Responsive Login Viewport Note:**
   - At compact desktop widths (`~862px`), the split login layout benefits from a responsive stack breakpoint; standard desktop (`>=1024px`) renders cleanly.
