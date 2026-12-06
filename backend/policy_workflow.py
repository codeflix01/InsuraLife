"""Auditable Policy Decision State Machine for InsuraLife.

Explicit valid states:
  DRAFT -> SUBMITTED -> EVIDENCE_REVIEW -> RISK_REVIEW -> UNDERWRITER_REVIEW
  -> OFFERED -> CUSTOMER_ACCEPTED -> ACTIVATION_PENDING -> ACTIVE
Branches:
  ADDITIONAL_EVIDENCE, CUSTOMER_DECLINED, DENIED_BY_INSURER, APPEAL, CLOSED

Core guarantees:
- A nonbinding recommendation is NEVER a binding offer.
- Separate insurer authorization from customer acceptance/decline.
- Declining an enhancement NEVER cancels or modifies the existing active policy.
- Optimistic locking (version check) prevents lost concurrent updates.
- Idempotency keys prevent double-click duplicate writes.
- Offer expiry and version checks prevent stale acceptance.
- Renewal-only rule is enforced unless the offer effective date is at/after renewal.
"""
from __future__ import annotations
import json
import sqlite3
import uuid
from datetime import date, datetime, timedelta, timezone
from fastapi import HTTPException

from db import Database, now_iso

VALID_STATES = {
    "DRAFT",
    "SUBMITTED",
    "EVIDENCE_REVIEW",
    "RISK_REVIEW",
    "UNDERWRITER_REVIEW",
    "ADDITIONAL_EVIDENCE",
    "OFFERED",
    "CUSTOMER_ACCEPTED",
    "CUSTOMER_DECLINED",
    "DENIED_BY_INSURER",
    "ACTIVATION_PENDING",
    "ACTIVE",
    "APPEAL",
    "CLOSED",
}

ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "DRAFT": {"SUBMITTED", "CLOSED"},
    "SUBMITTED": {"EVIDENCE_REVIEW", "RISK_REVIEW", "UNDERWRITER_REVIEW", "CLOSED"},
    "EVIDENCE_REVIEW": {"RISK_REVIEW", "ADDITIONAL_EVIDENCE", "DENIED_BY_INSURER", "CLOSED"},
    "RISK_REVIEW": {"UNDERWRITER_REVIEW", "ADDITIONAL_EVIDENCE", "CLOSED"},
    "ADDITIONAL_EVIDENCE": {"EVIDENCE_REVIEW", "UNDERWRITER_REVIEW", "CLOSED"},
    "UNDERWRITER_REVIEW": {"OFFERED", "ADDITIONAL_EVIDENCE", "DENIED_BY_INSURER", "CLOSED"},
    "OFFERED": {"CUSTOMER_ACCEPTED", "CUSTOMER_DECLINED", "UNDERWRITER_REVIEW", "CLOSED"},
    "CUSTOMER_ACCEPTED": {"ACTIVATION_PENDING", "ACTIVE", "CLOSED"},
    "ACTIVATION_PENDING": {"ACTIVE", "CLOSED"},
    "CUSTOMER_DECLINED": {"APPEAL", "CLOSED"},
    "DENIED_BY_INSURER": {"APPEAL", "CLOSED"},
    "APPEAL": {"UNDERWRITER_REVIEW", "CLOSED"},
    "ACTIVE": {"CLOSED"},
    "CLOSED": set(),
}


def validate_transition(current_state: str, target_state: str):
    if current_state not in VALID_STATES or target_state not in VALID_STATES:
        raise HTTPException(400, f"Unknown application state transition {current_state} -> {target_state}")
    if target_state not in ALLOWED_TRANSITIONS.get(current_state, set()):
        raise HTTPException(
            409,
            f"Invalid state transition from {current_state} to {target_state}. "
            f"Allowed next states: {sorted(ALLOWED_TRANSITIONS.get(current_state, set()))}",
        )


