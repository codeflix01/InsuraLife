# InsuraLife — Policy Discovery, Real Purchase Path & InsuraBot Readability Upgrade

## What Changed

1. **Conversational, Readable InsuraBot (`backend/retrieval.py`, `frontend/src/components/InsuraAI.jsx`)**
   - Answers directly in 1–2 plain-language sentences followed by at most 3 concise bullet points.
   - Eliminated all raw internal RAG markers (e.g. `[01_medical_document_verification#4]`), `.md` filenames, `Your account facts:`, and unstructured KB excerpt dumps from visible replies.
   - Structured `sources` metadata (`title`, `source_type`, `source_url`, `as_of`, `excerpt`, hidden `internal_id`) is rendered inside a clean collapsible **`Sources and policy documents`** drawer.
   - Added an optional **`Explain more`** button when expanded detail is available and safe JSX paragraph/bullet/link rendering (`FormattedMessage`, no raw HTML injection).
   - Dedicated plain-language guidance for `"How can I buy a new health insurance policy?"` and `"Get this policy for me"` explaining comparison → official insurer quote link → insurer application → uploading the issued policy back to InsuraLife.

2. **Responsive Real Indian Insurer Cards & Separated Demo Sandbox (`frontend/src/components/IndianPolicyCards.jsx`, `frontend/src/App.jsx`, `frontend/src/components/InsuraFinance.jsx`, `frontend/src/components/PolicyHub.jsx`)**
   - Replaced cramped multi-column horizontal tables with responsive 2-column (desktop) / 1-column (mobile) plan cards showing insurer, plan name, `Educational fit check`, `Official quote needed`, sum-insured range, room-rent rule, restoration, PED waiting period, co-pay/deductible, and expandable `Read Policy Details` (properly wrapped IRDAI UIN, wording version, exclusions, official CIS link, source provenance).
   - Put real named Indian insurer plans FIRST in **Dynamic Decisions**, **InsuraFinance**, and **PolicyHub**, all powered by the single schema-validated product registry (`backend/data/insurer_products.json`).
   - Isolated fictional sandbox plans (`Care Plus`, `Care Advance`, `Care Secure`) inside a clearly labeled collapsible **`Demo / Sandbox Practice Mode (Fictional Plans — Not Real Insurers)`** box, completely hidden in production (`demo_mode=False`).

3. **Versioned Schema-Validated Registry & Verified Official Insurer URLs (`backend/data/insurer_products.json`, `backend/india_rules_engine.py`)**
   - Pydantic-validated registry (`InsurerProductRegistry` / `InsurerProductRecord`) storing `insurer_id`, `product_id`, `uin`, `wording_version`, `effective_date`, `last_checked_at`, `official_cis_url`, `official_quote_url`, `quote_link_scope`, `url_verification_status`, `discovery_status`, `allowed_hosts`, `unknown_fields`, and `data_provenance`.
   - Strict HTTPS + official domain allowlist + anti-PHI validator (`validate_official_insurer_url`).
   - Real HTTP verification recorded honestly (`2026-12-04`):
     - `HTTP_200_VERIFIED`: HDFC ERGO (`www.hdfcergo.com`), Niva Bupa (`www.nivabupa.com`), Aditya Birla (`www.adityabirlahealthinsurance.com`), Tata AIG (`www.tataaig.com`), ManipalCigna (`www.manipalcigna.com`).
     - `JS_OR_WAF_PROTECTED_OFFICIAL_HOST`: Care Health (`www.careinsurance.com`, HTTP 403 WAF), ICICI Lombard (`www.icicilombard.com`, HTTP 403 WAF — never bypassed).
     - `TIMEOUT_CONFIRM_ON_INSURER_SITE`: Star Health (`www.starhealth.in`, timed out — flagged `Confirm current offering on insurer website`).
   - Controlled source refresh endpoint: `POST /api/india/products/refresh` (polite retry/backoff + redirect host check, never scrapes protected quote pages or bypasses WAF/CAPTCHA).

4. **Real Buying Workflow Without Pretending to Sell Insurance (`POST /api/india/products/quote-handoff`, `POST /api/policy/extract-document`)**
   - **Compare → Save → Get Official Quote → Apply on Insurer Website → Connect Your Issued Policy**.
   - Clicking **Get Official Quote** / **Visit insurer to get a quote** opens a transparent confirmation dialog (`"You are leaving InsuraLife and applying directly with the insurer."`) with a 6-step buying guide, logs `QUOTE_HANDOFF_STARTED` in the hash-chained audit trail ONLY (never creating `APPLICATION_SUBMITTED`, `QUOTE_RECEIVED`, or `POLICY_ACTIVE`), and opens the allowlisted official URL in a new secure tab (`noopener,noreferrer`).
   - **"I already bought a policy / Connect my policy"** extracts insurer, policy number, IRDAI UIN, policyholder name, sum insured, dates, and waiting periods, enforces policyholder name matching (`MATCHED` vs `MISMATCH_REVIEW_REQUIRED`), and persists as `CUSTOMER_PROVIDED_UNVERIFIED` (never silently marking `ACTIVE_ISSUED`).

## Verification

- **Backend `pytest`:** `72 passed, 0 failed` (including `backend/tests/test_policy_purchase_and_readability.py`).
- **Frontend Production Build:** `npm.cmd run build` (`vite build`) passed in `6.63s` (`2,000` modules, `0` errors).
- **Automated Browser Subagent Note:** The automated browser verifier encountered a host account verification error (`PERMISSION_DENIED 403`) on this turn; the live app is running on `http://127.0.0.1:5173/` for immediate visual inspection at 1440px, 768px, and 360px.
