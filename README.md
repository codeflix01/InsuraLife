# InsuraLife — AI-Powered Dynamic Health Insurance & Claims Intelligence Platform

InsuraLife is a customer-facing, India-specific dynamic health insurance decision-support platform featuring **all-labs offline medical-document verification** (local CPU OCR via `RapidOCR` ONNX, `libqpdf`/`pikepdf` structural forensics, offline QR/barcode security via `zxing-cpp` + OpenCV, real PDF PKCS#7 signature inspection, deterministic Document Trust Index), permanent original baseline + dynamic longitudinal health reassessment, customer-reported existing policy upload & confirmation, real Indian insurer plan comparisons & verified official quote handoff, `Decimal` InsuraFinance OOP simulator, policy-aware 16-point AI Claims Pre-Check with downloadable PDF reports, and evidence-grounded InsuraBot Q&A.

## Windows PowerShell Quick Start

Run from the project root (`InsuraLife_Autonomous_Demo`, containing `backend/` and `frontend/`):

```powershell
# 1. Backend virtual environment & pinned dependencies (Python 3.12)
py -3.12 -m venv backend\.venv
backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt

# 2. Run full backend test suite
Push-Location backend
.\.venv\Scripts\python.exe -m pytest tests -q
Pop-Location

# 3. Verify dataset licenses & SHA-256 hashes
backend\.venv\Scripts\python.exe scripts\setup_data.py --verify-licenses --verify-hashes

# 4. Run forensic & ML benchmarks
backend\.venv\Scripts\python.exe backend\evaluation\document_forensics\eval_forensics.py
Push-Location backend
.\.venv\Scripts\python.exe -m evaluation.run_full_eval
Pop-Location

# 5. Build frontend (always use npm.cmd on Windows PowerShell)
Push-Location frontend
npm.cmd install
npm.cmd run build
Pop-Location
```

### Start Locally (Two PowerShell Terminals)

**Terminal 1 — Backend (FastAPI on `http://127.0.0.1:8000`):**
```powershell
Push-Location backend
$env:INSURALIFE_JWT_SECRET = "change-this-to-a-32-char-random-local-secret"
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
```

**Terminal 2 — Frontend (Vite on `http://127.0.0.1:5173`):**
```powershell
Push-Location frontend
npm.cmd run dev -- --host 127.0.0.1 --port 5173
```

## Documentation & Honest System Boundaries

- [docs/IMPLEMENTATION_CHANGELOG.md](docs/IMPLEMENTATION_CHANGELOG.md) — Exact files created/updated and behavior changes
- [docs/LOCAL_VERIFICATION_MATRIX.md](docs/LOCAL_VERIFICATION_MATRIX.md) — Supported formats, 8-axis status architecture, what offline checks prove vs. do not prove
- [docs/REAL_TEST_RESULTS.md](docs/REAL_TEST_RESULTS.md) — Verbatim Windows test, build, forensic benchmark, and live browser E2E results
- [docs/MODEL_REGISTRY.md](docs/MODEL_REGISTRY.md) — Pinned ML/OCR/forensics artifacts, dataset SHA-256 provenance, and limitations
- [docs/INTEGRATION_MATRIX.md](docs/INTEGRATION_MATRIX.md) — Honest `LIVE` vs `OFFLINE` vs `SANDBOX` vs `UNAVAILABLE` provider matrix
- [docs/DOCUMENT_THREAT_MODEL.md](docs/DOCUMENT_THREAT_MODEL.md) — Threat model, adversarial defenses, and forensic model card
- [docs/FORENSIC_EVALUATION.md](docs/FORENSIC_EVALUATION.md) — Reproducible 17-case multi-lab positive & negative evaluation report
- [docs/KNOWN_LIMITATIONS_AND_PRODUCTION_GATES.md](docs/KNOWN_LIMITATIONS_AND_PRODUCTION_GATES.md) — Production launch gates & non-claims


## Real Indian Policy Buying Workflow

InsuraLife is an independent health-insurance decision companion (not an IRDAI-licensed insurer or broker). Customers follow a transparent 5-step path:

1. **Compare Real Indian Plans** — View responsive plan cards in **Dynamic Decisions** and **InsuraFinance** backed by the single schema-validated registry (`backend/data/insurer_products.json`). Fictional sandbox plans (`Care Plus`, `Care Advance`, `Care Secure`) are isolated inside a clearly labeled Demo/Sandbox section (hidden in production).
2. **Save & Compare Side by Side** — Shortlist plans (`POST /api/india/products/save`) or compare up to 3 plans side by side.
3. **Get Official Quote (External Handoff)** — Click **Get Official Quote** / **Visit insurer to get a quote**. InsuraLife confirms you are leaving for an allowlisted official insurer domain, logs `QUOTE_HANDOFF_STARTED` (`POST /api/india/products/quote-handoff`, never marking a policy purchased or active), and opens the insurer website in a secure new tab with zero customer PHI in the URL.
4. **Apply Directly with the Insurer** — Complete your medical disclosures, review the Customer Information Sheet (CIS) & policy wording, and pay the insurer directly if you accept their offer.
5. **Connect Your Issued Policy** — Upload your issued policy PDF under **I already bought a policy** (`POST /api/policy/extract-document`). InsuraLife extracts the insurer, policy number, UIN, sum insured, renewal date, and waiting period, enforces policyholder name matching, and saves it honestly as `CUSTOMER_PROVIDED_UNVERIFIED` until independently verified.

## Insurer Product Source-Refresh Process

- Official product metadata is stored in `backend/data/insurer_products.json` and validated via Pydantic (`backend/india_rules_engine.py`).
- To politely re-verify official insurer domain availability and update `last_checked_at`, call `POST /api/india/products/refresh` (authenticated) or run `refresh_insurer_product_sources()`.
- Refresh checks use strict HTTPS + official domain allowlists with retry/backoff, never scrape protected quote forms, never bypass WAF/CAPTCHA, and mark stale (>90 days) or unreachable sources with `Confirm current offering on insurer website`.
- See [docs/POLICY_PURCHASE_AND_READABILITY_UPGRADE.md](docs/POLICY_PURCHASE_AND_READABILITY_UPGRADE.md) for full details.

## Free-Tier Cloud Deployment & Uptime Reliability

- **Single-URL Render Deployment**: `Dockerfile` + `render.yaml` run the built React SPA and FastAPI backend under one HTTPS URL on Render Free Tier with `healthCheckPath: /api/health`.
- **Fast Startup & Thread-Safe Lazy Loading**: Heavy ML, TF-IDF indexing, `RapidOCR`/forensics, `PyMuPDF`, and `ReportLab` modules initialize lazily under `threading.RLock()` on first use instead of blocking server port binding.
- **Real Readiness Probe (`/api/health`)**: Verifies SQLite connectivity (`SELECT 1`, `users`), `state_dir` write capability, ML registry, and frontend SPA status, returning `503` if database or storage fails.
- **Uptime & Quota-Safe Keepalive (Free Tier)**: `.github/workflows/insuralife-uptime.yml` runs on a lightweight hourly cadence (`17 * ...` through `2027-01-16T23:59:59Z`) with 6 retries and exponential backoff (`5s, 10s, 20s, 35s, 45s`) so it survives Render's ~45s cold boot after 15-minute idle sleep without keeping the container pinned awake 24/7 (using ~90 of Render's 750 free instance hours across a 15-day window while reserving ~88% headroom for judging sessions). If instant zero-cold-start latency is needed during a fixed demo block, you may optionally enable a free external monitor (such as UptimeRobot or `cron-job.org` at 5–10 min intervals) *only* for that window so total monthly workspace instance hours stay well under 750h/month.
