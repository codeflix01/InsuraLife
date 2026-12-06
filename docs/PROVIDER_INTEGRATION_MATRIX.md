# InsuraLife V8 — Provider Integration Matrix

| Provider / Connector | Category | Default Status | Production (Unconfigured) | Official Docs | Required Credentials | Onboarding Notes |
|---|---|---|---|---|---|---|
| **Local Policy Wording Hybrid RAG** | Knowledge / RAG | `LIVE` | `LIVE` | Local `knowledge-base/*.md` | None | Approved versioned Markdown corpus with citations |
| **Metropolis Issuer Verifier** | Lab Provenance | `UNCONFIGURED` | `UNCONFIGURED` | `https://www.metropolisindia.com/` | `METROPOLIS_VERIFY_API_URL`, `METROPOLIS_VERIFY_API_KEY` | Public website/QR alone is NOT report authentication; requires partner API agreement |
| **Generic External Lab Verifier** | Lab Provenance | `UNCONFIGURED` | `UNCONFIGURED` | Partner-specific | `EXTERNAL_ISSUER_API_URL`, `EXTERNAL_ISSUER_API_KEY` | Works for any Indian or international lab with authenticated JSON endpoint |
| **PDF PKI Trust Anchor** | Crypto Signature | `UNCONFIGURED` | `UNCONFIGURED` | X.509 / PKCS#7 | `TRUSTED_ISSUER_CA_BUNDLE` | Verifies `/Type /Sig` `/ByteRange` + CA chain without trusting self-signed certs |
| **DigiLocker / API Setu** | Digital Documents | `UNCONFIGURED` | `UNCONFIGURED` | `https://apisetu.gov.in/digilocker` | `DIGILOCKER_CLIENT_ID`, `DIGILOCKER_CLIENT_SECRET`, `DIGILOCKER_REDIRECT_URI` | OAuth2 + OIDC + PKCE Requester registration on API Setu Partners Portal |
| **ABDM / ABHA HIE-CM (HIU)** | Health Records | `UNCONFIGURED` | `UNCONFIGURED` | `https://abdm.gov.in/` / `https://sandbox.abdm.gov.in/` | `ABDM_CLIENT_ID`, `ABDM_CLIENT_SECRET`, `ABDM_ENV` | Requires NHA Sandbox Milestone 3 HIU approval & patient ABHA consent |
| **NABL Directory** | Lab Discovery | `UNCONFIGURED` | `UNCONFIGURED` | `https://nabl-india.org/lab-accreditation/` | `NABL_DIRECTORY_SNAPSHOT_PATH` | Entity accreditation scope discovery ONLY (never authenticates individual reports) |
| **Licensed Insurer / Aggregator** | Quotes & Issuance | `SANDBOX` | `UNCONFIGURED` | `https://irdai.gov.in/` | `INSURER_PROVIDER_API_URL`, `INSURER_PROVIDER_API_KEY`, `INSURER_WEBHOOK_SECRET` | Sandbox simulation disabled (`403`) in `INSURALIFE_MODE=PRODUCTION` |
| **Claims / TPA Gateway** | Claims Submission | `UNCONFIGURED` | `UNCONFIGURED` | `https://irdai.gov.in/` | `CLAIMS_TPA_API_URL`, `CLAIMS_TPA_API_KEY` | Local draft extraction & pre-check only until carrier/TPA contract provisioned |
| **Telephony / ClamAV / Ollama / STT** | Ops & Voice | `UNCONFIGURED` | `UNCONFIGURED` | Provider-specific | `TELEPHONY_PROVIDER`, `MALWARE_SCAN_CMD`, `OLLAMA_MODEL`, `STT_PROVIDER` | Safe local fallbacks active; never fakes outbound calls |
