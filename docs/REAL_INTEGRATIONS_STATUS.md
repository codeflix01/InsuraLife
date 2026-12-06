# InsuraLife V6 — Real Integrations Status Summary

This file mirrors live connector states surfaced in the application's **Connector & Agent Diagnostics** panel (`GET /api/connectors/status`).

- **LIVE (`LIVE_TESTED`):** Approved local policy-wording Hybrid RAG knowledge base (`policy_wording_kb`), SQLite WAL persistence + hash-chained audit log, open-world PDF/DOCX/OCR extraction + CBC mixed-unit engine, calibrated `uci_cvd_v1` ML inference, Decimal-exact InsuraFinance engine, durable `DocumentAgent` workflow runtime (`workflow_runs`, `workflow_steps`, `background_jobs`).
- **SANDBOX (`SANDBOX_TESTED` — non-production only):** Synthetic local issuer ledger (for the 6 canonical demo fixtures), sandbox versioned product catalogue, and explicitly labeled `SANDBOX_SIMULATION` partner issuance confirmation (strictly returns HTTP `403` in `INSURALIFE_MODE=PRODUCTION`).
- **UNCONFIGURED / UNAVAILABLE (partner credentials or regulatory authorization required):** DigiLocker / API Setu Requester OAuth, ABDM / ABHA HIU v3, NABL directory snapshot, live Metropolis/lab provenance APIs, live licensed insurer/aggregator quoting & issuance APIs, Bima Sugam, TPA claims submission gateway, telephony callback provider, external ClamAV scanner, and optional local Ollama LLM.

See [INTEGRATION_MATRIX_VERIFIED.md](file:///C:/Users/Prasheeta%20Bang/.gemini/antigravity/scratch/InsuraLife_Autonomous_Demo/docs/INTEGRATION_MATRIX_VERIFIED.md) for required environment variables and partner onboarding paths.
