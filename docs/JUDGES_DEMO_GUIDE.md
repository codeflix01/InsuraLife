# InsuraLife — End-to-End Judges' Demonstration Guide

> All demo accounts, medical PDFs, labs, hospitals, policies, and prices are **synthetic**. Calibrated ML metrics come from the public **UCI Heart Disease** benchmark (CC BY 4.0) and are clearly labeled as research indicators, not actuarial pricing or clinical diagnosis.

## Complete Acceptance Demonstration (4–5 Minutes)

1. **Customer Login & Immutable Baseline**:
   - Sign in as `customer` / `Demo@123`.
   - Open **Document verification** → click **01 · Verified baseline PDF**.
   - Show the **RAS indicator (95/100)** AND the decomposed **DTI (100/100)** plus extracted & unit-normalized medical values.
   - Note that the original baseline (`10/100`) is locked as `is_baseline=True`.

2. **Verified Health Event & Longitudinal Reassessment**:
   - Click **02 · Verified cardiac event PDF**.
   - Open **Dynamic decisions**: show **Immutable Original Baseline (10/100)** vs **Current Index (86/100)**, the 5/8/10 configurable advisory tier (explicitly NOT an IRDAI rate), the **SCHEDULE FOR RENEWAL** nonbinding recommendation (existing ₹10L policy unchanged!), and the supplementary **Calibrated UCI ML Signal** honestly disclosing partial lab features.
   - Click **Request Authorized Insurer Underwriting Review** to submit a real persisted application (`UNDERWRITER_REVIEW`).

3. **Adversarial & Fraud-Review Cases**:
   - Return to **Document verification** and click **03 Blank**, **04 Unknown Issuer**, **05 Tampered**, and **06 Unsigned Word**.
   - Show that none of them alter trusted health risk, and every non-verified upload is automatically routed to the insurer's **Evidence & DTI Queue**.
   - Re-click **02 · Verified cardiac event PDF** to prove duplicate replay is blocked (`409 Conflict`).

4. **Insurer Underwriting, Authorized Offer & Governance**:
   - Log out and sign in as `insurer` / `Demo@123`.
   - Open **Underwriting & Queue**:
     - Under **Underwriting & Appeals**, inspect the customer's application and click **Issue Renewal Offer** (effective `2027-11-12` per renewal-only rule — attempting a pre-renewal date is blocked!).
     - Under **Evidence Queue**, review the tampered report and click **Confirm Invalid**.
     - Under **ML Registry, Audit & Connectors**, show the real UCI Heart Disease model card (ROC-AUC 0.8824), SHA-256 **CHAIN VERIFIED**, and honest `NOT_CONFIGURED` statuses for unconfigured external APIs.

5. **Customer Offer Decision (Accept or Decline), InsuraAI & Support**:
   - Log back in as `customer` / `Demo@123`.
   - Open **My Policy & Offers**: inspect exact offer terms, waiting periods, deductible, and expiry. Click **Accept Offer** (or **Decline Offer** to prove existing ₹10L policy stays 100% active!).
   - Open **InsuraAI**: ask *"Why did my risk change?"*, *"What are the exact terms of my offer?"*, and *"Can you raise a callback ticket?"* — show persisted conversation sidebar, scoped tool badges, citations, and explicit confirmation before ticket creation.
   - Open **Timeline & Alerts** to verify SHA-256 audit chain and deterministic orchestrator traces.
   - Restart the backend server and refresh: all policies, offers, risk history, chats, tickets, and audit hashes persist in SQLite.
