# InsuraLife V5 — External Integration & Connector Matrix

All external connectors are surfaced live in the **Connector & Agent Diagnostics** drawer (`GET /api/connectors/status`). Unconfigured external dependencies always report `UNCONFIGURED` (never faked as `LIVE`).

| Connector ID | System / Capability | Default Mode (`PUBLIC_DEMO` / `SANDBOX`) | `PRODUCTION` Mode (Unconfigured) | Configuration Variable(s) | Honest Boundary |
|---|---|---|---|---|---|
| `policy_wording_kb` | Approved Policy Wording Knowledge Base (Hybrid RAG) | `LIVE` | `LIVE` | Local `knowledge-base/*.md` | Grounded retrieval over approved local Markdown policy rules |
| `issuer_verification_api` | Hospital / NABL Lab Verification API | `SANDBOX` (local synthetic ledger for demo fixtures only) | `UNCONFIGURED` | `EXTERNAL_ISSUER_API_URL` | Real lab reports always remain `AUTHENTICITY_PENDING` until live API/PKI is connected |
| `insurer_product_feed` | Insurer-Owned Product & Tariff Feed (`policy_providers.py`) | `SANDBOX` (versioned sandbox catalogue) | `UNCONFIGURED` (returns empty live quotes) | `INSURER_PROVIDER_API_URL`, `INSURER_PROVIDER_API_KEY` | Never presents sandbox pricing as licensed IRDAI-filed live quotes |
| `irdai_regulatory_feed` | IRDAI Official Regulatory Updates | `UNCONFIGURED` | `UNCONFIGURED` | Manual legal/compliance review | Static reference excerpts only; no unreviewed scraping |
| `consented_wearables` | Consented Wearable / HealthKit / ABHA Feed | `UNCONFIGURED` | `UNCONFIGURED` | Partner OAuth / ABHA Gateway | Requires explicit patient consent & clinical validation |
| `telephony_callback` | Telephony / Automated Callback Provider | `UNCONFIGURED` | `UNCONFIGURED` | `TELEPHONY_PROVIDER` | Callback tickets persist locally as `REQUESTED` (`call_connected: false`) |
| `malware_scanner` | Upload Antivirus / Malware Scanner | `UNCONFIGURED` (built-in static hygiene active) | `UNCONFIGURED` (built-in static hygiene active) | `MALWARE_SCAN_CMD` | Built-in magic-byte, PDF active-content & DOCX macro checks always run |
| `ollama_llm` | Local Ollama LLM Phrasing | `UNCONFIGURED` (deterministic RAG fallback active) | `UNCONFIGURED` | `OLLAMA_MODEL`, `OLLAMA_URL` | Optional phrasing layer; strict grounding & injection guardrails always enforced |
| `voice_stt` | Server-Side Speech-to-Text (`POST /api/voice/transcribe`) | `UNCONFIGURED` (browser Web Speech API fallback) | `UNCONFIGURED` | `STT_PROVIDER` | Explicitly returns `STT_PROVIDER_NOT_CONFIGURED` if unset |
