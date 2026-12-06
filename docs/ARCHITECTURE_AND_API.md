# InsuraLife V5 — Architecture, API Surface & 3-Minute Demo Guide

## 1. System Architecture (V5)

```mermaid
flowchart TB
    subgraph UI["Original InsuraLife Customer UI (React + Vite)"]
        OV["Overview (DTI, Provisional Risk, 8 Agents)"]
        PD["Personal Details & Existing Policy Link"]
        DV["Document Verification & Reanalysis"]
        DD["Dynamic Decisions & Accept/Decline"]
        IF["InsuraFinance OOP Calculator"]
        CL["Claims Pre-Check"]
        IB["InsuraBot (SSE RAG + Voice + EN/HI/MR)"]
        DG["Connector & Agent Diagnostics Drawer"]
    end

    subgraph API["FastAPI Backend (backend/main.py)"]
        AUTH["Auth, RBAC, Rate Limit & Production Guards"]
        DOC["Open-World Document Engine & CBC Unit Reconciler"]
        VER["6-Dimension DTI & Hygiene Pipeline"]
        ENG["Immutable Baseline, Provisional Risk & UCI ML (uci_cvd_v1)"]
        WF["Policy Decision State Machine & Provider Adapter"]
        RAG["InsuraBot Hybrid TF-IDF/Lexical RAG + Scoped Tools"]
        ORCH["8-Agent Deterministic Orchestrator"]
    end

    subgraph STORE["SQLite WAL Persistence (Migrations v1-v4)"]
        DB[("users, customer_profiles, documents, risks,\npolicies, policy_link_requests, insurance_applications,\noffers, chat_messages, agent_traces, audit hash-chain")]
    end

    subgraph EXT["External Integrations (Honest LIVE / SANDBOX / UNCONFIGURED)"]
        LAB["NABL / Hospital Provenance API (UNCONFIGURED / SANDBOX)"]
        INS["Licensed Insurer / Aggregator API (UNCONFIGURED / SANDBOX)"]
        TEL["Telephony / Malware Scanner / Ollama (OPTIONAL)"]
    end

    UI --> AUTH
    AUTH --> DOC & VER & ENG & WF & RAG & ORCH
    DOC --> VER --> ORCH
    ENG --> ORCH
    WF --> ORCH
    ORCH --> DB
    VER -.-> LAB
    WF -.-> INS
    RAG -.-> TEL
```

---

## 2. Eight Coordinated Deterministic AI Agents (`backend/agents.py`)
1. **Medical Document Agent** — Open-world multi-page PDF/DOCX/OCR extraction, Page 7 instruction filtering, and CBC mixed-unit reconciliation (`x10^3/uL` vs `cells/cu.mm` + `UNIT_AMBIGUOUS`).
2. **Trust Agent** — 6-dimension DTI (`readability`, `issuer_identity_confidence`, `authenticity_provenance`, `patient_matching`, `consistency_tamper`, `baseline_readiness`).
3. **Baseline Agent** — Immutable baseline lock & patient-mismatch gating.
4. **Risk Agent** — Original vs current longitudinal risk reassessment, clearly badged `PROVISIONAL` screening insight, and calibrated UCI Heart Disease ML (`uci_cvd_v1`).
5. **Policy Agent** — Plan matching, renewal-only rule enforcement, offer prep, and accept/decline tracking.
6. **Claims Agent** — Document & policy completeness pre-check (never auto-settles or denies).
7. **InsuraFinance Agent** — Annual/monthly premiums, deductible, co-pay, and hospital bill out-of-pocket modeling.
8. **Support Agent** — Persisted InsuraBot Q&A (EN/HI/MR), confirmation-gated callback tickets, and notifications.

---

## 3. Key V5 API Endpoints
- **Auth & Profile:** `POST /api/auth/register`, `POST /api/login`, `GET /api/auth/me`, `GET/PUT /api/profile`, `GET /api/auth/export`
- **Documents & DTI:** `POST /api/reports/upload`, `POST /api/reports/{doc_id}/reanalyze`, `GET /api/reports/{doc_id}/download`, `POST /api/reports/{doc_id}/corrections`
- **Dashboard & Agents:** `GET /api/dashboard`, `GET /api/agent/status`, `GET /api/orchestrator/traces`, `GET /api/connectors/status`
- **Policies & Providers:** `GET /api/products`, `GET /api/policy/current`, `GET /api/policy/compare`, `POST /api/policy/link-request`, `POST /api/agent/apply`, `POST /api/offers/{offer_id}/decide`, `POST /api/sandbox/applications/{app_id}/confirm-issuance` *(disabled with HTTP 403 in `PRODUCTION`)*
- **ML & Evaluation:** `GET /api/ml/registry`, `POST /api/ml/predict`, `GET /api/ml/doc-eval`
- **Claims, Chat & Support:** `POST /api/claims`, `POST /api/chat`, `POST /api/chat/stream`, `POST /api/support`, `GET /api/audit/timeline`, `GET /api/audit/verify`

---

## 4. 3-Minute Live Demo Guide
1. **0:00–0:30 — Real Customer Registration & Clean Start:** Open `http://127.0.0.1:5173`, switch to **Register**, and create an account. Point out that the customer starts honestly in `No Policy` / `Profile incomplete` (no fake auto-issued policy, no insurer portal clutter).
2. **0:30–1:00 — Personal Details & Existing Policy Linking:** Open **Personal Details** in the sidebar, enter city/budget, save profile, and highlight the honest **Link Existing Health Policy** (`PENDING_PROVIDER_VERIFICATION`) workflow.
3. **1:00–1:45 — Open-World 7-Page Metropolis PDF & DTI:** Open **Document verification**, upload `metropolis_7page_redacted.pdf`, and show: `Report read — issuer verification pending`, `DTI 65/100`, `47 observations` (zero false `LOW` alerts on CBC differential counts, Page 7 filtered cleanly), and click **Reanalyze**. Return to **Overview** to show the clearly badged `PROVISIONAL — NOT VERIFIED BASELINE` Preliminary Screening Insight and all **8 Coordinated Agents** with real execution counts.
4. **1:45–2:30 — Dynamic Decisions, Accept/Decline & Sandbox Confirmation:** Open **Dynamic decisions**, select **Care Plus (₹10L)**, click **Accept Proposal**, then click **Simulate Sandbox Partner Confirmation** to watch the 6-step lifecycle transition cleanly to `Policy active` with Policy Version History persisted across browser reloads.
5. **2:30–3:00 — InsuraFinance, InsuraBot & Diagnostics:** Open **InsuraBot**, type `"hi"` and `"Why is DTI pending?"` to show grounded citations, then click **Connector & Agent Diagnostics** in the footer to demonstrate transparent `LIVE / SANDBOX / UNCONFIGURED` integration reporting.
