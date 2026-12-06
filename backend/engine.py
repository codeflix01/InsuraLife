"""InsuraLife demo decision logic. Illustrative, never clinical or insurer-authorized.

Preserves original teaching functions (risk_from_evidence, coverage_decision,
initial_recommendation, claim_triage) in explicitly labeled demo mode, while adding
configurable longitudinal review triggers (never automatic financial/coverage changes).
"""
from __future__ import annotations
from datetime import date, datetime
from math import ceil

DEMO_PRODUCTS = [
    {"name": "Care Basic", "sum_insured": 500000, "annual_premium": 8700},
    {"name": "Care Plus", "sum_insured": 1000000, "annual_premium": 14300},
    {"name": "Care Advance", "sum_insured": 1500000, "annual_premium": 20700},
    {"name": "Care Secure", "sum_insured": 2000000, "annual_premium": 26900},
    {"name": "Care Max", "sum_insured": 3000000, "annual_premium": 38900},
]


def risk_from_evidence(fields, previous=None):
    """A transparent teaching index (0-100), NOT diagnosis/probability/calibrated ML."""
    factors = []
    score = 10
    if previous:
        score = max(10, round(previous.get("score", 10) * 0.85))
        factors.append("Prior verified risk history retained with modest decay; not a medical forecast")

    def num(name):
        try:
            return float(fields.get(name) or 0)
        except (ValueError, TypeError):
            return 0

    if num("HBA1C") >= 6.5:
        score += 18
        factors.append("HbA1c elevated in supplied report")
    elif num("HBA1C") >= 5.7:
        score += 8
        factors.append("HbA1c above normal range in supplied report")
    if num("LDL") >= 160:
        score += 15
        factors.append("LDL elevated in supplied report")
    elif num("LDL") >= 130:
        score += 7
        factors.append("LDL moderately elevated in supplied report")
    if num("SBP") >= 140:
        score += 14
        factors.append("Systolic blood pressure elevated in supplied report")
    elif num("SBP") >= 130:
        score += 6
        factors.append("Systolic blood pressure above usual range")
    if fields.get("EVENT", "").upper() in {
        "CARDIAC_EVENT",
        "HEART_ATTACK",
        "ACUTE_MYOCARDIAL_INFARCTION",
    }:
        score += 48
        factors.append("New verified cardiac-event evidence triggers material reassessment")
    if not factors:
        factors.append("No configured high-severity findings in the verified sample report")
    score = min(score, 95)
    return {
        "score": score,
        "band": "High" if score >= 60 else "Moderate" if score >= 35 else "Lower",
        "factors": factors,
        "model_mode": "TEACHING_RULES_DEMO",
        "model_version": "teaching_rules_v1",
        "disclaimer": "Prototype teaching index; not a clinical risk probability, diagnosis, underwriting price, or actuarial model.",
    }


