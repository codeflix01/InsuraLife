"""Shared Single-Source-of-Truth Baseline Eligibility & Provisional Longitudinal Comparison Engine (V8).

Separates two distinct baseline states clearly across backend APIs, AI agents, InsuraBot, and frontend UI:
  A. PROVISIONAL_OFFLINE_BASELINE
     Unlocks immediately when genuine local offline checks pass on a readable medical report
     with usable clinical observations and valid patient binding (never blocked by an absent
     optional category such as Lipid Profile or by missing private laboratory API keys).
  B. VERIFIED_ISSUER_BASELINE
     Unlocks ONLY when authoritative issuer evidence or trusted cryptographic PKI verification
     confirms issuance. An offline-assessed report is NEVER represented as issuer-verified,
     and NEVER overwrites an existing verified baseline.

Negative files (empty/blank PDF or DOCX, all-black scan, corrupted/encrypted file, no medical
observations, patient mismatch, suspicious QR, tampered signature, failed offline checks)
STRICTLY remain blocked and NEVER unlock a provisional baseline.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from engine import DEMO_PRODUCTS, coverage_decision, initial_recommendation, preliminary_screening_insight
from ml.inference import predict_cardiac_risk


def evaluate_document_baseline_eligibility(
    verification: dict[str, Any],
    *,
    dependent_authorized: bool = False,
) -> dict[str, Any]:
    """Determine deterministically whether a single analyzed document qualifies for:
      - VERIFIED_ISSUER_BASELINE
      - PROVISIONAL_OFFLINE_BASELINE
      - BLOCKED (with exact blocking reasons)
    """
    axes = verification.get("verification_axes") or {}
    ov = verification.get("offline_verification") or {}
    meta = verification.get("metadata") or {}
    extracted = verification.get("extracted_fields") or []
    syn_fields = verification.get("fields") or {}
    status = str(verification.get("status") or "")

    ingestion_ok = axes.get("ingestion_status", "ACCEPTED") == "ACCEPTED"
    content_usability = axes.get("content_usability") or (
        "READABLE" if status in {"SOURCE_VERIFIED", "SOURCE_UNVERIFIED", "CONTENT_RECOGNIZED_AUTHENTICITY_PENDING"} else "UNREADABLE"
    )
    readable_ok = content_usability == "READABLE"
    has_usable_observations = (len(extracted) >= 1) or bool(syn_fields.get("HB") or syn_fields.get("HBA1C") or syn_fields.get("LDL") or syn_fields.get("SBP"))

    offline_checks_passed = bool(ov.get("passed")) or axes.get("local_checks_status") == "OFFLINE_CHECKS_PASSED"
    issuer_authenticated = bool(ov.get("issuer_authenticated")) or (status == "SOURCE_VERIFIED")
    patient_mismatch = bool(meta.get("patient_mismatch_detected")) and not dependent_authorized
    patient_binding = (
        "DEPENDENT_AUTHORIZED" if dependent_authorized
        else axes.get("patient_binding") or ("PATIENT_MISMATCH" if patient_mismatch else "PATIENT_MATCHED" if meta.get("patient_name_matched") else "PATIENT_UNRESOLVED")
    )

    qr_cons = (verification.get("offline_forensics") or {}).get("qr_consistency") or {}
    qr_conflict = bool(qr_cons.get("security_conflict") or qr_cons.get("field_mismatch"))
    sig_tampered = (verification.get("pdf_signature") or {}).get("status") == "SIGNATURE_TAMPERED"
    tamper_or_contradiction = sig_tampered or qr_conflict or (status == "SUSPICIOUS") or (axes.get("source_provenance") == "CONTRADICTED")

    blocking_reasons: list[str] = []
    if not ingestion_ok:
        blocking_reasons.append(f"File failed ingestion ({axes.get('ingestion_status')}).")
    if not readable_ok:
        blocking_reasons.append(f"Document content is not fully readable ({content_usability}).")
    if not has_usable_observations:
        blocking_reasons.append("Document contains no usable extracted medical observations.")
    if patient_mismatch:
        blocking_reasons.append("Patient identity does not match account holder or an authorized dependent.")
    if tamper_or_contradiction:
        blocking_reasons.append("Unresolved QR security/mismatch, signature tamper, or integrity contradiction.")
    if not offline_checks_passed and not issuer_authenticated:
        blocking_reasons.append(
            f"Mandatory local offline checks did not pass ({axes.get('local_checks_status', 'NOT_PASSED')})."
        )

    qualifies_verified = issuer_authenticated and not patient_mismatch and not tamper_or_contradiction and ingestion_ok
    qualifies_provisional = (
        not blocking_reasons
        and ingestion_ok
        and readable_ok
        and has_usable_observations
        and offline_checks_passed
        and not patient_mismatch
        and not tamper_or_contradiction
    )

    if qualifies_verified:
        evidence_level = "VERIFIED_ISSUER_BASELINE"
    elif qualifies_provisional:
        evidence_level = "PROVISIONAL_OFFLINE_BASELINE"
    else:
        evidence_level = "BLOCKED"

    return {
        "eligible": qualifies_verified or qualifies_provisional,
        "evidence_level": evidence_level,
        "offline_checks_passed": offline_checks_passed,
        "issuer_authenticated": issuer_authenticated,
        "patient_binding": patient_binding,
        "usable_observations_count": len(extracted),
        "blocking_reasons": blocking_reasons,
    }


def evaluate_account_eligibility(
    *,
    own_docs: list[dict],
    verified_risks: list[dict],
    provisional_snapshots: list[dict],
    active_policy: dict | None,
    profile: dict | None,
) -> dict[str, Any]:
    """Single server-side eligibility function powering Overview, Document Verification, My Health,
    Dynamic Decisions, InsuraFinance, Claims Pre-check, and InsuraBot consistently.
    """
    required_cats = (profile or {}).get("baseline_categories") or [
        "HEMATOLOGY",
        "METABOLIC_GLYCEMIC",
        "LIPID_PROFILE",
        "RENAL_URINALYSIS",
    ]
    READABLE_STATUSES = {"SOURCE_VERIFIED", "SOURCE_UNVERIFIED", "CONTENT_RECOGNIZED_AUTHENTICITY_PENDING"}

    doc_evals = [
        (d, evaluate_document_baseline_eligibility(d.get("verification") or {}, dependent_authorized=bool(d.get("dependent_id"))))
        for d in own_docs
    ]

    covered_cats = sorted(
        {
            cat
            for d, ev in doc_evals
            if (d.get("verification") or {}).get("status") in READABLE_STATUSES
            and not (d.get("verification") or {}).get("metadata", {}).get("patient_mismatch_detected")
            for cat in ((d.get("verification") or {}).get("categories_covered") or [])
        }
    )
    missing_optional_cats = [c for c in required_cats if c not in covered_cats]
    satisfied_count = sum(1 for c in required_cats if c in covered_cats)

    has_verified_doc = any(
        d.get("purpose") == "baseline" and ev["evidence_level"] == "VERIFIED_ISSUER_BASELINE"
        for d, ev in doc_evals
    )
    issuer_authenticated = has_verified_doc or bool(verified_risks)

    has_offline_passed_doc = any(ev["offline_checks_passed"] and ev["eligible"] for _, ev in doc_evals)
    has_provisional_snapshot = bool(provisional_snapshots)
    provisional_baseline_unlocked = (
        issuer_authenticated
        or has_provisional_snapshot
        or has_offline_passed_doc
    )

    if issuer_authenticated:
        baseline_evidence_level = "VERIFIED_ISSUER_BASELINE"
        baseline_status_code = "VERIFIED_ISSUER_BASELINE"
        baseline_status_headline = "VERIFIED BASELINE LOCKED — ISSUER AUTHENTICATED"
        baseline_access_label = "Unlocked for verified baseline"
        baseline_status_message = (
            "Your authoritative issuer-verified health baseline is permanently preserved. "
            "New verified or offline-checked health events update your current assessment without overwriting your original baseline."
        )
    elif provisional_baseline_unlocked:
        baseline_evidence_level = "PROVISIONAL_OFFLINE_BASELINE"
        baseline_status_code = "PROVISIONAL_OFFLINE_BASELINE"
        baseline_status_headline = "PROVISIONAL BASELINE UNLOCKED — OFFLINE CHECKS PASSED"
        baseline_access_label = "Unlocked for provisional analysis"
        baseline_status_message = (
            "Your provisional health baseline is ready. You can now explore health insights, risk trends and insurance recommendations. "
            "Independent laboratory verification may be required for insurer-authorized decisions."
        )
    else:
        baseline_evidence_level = "NONE"
        baseline_status_code = "NOT_UNLOCKED"
        baseline_status_headline = "BASELINE NOT YET UNLOCKED"
        baseline_access_label = "Locked — upload a readable laboratory report"
        latest_reasons = doc_evals[0][1]["blocking_reasons"] if doc_evals else []
        baseline_status_message = (
            f"Latest uploaded file could not unlock your provisional baseline: {' '.join(latest_reasons[:2])}"
            if latest_reasons
            else "Upload a readable laboratory PDF, DOCX, or scan from any laboratory to unlock your provisional health baseline."
        )

    return {
        "offline_checks_passed": has_offline_passed_doc or issuer_authenticated,
        "provisional_baseline_unlocked": provisional_baseline_unlocked,
        "issuer_authenticated": issuer_authenticated,
        "baseline_evidence_level": baseline_evidence_level,
        "baseline_status_code": baseline_status_code,
        "baseline_status_headline": baseline_status_headline,
        "baseline_status_message": baseline_status_message,
        "baseline_access_label": baseline_access_label,
        "can_view_risk_insights": provisional_baseline_unlocked,
        "can_upload_health_event": provisional_baseline_unlocked,
        "can_compare_plans": True,
        "can_prepare_claim": True,
        "can_submit_authorized_application": True,
        "requires_issuer_auth_for_binding_underwriting": not issuer_authenticated,
        "categories_satisfied_count": satisfied_count,
        "categories_total": len(required_cats),
        "covered_categories": covered_cats,
        "missing_optional_categories": missing_optional_cats,
        "active_policy_present": active_policy is not None,
    }


def _compact_observations(extracted_fields: list[dict]) -> list[dict]:
    out: list[dict] = []
    seen: set[str] = set()
    for ef in extracted_fields or []:
        code = str(ef.get("canonical_code") or "")
        if not code or code in seen:
            continue
        seen.add(code)
        out.append({
            "canonical_code": code,
            "canonical_name": ef.get("canonical_name") or code,
            "value": ef.get("value"),
            "numeric_value": ef.get("numeric_value"),
            "normalized_value": ef.get("normalized_value"),
            "unit": ef.get("normalized_unit") or ef.get("source_unit") or "",
            "source_unit": ef.get("source_unit") or "",
            "reference_interval": ef.get("reference_interval") or "",
            "abnormal_flag": ef.get("abnormal_flag") or "UNKNOWN",
            "category": ef.get("category") or "GENERAL_CLINICAL",
            "page": ef.get("page", 1),
        })
    return out


def _observation_fingerprint(observations: list[dict[str, Any]]) -> dict[str, tuple[str, str]]:
    """Canonical fingerprint of extracted medical observations for duplicate detection."""
    fp: dict[str, tuple[str, str]] = {}
    for o in observations or []:
        code = str(o.get("canonical_code") or "").strip().upper()
        if not code:
            continue
        nv = o.get("normalized_value") if o.get("normalized_value") is not None else o.get("numeric_value")
        val_key = f"{float(nv):.4f}" if isinstance(nv, (int, float)) else str(o.get("value") or "").strip().lower()
        unit_key = str(o.get("unit") or o.get("normalized_unit") or o.get("source_unit") or "").strip().lower()
        fp[code] = (val_key, unit_key)
    return fp


def find_duplicate_provisional_snapshot(
    existing_snapshots: list[dict[str, Any]],
    *,
    sha256: str,
    extracted_fields: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Return matching prior snapshot if an uploaded report is an exact file or biomarker duplicate."""
    if not existing_snapshots:
        return None
    new_obs = _compact_observations(extracted_fields)
    new_fp = _observation_fingerprint(new_obs)
    for snap in reversed(existing_snapshots):
        if sha256 and snap.get("sha256") and snap["sha256"] == sha256:
            return snap
        old_fp = _observation_fingerprint(snap.get("observations") or [])
        if new_fp and old_fp and new_fp == old_fp:
            return snap
    return None


