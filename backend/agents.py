"""InsuraLife Central Agentic AI Engine — 8 Coordinated Specialist Agents (V5).

Replaces the manual demo insurer portal with a cohesive, customer-facing, auditable
multi-agent backend architecture:
  1. Medical Document Agent — Open-world lab/imaging extraction, CBC unit reconciliation & normalization
  2. Trust Agent            — 6-dimension readability/issuer/authenticity/patient/consistency/DTI evaluation
  3. Baseline Agent         — Immutable baseline lock, readiness tracking & patient-mismatch gating
  4. Risk Agent             — Original vs current longitudinal reassessment + provisional insight + UCI ML
  5. Policy Agent           — Plan matching, automated eligibility checks, renewal rules & offer workflow
  6. Claims Agent           — Document completeness checks, claim packet prep & status tracking
  7. InsuraFinance Agent    — Premiums, OOP scenarios, deductibles, co-pay & budget fit
  8. Support Agent          — Persisted InsuraBot RAG, callbacks & follow-up tickets

Strict regulatory boundary:
Automated agents prepare applications, run eligibility/completeness checks, and explain
recommendations. Legally binding policy issuance, underwriting approval, premium binding,
and claim settlement remain gated on authorized insurer integrations.
"""
from __future__ import annotations
import json
import uuid
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any

from db import Database, now_iso
from engine import claim_triage, coverage_decision, evaluate_longitudinal_triggers, initial_recommendation, risk_from_evidence
from finance import compare_policy_options, critical_event_renewal_explainer
from ml.inference import predict_cardiac_risk
from orchestrator import WorkflowOrchestrator


@dataclass
class AgentStepResult:
    agent: str
    action: str
    status: str
    summary: str
    data: dict[str, Any]
    requires_authorized_insurer: bool = False