def preliminary_screening_insight(extracted_fields: list[dict], metadata: dict | None = None, age: int = 30) -> dict | None:
    """Compute a clearly labeled PROVISIONAL preliminary screening summary from open-world
    extracted laboratory results. NEVER written to the immutable verified `risks` table and
    NEVER treated as a verified underwriting baseline.
    """
    if not extracted_fields:
        return None
    by_code: dict[str, dict] = {}
    for ef in extracted_fields:
        code = ef.get("canonical_code")
        if code and code not in by_code:
            by_code[code] = ef

    def val_of(code: str) -> float | None:
        item = by_code.get(code)
        if not item:
            return None
        v = item.get("normalized_value")
        if v is None:
            v = item.get("numeric_value")
        try:
            return float(v) if v is not None else None
        except (TypeError, ValueError):
            return None

    score = 12
    factors: list[str] = []

    hba1c = val_of("HBA1C")
    if hba1c is not None:
        if hba1c >= 6.5:
            score += 18
            factors.append(f"HbA1c {hba1c}% is elevated (>=6.5% threshold)")
        elif hba1c >= 5.7:
            score += 8
            factors.append(f"HbA1c {hba1c}% is in borderline range (5.7-6.4%)")
        else:
            factors.append(f"HbA1c {hba1c}% within usual glycemic range")

    ldl = val_of("LDL")
    if ldl is not None:
        if ldl >= 160:
            score += 15
            factors.append(f"LDL cholesterol {ldl:g} mg/dL is elevated")
        elif ldl >= 130:
            score += 8
            factors.append(f"LDL cholesterol {ldl:g} mg/dL is moderately elevated")
        elif ldl > 100:
            score += 3
            factors.append(f"LDL cholesterol {ldl:g} mg/dL is slightly above optimal (<100)")

    fbs = val_of("GLUCOSE_FASTING")
    if fbs is not None:
        if fbs >= 126:
            score += 14
            factors.append(f"Fasting blood glucose {fbs:g} mg/dL is elevated")
        elif fbs >= 100:
            score += 6
            factors.append(f"Fasting blood glucose {fbs:g} mg/dL is borderline")

    sbp = val_of("SBP")
    if sbp is not None:
        if sbp >= 140:
            score += 14
            factors.append(f"Systolic BP {sbp:g} mmHg is elevated")
        elif sbp >= 130:
            score += 6
            factors.append(f"Systolic BP {sbp:g} mmHg is above usual range")

    creat = val_of("CREATININE")
    if creat is not None and creat > 1.3:
        score += 10
        factors.append(f"Serum creatinine {creat} mg/dL is above typical adult reference")

    hb = val_of("HB")
    if hb is not None and hb < 11.5:
        score += 8
        factors.append(f"Haemoglobin {hb} g/dL is below typical reference range")

    abnormal_other = [
        ef for ef in extracted_fields
        if ef.get("abnormal_flag") in {"HIGH", "LOW", "ABNORMAL_QUALITATIVE"}
        and ef.get("canonical_code") not in {"HBA1C", "LDL", "GLUCOSE_FASTING", "SBP", "CREATININE", "HB"}
    ]
    if abnormal_other:
        score += min(12, len(abnormal_other) * 3)
        names = ", ".join(ef.get("canonical_name", ef.get("canonical_code", "")) for ef in abnormal_other[:4])
        factors.append(f"{len(abnormal_other)} additional out-of-range observation(s): {names}")

    if not factors:
        factors.append(f"Reviewed {len(extracted_fields)} extracted observations with no major elevated screening markers.")

    score = min(90, score)
    return {
        "status": "PROVISIONAL_PRELIMINARY_SCREENING",
        "is_provisional": True,
        "verified_baseline_created": False,
        "score": score,
        "band": "High" if score >= 60 else "Moderate" if score >= 35 else "Lower",
        "observations_reviewed": len(extracted_fields),
        "factors": factors,
        "issuer_detected": (metadata or {}).get("detected_issuer_name") or "Laboratory not identified",
        "disclaimer": (
            "PROVISIONAL PRELIMINARY INSIGHT ONLY — derived from an uploaded report whose issuer verification is pending. "
            "Not a verified insurance baseline, not a medical diagnosis, and not an actuarial underwriting score."
        ),
    }


def evaluate_longitudinal_triggers(risk_history: list[dict]) -> dict:
    """Configurable 6-month deterioration / 12-month improvement review triggers ONLY.
    Never alters cover or premium automatically.
    """
    if len(risk_history) < 2:
        return {"trigger": "NONE", "note": "Need baseline plus at least one verified follow-up assessment."}
    baseline = risk_history[0]
    latest = risk_history[-1]
    delta = int(latest["score"]) - int(baseline["score"])
    try:
        t0 = datetime.fromisoformat(baseline["created_at"])
        t1 = datetime.fromisoformat(latest["created_at"])
        months = max(0.0, (t1 - t0).days / 30.4375)
    except Exception:
        months = 0.0

    if delta >= 20:
        return {
            "trigger": "DETERIORATION_REVIEW_RECOMMENDED",
            "baseline_score": baseline["score"],
            "current_score": latest["score"],
            "delta_from_original_baseline": delta,
            "months_elapsed": round(months, 1),
            "note": "Material deterioration versus immutable original baseline (6-month deterioration trigger threshold met). Advisory review only; zero automatic cover or premium change.",
        }
    if delta <= -15 and months >= 12.0:
        return {
            "trigger": "IMPROVEMENT_REVIEW_ELIGIBLE",
            "baseline_score": baseline["score"],
            "current_score": latest["score"],
            "delta_from_original_baseline": delta,
            "months_elapsed": round(months, 1),
            "note": "Sustained 12-month improvement trigger met. Eligible for optional renewal review; no automatic premium adjustment.",
        }
    return {
        "trigger": "MONITORING",
        "baseline_score": baseline["score"],
        "current_score": latest["score"],
        "delta_from_original_baseline": delta,
        "months_elapsed": round(months, 1),
        "note": "Longitudinal monitoring active against immutable original baseline.",
    }