def build_screening_score_explanation(score: int, band: str, observations_count: int) -> dict[str, Any]:
    """Plain-language explanation of the 0-100 Preliminary Screening-Concern Index (Lower = Less Concern)."""
    return {
        "index_name": "Preliminary Screening-Concern Index",
        "score": int(score),
        "scale": "0–100 (lower = lower detected concern; higher = more detected concern)",
        "direction_meaning": "A lower number means fewer abnormal screening signals were found in your uploaded report — it does NOT mean low accuracy.",
        "band": band,
        "observations_count": int(observations_count),
        "boundaries": "This is NOT a clinical diagnosis, NOT your Document Trust Index (DTI), and NOT an official insurer underwriting decision.",
    }


def _canonical_unit_key(raw_unit: str) -> str:
    """Normalize equivalent laboratory unit notations without fabricating scale conversions."""
    u = (raw_unit or "").strip().lower().replace("μ", "u").replace("µ", "u")
    if not u or u in {"-", "—", "ratio", "{ratio}", "[ph]", "ph"}:
        return ""
    if u in {"/ul", "cells/cu.mm", "/cumm", "/cu.mm", "cells/cumm", "cells/ul"}:
        return "/ul"
    if u in {"10*3/ul", "10^3/ul", "thou/ul", "k/ul", "x10^3/ul", "10^3/cumm"}:
        return "10*3/ul"
    if u in {"10*6/ul", "10^6/ul", "million/ul", "mill/cumm", "m/ul"}:
        return "10*6/ul"
    if u in {"/[hpf]", "avg/hpf", "/hpf", "per hpf"}:
        return "/hpf"
    if u in {"mm/h", "mm/hr", "mm/1st hr"}:
        return "mm/h"
    if u in {"g/dl", "gm/dl", "g%"}:
        return "g/dl"
    if u in {"mm[hg]", "mmhg"}:
        return "mmhg"
    return u