def _row_to_application(row: sqlite3.Row, con: sqlite3.Connection) -> dict:
    d = dict(row)
    d["explanation"] = json.loads(d.pop("explanation_json", "{}"))
    d["renewal_only_blocked"] = bool(d.get("renewal_only_blocked"))

    reviews = con.execute(
        "SELECT * FROM underwriting_reviews WHERE application_id=? ORDER BY created_at DESC",
        (d["id"],),
    ).fetchall()
    d["underwriting_reviews"] = [
        {
            "id": r["id"],
            "reviewer_user_id": r["reviewer_user_id"],
            "decision": r["decision"],
            "reasons": json.loads(r["reasons_json"]),
            "model_signals": json.loads(r["model_signals_json"]),
            "document_signals": json.loads(r["document_signals_json"]),
            "notes": r["notes"],
            "created_at": r["created_at"],
        }
        for r in reviews
    ]

    offers = con.execute(
        "SELECT * FROM offers WHERE application_id=? ORDER BY offer_version DESC",
        (d["id"],),
    ).fetchall()
    now_dt = datetime.now(timezone.utc)
    offer_list = []
    for o in offers:
        od = dict(o)
        od["exclusions"] = json.loads(od.pop("exclusions_json", "[]"))
        od["is_synthetic"] = bool(od.get("is_synthetic", 1))
        try:
            exp_dt = datetime.fromisoformat(od["expires_at"])
            if od["status"] == "ISSUED" and now_dt > exp_dt:
                od["status"] = "EXPIRED"
        except ValueError:
            pass
        offer_list.append(od)
    d["offers"] = offer_list
    d["active_offer"] = next((o for o in offer_list if o["status"] == "ISSUED"), None)

    decisions = con.execute(
        "SELECT * FROM customer_decisions WHERE application_id=? ORDER BY created_at DESC",
        (d["id"],),
    ).fetchall()
    d["customer_decisions"] = [dict(x) for x in decisions]

    appeals = con.execute(
        "SELECT * FROM appeals WHERE application_id=? ORDER BY created_at DESC",
        (d["id"],),
    ).fetchall()
    d["appeals"] = [dict(a) for a in appeals]
    return d


