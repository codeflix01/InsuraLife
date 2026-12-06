# InsuraLife — End-to-End Customer User Journeys

## Journey 1: New Customer Onboarding → Baseline → Plan Selection → Activation
1. **Register & Consent:** Customer creates a private account (`POST /api/auth/register`). Starts honestly in `NO_POLICY` / `Profile incomplete` (never auto-issued a fake active policy).
2. **Personal Details & Existing Coverage Question:** Customer opens **Personal Details** and indicates whether they are looking for a new policy or already hold one:
   - *If YES:* Uploads existing policy PDF/DOCX (`POST /api/policy/extract-document`) for AI auto-extraction → confirms details → stored as `DECLARED_POLICY_NOT_PROVIDER_VERIFIED` until provider confirmation.
   - *If NO:* Saves coverage goal, budget, and demographics (`PUT /api/profile`).
3. **Medical Baseline Upload:** Customer uploads a multi-panel lab report (`POST /api/reports/upload`). The durable `DocumentAgent` pipeline extracts all supported observations across pages, reconciles mixed CBC units, checks patient binding, attempts configured provenance checks, computes 6-dimension DTI, and provides a clearly badged `PROVISIONAL — NOT VERIFIED BASELINE` insight if issuer verification is unavailable.
4. **AI-Recommended Plans & Explicit Consent:** Customer opens **Dynamic decisions**, compares plans with disclosed source/timestamp and `InsuraFinance` OOP math, selects a plan (`POST /api/agent/apply`), reviews waiting periods/exclusions, checks explicit offer consent, and clicks **Accept Proposal** (`POST /api/offers/{id}/decide`) or **Decline** (leaving any existing policy untouched).
5. **Authoritative Provider Confirmation:** Only a cryptographically verified authoritative insurer response (or explicitly labeled `SANDBOX_SIMULATION` confirmation in non-production environments) transitions the policy to `ACTIVE`.

## Journey 2: Longitudinal Health Event → Reassessment → Renewal Guidance
1. Customer with an immutable verified baseline later uploads a new hospital event report (`purpose=event`).
2. **Immutable Baseline Guarantee:** Original baseline remains permanently preserved; current risk is reassessed with delta and top drivers.
3. **Renewal-Only & Financial Guidance:** Policy Agent checks coverage gaps and renewal eligibility without altering active cover automatically; InsuraFinance compares current cover vs higher-cover renewal scenarios.

## Journey 3: Claims Preparation, InsuraBot & Crash-Safe Persistence
1. Customer uploads hospital discharge/invoice documents on **Claims pre-check** → Claims Agent extracts documented bill totals & completeness checklist (`POST /api/claims/extract-packet`) and runs policy pre-checks (`POST /api/claims`, always `claim_paid: false`).
2. Customer asks InsuraBot (`"Why is my DTI pending?"`, `"What should I do next?"`, `"Request callback"`) → grounded answers with citations, persisted across logout/login and server restarts.
3. Optional **Connector & Agent Diagnostics** drawer (footer) exposes live `workflow_runs`, tool timings, and `LIVE / SANDBOX / UNAVAILABLE` connector health without cluttering the customer UI.