def compare_provisional_snapshots(
    baseline_snap: dict[str, Any],
    current_snap: dict[str, Any],
    active_policy: dict | None = None,
) -> dict[str, Any]:
    """Compare original provisional baseline vs updated provisional/synthetic health event on matched tests, units & dates."""
    b_obs = {o["canonical_code"]: o for o in (baseline_snap.get("observations") or []) if o.get("canonical_code")}
    c_obs = {o["canonical_code"]: o for o in (current_snap.get("observations") or []) if o.get("canonical_code")}

    ABNORMAL_FLAGS = {"HIGH", "LOW", "CRITICAL", "ABNORMAL", "ABNORMAL_QUALITATIVE"}
    matched_changes: list[dict[str, Any]] = []
    unit_incompatible: list[dict[str, Any]] = []
    improvements: list[dict[str, Any]] = []
    deteriorations: list[dict[str, Any]] = []
    newly_abnormal: list[str] = []
    newly_observed_concerns: list[dict[str, Any]] = []

    for code in sorted(set(b_obs.keys()) & set(c_obs.keys())):
        bo = b_obs[code]
        co = c_obs[code]
        bu = _canonical_unit_key(bo.get("unit") or "")
        cu = _canonical_unit_key(co.get("unit") or "")
        bv = bo.get("normalized_value") if bo.get("normalized_value") is not None else bo.get("numeric_value")
        cv = co.get("normalized_value") if co.get("normalized_value") is not None else co.get("numeric_value")

        if bu and cu and bu != cu:
            unit_incompatible.append({
                "canonical_code": code,
                "canonical_name": co.get("canonical_name") or bo.get("canonical_name") or code,
                "baseline_display": f"{bo.get('value')} {bo.get('unit')}",
                "current_display": f"{co.get('value')} {co.get('unit')}",
                "note": "Units differ across reports — raw values shown without fabricated conversion.",
            })
            continue

        delta = None
        direction = "UNCHANGED"
        if isinstance(bv, (int, float)) and isinstance(cv, (int, float)):
            delta = round(float(cv) - float(bv), 3)
            if abs(delta) < 1e-6:
                direction = "UNCHANGED"
            elif delta > 0:
                direction = "INCREASED"
            else:
                direction = "DECREASED"
        elif str(bo.get("value") or "").strip().lower() != str(co.get("value") or "").strip().lower():
            direction = "CHANGED"

        b_flag = str(bo.get("abnormal_flag") or "UNKNOWN").upper()
        c_flag = str(co.get("abnormal_flag") or "UNKNOWN").upper()
        b_abn = b_flag in ABNORMAL_FLAGS
        c_abn = c_flag in ABNORMAL_FLAGS

        # Distinguish genuine clinical improvement vs deterioration vs normal variation
        if b_abn and not c_abn and c_flag == "NORMAL":
            clinical_change = "IMPROVED"
        elif (not b_abn) and c_abn:
            clinical_change = "DETERIORATED"
        elif b_abn and c_abn:
            clinical_change = "STILL_OUT_OF_RANGE" if direction == "UNCHANGED" else "DETERIORATED"
        elif direction == "UNCHANGED":
            clinical_change = "UNCHANGED"
        else:
            clinical_change = "WITHIN_NORMAL_RANGE"

        row_item = {
            "canonical_code": code,
            "canonical_name": co.get("canonical_name") or bo.get("canonical_name") or code,
            "baseline_value": bo.get("value"),
            "current_value": co.get("value"),
            "unit": co.get("source_unit") or co.get("unit") or bo.get("source_unit") or bo.get("unit") or "",
            "delta": delta,
            "direction": direction,
            "clinical_change": clinical_change,
            "baseline_flag": b_flag,
            "current_flag": c_flag,
        }
        matched_changes.append(row_item)

        if clinical_change == "IMPROVED":
            improvements.append(row_item)
        elif clinical_change == "DETERIORATED":
            deteriorations.append(row_item)
            newly_abnormal.append(f"{row_item['canonical_name']} ({co.get('value')} {row_item['unit']})".strip())

    new_in_event = [
        {
            "canonical_code": o["canonical_code"],
            "canonical_name": o["canonical_name"],
            "baseline_status": "Not available in baseline",
            "value": o["value"],
            "unit": o.get("source_unit") or o.get("unit") or "",
            "reference_interval": o.get("reference_interval") or "",
            "abnormal_flag": o["abnormal_flag"],
        }
        for code, o in c_obs.items()
        if code not in b_obs
    ]
    for o in new_in_event:
        if str(o.get("abnormal_flag") or "").upper() in ABNORMAL_FLAGS:
            newly_observed_concerns.append(o)
            newly_abnormal.append(f"{o['canonical_name']} ({o['value']} {o['unit']})".strip())

    missing_from_event = [
        {"canonical_code": o["canonical_code"], "canonical_name": o["canonical_name"]}
        for code, o in b_obs.items()
        if code not in c_obs
    ]

    b_score = int(baseline_snap.get("score", 0))
    c_score = int(current_snap.get("score", 0))
    b_band = str(baseline_snap.get("band") or "")
    c_band = str(current_snap.get("band") or "")
    score_delta = c_score - b_score
    is_synthetic_demo = bool(
        current_snap.get("evidence_level") == "SYNTHETIC_DEMO_EVENT"
        or (current_snap.get("result") or {}).get("is_synthetic_demo")
    )

    is_same_report = (
        baseline_snap.get("document_id") == current_snap.get("document_id")
        or (baseline_snap.get("sha256") and baseline_snap.get("sha256") == current_snap.get("sha256"))
        or (
            bool(_observation_fingerprint(baseline_snap.get("observations") or []))
            and _observation_fingerprint(baseline_snap.get("observations") or [])
            == _observation_fingerprint(current_snap.get("observations") or [])
        )
    )
    material_change = (not is_same_report) and (
        abs(score_delta) >= 6 or (b_band != c_band) or len(newly_abnormal) > 0 or len(improvements) > 0
    )
    risk_increased_materially = (not is_same_report) and (score_delta >= 10 or (len(newly_abnormal) > 0 and c_score >= 35))

    unchanged_score_reason = ""
    if score_delta == 0 and not is_same_report:
        unchanged_score_reason = (
            f"The underlying screening rules computed the same index ({c_score}/100) because the observed changes stayed within normal reference ranges "
            "or balanced out without adding new elevated screening thresholds."
        )
    elif is_same_report:
        unchanged_score_reason = "This report matches the baseline observations — no new medical changes were detected."

    # Non-binding provisional coverage-review suggestion (NEVER modifies an active or customer-reported policy!)
    demo_prefix = "[Synthetic Demo Simulation] " if is_synthetic_demo else ""
    if active_policy:
        base_si = int(active_policy.get("sum_insured") or 1000000)
        pol_name = active_policy.get("product_name") or "Existing Policy"
        if not risk_increased_materially:
            provisional_decision = coverage_decision(b_score, c_score, active_policy)
            provisional_decision["status"] = "MAINTAIN"
            provisional_decision["suggested_coverage"] = base_si
            provisional_decision["recommendation_changed"] = False
            provisional_decision["material_change"] = material_change
            provisional_decision["existing_policy_unchanged"] = True
            provisional_decision["reason"] = (
                f"{demo_prefix}Detected screening concern improved ({b_score}/100 -> {c_score}/100; {len(improvements)} observation(s) normalized). "
                f"Your existing {pol_name} (₹{base_si:,}) remains unchanged and no new coverage increase is necessary."
                if (material_change and score_delta < 0)
                else f"{demo_prefix}No material risk increase detected compared with your original baseline ({b_score}/100 vs {c_score}/100) — no new coverage recommendation is necessary. Your existing {pol_name} (₹{base_si:,}) remains unchanged."
            )
            provisional_decision["coverage_gap_explanation"] = provisional_decision["reason"]
        else:
            provisional_decision = coverage_decision(b_score, c_score, active_policy)
            desired_si = 2000000 if (c_score >= 60 or score_delta >= 25) else 1500000
            suggested_si = max(int(provisional_decision.get("suggested_coverage") or base_si), desired_si if base_si < desired_si else base_si)
            provisional_decision["suggested_coverage"] = suggested_si
            provisional_decision["recommendation_changed"] = suggested_si > base_si or provisional_decision.get("status") != "MAINTAIN"
            provisional_decision["material_change"] = True
            provisional_decision["existing_policy_unchanged"] = True
            gap_amt = max(0, suggested_si - base_si)
            abn_note = f" Newly observed / elevated findings: {', '.join(newly_abnormal[:4])}." if newly_abnormal else ""
            if gap_amt > 0:
                provisional_decision["status"] = "SCHEDULE_FOR_RENEWAL"
                provisional_decision["coverage_gap_explanation"] = (
                    f"{demo_prefix}Your current screening-concern index moved from {b_score}/100 ({b_band}) to {c_score}/100 ({c_band}, {score_delta:+d} pts).{abn_note} "
                    f"Consider reviewing ₹{suggested_si:,} total cover (+₹{gap_amt:,} enhancement or super top-up) at renewal ({active_policy.get('ends_on') or 'next renewal'}). "
                    f"Your existing {pol_name} (₹{base_si:,}) is NOT modified automatically."
                )
            else:
                provisional_decision["coverage_gap_explanation"] = (
                    f"{demo_prefix}Your current screening-concern index moved from {b_score}/100 to {c_score}/100 ({score_delta:+d} pts).{abn_note} "
                    f"Your existing {pol_name} (₹{base_si:,}) already meets the ₹{suggested_si:,} suggested tier; review waiting periods & sublimits at renewal."
                )
            provisional_decision["reason"] = provisional_decision["coverage_gap_explanation"]
        provisional_decision["score"] = c_score
        provisional_decision["is_provisional"] = True
        provisional_decision["is_synthetic_demo"] = is_synthetic_demo
        provisional_decision["binding_offer"] = False
        provisional_decision["original_baseline_score"] = b_score
        provisional_decision["current_provisional_score"] = c_score
        provisional_decision["delta_from_baseline"] = score_delta
        provisional_decision["provisional_disclaimer"] = (
            "SYNTHETIC DEMO ASSESSMENT — generated from explicitly marked fictional test data to demonstrate dynamic recalculation. "
            "NOT lab-verified, NOT genuine medical evidence, and NEVER modifies your active policy."
            if is_synthetic_demo
            else "PROVISIONAL ADVISORY ONLY (offline checks passed; issuer not independently verified). "
            "Your existing policy is never modified automatically; insurer-authorized underwriting applies at renewal."
        )
    else:
        suggested = 2000000 if c_score >= 60 else 1500000 if c_score >= 35 else 1000000
        base_suggested = 2000000 if b_score >= 60 else 1500000 if b_score >= 35 else 1000000
        rec_changed = risk_increased_materially and (suggested > base_suggested or score_delta >= 12)
        gap_txt = (
            f"{demo_prefix}Your current screening-concern index shifted from {b_score}/100 ({b_band}) to {c_score}/100 ({c_band}, {score_delta:+d} pts). "
            f"Recommended target cover refreshed to ₹{suggested:,} (compare real Indian health plans with strong restoration & chronic-care options)."
            if rec_changed
            else f"{demo_prefix}No material risk increase detected ({b_score}/100 vs {c_score}/100) — baseline target cover of ₹{suggested:,} remains appropriate."
        )
        provisional_decision = {
            "status": "PROVISIONAL_REVIEW_RECOMMENDED" if rec_changed else "PROVISIONAL_PLAN_COMPARISON_READY",
            "score": c_score,
            "original_baseline_score": b_score,
            "current_provisional_score": c_score,
            "delta_from_baseline": score_delta,
            "current_coverage": 0,
            "suggested_coverage": suggested,
            "coverage_uplift_band": 10 if score_delta >= 30 else 8 if score_delta >= 15 else 5,
            "material_change": material_change,
            "recommendation_changed": rec_changed,
            "existing_policy_unchanged": True,
            "is_synthetic_demo": is_synthetic_demo,
            "coverage_gap_explanation": gap_txt,
            "reason": gap_txt,
            "binding_offer": False,
            "is_provisional": True,
        }

    b_date = (baseline_snap.get("result") or {}).get("report_date") or str(baseline_snap.get("created_at") or "")[:10]
    c_date = (current_snap.get("result") or {}).get("report_date") or str(current_snap.get("created_at") or "")[:10]
    summary_parts = [
        f"{demo_prefix}Original baseline ({baseline_snap.get('document_name')}, {b_date}, {b_score}/100 {b_band}) vs current assessment ({current_snap.get('document_name')}, {c_date}, {c_score}/100 {c_band}, delta {score_delta:+d})."
    ]
    if improvements:
        summary_parts.append(f"{len(improvements)} improvement(s) detected ({', '.join(i['canonical_name'] for i in improvements[:3])}).")
    if newly_observed_concerns:
        summary_parts.append(
            f"{len(newly_observed_concerns)} newly observed out-of-range marker(s) (not available in baseline — never compared against zero): "
            f"{', '.join(o['canonical_name'] for o in newly_observed_concerns[:4])}."
        )
    if deteriorations:
        summary_parts.append(f"{len(deteriorations)} matched marker(s) deteriorated.")
    if missing_from_event:
        summary_parts.append(f"{len(missing_from_event)} baseline biomarker(s) were not present in the follow-up report (kept as unknown — never invented).")
    if unchanged_score_reason:
        summary_parts.append(unchanged_score_reason)

    return {
        "baseline_document_id": baseline_snap.get("document_id"),
        "baseline_document_name": baseline_snap.get("document_name"),
        "baseline_report_date": b_date,
        "baseline_timestamp": baseline_snap.get("created_at"),
        "current_document_id": current_snap.get("document_id"),
        "current_document_name": current_snap.get("document_name"),
        "current_report_date": c_date,
        "current_timestamp": current_snap.get("created_at"),
        "evidence_ids": [baseline_snap.get("document_id"), current_snap.get("document_id")],
        "model_version": "preliminary_screening_rules_v2",
        "is_synthetic_demo": is_synthetic_demo,
        "baseline_score": b_score,
        "current_score": c_score,
        "score_delta": score_delta,
        "material_change": material_change,
        "recommendation_changed": bool(provisional_decision.get("recommendation_changed")),
        "unchanged_score_reason": unchanged_score_reason,
        "improvements": improvements,
        "deteriorations": deteriorations,
        "newly_observed_concerns": newly_observed_concerns,
        "newly_abnormal_observations": newly_abnormal,
        "matched_biomarker_changes": matched_changes,
        "unit_incompatible_pairs": unit_incompatible,
        "new_observations_in_event": new_in_event,
        "missing_from_event": missing_from_event,
        "longitudinal_summary": " ".join(summary_parts),
        "coverage_gap_explanation": provisional_decision.get("coverage_gap_explanation") or provisional_decision.get("reason"),
        "provisional_decision": provisional_decision,
    }