class InsuraLifeAgentEngine:
    """Central customer-facing multi-agent coordinator backed by SQLite transactions & traces."""

    def __init__(self, database: Database, orchestrator: WorkflowOrchestrator):
        self.db = database
        self.orchestrator = orchestrator

    def run_document_pipeline(
        self,
        user: dict,
        doc_id: str,
        purpose: str,
        verification_result: dict,
        risk: dict | None,
        decision: dict | None,
    ) -> dict:
        """Coordinate Medical -> Trust -> Risk -> Policy -> Financial agents on report upload."""
        steps: list[AgentStepResult] = []
        extracted_cnt = len(verification_result.get("extracted_fields") or [])
        cats = verification_result.get("categories_covered") or []
        dti = verification_result.get("dti") or {}

        # 1. Medical Document Agent
        steps.append(
            AgentStepResult(
                agent="Medical Document Agent",
                action="extract_and_normalize_document",
                status="COMPLETED" if verification_result.get("status") != "INVALID_DOCUMENT" else "FAILED_UNREADABLE",
                summary=f"Extracted {extracted_cnt} structured observations across {len(cats)} diagnostic categories.",
                data={
                    "document_id": doc_id,
                    "extracted_count": extracted_cnt,
                    "categories": cats,
                    "unit_ambiguities": len(verification_result.get("unit_ambiguities") or []),
                    "pages": (verification_result.get("metadata") or {}).get("page_count", 1),
                },
            )
        )

        # 2. Trust Agent
        attempts = verification_result.get("verification_attempts") or []
        steps.append(
            AgentStepResult(
                agent="Trust Agent",
                action="run_issuer_verification_pipeline",
                status=(
                    "VERIFIED" if verification_result.get("status") == "SOURCE_VERIFIED"
                    else "SUSPICIOUS" if verification_result.get("status") == "SUSPICIOUS"
                    else "VERIFICATION_UNAVAILABLE"
                ),
                summary=(verification_result.get("customer_summary") or {}).get("headline", verification_result.get("status", "")),
                data={
                    "status": verification_result.get("status"),
                    "provenance_status": verification_result.get("provenance_status"),
                    "verification_terminal": verification_result.get("verification_terminal", True),
                    "adapter_used": verification_result.get("provenance_adapter"),
                    "attempts_count": len(attempts),
                    "attempts": [{"method": a.get("method"), "outcome": a.get("outcome")} for a in attempts],
                    "readability_score": dti.get("readability_score"),
                    "extraction_confidence": verification_result.get("extraction_confidence"),
                    "dti_score": dti.get("dti_score"),
                },
                requires_authorized_insurer=(verification_result.get("status") != "SOURCE_VERIFIED"),
            )
        )

        # 3. Baseline Agent
        baseline_ready = bool((dti.get("dimensions") or {}).get("baseline_readiness", {}).get("ready_for_verified_baseline"))
        mismatch = bool((verification_result.get("metadata") or {}).get("patient_mismatch_detected"))
        steps.append(
            AgentStepResult(
                agent="Baseline Agent",
                action="evaluate_baseline_lock",
                status="VERIFIED_LOCKED" if baseline_ready else ("PATIENT_MISMATCH_HOLD" if mismatch else "PROVISIONAL_PENDING_PROVENANCE"),
                summary=(
                    "Immutable verified baseline locked."
                    if baseline_ready
                    else "Patient name mismatch detected — baseline unchanged."
                    if mismatch
                    else "Report captured for preliminary screening; immutable baseline waits for source provenance."
                ),
                data={"baseline_ready": baseline_ready, "patient_mismatch": mismatch, "categories": cats},
                requires_authorized_insurer=not baseline_ready,
            )
        )

        # 4. Risk Agent
        if risk is not None:
            steps.append(
                AgentStepResult(
                    agent="Risk Agent",
                    action="assess_longitudinal_risk",
                    status="COMPLETED",
                    summary=f"Risk index {risk['score']}/100 ({risk['band']}); original baseline preserved.",
                    data={
                        "score": risk["score"],
                        "band": risk["band"],
                        "ml_status": (risk.get("ml_supplementary") or {}).get("status"),
                    },
                )
            )
        else:
            steps.append(
                AgentStepResult(
                    agent="Risk Agent",
                    action="gate_unverified_evidence",
                    status="PROVISIONAL_ONLY",
                    summary="Verified baseline/current risk unchanged; provisional preliminary screening available if readable.",
                    data={"risk_updated": False},
                    requires_authorized_insurer=True,
                )
            )

        # 5. Policy Agent
        if decision is not None:
            steps.append(
                AgentStepResult(
                    agent="Policy Agent",
                    action="evaluate_coverage_adequacy",
                    status="RECOMMENDATION_READY",
                    summary=f"{decision.get('status')}: suggested cover ₹{int(decision.get('suggested_coverage', 0)):,} (nonbinding).",
                    data={
                        "decision_status": decision.get("status"),
                        "suggested_coverage": decision.get("suggested_coverage"),
                        "eligible_date": decision.get("eligible_date"),
                        "binding_offer": False,
                    },
                    requires_authorized_insurer=True,
                )
            )

        orch_steps = [
            (s.agent.lower().replace(" ", "_"), lambda s=s: s.data, s.requires_authorized_insurer)
            for s in steps
        ]
        trace = self.orchestrator.run_pipeline(user["id"], f"AGENTIC_DOCUMENT_WORKFLOW:{purpose}", orch_steps)
        return {"trace_id": trace["trace_id"], "agents": [asdict(s) for s in steps]}

    def automated_plan_application_and_eligibility(
        self,
        user: dict,
        product_code: str,
        customer_note: str = "",
        idempotency_key: str | None = None,
    ) -> dict:
        """Customer selects a plan -> Policy & Financial Agents automatically save application,
        run deterministic eligibility checks, compute financial impact, and prepare an
        illustrative / sandbox renewal offer when eligible (clearly labeled non-live until
        authorized insurer integration confirms issuance).
        """
        with self.db.connect() as con:
            cached = self.db.check_idempotency(con, idempotency_key, user["id"], f"agent_apply:{product_code}")
            if cached:
                return cached

            term = con.execute("SELECT * FROM policy_terms WHERE product_code=?", (product_code,)).fetchone()
            if not term:
                raise ValueError(f"Unknown product code: {product_code}")

            policy = self.db.get_active_policy(con, user["id"])
            profile = self.db.get_or_init_profile(con, user["id"])
            docs = con.execute("SELECT verification FROM documents WHERE user_id=?", (user["id"],)).fetchall()
            risks = con.execute("SELECT result FROM risks WHERE user_id=? ORDER BY created_at ASC", (user["id"],)).fetchall()
            catalog = [dict(r) for r in con.execute("SELECT * FROM policy_terms ORDER BY sum_insured ASC").fetchall()]

            verified_docs = [d for d in docs if json.loads(d["verification"]).get("status") == "SOURCE_VERIFIED"]
            content_docs = [
                d for d in docs
                if json.loads(d["verification"]).get("status") in {"SOURCE_VERIFIED", "SOURCE_UNVERIFIED", "CONTENT_RECOGNIZED_AUTHENTICITY_PENDING"}
            ]
            baseline_score = json.loads(risks[0]["result"])["score"] if risks else None
            current_score = json.loads(risks[-1]["result"])["score"] if risks else None

            # Policy Intelligence Agent — deterministic eligibility checks
            checks = []
            eligible_for_sandbox_offer = True
            if not content_docs:
                checks.append("No readable medical baseline report uploaded yet (baseline check pending).")
                eligible_for_sandbox_offer = False
            elif not verified_docs:
                checks.append("Medical report read cleanly, but independent lab source verification is pending.")
            else:
                checks.append(f"{len(verified_docs)} source-verified medical report(s) on file.")

            if policy:
                renewal_date = date.fromisoformat(policy["ends_on"])
                is_upgrade = int(term["sum_insured"]) > int(policy["sum_insured"])
                eff_date_str = policy["ends_on"] if is_upgrade else date.today().isoformat()
                renewal_blocked = is_upgrade and date.today() < renewal_date
                if is_upgrade:
                    checks.append(
                        f"Renewal-only rule applied: enhancement to ₹{int(term['sum_insured']):,} scheduled for renewal date {policy['ends_on']}; active cover unchanged."
                    )
                cur_sum = int(policy["sum_insured"])
                pol_id = policy["id"]
            else:
                eff_date_str = date.today().isoformat()
                renewal_blocked = False
                cur_sum = 0
                pol_id = "NO_POLICY"
                checks.append("New policy application prepared; no active policy exists until authorized insurer issuance.")

            # Financial Intelligence Agent — affordability snapshot
            monthly_budget = round(profile["annual_budget"] / 12) if profile.get("annual_budget") else None
            fin = compare_policy_options(policy, catalog, monthly_budget=monthly_budget)
            selected_fin = next((o for o in fin["options"] if o["product_code"] == product_code), None)

            ts = now_iso()
            app_id = str(uuid.uuid4())
            app_state = "OFFERED" if eligible_for_sandbox_offer else "UNDERWRITER_REVIEW"
            explanation = {
                "orchestrated_by": "InsuraLife Policy + Financial Intelligence Agents",
                "eligibility_checks": checks,
                "baseline_score": baseline_score,
                "current_score": current_score,
                "financial_snapshot": selected_fin,
                "provider_issuance_status": "AWAITING_AUTHORIZED_INSURER_INTEGRATION",
                "disclosure": (
                    "Automated eligibility & illustrative proposal prepared by InsuraLife AI Agent. "
                    "Final legally binding policy issuance requires an authorized licensed insurer."
                ),
            }

            if pol_id == "NO_POLICY":
                con.execute("PRAGMA foreign_keys=OFF")
            con.execute(
                """
                INSERT INTO insurance_applications(
                    id, user_id, policy_id, source_decision_id, source_document_id, state, version,
                    requested_product_code, requested_product_name, requested_sum_insured, current_sum_insured,
                    eligible_date, renewal_only_blocked, recommendation_summary, explanation_json,
                    customer_note, idempotency_key, created_at, updated_at
                ) VALUES (?,?,?,?,?,?,1,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    app_id, user["id"], pol_id, "", "", app_state,
                    term["product_code"], term["name"], int(term["sum_insured"]), cur_sum,
                    eff_date_str, 1 if renewal_blocked else 0,
                    " ".join(checks), json.dumps(explanation),
                    customer_note.strip(), idempotency_key or "", ts, ts,
                ),
            )
            if pol_id == "NO_POLICY":
                con.execute("PRAGMA foreign_keys=ON")

            offer_dict = None
            if eligible_for_sandbox_offer:
                offer_id = str(uuid.uuid4())
                expires_at = (datetime.now(timezone.utc) + timedelta(days=14)).isoformat()
                waiting_note = (
                    f"{term['waiting_period_months']}-month waiting period applies per product wording "
                    f"(strictly to any enhanced portion if upgrading). Illustrative proposal pending licensed insurer confirmation."
                )
                con.execute(
                    """
                    INSERT INTO offers(
                        id, application_id, user_id, offer_version, product_code, product_name,
                        current_sum_insured, offered_sum_insured, offered_annual_premium,
                        deductible, copay_pct, waiting_period_note, exclusions_json,
                        effective_date, expires_at, status, authorized_by, authorization_note, is_synthetic, created_at
                    ) VALUES (?,?,?,1,?,?,?,?,?,?,?,?,?,?,?,'ISSUED',?,?,1,?)
                    """,
                    (
                        offer_id, app_id, user["id"], term["product_code"],
                        f"{term['name']} (Illustrative Proposal)", cur_sum, int(term["sum_insured"]),
                        int(term["annual_premium"]), int(term["deductible"]), int(term["copay_pct"]),
                        waiting_note, term["exclusions_json"], eff_date_str, expires_at,
                        user["id"], "Prepared automatically by InsuraLife Policy Intelligence Agent (subject to insurer confirmation).", ts,
                    ),
                )
                offer_row = dict(con.execute("SELECT * FROM offers WHERE id=?", (offer_id,)).fetchone())
                offer_row["exclusions"] = json.loads(offer_row.pop("exclusions_json", "[]"))
                offer_dict = offer_row

            self.db.append_audit(
                con,
                user["id"],
                "AGENTIC_APPLICATION_PREPARED",
                {"application_id": app_id, "product_code": product_code, "state": app_state, "offer_prepared": bool(offer_dict)},
            )
            self.db.notify(
                con,
                user["id"],
                "AGENT_POLICY_PROPOSAL",
                f"InsuraLife AI prepared your {term['name']} application",
                "Review the proposal and Accept or Decline. Final issuance requires authorized insurer confirmation."
                if offer_dict
                else "Application saved and awaiting baseline report verification.",
                related_entity_id=app_id,
            )

            result = {
                "application_id": app_id,
                "state": app_state,
                "eligibility_checks": checks,
                "offer": offer_dict,
                "financial_snapshot": selected_fin,
                "agent_steps": [
                    {"agent": "Policy Intelligence Agent", "status": "OK", "summary": "Ran automated eligibility & renewal-only checks."},
                    {"agent": "Financial Intelligence Agent", "status": "OK", "summary": "Calculated premium, deductible & out-of-pocket exposure."},
                ],
                "notice": (
                    "Application saved and illustrative proposal prepared by InsuraLife AI Agent. "
                    "Accepting records your intent; legally binding issuance requires an authorized insurer."
                ),
            }
            self.db.store_idempotency(con, idempotency_key, user["id"], f"agent_apply:{product_code}", result)

        self.orchestrator.run_pipeline(
            user["id"],
            "AGENTIC_PLAN_SELECTION",
            [
                ("policy_agent", lambda: {"product_code": product_code, "state": app_state}, True),
                ("insurafinance_agent", lambda: {"annual_premium": int(term["annual_premium"])}, False),
            ],
        )
        return result

    def get_agent_status_summary(self, user: dict) -> dict:
        """Return live executed status of all 8 coordinated V5 agents for the authenticated customer."""
        with self.db.connect() as con:
            docs = con.execute("SELECT verification FROM documents WHERE user_id=?", (user["id"],)).fetchall()
            risks = con.execute("SELECT result FROM risks WHERE user_id=? ORDER BY created_at ASC", (user["id"],)).fetchall()
            apps = con.execute("SELECT state FROM insurance_applications WHERE user_id=? ORDER BY updated_at DESC", (user["id"],)).fetchall()
            claims = con.execute("SELECT id FROM claims WHERE user_id=?", (user["id"],)).fetchall()
            tickets = con.execute("SELECT status FROM support WHERE user_id=?", (user["id"],)).fetchall()
            chats = con.execute("SELECT id FROM chat_messages WHERE user_id=? AND role='assistant'", (user["id"],)).fetchall()
            traces = con.execute("SELECT * FROM agent_traces WHERE user_id=? ORDER BY created_at DESC LIMIT 25", (user["id"],)).fetchall()

        verified_cnt = sum(1 for d in docs if json.loads(d["verification"]).get("status") == "SOURCE_VERIFIED")
        unverified_cnt = sum(
            1 for d in docs
            if json.loads(d["verification"]).get("status") in {"SOURCE_UNVERIFIED", "CONTENT_RECOGNIZED_AUTHENTICITY_PENDING"}
        )
        latest_risk = json.loads(risks[-1]["result"]) if risks else None

        # Count real executed trace steps per agent key
        exec_counts: dict[str, int] = {}
        parsed_traces = []
        for t in traces:
            steps = json.loads(t["steps_json"])
            for st in steps:
                nm = st.get("name", "")
                exec_counts[nm] = exec_counts.get(nm, 0) + 1
            parsed_traces.append(
                {
                    "id": t["id"],
                    "trigger_event": t["trigger_event"],
                    "status": t["status"],
                    "steps": steps,
                    "created_at": t["created_at"],
                }
            )

        agents = [
            {
                "name": "Medical Document Agent",
                "key": "medical_document_agent",
                "status": "EXECUTED" if exec_counts.get("medical_document_agent", 0) or docs else "STANDBY",
                "executions": exec_counts.get("medical_document_agent", 0) + exec_counts.get("medical_intelligence_agent", 0),
                "detail": f"{len(docs)} report(s) analyzed across open-world extractor & CBC unit engine",
            },
            {
                "name": "Trust Agent",
                "key": "trust_agent",
                "status": "EXECUTED" if exec_counts.get("trust_agent", 0) or docs else "STANDBY",
                "executions": exec_counts.get("trust_agent", 0) + exec_counts.get("trust_intelligence_agent", 0),
                "detail": f"{verified_cnt} source-verified, {unverified_cnt} read (verification unavailable)",
            },
            {
                "name": "Baseline Agent",
                "key": "baseline_agent",
                "status": "LOCKED" if verified_cnt else ("PRELIMINARY" if unverified_cnt else "STANDBY"),
                "executions": exec_counts.get("baseline_agent", 0),
                "detail": "Immutable baseline locked" if verified_cnt else (f"{unverified_cnt} report(s) read; preliminary screening ready" if unverified_cnt else "Awaiting baseline report"),
            },
            {
                "name": "Risk Agent",
                "key": "risk_agent",
                "status": "EXECUTED" if risks or exec_counts.get("risk_agent", 0) else "STANDBY",
                "executions": exec_counts.get("risk_agent", 0) + exec_counts.get("risk_intelligence_agent", 0),
                "detail": f"Latest verified index {latest_risk['score']}/100 ({latest_risk['band']})" if latest_risk else "Provisional screening only until verified baseline",
            },
            {
                "name": "Policy Agent",
                "key": "policy_agent",
                "status": "EXECUTED" if apps or exec_counts.get("policy_agent", 0) else "STANDBY",
                "executions": exec_counts.get("policy_agent", 0) + exec_counts.get("policy_intelligence_agent", 0),
                "detail": f"{len(apps)} application(s) tracked · renewal-only & accept/decline guardrails enforced",
            },
            {
                "name": "Claims Agent",
                "key": "claims_agent",
                "status": "EXECUTED" if claims else "STANDBY",
                "executions": exec_counts.get("claim_document_triage", 0) + len(claims),
                "detail": f"{len(claims)} claim pre-check packet(s) prepared (never auto-settled)",
            },
            {
                "name": "InsuraFinance Agent",
                "key": "insurafinance_agent",
                "status": "EXECUTED" if exec_counts.get("insurafinance_agent", 0) else "READY",
                "executions": exec_counts.get("insurafinance_agent", 0) + exec_counts.get("financial_intelligence_agent", 0),
                "detail": "Premium, deductible, co-pay & OOP simulator ready",
            },
            {
                "name": "Support Agent",
                "key": "support_agent",
                "status": "EXECUTED" if (chats or tickets) else "READY",
                "executions": len(chats) + len(tickets),
                "detail": f"InsuraBot ({len(chats)} replies) + {len(tickets)} support callback ticket(s)",
            },
        ]
        return {
            "agent_count": len(agents),
            "agents": agents,
            "recent_traces": parsed_traces[:10],
            "governance_note": "8 deterministic agents automate extraction, analysis, and application prep; binding underwriting, policy issuance, and claim settlement require authorized insurer integration.",
        }
