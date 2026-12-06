"""Shared Single-Source-of-Truth Backend Coverage Resolver for InsuraLife.

Strictly separates the 5 policy coverage states across ALL modules
(Overview, My Coverage, Dynamic Decisions, InsuraFinance, Claims Pre-Check, InsuraBot):
  - NO_POLICY: No active insurer-verified or confirmed imported policy on file.
  - CUSTOMER_REPORTED_ACTIVE: Customer uploaded, reviewed, and explicitly confirmed an existing
    policy whose dates cover the evaluation date (independent insurer verification remains separate).
  - INSURER_VERIFIED_ACTIVE: Active insurer-issued/verified policy in `policies` table.
  - EXPIRED: Confirmed imported or issued policy whose expiry date is before the evaluation date.
  - NEEDS_REVIEW: Imported policy with policyholder mismatch, missing core fields, future start date,
    or awaiting customer confirmation.

Never labels a customer-uploaded or fictional sample PDF as genuinely insurer-issued.
"""
from __future__ import annotations

from datetime import date
import json
import re
import sqlite3
from typing import Any


def parse_iso_date(raw: str | None) -> date | None:
    if not raw or not isinstance(raw, str):
        return None
    s = raw.strip()[:10]
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


def check_policyholder_match(policyholder_name: str, expected_holder_name: str) -> tuple[str, bool]:
    if not policyholder_name.strip() or not expected_holder_name.strip():
        return "UNRESOLVED", False
    honorifics = {"mr", "mrs", "ms", "miss", "dr", "shri", "smt"}
    exp_tokens = {t for t in re.findall(r"[a-z]{2,}", expected_holder_name.lower()) if t not in honorifics}
    doc_tokens = {t for t in re.findall(r"[a-z]{2,}", policyholder_name.lower()) if t not in honorifics}
    if not exp_tokens or not doc_tokens:
        return "UNRESOLVED", False
    overlap = exp_tokens.intersection(doc_tokens)
    if len(overlap) >= min(2, len(exp_tokens)) or overlap == exp_tokens or (len(exp_tokens) == 1 and len(overlap) == 1):
        return "MATCHED", False
    return "MISMATCH_REVIEW_REQUIRED", True


def evaluate_imported_policy_status(
    *,
    insurer_name: str,
    sum_insured: int,
    starts_on: str,
    ends_on: str,
    policyholder_mismatch: bool,
    customer_confirmed: bool,
    as_of: date | None = None,
) -> tuple[str, str]:
    """Determine exact coverage state for a customer-imported policy."""
    today = as_of or date.today()
    if not customer_confirmed:
        return "NEEDS_REVIEW", "Extracted policy details require your review and explicit confirmation before activation."
    if policyholder_mismatch:
        return "NEEDS_REVIEW", "Policyholder name on the uploaded policy does not match your account profile."
    if not (insurer_name or "").strip() or int(sum_insured or 0) <= 0:
        return "NEEDS_REVIEW", "Core policy fields (insurer name and sum insured) are incomplete."

    d_start = parse_iso_date(starts_on)
    d_end = parse_iso_date(ends_on)
    if not d_start or not d_end:
        return "NEEDS_REVIEW", "Valid policy start and expiry dates are required to confirm active coverage."
    if d_end < d_start:
        return "NEEDS_REVIEW", "Policy expiry date cannot be earlier than the start date."
    if d_end < today:
        return "EXPIRED", f"Declared policy period ended on {d_end.isoformat()} (before {today.isoformat()})."
    if d_start > today:
        return "NEEDS_REVIEW", f"Declared policy period starts in the future ({d_start.isoformat()}); not active on {today.isoformat()}."
    return (
        "CUSTOMER_REPORTED_ACTIVE",
        f"Customer-confirmed existing coverage active for {today.isoformat()} (period {d_start.isoformat()} to {d_end.isoformat()}). Independent insurer authentication remains separate.",
    )


def _format_imported_as_policy(row: dict, resolved_status: str, status_note: str) -> dict[str, Any]:
    is_sample = bool(row.get("is_sample_test_document"))
    exclusions = json.loads(row.get("exclusions_json") or "[]")
    insured_members = json.loads(row.get("insured_members_json") or "[]")
    waiting_periods = json.loads(row.get("waiting_periods_json") or "{}")
    insurer = row.get("insurer_name") or "Declared Insurer"
    plan = row.get("plan_name") or "Imported Health Policy"
    display_product = f"{insurer} — {plan}" if plan and plan.lower() not in insurer.lower() else (plan or insurer)

    return {
        "id": row["id"],
        "user_id": row["user_id"],
        "policy_number": row.get("policy_number") or "CUSTOMER-DECLARED",
        "version": 1,
        "product_code": f"IMPORTED_{row['id'][:8].upper()}",
        "insurer_name": insurer,
        "plan_name": plan,
        "product_name": display_product,
        "uin": row.get("uin") or "",
        "policyholder_name": row.get("policyholder_name") or "",
        "insured_members": insured_members,
        "sum_insured": int(row.get("sum_insured") or 0),
        "annual_premium": int(row.get("annual_premium") or 0),
        "payment_frequency": row.get("payment_frequency") or "Annual",
        "deductible": int(row.get("deductible") or 0),
        "copay_pct": int(row.get("copay_pct") or 0),
        "starts_on": row.get("starts_on") or "",
        "ends_on": row.get("ends_on") or "",
        "term_years": 1,
        "status": resolved_status,
        "coverage_status": resolved_status,
        "effective_from": row.get("starts_on") or "",
        "waiting_period_months": int(row.get("waiting_period_months") or 36),
        "waiting_periods": waiting_periods,
        "nominee_name": row.get("nominee_name") or "",
        "nominee_relationship": row.get("nominee_relationship") or "",
        "exclusions": exclusions,
        "product_rule": (
            "Customer-imported policy terms used for preliminary adequacy, finance & claim pre-check analysis. "
            "Binding policy changes, renewals, and claim settlement require authorized insurer verification."
        ),
        "waiting_period_note": (
            f"Declared PED waiting period: {row.get('waiting_period_months') or 'Not stated'} months "
            "(verify exact issued wording & endorsements with your insurer)."
        ),
        "source_type": "TEST_SAMPLE_DOCUMENT" if is_sample else "CUSTOMER_IMPORTED_DOCUMENT",
        "issuer_authenticated": False,
        "issuer_verification_status": (
            "TEST_SAMPLE_NOT_ISSUER_AUTHENTICATED" if is_sample else (row.get("issuer_verification_status") or "UNVERIFIED_CUSTOMER_REPORTED")
        ),
        "policyholder_match_status": row.get("policyholder_match_status") or "UNRESOLVED",
        "is_customer_reported": True,
        "is_sample_test_document": is_sample,
        "status_note": status_note,
        "confirmed_at": row.get("confirmed_at") or row.get("updated_at") or "",
    }