def build_provisional_snapshot(
    *,
    verification: dict[str, Any],
    document_id: str,
    document_name: str,
    age: int = 30,
    is_baseline: bool = True,
    is_event: bool = False,
    baseline_snapshot: dict[str, Any] | None = None,
    active_policy: dict | None = None,
) -> dict[str, Any] | None:
    """Create a structured, evidence-backed provisional baseline or follow-up event snapshot."""
    extracted = verification.get("extracted_fields") or []
    meta = verification.get("metadata") or {}
    screening = preliminary_screening_insight(extracted, metadata=meta, age=age)
    if not screening:
        return None

    # Event-aware adjustment for genuine cardiac/hospital discharge narratives (real extracted text only!)
    report_type = str(meta.get("report_type") or "")
    if is_event and report_type == "HOSPITAL_DISCHARGE_OR_CLINICAL_EVENT":
        screening["score"] = min(90, int(screening["score"]) + 28)
        screening["band"] = "High" if screening["score"] >= 60 else "Moderate" if screening["score"] >= 35 else "Lower"
        screening["factors"].insert(
            0,
            "Hospital discharge / acute clinical event report detected in follow-up evidence (provisional reassessment).",
        )

    # Run supplementary ML model strictly on ACTUALLY extracted numeric values (never invents missing inputs!)
    ml_features: dict[str, Any] = {"age": age}
    for code, item in (verification.get("normalized_medical") or {}).items():
        if item.get("result_type") == "NUMERIC" and item.get("value") is not None:
            ml_features[code] = item["value"]
    ml_supp = predict_cardiac_risk(ml_features)

    observations = _compact_observations(extracted)
    categories = list(verification.get("categories_covered") or [])
    is_syn = bool(verification.get("is_synthetic_demo"))
    evidence_level = (
        "SYNTHETIC_DEMO_EVENT"
        if is_syn
        else "PROVISIONAL_OFFLINE_BASELINE"
        if is_baseline
        else "PROVISIONAL_OFFLINE_EVENT"
    )
    ts = datetime.now(timezone.utc).isoformat()

    screening["evidence_level"] = evidence_level
    screening["is_synthetic_demo"] = is_syn
    screening["document_id"] = document_id
    screening["document_name"] = document_name
    screening["sha256"] = verification.get("sha256") or ""
    screening["report_date"] = str(meta.get("report_date") or meta.get("collection_date") or ts[:10])
    screening["categories_covered"] = categories
    screening["ml_supplementary"] = ml_supp
    screening["issuer_authenticated"] = False
    screening["offline_checks_passed"] = False if is_syn else True
    screening["score_explanation"] = build_screening_score_explanation(
        int(screening["score"]), screening["band"], len(observations)
    )
    screening["limitations"] = (
        "SYNTHETIC DEMO ASSESSMENT — calculated from explicitly marked fictional test observations via the isolated demo pathway. "
        "NOT lab-verified, NOT offline-verified medical evidence, and NEVER used for real clinical, underwriting, or claims decisions."
        if is_syn
        else "Provisional screening-concern index (0–100; lower = fewer detected concern signals) computed solely from extracted observations that passed local offline checks. "
        "Missing optional panels (such as Lipid Profile if absent) are never fabricated. "
        "Not a clinical diagnosis, not your Document Trust Index (DTI), and not an official insurer underwriting decision."
    )

    snapshot = {
        "document_id": document_id,
        "document_name": document_name,
        "sha256": verification.get("sha256") or "",
        "evidence_level": evidence_level,
        "is_synthetic_demo": is_syn,
        "is_baseline": bool(is_baseline) and not is_syn,
        "score": int(screening["score"]),
        "band": screening["band"],
        "observations": observations,
        "result": screening,
        "created_at": ts,
    }

    if is_event and baseline_snapshot:
        comparison = compare_provisional_snapshots(baseline_snapshot, snapshot, active_policy=active_policy)
        snapshot["comparison"] = comparison
        snapshot["decision"] = comparison["provisional_decision"]
    else:
        if active_policy:
            dec = initial_recommendation(int(screening["score"]), active_policy)
            dec["is_provisional"] = True
            dec["binding_offer"] = False
        else:
            suggested = 1500000 if int(screening["score"]) >= 35 else 1000000
            dec = {
                "status": "PROVISIONAL_BASELINE_READY",
                "score": int(screening["score"]),
                "current_coverage": 0,
                "suggested_coverage": suggested,
                "reason": (
                    "Provisional baseline unlocked from offline-verified laboratory observations. "
                    "Explore illustrative plans in Dynamic Decisions & InsuraFinance; independent laboratory verification may be required for binding insurer underwriting."
                ),
                "binding_offer": False,
                "is_provisional": True,
            }
        snapshot["comparison"] = {}
        snapshot["decision"] = dec

    return snapshot