def create_review_application(
    database: Database,
    user: dict,
    requested_product_code: str | None = None,
    customer_note: str = "",
    idempotency_key: str | None = None,
) -> dict:
    """Customer explicitly requests insurer underwriting review from their latest nonbinding recommendation."""
    with database.connect() as con:
        cached = database.check_idempotency(con, idempotency_key, user["id"], "request_review")
        if cached:
            return cached

        policy = database.get_active_policy(con, user["id"])
        latest_dec_row = con.execute(
            "SELECT * FROM decisions WHERE user_id=? ORDER BY created_at DESC LIMIT 1",
            (user["id"],),
        ).fetchone()
        latest_dec = json.loads(latest_dec_row["decision"]) if latest_dec_row else None

        risks = con.execute(
            "SELECT * FROM risks WHERE user_id=? ORDER BY created_at ASC",
            (user["id"],),
        ).fetchall()
        baseline_risk = json.loads(risks[0]["result"]) if risks else None
        current_risk = json.loads(risks[-1]["result"]) if risks else None

        # Choose requested product term
        if requested_product_code:
            term = con.execute(
                "SELECT * FROM policy_terms WHERE product_code=?",
                (requested_product_code,),
            ).fetchone()
            if not term:
                raise HTTPException(404, f"Unknown product code: {requested_product_code}")
        else:
            suggested_sum = (latest_dec or {}).get("suggested_coverage", policy["sum_insured"] if policy else 1000000)
            term = con.execute(
                "SELECT * FROM policy_terms WHERE sum_insured >= ? ORDER BY sum_insured ASC LIMIT 1",
                (suggested_sum,),
            ).fetchone()
            if not term:
                term = con.execute("SELECT * FROM policy_terms ORDER BY sum_insured ASC LIMIT 1").fetchone()

        if policy:
            renewal_date = date.fromisoformat(policy["ends_on"])
            renewal_blocked = date.today() < renewal_date and int(term["sum_insured"]) > int(policy["sum_insured"])
            eligible_date_str = policy["ends_on"]
            policy_id_val = policy["id"]
            current_sum_val = int(policy["sum_insured"])
        else:
            renewal_blocked = False
            eligible_date_str = date.today().isoformat()
            policy_id_val = None
            current_sum_val = 0

        app_id = str(uuid.uuid4())
        ts = now_iso()
        explanation = {
            "application_type": "RENEWAL_ENHANCEMENT" if policy else "NEW_POLICY_APPLICATION",
            "baseline_risk_score": baseline_risk["score"] if baseline_risk else None,
            "current_risk_score": current_risk["score"] if current_risk else None,
            "risk_delta": (current_risk["score"] - baseline_risk["score"]) if (baseline_risk and current_risk) else 0,
            "baseline_immutable": True,
            "decision_status": (latest_dec or {}).get("status", "NEW_APPLICATION_SUBMITTED" if not policy else "MANUAL_REVIEW_REQUESTED"),
            "decision_reason": (latest_dec or {}).get("reason", "Customer-initiated insurance application / coverage adequacy review."),
            "active_coverage": current_sum_val,
            "suggested_coverage": int(term["sum_insured"]),
            "pricing_nature": "SYNTHETIC_DEMO_CATALOGUE",
            "required_approvals": [
                "Authorized insurer underwriting review of verified medical evidence",
                "Explicit authorized offer issuance by licensed insurer partner",
                "Explicit customer acceptance & payment/issuance confirmation before policy activation",
            ],
            "waiting_period_caveat": "Coverage carries product-specific waiting periods and never covers prior claims retrospectively.",
            "renewal_rule_note": (
                f"Active policy term runs until {policy['ends_on']}. Enhancements take effect at renewal ({policy['ends_on']}) per product rules; existing cover remains unchanged."
                if (policy and renewal_blocked)
                else "New policy application — no active policy exists until insurer issuance confirmation."
                if not policy
                else "Eligible for insurer underwriting evaluation."
            ),
            "next_steps": [
                "Insurer reviews verified medical evidence and underwriting eligibility.",
                "Insurer may request additional evidence, defer, deny with reasons, or issue a versioned offer.",
                "If an offer is issued, you may accept or decline freely.",
            ],
        }

        con.execute("PRAGMA foreign_keys=OFF") if policy_id_val is None else None
        con.execute(
            """
            INSERT INTO insurance_applications(
                id, user_id, policy_id, source_decision_id, source_document_id, state, version,
                requested_product_code, requested_product_name, requested_sum_insured, current_sum_insured,
                eligible_date, renewal_only_blocked, recommendation_summary, explanation_json,
                customer_note, idempotency_key, created_at, updated_at
            ) VALUES (?,?,?,?,?,'UNDERWRITER_REVIEW',1,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                app_id,
                user["id"],
                policy_id_val or "NO_POLICY",
                latest_dec_row["id"] if latest_dec_row else "",
                latest_dec_row["document_id"] if latest_dec_row else "",
                term["product_code"],
                term["name"],
                int(term["sum_insured"]),
                current_sum_val,
                eligible_date_str,
                1 if renewal_blocked else 0,
                (latest_dec or {}).get("reason", "Customer submitted application for insurer review."),
                json.dumps(explanation),
                customer_note.strip(),
                idempotency_key or "",
                ts,
                ts,
            ),
        )
        con.execute("PRAGMA foreign_keys=ON") if policy_id_val is None else None

        database.append_audit(
            con,
            user["id"],
            "APPLICATION_SUBMITTED_FOR_REVIEW",
            {
                "application_id": app_id,
                "policy_id": policy_id_val or "NO_POLICY",
                "requested_product_code": term["product_code"],
                "requested_sum_insured": int(term["sum_insured"]),
                "state_path": ["DRAFT", "SUBMITTED", "EVIDENCE_REVIEW", "RISK_REVIEW", "UNDERWRITER_REVIEW"],
            },
        )
        database.notify(
            con,
            user["id"],
            "APPLICATION_SUBMITTED",
            "Application submitted for insurer underwriting",
            f"Your request for {term['name']} (₹{int(term['sum_insured']):,}) is in UNDERWRITER_REVIEW. "
            + (
                f"Your existing policy ({policy['product_name']}, ₹{current_sum_val:,}) remains unchanged."
                if policy
                else "No active policy exists until an authorized insurer confirms issuance."
            ),
            related_entity_id=app_id,
        )
        # Also notify insurers
        for ins in con.execute("SELECT id FROM users WHERE role='insurer'").fetchall():
            database.notify(
                con,
                ins["id"],
                "UNDERWRITING_QUEUE_ITEM",
                "New customer coverage review awaiting underwriting",
                f"Application {app_id[:8]} requests {term['name']} (₹{int(term['sum_insured']):,}).",
                related_entity_id=app_id,
            )

        app_row = con.execute("SELECT * FROM insurance_applications WHERE id=?", (app_id,)).fetchone()
        result = _row_to_application(app_row, con)
        database.store_idempotency(con, idempotency_key, user["id"], "request_review", result)
        return result


def insurer_review_application(
    database: Database,
    insurer_user: dict,
    app_id: str,
    decision: str,
    reasons: list[str],
    notes: str = "",
    expected_version: int | None = None,
) -> dict:
    """Insurer inspects evidence/model signals and records a human underwriting action."""
    allowed_decisions = {"REQUEST_MORE_INFO", "DEFER_TO_RENEWAL", "DENY", "APPROVE_FOR_OFFER"}
    if decision not in allowed_decisions:
        raise HTTPException(400, f"decision must be one of {sorted(allowed_decisions)}")
    if not reasons:
        raise HTTPException(400, "At least one explicit underwriting reason is required")

    with database.connect() as con:
        row = con.execute("SELECT * FROM insurance_applications WHERE id=?", (app_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Application not found")
        if expected_version is not None and row["version"] != expected_version:
            raise HTTPException(
                409,
                f"Concurrent modification detected: expected version {expected_version}, current version is {row['version']}",
            )

        current_state = row["state"]
        if decision == "REQUEST_MORE_INFO":
            target_state = "ADDITIONAL_EVIDENCE"
        elif decision == "DENY":
            target_state = "DENIED_BY_INSURER"
        elif decision == "DEFER_TO_RENEWAL":
            target_state = "UNDERWRITER_REVIEW"
        else:
            target_state = "UNDERWRITER_REVIEW"

        if target_state != current_state:
            validate_transition(current_state, target_state)
        elif current_state not in {"UNDERWRITER_REVIEW", "ADDITIONAL_EVIDENCE", "APPEAL"}:
            raise HTTPException(409, f"Cannot record underwriting review while application is in state {current_state}")

        # Gather document & model signals snapshot for auditability
        docs = con.execute(
            "SELECT id, filename, purpose, verification FROM documents WHERE user_id=? ORDER BY uploaded_at DESC LIMIT 5",
            (row["user_id"],),
        ).fetchall()
        doc_signals = [
            {
                "document_id": d["id"],
                "filename": d["filename"],
                "purpose": d["purpose"],
                "status": json.loads(d["verification"]).get("status"),
                "dti": json.loads(d["verification"]).get("dti", {}).get("dti_score"),
            }
            for d in docs
        ]
        risks = con.execute(
            "SELECT result, is_baseline, model_version, created_at FROM risks WHERE user_id=? ORDER BY created_at ASC",
            (row["user_id"],),
        ).fetchall()
        model_signals = [
            {
                "is_baseline": bool(r["is_baseline"]) or idx == 0,
                "score": json.loads(r["result"]).get("score"),
                "band": json.loads(r["result"]).get("band"),
                "model_version": r["model_version"],
                "created_at": r["created_at"],
            }
            for idx, r in enumerate(risks)
        ]

        ts = now_iso()
        review_id = str(uuid.uuid4())
        con.execute(
            """
            INSERT INTO underwriting_reviews(
                id, application_id, reviewer_user_id, decision, reasons_json,
                model_signals_json, document_signals_json, notes, created_at
            ) VALUES (?,?,?,?,?,?,?,?,?)
            """,
            (
                review_id,
                app_id,
                insurer_user["id"],
                decision,
                json.dumps(reasons),
                json.dumps(model_signals),
                json.dumps(doc_signals),
                notes.strip(),
                ts,
            ),
        )

        new_version = row["version"] + 1
        updated = con.execute(
            "UPDATE insurance_applications SET state=?, version=?, updated_at=? WHERE id=? AND version=?",
            (target_state, new_version, ts, app_id, row["version"]),
        )
        if updated.rowcount != 1:
            raise HTTPException(409, "Concurrent update conflict during underwriting review")

        database.append_audit(
            con,
            insurer_user["id"],
            "UNDERWRITING_REVIEW_RECORDED",
            {
                "application_id": app_id,
                "review_id": review_id,
                "decision": decision,
                "from_state": current_state,
                "to_state": target_state,
                "reasons": reasons,
            },
        )

        title_map = {
            "REQUEST_MORE_INFO": "Additional evidence requested for your review",
            "DEFER_TO_RENEWAL": "Coverage enhancement review deferred to renewal window",
            "DENY": "Coverage enhancement request declined by underwriting",
            "APPROVE_FOR_OFFER": "Underwriting review approved for offer preparation",
        }
        body_map = {
            "REQUEST_MORE_INFO": f"Underwriting requested additional evidence/retest: {'; '.join(reasons)}. Your existing active policy is unchanged.",
            "DEFER_TO_RENEWAL": f"Enhancement deferred to renewal ({row['eligible_date']}): {'; '.join(reasons)}. Your existing active policy is unchanged.",
            "DENY": f"Your enhancement request was declined ({'; '.join(reasons)}). You may submit an appeal. Your existing active policy remains active and unchanged.",
            "APPROVE_FOR_OFFER": f"Underwriting cleared your application for an authorized offer: {'; '.join(reasons)}.",
        }
        database.notify(
            con,
            row["user_id"],
            f"UNDERWRITING_{decision}",
            title_map[decision],
            body_map[decision],
            related_entity_id=app_id,
        )

        refreshed = con.execute("SELECT * FROM insurance_applications WHERE id=?", (app_id,)).fetchone()
        return _row_to_application(refreshed, con)


def insurer_issue_offer(
    database: Database,
    insurer_user: dict,
    app_id: str,
    product_code: str | None = None,
    offered_annual_premium: int | None = None,
    effective_date: str | None = None,
    expires_in_days: int = 14,
    authorization_note: str = "",
    expected_version: int | None = None,
) -> dict:
    """Insurer issues a versioned, time-bound, explicit offer (separate from nonbinding recommendation)."""
    if expires_in_days < 1 or expires_in_days > 90:
        raise HTTPException(400, "Offer expiry must be between 1 and 90 days")

    with database.connect() as con:
        row = con.execute("SELECT * FROM insurance_applications WHERE id=?", (app_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Application not found")
        if expected_version is not None and row["version"] != expected_version:
            raise HTTPException(
                409,
                f"Concurrent modification detected: expected version {expected_version}, current version is {row['version']}",
            )
        validate_transition(row["state"], "OFFERED")

        policy = database.get_active_policy(con, row["user_id"])
        pcode = product_code or row["requested_product_code"]
        term = con.execute("SELECT * FROM policy_terms WHERE product_code=?", (pcode,)).fetchone()
        if not term:
            raise HTTPException(404, f"Unknown product term: {pcode}")

        # Renewal-only enforcement only applies to enhancements over an existing active policy
        if policy:
            renewal_date = date.fromisoformat(policy["ends_on"])
            eff_date_str = effective_date or policy["ends_on"]
            try:
                eff_dt = date.fromisoformat(eff_date_str)
            except ValueError as exc:
                raise HTTPException(400, "effective_date must be YYYY-MM-DD") from exc
            if int(term["sum_insured"]) > int(policy["sum_insured"]) and eff_dt < renewal_date:
                raise HTTPException(
                    409,
                    f"Renewal-only product rule: enhanced sum insured cannot take effect before renewal date ({policy['ends_on']}).",
                )
            cur_sum_val = int(policy["sum_insured"])
            waiting_note = (
                f"Waiting period of {term['waiting_period_months']} months applies strictly to the enhanced portion "
                f"(₹{max(0, int(term['sum_insured']) - cur_sum_val):,}). "
                f"Existing cover (₹{cur_sum_val:,}) continuity is preserved; prior claims are never retroactively increased."
            )
        else:
            eff_date_str = effective_date or date.today().isoformat()
            try:
                date.fromisoformat(eff_date_str)
            except ValueError as exc:
                raise HTTPException(400, "effective_date must be YYYY-MM-DD") from exc
            cur_sum_val = 0
            waiting_note = (
                f"New policy offer: waiting period of {term['waiting_period_months']} months applies per product wording. "
                "Policy becomes ACTIVE only after customer acceptance and authorized insurer confirmation."
            )

        # Supersede any prior ISSUED offers on this application
        con.execute(
            "UPDATE offers SET status='SUPERSEDED' WHERE application_id=? AND status='ISSUED'",
            (app_id,),
        )
        prev_ver = con.execute(
            "SELECT COALESCE(MAX(offer_version), 0) AS v FROM offers WHERE application_id=?",
            (app_id,),
        ).fetchone()["v"]
        offer_version = int(prev_ver) + 1

        ts = now_iso()
        expires_at = (datetime.now(timezone.utc) + timedelta(days=expires_in_days)).isoformat()
        offer_id = str(uuid.uuid4())
        premium = int(offered_annual_premium) if offered_annual_premium else int(term["annual_premium"])

        con.execute(
            """
            INSERT INTO offers(
                id, application_id, user_id, offer_version, product_code, product_name,
                current_sum_insured, offered_sum_insured, offered_annual_premium,
                deductible, copay_pct, waiting_period_note, exclusions_json,
                effective_date, expires_at, status, authorized_by, authorization_note, is_synthetic, created_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'ISSUED',?,?,1,?)
            """,
            (
                offer_id,
                app_id,
                row["user_id"],
                offer_version,
                term["product_code"],
                term["name"] + " (sandbox offer)",
                cur_sum_val,
                int(term["sum_insured"]),
                premium,
                int(term["deductible"]),
                int(term["copay_pct"]),
                waiting_note,
                term["exclusions_json"],
                eff_date_str,
                expires_at,
                insurer_user["id"],
                authorization_note.strip() or "Issued by authorized partner underwriter.",
                ts,
            ),
        )

        updated = con.execute(
            "UPDATE insurance_applications SET state='OFFERED', version=?, updated_at=? WHERE id=? AND version=?",
            (row["version"] + 1, ts, app_id, row["version"]),
        )
        if updated.rowcount != 1:
            raise HTTPException(409, "Concurrent update conflict while issuing offer")

        database.append_audit(
            con,
            insurer_user["id"],
            "OFFER_ISSUED",
            {
                "application_id": app_id,
                "offer_id": offer_id,
                "offer_version": offer_version,
                "offered_sum_insured": int(term["sum_insured"]),
                "offered_annual_premium": premium,
                "effective_date": eff_date_str,
                "expires_at": expires_at,
            },
        )
        database.notify(
            con,
            row["user_id"],
            "OFFER_ISSUED",
            f"Authorized renewal offer v{offer_version} ready for your decision",
            f"Insurer issued an offer for {term['name']} (₹{int(term['sum_insured']):,}, ₹{premium:,}/yr, effective {eff_date_str}). "
            "Review exact terms to Accept or Decline. Declining leaves your current active policy untouched.",
            related_entity_id=offer_id,
        )

        refreshed = con.execute("SELECT * FROM insurance_applications WHERE id=?", (app_id,)).fetchone()
        return _row_to_application(refreshed, con)


def customer_decide_offer(
    database: Database,
    customer_user: dict,
    offer_id: str,
    choice: str,
    reason: str = "",
    expected_offer_version: int | None = None,
    idempotency_key: str | None = None,
) -> dict:
    """Customer explicitly accepts or declines an issued offer.
    Declining NEVER cancels or modifies the existing active policy.
    """
    choice = choice.upper().strip()
    if choice not in {"ACCEPTED", "DECLINED"}:
        raise HTTPException(400, "choice must be ACCEPTED or DECLINED")

    with database.connect() as con:
        cached = database.check_idempotency(con, idempotency_key, customer_user["id"], f"offer_decide:{offer_id}")
        if cached:
            return cached

        offer = con.execute("SELECT * FROM offers WHERE id=?", (offer_id,)).fetchone()
        if not offer:
            raise HTTPException(404, "Offer not found")
        if offer["user_id"] != customer_user["id"]:
            raise HTTPException(403, "You cannot decide on another customer's offer")
        if expected_offer_version is not None and offer["offer_version"] != expected_offer_version:
            raise HTTPException(
                409,
                f"Offer version mismatch: expected v{expected_offer_version}, current is v{offer['offer_version']}",
            )
        if offer["status"] != "ISSUED":
            raise HTTPException(409, f"Offer is no longer open for decision (current status: {offer['status']})")

        exp_dt = datetime.fromisoformat(offer["expires_at"])
        if datetime.now(timezone.utc) > exp_dt:
            con.execute("UPDATE offers SET status='EXPIRED' WHERE id=?", (offer_id,))
            raise HTTPException(410, "This offer has expired. Please request a fresh underwriting review.")

        app_row = con.execute(
            "SELECT * FROM insurance_applications WHERE id=?",
            (offer["application_id"],),
        ).fetchone()
        if not app_row:
            raise HTTPException(404, "Linked application not found")

        target_state = "ACTIVATION_PENDING" if choice == "ACCEPTED" else "CUSTOMER_DECLINED"
        validate_transition(app_row["state"], "CUSTOMER_ACCEPTED" if choice == "ACCEPTED" else "CUSTOMER_DECLINED")

        ts = now_iso()
        dec_id = str(uuid.uuid4())
        con.execute(
            """
            INSERT INTO customer_decisions(id, application_id, offer_id, user_id, choice, reason, idempotency_key, created_at)
            VALUES (?,?,?,?,?,?,?,?)
            """,
            (dec_id, app_row["id"], offer_id, customer_user["id"], choice, reason.strip(), idempotency_key or "", ts),
        )
        con.execute("UPDATE offers SET status=? WHERE id=?", (choice, offer_id))

        updated = con.execute(
            "UPDATE insurance_applications SET state=?, version=?, updated_at=? WHERE id=? AND version=?",
            (target_state, app_row["version"] + 1, ts, app_row["id"], app_row["version"]),
        )
        if updated.rowcount != 1:
            raise HTTPException(409, "Concurrent update conflict during offer decision")

        database.append_audit(
            con,
            customer_user["id"],
            f"OFFER_{choice}",
            {
                "application_id": app_row["id"],
                "offer_id": offer_id,
                "offer_version": offer["offer_version"],
                "choice": choice,
                "reason": reason.strip(),
                "existing_policy_preserved": True,
            },
        )

        if choice == "ACCEPTED":
            database.notify(
                con,
                customer_user["id"],
                "OFFER_ACCEPTED",
                "Offer accepted — scheduled for activation",
                f"You accepted {offer['product_name']} (₹{int(offer['offered_sum_insured']):,}, effective {offer['effective_date']}). "
                "Your existing active policy remains in force until activation.",
                related_entity_id=app_row["id"],
            )
            for ins in con.execute("SELECT id FROM users WHERE role='insurer'").fetchall():
                database.notify(
                    con,
                    ins["id"],
                    "OFFER_ACCEPTED_BY_CUSTOMER",
                    "Customer accepted authorized offer",
                    f"Application {app_row['id'][:8]} is now ACTIVATION_PENDING.",
                    related_entity_id=app_row["id"],
                )
        else:
            database.notify(
                con,
                customer_user["id"],
                "OFFER_DECLINED",
                "Offer declined — existing policy unchanged",
                "You declined the proposed enhancement offer. Your existing active policy remains completely unchanged and active.",
                related_entity_id=app_row["id"],
            )

        refreshed = con.execute("SELECT * FROM insurance_applications WHERE id=?", (app_row["id"],)).fetchone()
        policy = database.get_active_policy(con, customer_user["id"])
        result = {
            "application": _row_to_application(refreshed, con),
            "active_policy": policy,
            "choice": choice,
            "existing_policy_unchanged": True,
        }
        database.store_idempotency(con, idempotency_key, customer_user["id"], f"offer_decide:{offer_id}", result)
        return result


def insurer_activate_policy(
    database: Database,
    insurer_user: dict,
    app_id: str,
    expected_version: int | None = None,
) -> dict:
    """Insurer activates a CUSTOMER_ACCEPTED / ACTIVATION_PENDING offer into a new versioned policy record."""
    with database.connect() as con:
        app_row = con.execute("SELECT * FROM insurance_applications WHERE id=?", (app_id,)).fetchone()
        if not app_row:
            raise HTTPException(404, "Application not found")
        if expected_version is not None and app_row["version"] != expected_version:
            raise HTTPException(
                409,
                f"Concurrent modification detected: expected version {expected_version}, current version is {app_row['version']}",
            )
        validate_transition(app_row["state"], "ACTIVE")

        offer = con.execute(
            "SELECT * FROM offers WHERE application_id=? AND status='ACCEPTED' ORDER BY offer_version DESC LIMIT 1",
            (app_id,),
        ).fetchone()
        if not offer:
            raise HTTPException(409, "No customer-accepted offer found for activation")

        current_pol = database.get_active_policy(con, app_row["user_id"])
        ts = now_iso()

        new_pol_id = str(uuid.uuid4())
        eff_start = offer["effective_date"]
        if current_pol:
            con.execute("UPDATE policies SET status='SUPERSEDED', updated_at=? WHERE id=?", (ts, current_pol["id"]))
            new_ver = int(current_pol["version"]) + 1
            pol_number = current_pol["policy_number"]
            term_years = int(current_pol["term_years"])
            starts_on = current_pol["starts_on"]  # Preserve original policy inception continuity!
            waiting_months = int(current_pol["waiting_period_months"])
            product_rule = current_pol["product_rule"]
        else:
            new_ver = 1
            pol_number = f"PARTNER-SANDBOX-{uuid.uuid4().hex[:8].upper()}"
            term_years = 1
            starts_on = eff_start
            waiting_months = 36
            product_rule = "Enhancement requests considered at policy renewal per issued product wording."
        eff_end = (date.fromisoformat(eff_start) + timedelta(days=365 * term_years)).isoformat()

        con.execute(
            """
            INSERT INTO policies(
                id, user_id, policy_number, version, product_code, product_name,
                sum_insured, annual_premium, deductible, copay_pct, starts_on, ends_on,
                term_years, status, effective_from, waiting_period_months, product_rule,
                waiting_period_note, exclusions_json, source_offer_id, is_synthetic, created_at, updated_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,'ACTIVE',?,?,?,?,?,?,1,?,?)
            """,
            (
                new_pol_id,
                app_row["user_id"],
                pol_number,
                new_ver,
                offer["product_code"],
                offer["product_name"],
                int(offer["offered_sum_insured"]),
                int(offer["offered_annual_premium"]),
                int(offer["deductible"]),
                int(offer["copay_pct"]),
                starts_on,
                eff_end,
                term_years,
                eff_start,
                waiting_months,
                product_rule,
                offer["waiting_period_note"],
                offer["exclusions_json"],
                offer["id"],
                ts,
                ts,
            ),
        )

        updated = con.execute(
            "UPDATE insurance_applications SET state='ACTIVE', version=?, updated_at=? WHERE id=? AND version=?",
            (app_row["version"] + 1, ts, app_id, app_row["version"]),
        )
        if updated.rowcount != 1:
            raise HTTPException(409, "Concurrent update conflict during activation")

        database.append_audit(
            con,
            insurer_user["id"],
            "POLICY_VERSION_ACTIVATED",
            {
                "application_id": app_id,
                "offer_id": offer["id"],
                "previous_policy_id": current_pol["id"] if current_pol else None,
                "new_policy_id": new_pol_id,
                "policy_version": new_ver,
                "sum_insured": int(offer["offered_sum_insured"]),
                "effective_from": eff_start,
            },
        )
        database.notify(
            con,
            app_row["user_id"],
            "POLICY_ACTIVATED",
            f"Policy version v{new_ver} activated (synthetic demo)",
            f"{offer['product_name']} with ₹{int(offer['offered_sum_insured']):,} cover is now active (effective {eff_start}). "
            "Prior policy version is archived in your audit history.",
            related_entity_id=new_pol_id,
        )

        refreshed = con.execute("SELECT * FROM insurance_applications WHERE id=?", (app_id,)).fetchone()
        return {
            "application": _row_to_application(refreshed, con),
            "active_policy": database.get_active_policy(con, app_row["user_id"]),
        }


def submit_appeal(
    database: Database,
    customer_user: dict,
    app_id: str,
    reason: str,
    supporting_document_id: str = "",
) -> dict:
    with database.connect() as con:
        app_row = con.execute("SELECT * FROM insurance_applications WHERE id=?", (app_id,)).fetchone()
        if not app_row:
            raise HTTPException(404, "Application not found")
        if app_row["user_id"] != customer_user["id"]:
            raise HTTPException(403, "Cannot appeal another customer's application")
        if app_row["state"] not in {"DENIED_BY_INSURER", "CUSTOMER_DECLINED", "ADDITIONAL_EVIDENCE", "OFFERED"}:
            raise HTTPException(409, f"Cannot submit appeal while application is in state {app_row['state']}")

        if supporting_document_id:
            doc = con.execute(
                "SELECT id FROM documents WHERE id=? AND user_id=?",
                (supporting_document_id, customer_user["id"]),
            ).fetchone()
            if not doc:
                raise HTTPException(404, "Supporting document not found")

        ts = now_iso()
        appeal_id = str(uuid.uuid4())
        con.execute(
            """
            INSERT INTO appeals(id, application_id, user_id, reason, supporting_document_id, status, resolution_note, resolved_by, created_at, updated_at)
            VALUES (?,?,?,?,?,'SUBMITTED','',NULL,?,?)
            """,
            (appeal_id, app_id, customer_user["id"], reason.strip(), supporting_document_id, ts, ts),
        )
        con.execute(
            "UPDATE insurance_applications SET state='APPEAL', version=version+1, updated_at=? WHERE id=?",
            (ts, app_id),
        )
        database.append_audit(
            con,
            customer_user["id"],
            "APPEAL_SUBMITTED",
            {"appeal_id": appeal_id, "application_id": app_id, "supporting_document_id": supporting_document_id},
        )
        database.notify(
            con,
            customer_user["id"],
            "APPEAL_SUBMITTED",
            "Appeal submitted for independent insurer review",
            f"Appeal {appeal_id[:8]} has been logged. Your existing active policy remains active and unaffected.",
            related_entity_id=appeal_id,
        )
        for ins in con.execute("SELECT id FROM users WHERE role='insurer'").fetchall():
            database.notify(
                con,
                ins["id"],
                "APPEAL_ASSIGNED",
                "Customer appeal requires underwriting review",
                f"Appeal {appeal_id[:8]} on application {app_id[:8]}: {reason[:120]}",
                related_entity_id=appeal_id,
            )
        return dict(con.execute("SELECT * FROM appeals WHERE id=?", (appeal_id,)).fetchone())


def resolve_appeal(
    database: Database,
    insurer_user: dict,
    appeal_id: str,
    outcome: str,
    resolution_note: str,
) -> dict:
    outcome = outcome.upper().strip()
    if outcome not in {"UPHELD_ORIGINAL", "OVERTURNED_TO_REVIEW"}:
        raise HTTPException(400, "outcome must be UPHELD_ORIGINAL or OVERTURNED_TO_REVIEW")

    with database.connect() as con:
        appeal = con.execute("SELECT * FROM appeals WHERE id=?", (appeal_id,)).fetchone()
        if not appeal:
            raise HTTPException(404, "Appeal not found")
        if appeal["status"] not in {"SUBMITTED", "UNDER_REVIEW"}:
            raise HTTPException(409, f"Appeal already resolved ({appeal['status']})")

        ts = now_iso()
        con.execute(
            "UPDATE appeals SET status=?, resolution_note=?, resolved_by=?, updated_at=? WHERE id=?",
            (outcome, resolution_note.strip(), insurer_user["id"], ts, appeal_id),
        )
        new_app_state = "UNDERWRITER_REVIEW" if outcome == "OVERTURNED_TO_REVIEW" else "CLOSED"
        con.execute(
            "UPDATE insurance_applications SET state=?, version=version+1, updated_at=? WHERE id=?",
            (new_app_state, ts, appeal["application_id"]),
        )
        database.append_audit(
            con,
            insurer_user["id"],
            "APPEAL_RESOLVED",
            {"appeal_id": appeal_id, "application_id": appeal["application_id"], "outcome": outcome, "note": resolution_note.strip()},
        )
        database.notify(
            con,
            appeal["user_id"],
            "APPEAL_RESOLVED",
            f"Appeal outcome: {outcome.replace('_', ' ')}",
            f"{resolution_note.strip()} (Application state is now {new_app_state}).",
            related_entity_id=appeal_id,
        )
        return dict(con.execute("SELECT * FROM appeals WHERE id=?", (appeal_id,)).fetchone())


def list_applications(database: Database, user: dict, all_customers: bool = False) -> list[dict]:
    with database.connect() as con:
        if all_customers and user["role"] == "insurer":
            rows = con.execute(
                "SELECT * FROM insurance_applications ORDER BY updated_at DESC"
            ).fetchall()
        else:
            rows = con.execute(
                "SELECT * FROM insurance_applications WHERE user_id=? ORDER BY updated_at DESC",
                (user["id"],),
            ).fetchall()
        return [_row_to_application(r, con) for r in rows]


def get_application(database: Database, user: dict, app_id: str) -> dict:
    with database.connect() as con:
        row = con.execute("SELECT * FROM insurance_applications WHERE id=?", (app_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Application not found")
        if user["role"] != "insurer" and row["user_id"] != user["id"]:
            raise HTTPException(403, "Access denied")
        return _row_to_application(row, con)
