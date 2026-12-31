"""India-Specific Policy-Aware AI Claim Eligibility, Rejection-Risk & Expense Review Engine.

Evaluates extracted hospital claim evidence against:
  - Customer's resolved coverage (verified or customer-reported imported policy)
  - Versioned Indian insurer product wording & CIS catalog (`backend/data/insurer_products.json`)
  - IRDAI Health Insurance standard waiting-period & exclusion rules (Excl01-Excl18)

Strict safety & honesty invariants:
  1. Never invent missing policy clauses, riders, sublimits, or payouts.
  2. Never mark a claim approved, denied, or settled on behalf of an insurer (`claim_paid=False`).
  3. Never treat a customer-uploaded or fictional test PDF as insurer-authenticated coverage.
  4. Never assume every emergency is an accident; require documented accident causation for 30-day wait exception.
  5. Never treat the 36-month PED waiting period as applicable unless relevant clinical/history evidence supports it.
  6. Never assume 100% insurer payout simply because bill total < Sum Insured.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
import io
import json
from pathlib import Path
import re
from typing import Any

CATALOG_PATH = Path(__file__).resolve().parent / "data" / "insurer_products.json"

# Exact 5 customer-facing preliminary screening outcomes required
OUTCOME_NO_ISSUES = "NO MATERIAL ISSUES IDENTIFIED"
OUTCOME_NEEDS_DOCS = "NEEDS MORE DOCUMENTS"
OUTCOME_COVERAGE_ISSUE = "POTENTIAL COVERAGE ISSUE"
OUTCOME_EXCLUSION_CONFLICT = "POSSIBLE EXCLUSION / WAITING-PERIOD CONFLICT"
OUTCOME_INSUFFICIENT_POLICY = "INSUFFICIENT POLICY INFORMATION"


# ---------------------------------------------------------------------------
# Date parsing helpers (handles ISO, DD Mon YYYY, DD-MM-YYYY, DD/MM/YYYY)
# ---------------------------------------------------------------------------

_MONTH_MAP = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}


def parse_flexible_date(raw: str | None) -> date | None:
    if not raw or not isinstance(raw, str):
        return None
    s = raw.strip()
    if not s:
        return None
    # Strip trailing time like ", 09:20"
    s = re.split(r"[,T\s]+\d{1,2}:\d{2}", s)[0].strip()
    m_iso = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})$", s)
    if m_iso:
        try:
            return date(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))
        except ValueError:
            return None
    m_dmy_text = re.match(r"^(\d{1,2})[\s./-]+([A-Za-z]{3,9})[\s./-]+(\d{2,4})$", s)
    if m_dmy_text:
        d_i = int(m_dmy_text.group(1))
        mon = _MONTH_MAP.get(m_dmy_text.group(2)[:3].lower())
        y_i = int(m_dmy_text.group(3))
        if y_i < 100:
            y_i += 2000
        if mon:
            try:
                return date(y_i, mon, d_i)
            except ValueError:
                return None
    m_dmy_num = re.match(r"^(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})$", s)
    if m_dmy_num:
        a, b, y_i = int(m_dmy_num.group(1)), int(m_dmy_num.group(2)), int(m_dmy_num.group(3))
        if y_i < 100:
            y_i += 2000
        # Indian standard DD-MM-YYYY
        try:
            return date(y_i, b, a)
        except ValueError:
            try:
                return date(y_i, a, b)
            except ValueError:
                return None
    return None


# ---------------------------------------------------------------------------
# Versioned Indian Insurer Catalog Lookup (never invents clauses)
# ---------------------------------------------------------------------------

def _load_insurer_catalog() -> list[dict[str, Any]]:
    try:
        data = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
        return data.get("products") or []
    except Exception:
        return []


def match_catalog_product(policy: dict[str, Any] | None) -> dict[str, Any] | None:
    """Strictly match a catalog reference product ONLY by exact UIN OR matching BOTH insurer AND specific plan name.

    Never uses loose insurer-only keyword matching to assert unconfirmed clauses/waiting periods from a different product.
    """
    if not policy:
        return None
    products = _load_insurer_catalog()
    uin = (policy.get("uin") or "").strip().upper()
    insurer = (policy.get("insurer_name") or "").lower()
    plan = (policy.get("plan_name") or policy.get("product_name") or "").lower()
    combined = f"{insurer} {plan}".strip()

    if uin:
        for p in products:
            if (p.get("uin") or "").upper() == uin:
                return p

    if not insurer.strip() or not plan.strip():
        return None

    stop_ins = {"health", "insurance", "general", "allied", "limited", "india", "company", "co", "ltd"}
    stop_plan = {"health", "insurance", "policy", "plan", "base", "plus", "max", "vip", "individual", "family", "floater", "care"}
    best: tuple[int, dict[str, Any]] | None = None
    for p in products:
        p_ins = (p.get("insurer") or "").lower()
        p_name = (p.get("product_name") or "").lower()
        p_var = (p.get("variant") or "").lower()
        ins_tokens = [t for t in re.findall(r"[a-z]{3,}", p_ins) if t not in stop_ins]
        name_tokens = [t for t in re.findall(r"[a-z0-9]{2,}", f"{p_name} {p_var}") if t not in stop_plan]
        ins_matched = bool(ins_tokens) and all(t in combined for t in ins_tokens[:2])
        plan_hits = sum(1 for t in name_tokens if t in plan)
        var_exact = bool(p_var and p_var in plan)
        # Require BOTH insurer match AND explicit plan/product name match (no approximate insurer-only guesses!)
        if ins_matched and (plan_hits >= 1 or var_exact):
            score = 4 + plan_hits * 2 + (3 if var_exact else 0)
            if best is None or score > best[0]:
                best = (score, p)
    return best[1] if best else None


# ---------------------------------------------------------------------------
# Clinical Signal Detectors (Waiting Periods, Exclusions, Accident vs Illness)
# ---------------------------------------------------------------------------

_ACCIDENT_EXPLICIT_RE = re.compile(
    r"\b("
    r"accidental\s+(?:injury|fall|trauma|fracture|burn|laceration|wound|impact|collision)|"
    r"road\s+traffic\s+accident|\brta\b|motor\s+vehicle\s+accident|"
    r"fall\s+(?:from|with|leading\s+to)|trauma(?:tic)?\s+(?:injury|fracture)|"
    r"hit\s+by|blunt\s+trauma|penetrating\s+injury|sports\s+injury|"
    r"fracture\s+(?:of|secondary\s+to|following\s+(?:a\s+)?(?:fall|accident|trauma))"
    r")\b",
    re.I,
)

_EMERGENCY_RE = re.compile(r"\b(emergency|urgent|acute\s+admission|casualty|er\s+admission)\b", re.I)

_NON_ACCIDENT_ILLNESS_RE = re.compile(
    r"\b("
    r"viral\s+(?:fever|pneumonia|infection)|dengue|malaria|typhoid|pneumonia|"
    r"appendicitis|gastroenteritis|urinary\s+tract\s+infection|\buti\b|sepsis|"
    r"bronchitis|asthma\s+exacerbation|cholangitis|cholecystitis|pancreatitis|"
    r"myocardial\s+infarction|angina|stroke|cerebrovascular|cellulitis|abscess|"
    r"jaundice|hepatitis|covid|influenza|migraine|vertigo|gastritis"
    r")\b",
    re.I,
)

_PED_EVIDENCE_RE = re.compile(
    r"\b("
    r"pre[\s-]*existing(?:\s+(?:disease|condition|illness))?|"
    r"known\s+case\s+of|\bk/c/o\b|\bkco\b|"
    r"history\s+of\s+(?:[a-z\s]{2,40})\s+(?:since|for\s+\d+\s*(?:year|yr|month))|"
    r"long[\s-]*standing\s+(?:diabetes|hypertension|asthma|cad|ckd|thyroid|arthritis)|"
    r"chronic\s+(?:kidney\s+disease|liver\s+disease|obstructive|heart\s+failure|diabetes|hypertension|renal|cardiac|coronary)|"
    r"uncontrolled\s+(?:type\s*2\s*)?diabetes|long[\s-]*term\s+(?:insulin|antihypertensive|metformin)|"
    r"prior\s+(?:cardiac|bypass|cabg|angioplasty|stent|surgery\s+for\s+same)"
    r")\b",
    re.I,
)

_SPECIFIC_24M_AILMENTS: list[tuple[str, re.Pattern[str]]] = [
    ("Cataract", re.compile(r"\bcataract\b", re.I)),
    ("Hernia / Hydrocele", re.compile(r"\b(hernia|hydrocele)\b", re.I)),
    ("Piles / Fissure / Fistula", re.compile(r"\b(piles|hemorrhoids?|haemorrhoids?|anal\s+fissure|fistula)\b", re.I)),
    ("Sinusitis / Deviated Nasal Septum", re.compile(r"\b(sinusitis|septoplasty|deviated\s+nasal\s+septum|\bdns\b)\b", re.I)),
    ("Gallstones / Cholelithiasis", re.compile(r"\b(gall\s*stones?|cholelithiasis|cholecystectomy)\b", re.I)),
    ("Kidney / Urinary Stones", re.compile(r"\b(kidney\s+stones?|renal\s+calcul(?:us|i)|urolithiasis|nephrolithiasis|ureteric\s+stone)\b", re.I)),
    ("Hysterectomy / Uterine Fibroids", re.compile(r"\b(hysterectomy|uterine\s+fibroids?|myomectomy)\b", re.I)),
    ("Joint Replacement (Non-Accidental)", re.compile(r"\b(joint\s+replacement|knee\s+replacement|hip\s+replacement|arthroplasty|osteoarthritis)\b", re.I)),
    ("Benign Prostatic Hypertrophy (BPH)", re.compile(r"\b(benign\s+prostatic|\bbph\b|\bturp\b)\b", re.I)),
    ("Varicose Veins", re.compile(r"\bvaricose\s+veins?\b", re.I)),
    ("Tonsillectomy / Adenoidectomy", re.compile(r"\b(tonsillectomy|adenoidectomy|chronic\s+tonsillitis)\b", re.I)),
]

_PERMANENT_EXCLUSIONS: list[tuple[str, str, re.Pattern[str]]] = [
    (
        "Cosmetic / Aesthetic Procedure",
        "IRDAI Standard Exclusion Excl08 (Cosmetic or Plastic Surgery — non-reconstructive)",
        re.compile(r"\b(cosmetic\s+(?:surgery|procedure|rhinoplasty|liposuction)|aesthetic\s+(?:surgery|procedure)|liposuction|hair\s+transplant|botox|elective\s+rhinoplasty|breast\s+augmentation)\b", re.I),
    ),
    (
        "Obesity / Weight-Control Treatment",
        "IRDAI Standard Exclusion Excl06 (Obesity / Weight Control)",
        re.compile(r"\b(weight[\s-]*loss\s+surgery|elective\s+bariatric|cosmetic\s+slimming)\b", re.I),
    ),
    (
        "Infertility / Sterility / IVF",
        "IRDAI Standard Exclusion Excl17 (Sterility and Infertility)",
        re.compile(r"\b(infertility\s+treatment|\bivf\b|in[\s-]*vitro\s+fertilization|assisted\s+reproduction|egg\s+freezing)\b", re.I),
    ),
    (
        "Unproven / Experimental Treatment",
        "IRDAI Standard Exclusion Excl16 (Unproven Treatments)",
        re.compile(r"\b(unproven\s+treatment|experimental\s+(?:therapy|procedure|drug)|investigational\s+stem\s+cell)\b", re.I),
    ),
    (
        "Alcohol / Substance Abuse",
        "IRDAI Standard Exclusion Excl12 (Treatment for Alcoholism, Drug or Substance Abuse)",
        re.compile(r"\b(alcohol(?:ic|ism)?\s+(?:intoxication|dependence|rehab|withdrawal)|drug\s+abuse|substance\s+abuse|narcotic\s+overdose)\b", re.I),
    ),
    (
        "Self-Inflicted Injury",
        "IRDAI Standard Exclusion (Intentional Self-Injury)",
        re.compile(r"\b(self[\s-]*inflicted\s+injury|intentional\s+self[\s-]*harm|suicide\s+attempt)\b", re.I),
    ),
    (
        "Routine Dental (Non-Accidental)",
        "Standard Policy Exclusion (Dental treatment unless necessitated by accident)",
        re.compile(r"\b(routine\s+dental|root\s+canal|dental\s+implant|scaling\s+and\s+polishing|orthodontic\s+braces)\b", re.I),
    ),
    (
        "Diagnostic / Investigation-Only Admission",
        "IRDAI Standard Exclusion Excl04 (Investigation & Evaluation without active inpatient treatment)",
        re.compile(r"\b(admission\s+for\s+investigation\s+only|diagnostic[\s-]*only\s+admission|routine\s+health\s+checkup\s+admission)\b", re.I),
    ),
]


# ---------------------------------------------------------------------------
# Itemized Expense Classifier & Calculator (Honest, Zero-Fabrication)
# ---------------------------------------------------------------------------

def _classify_expense_item(
    item_label: str,
    amount: float,
    *,
    is_duplicate: bool,
    policy_usable: bool,
    confirmed_excluded: bool,
    catalog_product: dict[str, Any] | None,
    policy: dict[str, Any] | None,
    hospital_days: int | None,
) -> dict[str, Any]:
    low = item_label.lower()
    if is_duplicate:
        return {
            "item": item_label,
            "amount": amount,
            "category": "DUPLICATE_CHARGE",
            "status": "POTENTIALLY_EXCLUDED",
            "admissible_estimate": 0.0,
            "excluded_estimate": amount,
            "unknown_amount": 0.0,
            "note": "Duplicate line item matching an identical charge on the bill — insurers disallow duplicate billing; ask hospital billing desk to correct.",
        }
    if confirmed_excluded:
        return {
            "item": item_label,
            "amount": amount,
            "category": "EXCLUDED_CLAIM",
            "status": "POTENTIALLY_EXCLUDED",
            "admissible_estimate": 0.0,
            "excluded_estimate": amount,
            "unknown_amount": 0.0,
            "note": "Potentially inadmissible because a waiting-period or policy exclusion conflict was detected for this hospitalization.",
        }
    if not policy_usable:
        return {
            "item": item_label,
            "amount": amount,
            "category": "UNASSESSED_NO_ACTIVE_POLICY",
            "status": "UNKNOWN_POLICY_CONFIRMATION",
            "admissible_estimate": 0.0,
            "excluded_estimate": 0.0,
            "unknown_amount": amount,
            "note": "Cannot determine admissibility without an active confirmed policy schedule covering the hospitalization date.",
        }

    # Explicitly non-payable administrative / non-medical items (IRDAI List I)
    if re.search(r"\b(registration|admission\s+kit|documentation|administrative|attendant\s+(?:food|charges)|dietary|toiletries|non[\s-]*medical|luxury\s+tax|telephone|tv\s+charges|surcharge)\b", low):
        return {
            "item": item_label,
            "amount": amount,
            "category": "NON_PAYABLE_ADMIN",
            "status": "POTENTIALLY_EXCLUDED",
            "admissible_estimate": 0.0,
            "excluded_estimate": amount,
            "unknown_amount": 0.0,
            "note": "Standard IRDAI non-medical/administrative items are usually excluded unless specifically waived by a consumables add-on.",
        }

    # Pure consumables / medical supplies
    if re.search(r"\b(consumables?|disposables?|medical\s+supplies|gloves|syringes|ppe\s+kit)\b", low) and not re.search(r"\b(medicine|pharmacy|drug|implant)\b", low):
        return {
            "item": item_label,
            "amount": amount,
            "category": "CONSUMABLES",
            "status": "UNKNOWN_POLICY_CONFIRMATION",
            "admissible_estimate": 0.0,
            "excluded_estimate": 0.0,
            "unknown_amount": amount,
            "note": "Non-medical consumables (IRDAI List I) are commonly deducted unless your issued schedule includes a consumables rider (e.g., Claim Protect).",
        }

    # Bundled medicines + surgical consumables
    if re.search(r"\b(consumables?|disposables?|supplies)\b", low) and re.search(r"\b(medicine|pharmacy|drug|surgical)\b", low):
        rider_hint = ""
        if catalog_product and "claim protect" in (catalog_product.get("day_care") or "").lower():
            rider_hint = f" ({catalog_product.get('product_name')} references Claim Protect, but your issued policy schedule & itemized pharmacy breakup are required to confirm)."
        return {
            "item": item_label,
            "amount": amount,
            "category": "MEDICINES_AND_CONSUMABLES",
            "status": "UNKNOWN_POLICY_CONFIRMATION",
            "admissible_estimate": 0.0,
            "excluded_estimate": 0.0,
            "unknown_amount": amount,
            "note": f"Bundled medicines & surgical consumables: inpatient medicines are typically admissible, while non-medical consumables may be deducted without an itemized pharmacy split or verified consumables cover{rider_hint}",
        }

    # Ambulance charges — typically subject to a per-hospitalization sublimit
    if re.search(r"\bambulance\b", low):
        return {
            "item": item_label,
            "amount": amount,
            "category": "AMBULANCE_SUBLIMIT",
            "status": "UNKNOWN_POLICY_CONFIRMATION",
            "admissible_estimate": 0.0,
            "excluded_estimate": 0.0,
            "unknown_amount": amount,
            "note": "Road ambulance expenses are covered up to the exact per-hospitalization sublimit stated in your issued policy schedule (often ₹2,000–₹5,000 or actuals per variant). Amount admissible cannot be confirmed without issued wording.",
        }

    # Physiotherapy / rehabilitation / follow-up
    if re.search(r"\b(physiotherapy|rehab|follow[\s-]*up)\b", low):
        return {
            "item": item_label,
            "amount": amount,
            "category": "PHYSIOTHERAPY_FOLLOWUP",
            "status": "UNKNOWN_POLICY_CONFIRMATION",
            "admissible_estimate": 0.0,
            "excluded_estimate": 0.0,
            "unknown_amount": amount,
            "note": "Physiotherapy and follow-up charges are generally evaluated under inpatient or post-hospitalization benefits when backed by the treating orthopedic doctor's written prescription.",
        }

    # Room & Nursing — check room-rent cap if known!
    if re.search(r"\b(room|nursing|bed|ward|icu)\b", low):
        cap_pct = catalog_product.get("room_rent_cap_pct") if catalog_product else None
        si = int((policy or {}).get("sum_insured") or 0)
        days_m = re.search(r"\((\d+)\s*days?\)", low)
        days = int(days_m.group(1)) if days_m else (hospital_days or 1)
        per_day = amount / max(1, days)
        if cap_pct and si > 0:
            allowed_per_day = (si * float(cap_pct) / 100.0)
            if per_day > allowed_per_day:
                est_adm = round(allowed_per_day * max(1, days), 2)
                est_exc = round(max(0.0, amount - est_adm), 2)
                return {
                    "item": item_label,
                    "amount": amount,
                    "category": "ROOM_RENT_CAP_EXCEEDED",
                    "status": "PARTIAL_SUBLIMIT",
                    "admissible_estimate": est_adm,
                    "excluded_estimate": est_exc,
                    "unknown_amount": 0.0,
                    "note": f"Billed room rent (~₹{int(round(per_day)):,}/day) exceeds the {cap_pct}% Sum Insured cap (₹{int(round(allowed_per_day)):,}/day) — may trigger proportionate deductions on associate charges.",
                }
        room_rule = (catalog_product.get("room_rent_limit") if catalog_product else None) or "Verify room-category eligibility on issued policy schedule"
        return {
            "item": item_label,
            "amount": amount,
            "category": "ROOM_AND_NURSING",
            "status": "POTENTIALLY_ADMISSIBLE",
            "admissible_estimate": amount,
            "excluded_estimate": 0.0,
            "unknown_amount": 0.0,
            "note": f"Inpatient room & nursing ({days} day(s), ~₹{int(round(per_day)):,}/day). Reference policy rule: {room_rule}.",
        }

    # Core inpatient clinical items (OT, surgeon, anesthesia, emergency assessment, imaging, lab, medicines)
    if re.search(
        r"\b(operating\s*theatre|\bot\b|surgeons?|doctors?|consult\w*|anaesth\w*|anesth\w*|imaging|radiology|"
        r"x[\s-]*rays?|scans?|mri|ct\b|patholog\w*|lab(?:oratory)?|investigations?|diagnostics?|"
        r"emergency\s+admission|medicines?|pharmacy|blood|oxygen|implants?|procedures?|surgery|surgical)\b",
        low,
    ):
        return {
            "item": item_label,
            "amount": amount,
            "category": "CORE_INPATIENT_CLINICAL",
            "status": "POTENTIALLY_ADMISSIBLE",
            "admissible_estimate": amount,
            "excluded_estimate": 0.0,
            "unknown_amount": 0.0,
            "note": "Core inpatient medical/surgical expense — typically admissible under inpatient hospitalization cover when supported by clinical records, prescriptions, and reports.",
        }

    return {
        "item": item_label,
        "amount": amount,
        "category": "OTHER_ITEM",
        "status": "UNKNOWN_POLICY_CONFIRMATION",
        "admissible_estimate": 0.0,
        "excluded_estimate": 0.0,
        "unknown_amount": amount,
        "note": "Expense category requires verification against your issued policy wording and itemized hospital breakup.",
    }


def build_expense_review(
    *,
    pkt: dict[str, Any],
    claimed_amount: int,
    policy: dict[str, Any] | None,
    remaining_sum_insured: int | None,
    catalog_product: dict[str, Any] | None,
    policy_usable: bool,
    confirmed_excluded: bool,
    hospital_days: int | None,
) -> dict[str, Any]:
    total_bill = float(pkt.get("documented_bill_total") or 0.0)
    advance_paid = float(pkt.get("advance_paid") or 0.0)
    outstanding_balance = float(
        pkt.get("outstanding_balance")
        if pkt.get("outstanding_balance") is not None
        else max(0.0, total_bill - advance_paid)
    )
    itemized = pkt.get("itemized_charges") or []
    dup_keys = {(d["item"].strip().lower(), round(float(d["amount"]), 2)) for d in (pkt.get("duplicate_line_items") or [])}

    seen_counts: dict[tuple[str, float], int] = {}
    breakdown: list[dict[str, Any]] = []
    pot_adm = 0.0
    pot_exc = 0.0
    unknown_amt = 0.0
    sublimits: list[dict[str, Any]] = []

    for row in itemized:
        lbl = str(row.get("item") or "Charge")
        amt = float(row.get("amount") or 0.0)
        key = (lbl.strip().lower(), round(amt, 2))
        seen_counts[key] = seen_counts.get(key, 0) + 1
        is_dup = key in dup_keys and seen_counts[key] > 1

        cls = _classify_expense_item(
            lbl,
            amt,
            is_duplicate=is_dup,
            policy_usable=policy_usable,
            confirmed_excluded=confirmed_excluded,
            catalog_product=catalog_product,
            policy=policy,
            hospital_days=hospital_days,
        )
        breakdown.append(cls)
        pot_adm += cls["admissible_estimate"]
        pot_exc += cls["excluded_estimate"]
        unknown_amt += cls["unknown_amount"]

        if cls["category"] in {"AMBULANCE_SUBLIMIT", "ROOM_RENT_CAP_EXCEEDED", "CONSUMABLES", "MEDICINES_AND_CONSUMABLES"}:
            sublimits.append({
                "item": lbl,
                "billed_amount": amt,
                "category": cls["category"],
                "rule": cls["note"],
            })

    # If no itemized lines were extracted, keep total in unknown/excluded honestly
    if not itemized and total_bill > 0:
        if confirmed_excluded:
            pot_exc = total_bill
        else:
            unknown_amt = total_bill

    # Deductible, co-pay & remaining Sum Insured calculations (ONLY when policy evidence exists!)
    deductible: int | None = None
    copay_pct: int | None = None
    copay_est_min: float | None = None
    copay_est_max: float | None = None
    excess_over_si: float | None = None
    oop_min: float | None = None
    oop_max: float | None = None
    insurer_share_min: float | None = None
    insurer_share_max: float | None = None

    if policy_usable and policy:
        deductible = int(policy.get("deductible") or 0)
        copay_pct = int(policy.get("copay_pct") or 0)
        rem_si = int(remaining_sum_insured if remaining_sum_insured is not None else (policy.get("sum_insured") or 0))

        # Best-case admissible (if unknown items are approved) vs conservative admissible (only clearly admissible items)
        gross_best = max(0.0, pot_adm + unknown_amt)
        gross_conservative = max(0.0, pot_adm)

        after_ded_best = max(0.0, gross_best - deductible)
        after_ded_cons = max(0.0, gross_conservative - deductible)

        copay_best = round(after_ded_best * (copay_pct / 100.0), 2)
        copay_cons = round(after_ded_cons * (copay_pct / 100.0), 2)

        capped_best = min(float(rem_si), max(0.0, after_ded_best - copay_best))
        capped_cons = min(float(rem_si), max(0.0, after_ded_cons - copay_cons))

        base_total = total_bill if total_bill > 0 else float(claimed_amount)
        excess_over_si = round(max(0.0, float(claimed_amount) - float(rem_si)), 2)

        copay_est_min = copay_cons
        copay_est_max = copay_best
        insurer_share_max = round(capped_best, 2)
        insurer_share_min = round(capped_cons, 2)
        oop_min = round(max(0.0, base_total - capped_best), 2)
        oop_max = round(max(0.0, base_total - capped_cons), 2)

        if confirmed_excluded:
            insurer_share_min = 0.0
            insurer_share_max = 0.0
            oop_min = base_total
            oop_max = base_total
            calculation_note = (
                "Because a policy exclusion or waiting-period conflict was detected, the insurer could disallow the full claim "
                f"(up to ₹{int(round(base_total)):,} out of pocket) unless valid exception/continuity evidence overrides it."
            )
        elif unknown_amt > 0:
            calculation_note = (
                f"Even though the bill (₹{int(round(base_total)):,}) is {'within' if excess_over_si == 0 else 'above'} your declared remaining Sum Insured (₹{rem_si:,}), "
                f"full payout is NEVER guaranteed: ₹{int(round(pot_adm)):,} consists of core inpatient charges, while ₹{int(round(unknown_amt)):,} "
                f"depends on policy schedule verification (bundled consumables, ambulance sublimit, physiotherapy linkage). "
                f"Estimated out-of-pocket exposure ranges from ₹{int(round(oop_min)):,} to ₹{int(round(oop_max)):,} depending on insurer adjudication."
            )
        else:
            calculation_note = (
                f"Based on declared policy terms (remaining Sum Insured ₹{rem_si:,}, deductible ₹{deductible:,}, co-pay {copay_pct}%), "
                f"potentially admissible charges total ₹{int(round(pot_adm)):,} with estimated customer out-of-pocket of ₹{int(round(oop_min)):,}. "
                "Final admissibility remains subject to issued policy wording and TPA adjudication."
            )
    else:
        calculation_note = (
            "Numerical insurer share and out-of-pocket estimates cannot be calculated because no active, confirmed policy "
            "covers this hospitalization date. Confirm an active policy schedule to unlock expense-to-policy calculations."
        )

    return {
        "total_hospital_bill": round(total_bill, 2),
        "advance_paid": round(advance_paid, 2),
        "outstanding_balance": round(outstanding_balance, 2),
        "claimed_amount": int(claimed_amount),
        "potentially_admissible_charges": round(pot_adm, 2) if policy_usable else None,
        "potentially_excluded_charges": round(pot_exc, 2),
        "unknown_amounts_requiring_policy_confirmation": round(unknown_amt, 2),
        "deductible": deductible,
        "copay_pct": copay_pct,
        "estimated_copay_min": copay_est_min,
        "estimated_copay_max": copay_est_max,
        "applicable_sublimits": sublimits,
        "excess_over_sum_insured": excess_over_si,
        "estimated_insurer_share_min": insurer_share_min,
        "estimated_insurer_share_max": insurer_share_max,
        "possible_customer_oop_min": oop_min,
        "possible_customer_oop_max": oop_max,
        "itemized_breakdown": breakdown,
        "calculation_note": calculation_note,
    }


# ---------------------------------------------------------------------------
# Main Policy-Aware Claims Pre-Check Engine (16 Rule Areas)
# ---------------------------------------------------------------------------

def evaluate_claim_precheck(
    *,
    pkt: dict[str, Any],
    filename: str,
    claim_type: str,
    claimed_amount: int,
    cov: dict[str, Any],
    user: dict[str, Any],
    prior_claims_total_in_year: int = 0,
    as_of: date | None = None,
) -> dict[str, Any]:
    """Run full 16-point India health-insurance claim eligibility & rejection-risk screening."""
    today = as_of or date.today()
    cov_status = cov.get("coverage_status") or "NO_POLICY"
    policy = cov.get("effective_policy")
    latest_pol = cov.get("latest_policy_record") or policy
    catalog_product = match_catalog_product(latest_pol)

    is_sample_doc = bool(pkt.get("is_sample_test_document"))
    is_sample_pol = bool(latest_pol and latest_pol.get("is_sample_test_document"))
    is_customer_reported = bool(latest_pol and latest_pol.get("is_customer_reported"))
    issuer_authenticated = bool(cov.get("issuer_authenticated"))

    # Combine documented clinical text cleanly for rule matching
    diag_txt = str(pkt.get("diagnosis_summary") or "")
    adm_type_txt = str(pkt.get("admission_type") or "")
    narrative_txt = str(pkt.get("clinical_narrative") or "")
    clinical_blob = "\n".join(x for x in (diag_txt, adm_type_txt, narrative_txt) if x and x != "Not detected")

    adm_date = parse_flexible_date(pkt.get("admission_date"))
    dis_date = parse_flexible_date(pkt.get("discharge_date"))
    pol_start = parse_flexible_date((latest_pol or {}).get("starts_on"))
    pol_end = parse_flexible_date((latest_pol or {}).get("ends_on"))

    hospital_days: int | None = pkt.get("hospital_days_billed")
    if hospital_days is None and adm_date and dis_date and dis_date >= adm_date:
        hospital_days = max(1, (dis_date - adm_date).days)

    checks_passed: list[dict[str, str]] = []
    concerns: list[dict[str, Any]] = []
    missing_documents: list[dict[str, str]] = []
    relevant_clauses: list[dict[str, str]] = []
    suggested_actions: list[str] = []

    def add_concern(
        *,
        cid: str,
        title: str,
        severity: str,
        certainty: str,
        category: str,
        evidence: str,
        policy_clause: str,
        explanation: str,
        next_step: str,
    ) -> None:
        concerns.append({
            "id": cid,
            "title": title,
            "severity": severity,
            "status": certainty,  # "CONFIRMED" | "UNCERTAIN"
            "category": category,
            "evidence": evidence,
            "policy_clause": policy_clause,
            "explanation": explanation,
            "next_step": next_step,
        })

    def add_clause(ref: str, title: str, source: str, summary: str, applicability: str) -> None:
        if not any(c["clause_ref"] == ref for c in relevant_clauses):
            relevant_clauses.append({
                "clause_ref": ref,
                "title": title,
                "source": source,
                "summary": summary,
                "applicability": applicability,
            })

    # 0. Fictional / Sample Test Document Flag (always transparent!)
    if is_sample_doc or is_sample_pol:
        add_concern(
            cid="SAMPLE_TEST_DOCUMENT",
            title="Fictional / Sample Test Evidence Detected",
            severity="MEDIUM",
            certainty="CONFIRMED",
            category="AUTHENTICITY_PROVENANCE",
            evidence=(
                "Uploaded claim PDF and/or policy PDF contains explicit sample/test-only disclaimers "
                f"('{pkt.get('hospital_name')}', policy '{(latest_pol or {}).get('policy_number') or 'N/A'}')."
            ),
            policy_clause="InsuraLife Evidence Integrity & IRDAI Claim Documentation Standard",
            explanation=(
                "This file is visibly marked as a fictional training/test document. It is evaluated only as "
                "customer-reported test evidence and is NOT an authentic hospital bill or insurer-authenticated contract."
            ),
            next_step="For a real insurance claim, upload the authentic hospital-issued itemized bill, signed discharge summary, and insurer-issued policy schedule.",
        )

    # 1. Policy Active Status & Hospitalization Date Coverage
    policy_usable_for_hosp = False
    policy_wording_source = "NO_POLICY"
    full_wording_available = False
    unknown_policy_terms: list[str] = []

    if cov_status == "NO_POLICY" or not latest_pol:
        policy_wording_source = "NO_POLICY"
        add_concern(
            cid="NO_POLICY_ON_FILE",
            title="No Active Health Insurance Policy Linked",
            severity="CRITICAL",
            certainty="CONFIRMED",
            category="POLICY_COVERAGE",
            evidence="Account coverage status is NO_POLICY (no insurer-verified or customer-confirmed policy on file).",
            policy_clause="Policy Schedule & Coverage Inception Verification",
            explanation="Without a linked policy schedule and wording, InsuraLife cannot verify sum insured, waiting periods, room-rent limits, or exclusions.",
            next_step="Upload and confirm your existing policy schedule under Personal Details → Existing Health Insurance before re-running this pre-check.",
        )
        missing_documents.append({
            "document": "Active Health Insurance Policy Schedule & Policy Wording",
            "priority": "REQUIRED",
            "reason": "Required to verify coverage dates, sum insured, waiting periods, sublimits, and exclusions.",
            "action": "Upload your policy PDF under Personal Details and confirm the extracted terms.",
        })
    elif cov_status == "EXPIRED":
        policy_wording_source = "EXPIRED_POLICY"
        add_concern(
            cid="POLICY_EXPIRED",
            title="Linked Policy Has Expired",
            severity="CRITICAL",
            certainty="CONFIRMED",
            category="POLICY_COVERAGE",
            evidence=f"Policy '{latest_pol.get('product_name')}' ended on {latest_pol.get('ends_on') or 'unknown date'} (evaluated on {today.isoformat()}).",
            policy_clause="Policy Period / Coverage Continuity Clause",
            explanation="Claims for hospitalizations occurring after policy expiry (outside grace-period renewal rules) are routinely rejected by insurers.",
            next_step="Verify whether you hold a renewed policy certificate covering the admission date and upload the renewed policy schedule.",
        )
    elif cov_status == "NEEDS_REVIEW":
        policy_wording_source = "NEEDS_REVIEW_POLICY"
        add_concern(
            cid="POLICY_NEEDS_REVIEW",
            title="Imported Policy Details Incomplete or Unconfirmed",
            severity="HIGH",
            certainty="CONFIRMED",
            category="POLICY_COVERAGE",
            evidence=cov.get("status_note") or "Imported policy has missing dates, policyholder mismatch, or pending confirmation.",
            policy_clause="Policy Schedule Verification",
            explanation="Policy terms cannot be relied upon for eligibility calculations until core fields (insurer, sum insured, start/expiry dates, policyholder) are resolved.",
            next_step="Open Personal Details → Existing Health Insurance to resolve warnings and confirm your policy schedule.",
        )
    else:
        # Policy exists & is active (`INSURER_VERIFIED_ACTIVE` or `CUSTOMER_REPORTED_ACTIVE`)
        if issuer_authenticated:
            policy_wording_source = "INSURER_VERIFIED_POLICY"
            full_wording_available = True
        elif catalog_product:
            policy_wording_source = "CUSTOMER_REPORTED_POLICY_WITH_CATALOG_REFERENCE"
            full_wording_available = False
            unknown_policy_terms.extend([
                "Issued policy endorsements & optional riders (e.g. consumables cover / Claim Protect)",
                "Exact road ambulance per-hospitalization sublimit on issued schedule",
                "Prior claim utilization & portability continuity credits from earlier insurers",
            ])
        else:
            policy_wording_source = "CUSTOMER_REPORTED_POLICY_PARTIAL"
            full_wording_available = False
            unknown_policy_terms.extend([
                "Full insurer policy wording, disease-wise sublimits, and room-rent cap",
                "Exact consumables rider, ambulance sublimit, and endorsements",
                "Prior claim utilization & portability continuity credits",
            ])

        if is_customer_reported:
            add_concern(
                cid="UNVERIFIED_CUSTOMER_REPORTED_POLICY",
                title="Policy Terms Are Customer-Reported (Not Insurer-Authenticated)",
                severity="LOW",
                certainty="CONFIRMED",
                category="POLICY_PROVENANCE",
                evidence=f"Policy '{latest_pol.get('product_name')}' (#{latest_pol.get('policy_number')}) is stored as customer-reported evidence.",
                policy_clause="Policy Schedule & Endorsement Verification",
                explanation=(
                    "Your uploaded policy document is used for preliminary analysis only; InsuraLife is not connected to the insurer's live policy administration system "
                    "to verify active premium payment, endorsements, or optional riders."
                ),
                next_step="Keep your insurer-issued policy schedule & Customer Information Sheet (CIS) handy to confirm exact riders and sublimits before submitting.",
            )

        # Check hospitalization date against policy start & end dates
        if adm_date and pol_start and pol_end:
            if pol_start <= adm_date <= pol_end:
                policy_usable_for_hosp = True
                checks_passed.append({
                    "check": "Policy Active on Hospitalization Date",
                    "detail": f"Admission date ({adm_date.isoformat()}) falls within declared policy period ({pol_start.isoformat()} to {pol_end.isoformat()}).",
                    "evidence": f"Policy #{latest_pol.get('policy_number')} ({'Insurer-verified' if issuer_authenticated else 'Customer-reported'}).",
                })
            elif adm_date < pol_start:
                add_concern(
                    cid="ADMISSION_BEFORE_POLICY_START",
                    title="Hospitalization Started Before Policy Start Date",
                    severity="CRITICAL",
                    certainty="CONFIRMED",
                    category="POLICY_PERIOD",
                    evidence=f"Admission date {adm_date.isoformat()} is earlier than policy start date {pol_start.isoformat()}.",
                    policy_clause="Policy Period / Inception Date Clause",
                    explanation="Health insurance does not cover hospitalizations that began prior to policy inception.",
                    next_step="Verify whether you held an earlier continuous policy covering the admission date and file with that insurer.",
                )
            else:
                add_concern(
                    cid="ADMISSION_AFTER_POLICY_EXPIRY",
                    title="Hospitalization Occurred After Policy Expiry Date",
                    severity="CRITICAL",
                    certainty="CONFIRMED",
                    category="POLICY_PERIOD",
                    evidence=f"Admission date {adm_date.isoformat()} is after policy expiry date {pol_end.isoformat()}.",
                    policy_clause="Policy Period / Expiry Clause",
                    explanation="Hospitalizations after policy expiry are not covered unless an active renewed policy covers the admission date.",
                    next_step="Upload your renewed policy schedule covering the hospitalization date.",
                )
        else:
            policy_usable_for_hosp = bool(policy)
            add_concern(
                cid="MISSING_ADMISSION_OR_POLICY_DATE",
                title="Hospitalization Date or Policy Period Could Not Be Fully Cross-Checked",
                severity="MEDIUM",
                certainty="UNCERTAIN",
                category="POLICY_PERIOD",
                evidence=f"Admission date='{pkt.get('admission_date') or 'missing'}', Policy period='{pol_start}' to '{pol_end}'.",
                policy_clause="Policy Period & Admission Date Verification",
                explanation="Insurers verify exact admission date/time against policy inception and expiry dates.",
                next_step="Ensure the discharge summary and hospital bill clearly print exact admission and discharge dates.",
            )

    # 2. Insured Member Identity & Eligibility
    pat_name = pkt.get("patient_name") or "Not detected"
    pat_mismatch = bool(pkt.get("patient_mismatch_detected") or pkt.get("packet_status") == "UNTRUSTED_REVIEW_REQUIRED")
    if pat_mismatch:
        add_concern(
            cid="PATIENT_IDENTITY_MISMATCH",
            title="Patient Name on Hospital Bill Does Not Match Account / Policyholder",
            severity="CRITICAL",
            certainty="CONFIRMED",
            category="MEMBER_IDENTITY",
            evidence=f"Bill patient name '{pat_name}' does not match account holder '{user.get('display_name')}' (status: {pkt.get('patient_match_status')}).",
            policy_clause="Insured Person Schedule & Identity Verification Clause",
            explanation="Insurers reject claims when the patient named on hospital records is not listed as an insured member on the policy schedule.",
            next_step="Confirm the bill belongs to a covered family member on your policy schedule, or request a corrected hospital bill & ID match before submission.",
        )
    elif pat_name != "Not detected":
        checks_passed.append({
            "check": "Insured Member Identity Match",
            "detail": f"Patient '{pat_name}' matches account profile '{user.get('display_name')}'.",
            "evidence": f"Match status: {pkt.get('patient_match_status') or 'MATCHED'}.",
        })
    else:
        add_concern(
            cid="PATIENT_NAME_MISSING",
            title="Patient Name Not Clearly Detected on Claim Document",
            severity="HIGH",
            certainty="UNCERTAIN",
            category="MEMBER_IDENTITY",
            evidence="Hospital bill extraction could not read a clear patient name.",
            policy_clause="Insured Person Identification",
            explanation="Claims without a clearly printed patient name matching KYC and policy schedule face query/rejection.",
            next_step="Upload a clearer scan/PDF of the hospital bill and discharge summary showing the patient's full name.",
        )

    # 3. Initial Waiting Period (30 Days) & Documented Accident Exception
    wp_dict = (latest_pol or {}).get("waiting_periods") or {}
    initial_wait_days = int(
        wp_dict.get("initial_days")
        or (catalog_product.get("initial_waiting_days") if catalog_product else None)
        or 30
    )
    ped_wait_months = int(
        wp_dict.get("ped_months")
        or (latest_pol or {}).get("waiting_period_months")
        or (catalog_product.get("ped_waiting_months") if catalog_product else None)
        or 36
    )
    specific_wait_months = int(
        wp_dict.get("specific_illness_months")
        or (catalog_product.get("specific_disease_waiting_months") if catalog_product else None)
        or 24
    )

    days_since_start: int | None = (adm_date - pol_start).days if (adm_date and pol_start) else None
    months_since_start: float | None = round(days_since_start / 30.4375, 1) if days_since_start is not None else None

    accident_documented = bool(_ACCIDENT_EXPLICIT_RE.search(clinical_blob))
    emergency_mentioned = bool(_EMERGENCY_RE.search(clinical_blob))
    non_accident_illness = bool(_NON_ACCIDENT_ILLNESS_RE.search(clinical_blob)) and not accident_documented

    inside_initial_wait = days_since_start is not None and 0 <= days_since_start < initial_wait_days
    accident_exception_status = "NOT_APPLICABLE"
    confirmed_waiting_or_exclusion = False

    if policy_usable_for_hosp and inside_initial_wait:
        day_num = days_since_start + 1
        pol_ref_name = (
            f"{catalog_product['insurer']} {catalog_product['product_name']} (UIN {catalog_product['uin']})"
            if catalog_product
            else (latest_pol or {}).get("product_name") or "Declared Policy"
        )
        add_clause(
            "IRDAI-EXCL03-INITIAL-30D",
            f"Initial {initial_wait_days}-Day Waiting Period & Accident Exception",
            f"IRDAI Standard Clause Excl03 / {pol_ref_name}",
            f"Expenses related to any illness within {initial_wait_days} days of policy inception are excluded, EXCEPT claims arising due to an Accident.",
            "DIRECTLY_APPLICABLE",
        )
        if accident_documented:
            accident_exception_status = "ACCIDENT_EXCEPTION_LIKELY_SUBJECT_TO_VERIFICATION"
            add_concern(
                cid="INITIAL_WAIT_DAY_PROXIMITY_ACCIDENT_SCRUTINY",
                title=f"Hospitalization Occurred {days_since_start} Day(s) After Policy Start (Day {day_num} — Inside {initial_wait_days}-Day Wait; Accident Exception Applies Subject to Proof)",
                severity="HIGH",
                certainty="UNCERTAIN",
                category="INITIAL_WAITING_PERIOD",
                evidence=(
                    f"Policy start: {pol_start.isoformat()}; Admission: {adm_date.isoformat()} (Day {day_num}). "
                    f"Uploaded record documents an accidental injury ('{diag_txt or adm_type_txt}')."
                ),
                policy_clause=f"IRDAI Standard Exclusion Excl03 ({initial_wait_days}-Day Waiting Period — Accident Exception) / {pol_ref_name}",
                explanation=(
                    f"Because admission occurred immediately after policy inception (Day {day_num}), the {initial_wait_days}-day initial waiting period is triggered. "
                    "Under standard Indian policy terms, genuine accidental injuries are exempted from the 30-day wait — HOWEVER, early-duration claims receive strict insurer/TPA investigation "
                    "to verify the accident occurred AFTER policy inception and is not a pre-existing injury or non-accidental illness."
                ),
                next_step=(
                    "Attach objective trauma/accident proof before filing: emergency casualty/triage note showing exact time & mechanism of injury, "
                    "X-ray/imaging report confirming acute fracture/trauma, treating doctor's accident certificate, and MLC/police intimation if applicable."
                ),
            )
            missing_documents.append({
                "document": "Objective Accident & Trauma Proof (Emergency Triage Note / X-Ray Film / MLC or Doctor Accident Certificate)",
                "priority": "REQUIRED",
                "reason": f"Admission occurred on Day {day_num} of the policy; insurer will require objective proof to grant the Excl03 accident exception.",
                "action": "Collect the emergency room intake sheet, dated imaging/X-ray report, and accident narration from the hospital.",
            })
        elif non_accident_illness:
            accident_exception_status = "NON_ACCIDENT_ILLNESS_CONFLICT"
            confirmed_waiting_or_exclusion = True
            emerg_note = (
                " Note: An emergency admission for an illness is NOT automatically exempt — the 30-day exception applies specifically to accidental injuries, not medical emergencies."
                if emergency_mentioned
                else ""
            )
            add_concern(
                cid="INITIAL_30_DAY_WAITING_PERIOD_CONFLICT",
                title=f"High Rejection Risk: Non-Accident Illness Inside {initial_wait_days}-Day Initial Waiting Period",
                severity="CRITICAL",
                certainty="CONFIRMED",
                category="INITIAL_WAITING_PERIOD",
                evidence=(
                    f"Admission date {adm_date.isoformat()} is Day {day_num} after policy start ({pol_start.isoformat()}), "
                    f"with documented illness '{diag_txt or 'non-accidental medical condition'}'."
                ),
                policy_clause=f"IRDAI Standard Exclusion Excl03 ({initial_wait_days}-Day Initial Waiting Period) / {pol_ref_name}",
                explanation=(
                    f"Non-accidental illnesses hospitalized during the first {initial_wait_days} days of a fresh policy are excluded under standard Indian health policy terms.{emerg_note}"
                ),
                next_step=(
                    "Check if this is a renewed/ported policy with continuity from a prior insurer (attach prior policy copy to waive the 30-day wait). "
                    "Otherwise, confirm with the insurer before incurring reimbursement expectations."
                ),
            )
        else:
            accident_exception_status = "UNCLEAR_CAUSE_WITHIN_INITIAL_WAIT"
            add_concern(
                cid="INITIAL_WAIT_CAUSE_UNCONFIRMED",
                title=f"Hospitalization Within First {initial_wait_days} Days — Cause Not Confirmed as Accidental",
                severity="HIGH",
                certainty="UNCERTAIN",
                category="INITIAL_WAITING_PERIOD",
                evidence=(
                    f"Admission date {adm_date.isoformat()} is Day {day_num} after policy start ({pol_start.isoformat()}); "
                    f"uploaded text does not clearly establish whether hospitalization resulted from an acute accident."
                ),
                policy_clause=f"IRDAI Standard Exclusion Excl03 ({initial_wait_days}-Day Initial Waiting Period)",
                explanation=(
                    "An emergency alone does not waive the 30-day waiting period; only documented accidental injuries (or renewed/ported policies with continuity) are exempt."
                ),
                next_step="Upload the complete Discharge Summary stating exact clinical diagnosis and cause of hospitalization (accident vs illness).",
            )
    elif policy_usable_for_hosp and days_since_start is not None and days_since_start >= initial_wait_days:
        checks_passed.append({
            "check": f"Initial {initial_wait_days}-Day Waiting Period Cleared",
            "detail": f"Hospitalization occurred {days_since_start} days after policy start (past the {initial_wait_days}-day initial wait).",
            "evidence": f"Start {pol_start.isoformat()} → Admission {adm_date.isoformat()}.",
        })

    # 4. Pre-Existing Disease (PED) 36-Month Waiting Period (ONLY trigger when relevant evidence supports it!)
    ped_match = _PED_EVIDENCE_RE.search(clinical_blob)
    ped_triggered = False
    ped_reason = "No pre-existing or chronic disease evidence found in uploaded hospital bill/discharge summary."
    if policy_usable_for_hosp and months_since_start is not None:
        if ped_match and months_since_start < ped_wait_months:
            ped_triggered = True
            confirmed_waiting_or_exclusion = True
            ped_reason = f"Clinical text references potential pre-existing/chronic history ('{ped_match.group(0)}') while policy duration is ~{months_since_start:.1f} months (< {ped_wait_months} months)."
            add_clause(
                "IRDAI-EXCL01-PED",
                f"Pre-Existing Disease (PED) {ped_wait_months}-Month Waiting Period",
                "IRDAI Standard Clause Excl01 (capped at 36 months under IRDAI 2024 Master Circular)",
                f"Treatment directly related to a pre-existing disease is excluded until {ped_wait_months} months of continuous coverage (or applicable portability continuity credits) are completed.",
                "POTENTIALLY_TRIGGERED",
            )
            add_concern(
                cid="PED_WAITING_PERIOD_CONFLICT",
                title=f"Possible {ped_wait_months}-Month Pre-Existing Disease (PED) Waiting-Period Conflict",
                severity="HIGH",
                certainty="UNCERTAIN",
                category="PED_WAITING_PERIOD",
                evidence=ped_reason,
                policy_clause=f"IRDAI Standard Exclusion Excl01 ({ped_wait_months}-Month PED Waiting Period & Portability Continuity)",
                explanation=(
                    "Insurers scrutinize claims tied to pre-existing or chronic conditions during the PED waiting period. "
                    "If you ported from an earlier policy with continuous coverage, IRDAI portability credits may reduce or waive this wait."
                ),
                next_step="Check whether this condition was diagnosed before policy start; if you have continuous prior insurance, attach prior policy schedules for portability credit, or obtain a treating doctor's note confirming acute onset.",
            )
        else:
            checks_passed.append({
                "check": f"PED Waiting Period ({ped_wait_months} Months) Not Triggered by Current Evidence",
                "detail": (
                    f"No pre-existing/chronic disease indicator was found in the uploaded clinical record, so the {ped_wait_months}-month PED waiting period is NOT treated as applicable here "
                    "(insurers may still verify past medical disclosures during claim adjudication)."
                ),
                "evidence": f"Clinical presentation: '{diag_txt or 'acute episode'}'.",
            })
            add_clause(
                "IRDAI-EXCL01-PED",
                f"Pre-Existing Disease (PED) {ped_wait_months}-Month Waiting Period",
                "IRDAI Standard Clause Excl01",
                f"Applies only to conditions diagnosed/treated within 36 months prior to policy inception; not triggered by an acute accidental injury.",
                "NOT_TRIGGERED_BY_CURRENT_EVIDENCE",
            )

    # 5. Specific Disease / Procedure 24-Month Waiting Period
    spec_matched: list[str] = []
    for label, pat in _SPECIFIC_24M_AILMENTS:
        if pat.search(clinical_blob):
            # Joint replacement due to acute accident is typically exempt from 24-month specific wait
            if "Joint Replacement" in label and accident_documented:
                continue
            spec_matched.append(label)

    if policy_usable_for_hosp and spec_matched and months_since_start is not None and months_since_start < specific_wait_months:
        confirmed_waiting_or_exclusion = True
        add_clause(
            "IRDAI-EXCL02-SPEC-24M",
            f"Specified Disease / Procedure {specific_wait_months}-Month Waiting Period",
            "IRDAI Standard Clause Excl02",
            f"Listed slow-growing/specified conditions ({', '.join(spec_matched)}) carry a {specific_wait_months}-month waiting period unless waived via renewal/portability continuity.",
            "DIRECTLY_APPLICABLE",
        )
        add_concern(
            cid="SPECIFIC_DISEASE_WAITING_PERIOD",
            title=f"Possible {specific_wait_months}-Month Specified-Disease Waiting-Period Conflict ({', '.join(spec_matched)})",
            severity="HIGH",
            certainty="CONFIRMED",
            category="SPECIFIC_WAITING_PERIOD",
            evidence=f"Documented diagnosis/procedure matches listed condition(s): {', '.join(spec_matched)}; policy duration is ~{months_since_start:.1f} months (< {specific_wait_months} months).",
            policy_clause=f"IRDAI Standard Exclusion Excl02 ({specific_wait_months}-Month Specified Disease/Procedure Wait)",
            explanation="Standard Indian health policies apply a 24-month waiting period for listed planned ailments unless covered by prior continuous policy credits.",
            next_step="Attach previous continuous policy schedules if ported/renewed for 24+ months; otherwise confirm coverage with your insurer before filing.",
        )

    # 6. Permanent / Standard Policy Exclusions
    excl_hits: list[tuple[str, str]] = []
    for label, clause_ref, pat in _PERMANENT_EXCLUSIONS:
        if pat.search(clinical_blob):
            if ("Cosmetic" in label or "Dental" in label) and accident_documented:
                continue
            excl_hits.append((label, clause_ref))

    if excl_hits:
        confirmed_waiting_or_exclusion = True
        for label, clause_ref in excl_hits:
            add_clause(
                f"EXCL-{label[:16].upper().replace(' ', '_')}",
                label,
                clause_ref,
                "Standard health insurance exclusion unless an explicit policy rider/exception applies.",
                "DIRECTLY_APPLICABLE",
            )
            add_concern(
                cid=f"PERMANENT_EXCLUSION_{label[:12].upper().replace(' ', '_')}",
                title=f"Potential Policy Exclusion: {label}",
                severity="CRITICAL",
                certainty="CONFIRMED",
                category="POLICY_EXCLUSION",
                evidence=f"Uploaded clinical summary references '{label}' ('{diag_txt[:120]}').",
                policy_clause=clause_ref,
                explanation=f"{label} is generally excluded under standard IRDAI health insurance policy wordings unless an explicit exception (such as post-accident reconstruction) is documented.",
                next_step="Verify exact wording & riders on your policy schedule and ask your treating specialist to clarify medical necessity if this is an accidental/reconstructive case.",
            )

    # 7. Room-Rent Restrictions & Proportionate Deduction Check
    if policy_usable_for_hosp and catalog_product:
        rr_limit = catalog_product.get("room_rent_limit") or ""
        rr_cap = catalog_product.get("room_rent_cap_pct")
        add_clause(
            "ROOM-RENT-RULE",
            "Room Rent & ICU Eligibility",
            f"{catalog_product['insurer']} — {catalog_product['product_name']} ({catalog_product.get('wording_version', 'CIS')})",
            rr_limit or "Refer to issued policy schedule for room category limits.",
            "APPLICABLE_REFERENCE",
        )
        if rr_cap is None and ("no room-rent cap" in rr_limit.lower() or "any room" in rr_limit.lower()):
            checks_passed.append({
                "check": "Room-Rent Cap Check (Reference Product Rule)",
                "detail": f"{catalog_product['product_name']} states '{rr_limit}' (no proportionate deduction expected on standard rooms; confirm on issued schedule).",
                "evidence": f"Reference UIN {catalog_product.get('uin')}.",
            })

    # 8. Sum Insured & Remaining Coverage Check
    remaining_si: int | None = None
    if policy_usable_for_hosp and policy:
        si = int(policy.get("sum_insured") or 0)
        remaining_si = max(0, si - int(prior_claims_total_in_year or 0))
        if claimed_amount > remaining_si:
            add_concern(
                cid="INSUFFICIENT_REMAINING_COVERAGE",
                title="Claimed Amount Exceeds Available Remaining Sum Insured",
                severity="HIGH",
                certainty="CONFIRMED",
                category="SUM_INSURED",
                evidence=(
                    f"Claimed ₹{claimed_amount:,} exceeds remaining Sum Insured ₹{remaining_si:,} "
                    f"(Base Sum Insured ₹{si:,}, prior claims this year ₹{prior_claims_total_in_year:,})."
                ),
                policy_clause="Sum Insured Limit & Restoration / Super Top-Up Clause",
                explanation=(
                    f"At least ₹{claimed_amount - remaining_si:,} exceeds your available base coverage and will be out of pocket "
                    "unless automatic restoration or a linked super top-up policy applies."
                ),
                next_step="Check whether your policy's Sum Insured Restoration / Refill benefit or a secondary Super Top-Up policy can absorb the excess.",
            )
        else:
            checks_passed.append({
                "check": "Claim Within Declared Remaining Sum Insured",
                "detail": f"Claimed ₹{claimed_amount:,} is within declared remaining Sum Insured ₹{remaining_si:,} (note: admissibility still depends on itemized rules & sublimits).",
                "evidence": f"Base Sum Insured ₹{si:,}; prior utilization ₹{prior_claims_total_in_year:,}.",
            })

    # 9. Bill Arithmetic, Claimed Amount vs Grand Total, & Duplicate Line Items
    doc_total = float(pkt.get("documented_bill_total") or 0.0)
    item_sum = float(pkt.get("itemized_sum") or 0.0)
    adv_paid = float(pkt.get("advance_paid") or 0.0)
    out_bal = float(pkt.get("outstanding_balance") if pkt.get("outstanding_balance") is not None else max(0.0, doc_total - adv_paid))
    dup_items = pkt.get("duplicate_line_items") or []

    if pkt.get("bill_arithmetic_mismatch"):
        add_concern(
            cid="BILL_ARITHMETIC_MISMATCH",
            title="Hospital Bill Grand Total Does Not Match Sum of Itemized Charges",
            severity="HIGH",
            certainty="CONFIRMED",
            category="BILL_ARITHMETIC",
            evidence=f"Stated hospital bill total is ₹{int(round(doc_total)):,}, but extracted itemized charges sum to ₹{int(round(item_sum)):,} (difference ₹{int(round(abs(doc_total - item_sum))):,}).",
            policy_clause="Itemized Billing Accuracy & TPA Audit Requirement",
            explanation="TPAs routinely put claims on query/hold when the itemized bill breakup does not reconcile with the stated grand total.",
            next_step="Request a revised, arithmetically reconciled itemized final bill from the hospital billing desk before submission.",
        )
    elif doc_total > 0 and item_sum > 0:
        checks_passed.append({
            "check": "Hospital Bill Arithmetic Verified",
            "detail": f"{len(pkt.get('itemized_charges') or [])} itemized charges sum cleanly to Grand Total ₹{int(round(doc_total)):,} (Advance ₹{int(round(adv_paid)):,}; Balance ₹{int(round(out_bal)):,}).",
            "evidence": f"Itemized sum ₹{int(round(item_sum)):,} == Grand Total ₹{int(round(doc_total)):,}.",
        })

    if dup_items:
        dup_desc = ", ".join(f"'{d['item']}' (₹{int(round(float(d['amount']))):,})" for d in dup_items[:3])
        add_concern(
            cid="DUPLICATE_BILL_LINE_ITEM",
            title="Duplicate Charge Detected in Itemized Hospital Bill",
            severity="HIGH",
            certainty="CONFIRMED",
            category="DUPLICATE_CHARGE",
            evidence=f"Repeated identical line item(s) found on the bill: {dup_desc}.",
            policy_clause="Duplicate Billing Audit / Reasonable & Customary Charges Clause",
            explanation="Insurers disallow duplicate line items and may flag the entire invoice for billing investigation.",
            next_step="Ask the hospital billing department to remove duplicate entries or provide itemized date-stamped justification for each separate charge.",
        )

    if doc_total > 0 and abs(claimed_amount - round(doc_total)) > 1:
        extra_hint = (
            " It looks like you entered the Outstanding Balance instead of the Total Hospital Bill — for reimbursement claims you usually claim the total eligible hospital bill (with advance receipts attached)."
            if abs(claimed_amount - round(out_bal)) <= 1 and adv_paid > 0
            else ""
        )
        add_concern(
            cid="CLAIMED_AMOUNT_DIFFERS_FROM_BILL_TOTAL",
            title="Submitted Claim Amount Differs from Extracted Hospital Bill Total",
            severity="MEDIUM",
            certainty="CONFIRMED",
            category="BILL_ARITHMETIC",
            evidence=f"Claimed amount ₹{claimed_amount:,} vs extracted bill grand total ₹{int(round(doc_total)):,}.{extra_hint}",
            policy_clause="Claim Form Amount Reconciliation",
            explanation="Mismatch between the claim form total and the final hospital invoice can trigger TPA queries or under-claim your eligible reimbursement.",
            next_step=f"Verify whether your claimed amount should be updated to ₹{int(round(doc_total)):,} (total bill) before submitting.",
        )

    # 10. Medical-Document Inconsistencies (Dates, Duplicate File Hash, Trust Warnings)
    if adm_date and dis_date and dis_date < adm_date:
        add_concern(
            cid="INVALID_DISCHARGE_BEFORE_ADMISSION",
            title="Discharge Date Is Earlier Than Admission Date",
            severity="HIGH",
            certainty="CONFIRMED",
            category="DOCUMENT_CONSISTENCY",
            evidence=f"Admission date '{adm_date.isoformat()}' is after discharge date '{dis_date.isoformat()}'.",
            policy_clause="Hospitalization Dates Verification",
            explanation="Contradictory hospitalization dates cause immediate TPA document queries.",
            next_step="Ask the hospital to correct the admission/discharge dates on the invoice and discharge summary.",
        )
    if pkt.get("duplicate_invoice_detected"):
        add_concern(
            cid="DUPLICATE_INVOICE_FILE",
            title="Identical Invoice File Already Uploaded Previously",
            severity="MEDIUM",
            certainty="CONFIRMED",
            category="DUPLICATE_SUBMISSION",
            evidence=f"File SHA-256 matches an earlier saved claim packet ('{filename}').",
            policy_clause="Duplicate Claim Prevention Control",
            explanation="Submitting the same invoice twice to an insurer can trigger a fraud/duplicate-claim hold.",
            next_step="Confirm you are not submitting a duplicate claim for the same hospitalization.",
        )

    # 11. Required Documents & Claim-Notification Audit
    has_discharge = bool(pkt.get("has_discharge_summary"))
    has_itemized = bool(pkt.get("has_itemized_bill") or len(pkt.get("itemized_charges") or []) > 0)
    has_receipt = bool(pkt.get("has_payment_receipt"))

    if not has_discharge:
        add_concern(
            cid="MISSING_DISCHARGE_SUMMARY",
            title="Discharge Summary Not Detected in Uploaded Evidence",
            severity="HIGH",
            certainty="CONFIRMED",
            category="MISSING_DOCUMENTS",
            evidence=f"Uploaded file '{filename}' contains billing information but no Discharge Summary section was detected.",
            policy_clause="Mandatory Claim Documentation Requirement (IRDAI / Insurer Claim Checklist)",
            explanation="Without a signed Discharge Summary stating diagnosis, admission/discharge timestamps, clinical course, and treatment given, insurers cannot adjudicate medical necessity or waiting-period exceptions.",
            next_step="Upload the hospital-signed Discharge Summary before submitting your claim to the insurer/TPA.",
        )
        missing_documents.append({
            "document": "Signed Hospital Discharge Summary",
            "priority": "REQUIRED",
            "reason": "Mandatory to verify diagnosis, inpatient treatment duration, and accident vs illness causation.",
            "action": "Obtain the signed Discharge Summary from the hospital medical records desk.",
        })
    else:
        checks_passed.append({
            "check": "Discharge Summary Detected",
            "detail": "Uploaded evidence includes a Discharge Summary section with clinical context and dates.",
            "evidence": f"Extracted from '{filename}'.",
        })

    if not has_itemized:
        missing_documents.append({
            "document": "Detailed Itemized Hospital Bill Breakup",
            "priority": "REQUIRED",
            "reason": "Insurers require line-by-line billing (room, OT, surgeon, pharmacy, diagnostics) rather than a lump sum.",
            "action": "Request the full itemized hospital invoice with HSN/pharmacy breakup.",
        })

    if adv_paid > 0 and not has_receipt:
        missing_documents.append({
            "document": f"Hospital Payment Receipts (including ₹{int(round(adv_paid)):,} advance & final settlement receipt)",
            "priority": "REQUIRED",
            "reason": "Reimbursement claims require stamped hospital payment receipts matching the total paid amount.",
            "action": "Attach numbered hospital receipts for the advance deposit and final bill payment.",
        })

    if any(re.search(r"\b(imaging|lab|patholog|x[\s-]*ray|scan|diagnostic)\b", (r.get("item") or ""), re.I) for r in (pkt.get("itemized_charges") or [])):
        missing_documents.append({
            "document": "Supporting Diagnostic, X-Ray / Imaging & Lab Reports + Doctor Prescriptions",
            "priority": "REQUIRED",
            "reason": "Bill includes diagnostic/imaging and laboratory charges; insurers require the actual reports and prescriptions to approve those line items.",
            "action": "Attach all lab reports, radiology/X-ray films or reports, and pharmacy prescriptions.",
        })

    if any(re.search(r"\b(consumables?|pharmacy|medicine)\b", (r.get("item") or ""), re.I) for r in (pkt.get("itemized_charges") or [])):
        missing_documents.append({
            "document": "Itemized Pharmacy & Surgical Consumables Breakup",
            "priority": "RECOMMENDED",
            "reason": "Separating prescription medicines from non-medical consumables prevents blanket deductions on the entire bundled line item.",
            "action": "Ask the hospital pharmacy for an itemized drug-wise invoice separating medicines from non-medical supplies.",
        })

    if claim_type.upper() == "REIMBURSEMENT":
        missing_documents.append({
            "document": "Completed Claim Form (Part A & Part B), Policyholder KYC & Cancelled Cheque / NEFT Mandate",
            "priority": "REQUIRED",
            "reason": "Standard IRDAI reimbursement filing requirements for direct bank payout.",
            "action": "Have the hospital stamp Part B of the insurer's claim form and attach your PAN/Aadhaar KYC and cancelled cheque.",
        })

    # Pre/Post hospitalization & notification clause
    pre_post_rule = (catalog_product.get("pre_post_hospitalization_days") if catalog_product else None) or "Typically 60–90 days pre / 180 days post (confirm on schedule)"
    add_clause(
        "PRE-POST-HOSP-AND-INTIMATION",
        "Claim Intimation, Submission Timeline & Pre/Post-Hospitalization",
        f"{catalog_product['insurer']} {catalog_product['product_name']} / IRDAI Health Regulations" if catalog_product else "Standard IRDAI Health Claim Guidelines",
        f"Emergency hospitalization should generally be intimated within 24–48 hours and reimbursement documents submitted within 15–30 days of discharge. Pre/post window: {pre_post_rule}.",
        "GENERAL_SUBMISSION_GUIDANCE",
    )

    # 12. Real Claim Expense Review (itemized vs policy rules)
    expense_review = build_expense_review(
        pkt=pkt,
        claimed_amount=claimed_amount,
        policy=policy,
        remaining_sum_insured=remaining_si,
        catalog_product=catalog_product,
        policy_usable=policy_usable_for_hosp,
        confirmed_excluded=confirmed_waiting_or_exclusion,
        hospital_days=hospital_days,
    )

    # Surface material expense sublimits / bundled consumables as explicit concerns
    for sub in expense_review.get("applicable_sublimits") or []:
        if sub["category"] == "AMBULANCE_SUBLIMIT":
            add_concern(
                cid="AMBULANCE_SUBLIMIT_CHECK",
                title=f"Ambulance Charge (₹{int(round(sub['billed_amount'])):,}) Likely Subject to Policy Sublimit",
                severity="MEDIUM",
                certainty="UNCERTAIN",
                category="SUBLIMITS",
                evidence=f"Itemized bill includes '{sub['item']}' for ₹{int(round(sub['billed_amount'])):,}.",
                policy_clause="Road Ambulance Expense Sublimit Clause (verify exact limit on issued policy schedule)",
                explanation="Indian health policies typically cap road ambulance reimbursement per hospitalization; any amount above the schedule cap is paid out of pocket.",
                next_step="Check your issued policy schedule for the exact ambulance cap and attach the ambulance operator's stamped bill.",
            )
        elif sub["category"] in {"MEDICINES_AND_CONSUMABLES", "CONSUMABLES"}:
            add_concern(
                cid="CONSUMABLES_DEDUCTION_RISK",
                title=f"Possible Non-Payable Consumables Deduction on '{sub['item']}' (₹{int(round(sub['billed_amount'])):,})",
                severity="MEDIUM",
                certainty="UNCERTAIN",
                category="CONSUMABLES_EXCLUSION",
                evidence=f"Bill lists '{sub['item']}' totaling ₹{int(round(sub['billed_amount'])):,} without separating IRDAI non-medical consumables from prescription drugs.",
                policy_clause="IRDAI List I Non-Medical Items / Optional Consumables Rider (e.g., Claim Protect)",
                explanation="Unless your issued schedule includes a consumables waiver rider, non-medical items (gloves, syringes, drapes, dressings) may be deducted.",
                next_step="Verify whether Claim Protect / consumables cover is active on your issued policy schedule and request a detailed pharmacy vs consumables breakup from the hospital.",
            )
        elif sub["category"] == "ROOM_RENT_CAP_EXCEEDED":
            add_concern(
                cid="ROOM_RENT_PROPORTIONATE_DEDUCTION",
                title="Room Rent Exceeds Policy Cap — Proportionate Deduction Risk",
                severity="HIGH",
                certainty="CONFIRMED",
                category="ROOM_RENT",
                evidence=sub["rule"],
                policy_clause="Room Rent Limit & Associate Medical Expenses Clause",
                explanation="Exceeding the policy room-rent limit can trigger proportionate deductions across surgeon, OT, and diagnostic charges.",
                next_step="Confirm room category entitlement on your issued policy schedule before filing.",
            )

    # 13. Determine Exact Preliminary Screening Outcome (strictly 1 of the 5 required labels)
    if cov_status == "NO_POLICY" or (cov_status == "NEEDS_REVIEW" and not policy):
        screening_outcome = OUTCOME_INSUFFICIENT_POLICY
    elif confirmed_waiting_or_exclusion:
        screening_outcome = OUTCOME_EXCLUSION_CONFLICT
    elif (
        cov_status == "EXPIRED"
        or pat_mismatch
        or any(
            c["id"] in {
                "ADMISSION_BEFORE_POLICY_START",
                "ADMISSION_AFTER_POLICY_EXPIRY",
                "INSUFFICIENT_REMAINING_COVERAGE",
                "INITIAL_WAIT_DAY_PROXIMITY_ACCIDENT_SCRUTINY",
                "INITIAL_WAIT_CAUSE_UNCONFIRMED",
                "BILL_ARITHMETIC_MISMATCH",
                "DUPLICATE_BILL_LINE_ITEM",
                "ROOM_RENT_PROPORTIONATE_DEDUCTION",
                "INVALID_DISCHARGE_BEFORE_ADMISSION",
            }
            for c in concerns
        )
    ):
        screening_outcome = OUTCOME_COVERAGE_ISSUE
    elif any(c["id"] in {"MISSING_DISCHARGE_SUMMARY", "PATIENT_NAME_MISSING"} for c in concerns) or any(
        d["priority"] == "REQUIRED" for d in missing_documents
    ):
        screening_outcome = OUTCOME_NEEDS_DOCS
    else:
        screening_outcome = OUTCOME_NO_ISSUES

    # Build concise customer-readable summary & ordered action checklist
    high_concerns = [c for c in concerns if c["severity"] in {"CRITICAL", "HIGH"}]
    if screening_outcome == OUTCOME_INSUFFICIENT_POLICY:
        summary = (
            "Hospital bill extracted cleanly, but no active confirmed policy is on file yet — upload and confirm your policy schedule "
            "so we can verify waiting periods, exclusions, sublimits, and expected out-of-pocket costs."
        )
    elif screening_outcome == OUTCOME_EXCLUSION_CONFLICT:
        summary = (
            f"We identified {len(high_concerns)} serious waiting-period or policy-exclusion conflict(s) that could cause claim rejection "
            "unless continuity credits or documented exception proof applies."
        )
    elif screening_outcome == OUTCOME_COVERAGE_ISSUE:
        if accident_exception_status == "ACCIDENT_EXCEPTION_LIKELY_SUBJECT_TO_VERIFICATION":
            summary = (
                f"Your hospitalization began on Day {(days_since_start or 0) + 1} after policy start ({pol_start.isoformat()}), inside the {initial_wait_days}-day initial wait. "
                "The uploaded discharge summary documents an accidental injury, which generally qualifies for the Excl03 accident exception — "
                "however, insurers strictly verify objective accident proof, and ₹"
                f"{int(round(expense_review['unknown_amounts_requiring_policy_confirmation'])):,} of expenses require policy schedule/sublimit confirmation."
            )
        else:
            summary = (
                f"We found {len(high_concerns)} coverage or billing issue(s) to address before filing so you can reduce the risk of TPA query or rejection."
            )
    elif screening_outcome == OUTCOME_NEEDS_DOCS:
        req_cnt = sum(1 for d in missing_documents if d["priority"] == "REQUIRED")
        summary = (
            f"No major waiting-period or exclusion conflict was found on current evidence, but {req_cnt} required supporting document(s) "
            "should be attached before submitting your claim to the insurer/TPA."
        )
    else:
        summary = (
            "No material coverage, waiting-period, or arithmetic issues were identified from the currently available records. "
            "Final adjudication and payment remain solely with your licensed insurer/TPA."
        )

    # Deduplicated ordered action checklist
    seen_act: set[str] = set()
    for c in sorted(concerns, key=lambda x: {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}.get(x["severity"], 4)):
        step = c["next_step"]
        if step not in seen_act:
            seen_act.add(step)
            suggested_actions.append(step)
    for m in missing_documents:
        if m["priority"] == "REQUIRED" and m["action"] not in seen_act:
            seen_act.add(m["action"])
            suggested_actions.append(m["action"])

    return {
        "screening_outcome": screening_outcome,
        "screening_summary": summary,
        "checks_passed": checks_passed,
        "concerns": concerns,
        "missing_documents": missing_documents,
        "expense_review": expense_review,
        "relevant_clauses": relevant_clauses,
        "suggested_actions": suggested_actions[:8],
        "waiting_period_analysis": {
            "policy_start_date": pol_start.isoformat() if pol_start else "",
            "admission_date": adm_date.isoformat() if adm_date else "",
            "discharge_date": dis_date.isoformat() if dis_date else "",
            "days_since_policy_start": days_since_start,
            "months_since_policy_start": months_since_start,
            "initial_wait_days": initial_wait_days,
            "inside_initial_wait": inside_initial_wait,
            "accident_documented": accident_documented,
            "emergency_mentioned": emergency_mentioned,
            "accident_exception_status": accident_exception_status,
            "ped_wait_months": ped_wait_months,
            "ped_triggered": ped_triggered,
            "ped_reason": ped_reason,
            "specific_wait_months": specific_wait_months,
            "specific_disease_triggered": bool(spec_matched and months_since_start is not None and months_since_start < specific_wait_months),
            "specific_disease_matched": spec_matched,
        },
        "policy_context": {
            "insurer_name": (latest_pol or {}).get("insurer_name") or (catalog_product.get("insurer") if catalog_product else ""),
            "plan_name": (latest_pol or {}).get("plan_name") or (latest_pol or {}).get("product_name") or "",
            "uin": (latest_pol or {}).get("uin") or (catalog_product.get("uin") if catalog_product else ""),
            "policy_number": (latest_pol or {}).get("policy_number") or "",
            "coverage_status": cov_status,
            "issuer_authenticated": issuer_authenticated,
            "is_customer_reported": is_customer_reported,
            "is_sample_test_document": is_sample_doc or is_sample_pol,
            "starts_on": pol_start.isoformat() if pol_start else "",
            "ends_on": pol_end.isoformat() if pol_end else "",
            "sum_insured": int((latest_pol or {}).get("sum_insured") or 0),
            "remaining_sum_insured": remaining_si,
            "policy_wording_source": policy_wording_source,
            "full_policy_wording_available": full_wording_available,
            "unknown_policy_terms": unknown_policy_terms,
            "official_wording_url": (catalog_product.get("official_wording_url") if catalog_product else ""),
        },
        "disclaimer": (
            "Preliminary AI claim eligibility & rejection-risk screening ONLY — NOT an insurer approval, denial, "
            "pre-authorization, or settlement decision. Final claim admissibility depends on your issued policy contract, "
            "endorsements, medical scrutiny, and licensed insurer/TPA adjudication."
        ),
    }


# ---------------------------------------------------------------------------
# Downloadable Pre-Check Report PDF Generator (ReportLab)
# ---------------------------------------------------------------------------

def _esc(text: Any) -> str:
    s = str(text or "")
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _inr(val: float | int | None) -> str:
    if val is None:
        return "Not calculable"
    return f"INR {int(round(float(val))):,}"


def generate_claim_precheck_pdf(
    *,
    claim_id: str,
    created_at: str,
    customer_name: str,
    triage: dict[str, Any],
) -> bytes:
    """Build a readable, customer-ready PDF summary of the actual claim pre-check assessment and limitations."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=15 * mm,
        bottomMargin=15 * mm,
        title=f"InsuraLife Claim Pre-Check Report - {claim_id[:8]}",
    )
    styles = getSampleStyleSheet()
    h1 = ParagraphStyle("H1", parent=styles["Heading1"], fontSize=15, textColor=colors.HexColor("#0f2942"), spaceAfter=4)
    h2 = ParagraphStyle("H2", parent=styles["Heading2"], fontSize=11.5, textColor=colors.HexColor("#1b4965"), spaceBefore=10, spaceAfter=4)
    body = ParagraphStyle("Body", parent=styles["BodyText"], fontSize=9.2, leading=13, textColor=colors.HexColor("#1f2937"))
    small = ParagraphStyle("Small", parent=styles["BodyText"], fontSize=8.2, leading=11.5, textColor=colors.HexColor("#4b5563"))
    warn_style = ParagraphStyle("Warn", parent=styles["BodyText"], fontSize=9, leading=12.5, textColor=colors.HexColor("#92400e"))

    assessment = triage.get("assessment") or {}
    pol = assessment.get("policy_context") or {}
    exp = assessment.get("expense_review") or {}
    wp = assessment.get("waiting_period_analysis") or {}
    outcome = assessment.get("screening_outcome") or triage.get("status") or "PRELIMINARY PRE-CHECK"

    story: list[Any] = []
    story.append(Paragraph("InsuraLife — Claim Eligibility &amp; Rejection-Risk Pre-Check Report", h1))
    story.append(
        Paragraph(
            f"Report ID: {_esc(claim_id[:12])} &nbsp;|&nbsp; Generated: {_esc(created_at[:19])} &nbsp;|&nbsp; Customer: {_esc(customer_name)}",
            small,
        )
    )
    story.append(Spacer(1, 5))

    # Sample test document banner if applicable
    if triage.get("is_sample_test_document") or pol.get("is_sample_test_document"):
        banner = Table(
            [[Paragraph("<b>FICTIONAL SAMPLE / TEST DOCUMENT NOTICE:</b> One or more uploaded documents are visibly marked as sample test records, NOT authentic hospital bills or insurer-issued policies.", warn_style)]],
            colWidths=[178 * mm],
        )
        banner.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#fef3c7")),
            ("BOX", (0, 0), (-1, -1), 0.8, colors.HexColor("#d97706")),
            ("PADDING", (0, 0), (-1, -1), 7),
        ]))
        story.append(banner)
        story.append(Spacer(1, 6))

    # Screening Outcome Callout
    outcome_tbl = Table(
        [
            [Paragraph(f"<b>PRELIMINARY SCREENING OUTCOME: {_esc(outcome)}</b>", body)],
            [Paragraph(_esc(assessment.get("screening_summary") or triage.get("notice") or ""), body)],
        ],
        colWidths=[178 * mm],
    )
    outcome_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#eff6ff")),
        ("BOX", (0, 0), (-1, -1), 0.8, colors.HexColor("#2563eb")),
        ("PADDING", (0, 0), (-1, -1), 7),
    ]))
    story.append(outcome_tbl)
    story.append(Spacer(1, 6))

    # Policy & Hospitalization Summary
    story.append(Paragraph("1. Claim &amp; Policy Context", h2))
    ctx_rows = [
        ["Evidence Reviewed", _esc(triage.get("evidence_name") or "Claim Packet"), "Hospital", _esc(triage.get("hospital_name") or "Not detected")],
        ["Admission / Discharge", f"{_esc(wp.get('admission_date') or '—')} to {_esc(wp.get('discharge_date') or '—')}", "Coverage Status", _esc(pol.get("coverage_status") or triage.get("policy_coverage_status") or "NO_POLICY")],
        ["Insurer & Plan", _esc(f"{pol.get('insurer_name') or 'Not on file'} — {pol.get('plan_name') or ''}".strip(" —")), "Policy Period", f"{_esc(pol.get('starts_on') or '—')} to {_esc(pol.get('ends_on') or '—')}"],
        ["Declared Sum Insured", _inr(pol.get("sum_insured") if pol.get("sum_insured") else None), "Issuer Authenticated", "Yes" if pol.get("issuer_authenticated") else "No (Customer-reported / Unverified)"],
    ]
    ctx_tbl = Table(ctx_rows, colWidths=[35 * mm, 54 * mm, 35 * mm, 54 * mm])
    ctx_tbl.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
        ("FONTNAME", (2, 0), (2, -1), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8.2),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d1d5db")),
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#f3f4f6")),
        ("BACKGROUND", (2, 0), (2, -1), colors.HexColor("#f3f4f6")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("PADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(ctx_tbl)

    # Checks Passed
    passed = assessment.get("checks_passed") or []
    if passed:
        story.append(Paragraph("2. Checks Passed", h2))
        for p in passed:
            story.append(Paragraph(f"• <b>{_esc(p['check'])}:</b> {_esc(p['detail'])}", body))

    # Potential Rejection / Coverage Concerns
    concerns = assessment.get("concerns") or []
    story.append(Paragraph(f"3. Potential Rejection &amp; Coverage Concerns ({len(concerns)})", h2))
    if not concerns:
        story.append(Paragraph("No material rejection or coverage concerns identified from currently available records.", body))
    else:
        for idx, c in enumerate(concerns, 1):
            story.append(
                Paragraph(
                    f"<b>{idx}. [{_esc(c['severity'])} | {_esc(c['status'])}] {_esc(c['title'])}</b><br/>"
                    f"<i>Why it matters:</i> {_esc(c['explanation'])}<br/>"
                    f"<i>Evidence triggered:</i> {_esc(c['evidence'])}<br/>"
                    f"<i>Policy clause:</i> {_esc(c['policy_clause'])}<br/>"
                    f"<i>What to do next:</i> {_esc(c['next_step'])}",
                    body,
                )
            )
            story.append(Spacer(1, 4))

    # Missing Evidence
    missing = assessment.get("missing_documents") or []
    if missing:
        story.append(Paragraph(f"4. Missing Evidence &amp; Pre-Submission Checklist ({len(missing)})", h2))
        for m in missing:
            story.append(Paragraph(f"• <b>[{_esc(m['priority'])}] {_esc(m['document'])}:</b> {_esc(m['reason'])} <i>Action: {_esc(m['action'])}</i>", body))

    # Claim Expense Review
    story.append(Paragraph("5. Claim Expense &amp; Out-of-Pocket Review", h2))
    oop_range = (
        f"{_inr(exp.get('possible_customer_oop_min'))} to {_inr(exp.get('possible_customer_oop_max'))}"
        if exp.get("possible_customer_oop_min") is not None
        else "Cannot estimate without active policy"
    )
    fin_rows = [
        ["Total Hospital Bill", _inr(exp.get("total_hospital_bill")), "Advance Paid", _inr(exp.get("advance_paid"))],
        ["Outstanding Balance", _inr(exp.get("outstanding_balance")), "Potentially Admissible", _inr(exp.get("potentially_admissible_charges"))],
        ["Potentially Excluded", _inr(exp.get("potentially_excluded_charges")), "Unknown (Needs Policy Check)", _inr(exp.get("unknown_amounts_requiring_policy_confirmation"))],
        ["Deductible / Co-pay", f"{_inr(exp.get('deductible'))} / {exp.get('copay_pct') if exp.get('copay_pct') is not None else 'N/A'}%", "Possible Out-of-Pocket", oop_range],
    ]
    fin_tbl = Table(fin_rows, colWidths=[38 * mm, 51 * mm, 42 * mm, 47 * mm])
    fin_tbl.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
        ("FONTNAME", (2, 0), (2, -1), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8.2),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d1d5db")),
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#f3f4f6")),
        ("BACKGROUND", (2, 0), (2, -1), colors.HexColor("#f3f4f6")),
        ("PADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(fin_tbl)
    story.append(Spacer(1, 4))
    story.append(Paragraph(_esc(exp.get("calculation_note") or ""), small))

    breakdown = exp.get("itemized_breakdown") or []
    if breakdown:
        story.append(Spacer(1, 4))
        item_rows = [[Paragraph("<b>Itemized Charge</b>", small), Paragraph("<b>Billed</b>", small), Paragraph("<b>Assessment</b>", small), Paragraph("<b>Policy Note</b>", small)]]
        for row in breakdown:
            item_rows.append([
                Paragraph(_esc(row["item"]), small),
                Paragraph(_inr(row["amount"]), small),
                Paragraph(_esc(row["status"].replace("_", " ")), small),
                Paragraph(_esc(row["note"]), small),
            ])
        it_tbl = Table(item_rows, colWidths=[44 * mm, 24 * mm, 34 * mm, 76 * mm], repeatRows=1)
        it_tbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e5e7eb")),
            ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#d1d5db")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("PADDING", (0, 0), (-1, -1), 4),
        ]))
        story.append(it_tbl)

    # Relevant Clauses & Limitations
    clauses = assessment.get("relevant_clauses") or []
    if clauses:
        story.append(Paragraph("6. Relevant Insurer Policy Clauses &amp; Regulatory Rules", h2))
        for cl in clauses:
            story.append(Paragraph(f"• <b>{_esc(cl['title'])}</b> ({_esc(cl['source'])}): {_esc(cl['summary'])}", small))

    story.append(Spacer(1, 8))
    disc = Table(
        [[Paragraph(f"<b>IMPORTANT LIMITATIONS &amp; DISCLAIMER:</b> {_esc(assessment.get('disclaimer') or triage.get('notice') or '')}", small)]],
        colWidths=[178 * mm],
    )
    disc.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f9fafb")),
        ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#9ca3af")),
        ("PADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(disc)

    doc.build(story)
    return buf.getvalue()