def coverage_decision(previous_score, current_score, policy, as_of=None):
    as_of = as_of or date.today()
    change = max(0, current_score - previous_score)
    band = 10 if change >= 30 else 8 if change >= 15 else 5
    current = int(policy["sum_insured"])
    tentative = ceil(current * (1 + band / 100))
    risk_gap = 500000 if change >= 30 else 250000 if change >= 15 else 0
    desired = max(tentative, current + risk_gap) if change > 10 else current
    available = next((p for p in DEMO_PRODUCTS if p["sum_insured"] >= desired), None)
    target = available["sum_insured"] if available else current
    renewal = date.fromisoformat(policy["ends_on"])
    if change <= 10:
        status, why = (
            "MAINTAIN",
            "No sufficiently material change detected for a new coverage proposal.",
        )
    elif target <= current:
        status, why = (
            "EXCEPTION",
            "No supported higher-coverage product available in the demonstration catalogue.",
        )
    elif as_of < renewal:
        status, why = (
            "SCHEDULE_FOR_RENEWAL",
            "A review may be useful, but this demo product allows enhancements at renewal only. Existing cover is unchanged.",
        )
    else:
        status, why = (
            "UNDERWRITING_REQUIRED",
            "The extra sum insured requires product-specific underwriting; never automatically bind enhanced cover.",
        )
    return {
        "status": status,
        "coverage_uplift_band": band,
        "uplift_meaning": "InsuraLife configured advisory tier; not an IRDAI percentage, premium loading or pricing rule",
        "current_coverage": current,
        "suggested_coverage": target,
        "recommended_product": available["name"] if available and target > current else policy["product_name"],
        "illustrative_annual_premium": available["annual_premium"] if available and target > current else None,
        "eligible_date": renewal.isoformat() if status == "SCHEDULE_FOR_RENEWAL" else None,
        "reason": why,
        "risk_delta": current_score - previous_score,
        "conditions": [
            "Customer must request/consent to enhancement",
            "Insurer-authorized underwriting of increased portion",
            "Waiting periods on additional cover may apply",
            "Current or past claims are never retrospectively increased",
            "Individual claims do not trigger claim-based renewal loading",
        ],
        "binding_offer": False,
    }


def initial_recommendation(score, policy):
    existing = int(policy["sum_insured"])
    return {
        "status": "BASELINE_ESTABLISHED",
        "score": score,
        "current_coverage": existing,
        "suggested_coverage": existing,
        "reason": "Verified baseline established. Existing demonstration policy remains active; no age-only automatic price change.",
        "binding_offer": False,
    }


def claim_triage(verification_status, doc_fields, policy, amount, today=None, expected_patient="DEMO-24"):
    """Pre-authorization workflow ONLY. Never final denial or settlement."""
    reasons = []
    if verification_status != "SOURCE_VERIFIED":
        return {
            "status": "EVIDENCE_FOLLOW_UP",
            "reasons": [
                "Issuer/source evidence not confirmed; request accessible source verification or additional evidence. Do not reject solely for missing documents."
            ],
            "claim_paid": False,
        }
    if expected_patient and doc_fields.get("PATIENT_ID") != expected_patient:
        return {
            "status": "EXCEPTION_REVIEW",
            "reasons": ["Patient identifier conflicts with the policy record."],
            "claim_paid": False,
        }
    try:
        event_date = date.fromisoformat(doc_fields.get("ISSUED_AT", ""))
        if not date.fromisoformat(policy["starts_on"]) <= event_date <= date.fromisoformat(policy["ends_on"]):
            reasons.append("The event date is outside the current policy term; examine continuity and policy documents.")
    except ValueError:
        reasons.append("Insufficient date evidence for coverage assessment.")
    if amount <= 0:
        reasons.append("A positive claimed amount is required.")
    if amount > policy["sum_insured"]:
        reasons.append("Claim exceeds shown sum insured; consider limits, sublimits and other applicable rules.")
    if doc_fields.get("EVENT", "").upper() in {
        "HEART_ATTACK",
        "CARDIAC_EVENT",
        "ACUTE_MYOCARDIAL_INFARCTION",
    }:
        reasons.append(
            "Cardiac event requires applicable waiting-period, pre-existing-condition, medical necessity and policy terms checks; no automatic denial."
        )
    status = "EXCEPTION_REVIEW" if reasons else "AUTO_CHECKS_PASSED"
    if not reasons:
        reasons = [
            "Source and basic policy/date/amount checks passed. Final authorization and payment remain insurer/hospital responsibilities."
        ]
    return {"status": status, "reasons": reasons, "claim_paid": False}