def resolve_customer_coverage(
    database,
    con: sqlite3.Connection,
    user_id: int,
    as_of: date | None = None,
) -> dict[str, Any]:
    """Single shared backend coverage resolver for ALL policy-dependent modules."""
    today = as_of or date.today()

    # 1. Highest precedence: active insurer-verified / issued policy in `policies` table
    verified_pol = database.get_active_policy(con, user_id)
    if verified_pol:
        d_end = parse_iso_date(verified_pol.get("ends_on"))
        if d_end and d_end < today:
            pol_copy = {
                **verified_pol,
                "coverage_status": "EXPIRED",
                "issuer_authenticated": True,
                "is_customer_reported": False,
                "is_sample_test_document": bool(verified_pol.get("is_synthetic")),
            }
            return {
                "coverage_status": "EXPIRED",
                "usable_for_preliminary_workflows": False,
                "issuer_authenticated": True,
                "binding_insurer_actions_allowed": False,
                "is_customer_reported": False,
                "is_sample_test_document": bool(verified_pol.get("is_synthetic")),
                "effective_policy": None,
                "latest_policy_record": pol_copy,
                "status_label": "Policy expired",
                "status_note": f"Policy expired on {d_end.isoformat()}. Upload a renewed policy or compare renewal plans.",
            }
        pol_copy = {
            **verified_pol,
            "coverage_status": "INSURER_VERIFIED_ACTIVE",
            "issuer_authenticated": True,
            "issuer_verification_status": "INSURER_VERIFIED",
            "is_customer_reported": False,
            "is_sample_test_document": bool(verified_pol.get("is_synthetic")),
        }
        return {
            "coverage_status": "INSURER_VERIFIED_ACTIVE",
            "usable_for_preliminary_workflows": True,
            "issuer_authenticated": True,
            "binding_insurer_actions_allowed": True,
            "is_customer_reported": False,
            "is_sample_test_document": bool(verified_pol.get("is_synthetic")),
            "effective_policy": pol_copy,
            "latest_policy_record": pol_copy,
            "status_label": "Policy active (insurer verified)",
            "status_note": "Active insurer-verified policy on file.",
        }

    # 2. Next: latest customer-confirmed imported existing policy in `customer_imported_policies`
    imp_row = con.execute(
        """
        SELECT * FROM customer_imported_policies
        WHERE user_id=?
        ORDER BY updated_at DESC, created_at DESC LIMIT 1
        """,
        (user_id,),
    ).fetchone()

    if imp_row:
        r = dict(imp_row)
        mismatch = r.get("policyholder_match_status") == "MISMATCH_REVIEW_REQUIRED"
        status_code, status_note = evaluate_imported_policy_status(
            insurer_name=r.get("insurer_name") or "",
            sum_insured=int(r.get("sum_insured") or 0),
            starts_on=r.get("starts_on") or "",
            ends_on=r.get("ends_on") or "",
            policyholder_mismatch=mismatch,
            customer_confirmed=bool(r.get("customer_confirmed")),
            as_of=today,
        )
        formatted = _format_imported_as_policy(r, status_code, status_note)
        is_usable = status_code == "CUSTOMER_REPORTED_ACTIVE"
        label_map = {
            "CUSTOMER_REPORTED_ACTIVE": (
                "Sample test policy active (customer reported)"
                if formatted["is_sample_test_document"]
                else "Coverage active (customer reported)"
            ),
            "EXPIRED": "Imported policy expired",
            "NEEDS_REVIEW": "Imported policy needs review",
        }
        return {
            "coverage_status": status_code,
            "usable_for_preliminary_workflows": is_usable,
            "issuer_authenticated": False,
            "binding_insurer_actions_allowed": False,
            "is_customer_reported": True,
            "is_sample_test_document": formatted["is_sample_test_document"],
            "effective_policy": formatted if is_usable else None,
            "latest_policy_record": formatted,
            "status_label": label_map.get(status_code, status_code.replace("_", " ").title()),
            "status_note": status_note,
        }

    # 3. Default: NO_POLICY (uploading alone without confirmation stays NO_POLICY!)
    return {
        "coverage_status": "NO_POLICY",
        "usable_for_preliminary_workflows": False,
        "issuer_authenticated": False,
        "binding_insurer_actions_allowed": False,
        "is_customer_reported": False,
        "is_sample_test_document": False,
        "effective_policy": None,
        "latest_policy_record": None,
        "status_label": "No active policy",
        "status_note": "No active policy on file. Upload and confirm your existing policy in Personal Details, or compare real Indian plans.",
    }
