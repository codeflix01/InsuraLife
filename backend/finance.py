"""InsuraFinance — Insurance Affordability, Policy Comparison, Renewal & Regulatory Rulebook.

Strictly educational / informational comparison using disclosed synthetic/configured
catalogues unless a real licensed insurer quote provider is configured and authenticated.
NEVER claims UIN approval, licensed insurer status, or binding live quotes.
"""
from __future__ import annotations
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
import json
from typing import Any

from india_rules_engine import classify_health_gst, get_india_rules_summary, match_indian_insurer_products

TWO_DP = Decimal("0.01")
ONE_RS = Decimal("1")


def _d(v: int | float | str) -> Decimal:
    return Decimal(str(v))


def _money2(v: Decimal) -> float:
    return float(v.quantize(TWO_DP, rounding=ROUND_HALF_UP))


def _rupee(v: Decimal) -> int:
    return int(v.quantize(ONE_RS, rounding=ROUND_HALF_UP))

IRDAI_RULEBOOK_META = {
    "rulebook_version": "2024.09-india-ref",
    "legal_review_required": True,
    "licensed_insurer_or_intermediary": False,
    "sources": [
        {
            "title": "IRDAI (Insurance Products) Regulations, 2024",
            "dated": "2024-03-20",
            "url": "https://aiia.gov.in/wp-content/uploads/2025/08/IRDAI-Health-Insurance-Regulations.pdf",
        },
        {
            "title": "IRDAI Master Circular on Health Insurance Business",
            "dated": "2024-05-29",
            "url": "https://www.caalley.com/irdai_mc/Master_Circular_on_Health_Insurance_Business_29052024.pdf",
        },
        {
            "title": "IRDAI Master Circular on Protection of Policyholders' Interests",
            "dated": "2024-09-05",
            "url": "https://caalley.com/irdai_mc/MC_Protection_of_Policyholders_interests_2024.pdf",
        },
    ],
    "key_rules": [
        "Individual claim history alone does not justify refusal to renew an active health insurance policy (subject to fraud/misrepresentation exceptions).",
        "No fresh medical underwriting at renewal when sum insured does not change; underwriting may apply strictly to the increased portion if enhancement is requested.",
        "Pre-existing disease (PED) waiting period capped at 36 months of continuous coverage under 2024 regulations; verify current wording and superseding circulars before live deployment.",
        "Newly added sum insured never retroactively covers prior or ongoing hospitalizations.",
    ],
}


def compare_policy_options(
    current_policy: dict | None,
    catalog_rows: list[dict],
    monthly_budget: int | None = None,
    sample_bills: list[int] | None = None,
    top_n_matched: int | None = None,
) -> dict:
    bills = sample_bills or [200000, 500000, 1200000]
    current_premium = int(current_policy["annual_premium"]) if current_policy else 0
    current_sum = int(current_policy["sum_insured"]) if current_policy else 0
    annual_budget = (monthly_budget * 12) if (monthly_budget and monthly_budget > 0) else None

    comparisons = []
    for row in catalog_rows:
        exclusions = (
            json.loads(row["exclusions_json"])
            if isinstance(row.get("exclusions_json"), str)
            else row.get("exclusions", [])
        )
        sum_insured = int(row["sum_insured"])
        annual_premium = int(row["annual_premium"])
        deductible = int(row.get("deductible", 0))
        copay_pct = int(row.get("copay_pct", 0))
        monthly_cost = _money2(_d(annual_premium) / Decimal("12"))
        delta_annual = (annual_premium - current_premium) if current_policy else annual_premium
        delta_monthly = _money2(_d(delta_annual) / Decimal("12"))

        scenarios = []
        for bill in bills:
            bill_d = _d(bill)
            ded_d = _d(deductible)
            si_d = _d(sum_insured)
            after_deductible = max(Decimal("0"), bill_d - ded_d)
            copay_amt = (after_deductible * _d(copay_pct) / Decimal("100")).quantize(ONE_RS, rounding=ROUND_HALF_UP)
            insurer_eligible = min(si_d, max(Decimal("0"), after_deductible - copay_amt))
            out_of_pocket = max(Decimal("0"), bill_d - insurer_eligible)
            scenarios.append(
                {
                    "hospital_bill": bill,
                    "estimated_insurer_share": _rupee(insurer_eligible),
                    "estimated_out_of_pocket": _rupee(out_of_pocket),
                    "coverage_gap": _rupee(max(Decimal("0"), bill_d - si_d)),
                }
            )

        budget_pct = _money2((_d(annual_premium) / _d(annual_budget)) * Decimal("100")) if annual_budget else None
        comparisons.append(
            {
                "product_code": row["product_code"],
                "version": row.get("version", 1),
                "name": row["name"],
                "sum_insured": sum_insured,
                "annual_premium": annual_premium,
                "monthly_cost": monthly_cost,
                "incremental_annual_cost": delta_annual,
                "incremental_monthly_cost": delta_monthly,
                "deductible": deductible,
                "copay_pct": copay_pct,
                "waiting_period_months": int(row.get("waiting_period_months", 36)),
                "sublimits": row.get("sublimits", ""),
                "exclusions": exclusions,
                "effective_from": row.get("effective_from", ""),
                "source_type": row.get("source_type", "SYNTHETIC_FIXTURE"),
                "quote_nature": "INFORMATIONAL_CATALOG_ILLUSTRATION",
                "is_current_tier": bool(current_policy and sum_insured == current_sum),
                "is_upgrade_option": bool(not current_policy or sum_insured > current_sum),
                "budget_impact_pct": budget_pct,
                "within_budget": (annual_premium <= annual_budget) if annual_budget else None,
                "out_of_pocket_scenarios": scenarios,
            }
        )

    matched_top = comparisons
    if annual_budget and top_n_matched:
        within = [c for c in comparisons if c["within_budget"]]
        matched_top = (within[-top_n_matched:] if len(within) >= top_n_matched else comparisons[:top_n_matched])
    elif top_n_matched:
        matched_top = comparisons[:top_n_matched]

    gst = classify_health_gst(policy_category="INDIVIDUAL")
    india_matched = match_indian_insurer_products(
        target_sum_insured=current_sum if current_sum >= 500000 else 1000000,
    )

    return {
        "policy_status": "ACTIVE" if current_policy else "NO_POLICY",
        "current_policy": (
            {
                "policy_number": current_policy.get("policy_number"),
                "version": current_policy.get("version", 1),
                "product_name": current_policy["product_name"],
                "sum_insured": current_sum,
                "annual_premium": current_premium,
                "starts_on": current_policy["starts_on"],
                "ends_on": current_policy["ends_on"],
                "deductible": current_policy.get("deductible", 0),
                "copay_pct": current_policy.get("copay_pct", 0),
            }
            if current_policy
            else None
        ),
        "assumptions": {
            "monthly_budget_entered": monthly_budget,
            "sample_hospital_bills": bills,
            "existing_policy_unchanged": True,
            "provider_quote_api_status": "NOT_CONFIGURED",
            "gst_rate_pct": float(gst["gst_rate_pct"]),
            "gst_status": gst["gst_status"],
            "gst_note": gst["note"],
            "waiting_period_caveat": "Enhanced sum insured carries product-specific waiting periods and never covers prior claims retrospectively.",
        },
        "options": matched_top,
        "all_options_count": len(comparisons),
        "india_insurer_products": india_matched["products"],
        "gst_classification": {**gst, "gst_rate_pct": float(gst["gst_rate_pct"])},
        "rulebook": IRDAI_RULEBOOK_META,
        "india_rules": get_india_rules_summary(),
        "disclaimer": (
            "Company-specific Indian product clauses are sourced from official insurer portals with 'Quote needed' where no live feed exists. "
            "Illustrative scenario tiers use disclosed synthetic sample premiums — NOT regulated financial advice or binding insurer quotes."
        ),
    }


def simulate_hospital_bill(
    *,
    bill_amount: int | float,
    sum_insured: int | float = 1000000,
    deductible: int | float = 0,
    copay_pct: int | float = 0,
    non_payable_items: int | float = 0,
    room_rent_actual: int | float = 0,
    room_rent_limit: int | float = 0,
    sublimit_cap: int | float | None = None,
    remaining_sum_insured: int | float | None = None,
    restoration_available: bool = False,
    waiting_period_active: bool = False,
    policy_category: str = "INDIVIDUAL",
    as_of_date: date | str | None = None,
) -> dict[str, Any]:
    """Deterministic Decimal-safe Indian hospital bill out-of-pocket simulator.

    Order of operations matches standard Indian health policy wording:
      1. Remove non-payable consumables/excluded items (unless consumables rider covers them)
      2. Apply proportionate room-rent deduction ONLY when room_rent_limit > 0 and room_rent_actual > room_rent_limit
      3. Apply optional procedure/disease sub-limit cap
      4. Apply deductible
      5. Apply co-pay percentage on remaining admissible amount
      6. Cap conditional insurer share at available remaining sum insured (+ optional restoration if exhausted)
    Guarantees exact rupee conservation: conditional_insurer_share + estimated_customer_oop == bill_amount.
    """
    bill_d = max(Decimal("0"), _d(bill_amount))
    si_d = max(Decimal("0"), _d(sum_insured))
    rem_si_d = max(Decimal("0"), _d(remaining_sum_insured)) if remaining_sum_insured is not None else si_d
    ded_d = max(Decimal("0"), _d(deductible))
    copay_d = min(Decimal("100"), max(Decimal("0"), _d(copay_pct)))
    non_pay_d = min(bill_d, max(Decimal("0"), _d(non_payable_items)))

    warnings: list[str] = []
    unresolved_terms: list[str] = []

    if waiting_period_active:
        warnings.append(
            "Selected waiting period is marked ACTIVE — claims for conditions still within initial (30-day), "
            "specific-disease (24-month), or PED (up to 36-month) waiting periods are typically non-admissible under policy wording."
        )

    # Step 1: Non-payable consumables
    admissible = max(Decimal("0"), bill_d - non_pay_d)

    # Step 2: Room-rent proportionate deduction (only when room rent exceeds contractual cap)
    prop_deduction = Decimal("0")
    room_ratio = Decimal("1")
    rr_act = max(Decimal("0"), _d(room_rent_actual))
    rr_lim = max(Decimal("0"), _d(room_rent_limit))
    if rr_lim > Decimal("0") and rr_act > rr_lim:
        room_ratio = rr_lim / rr_act
        after_room = (admissible * room_ratio).quantize(ONE_RS, rounding=ROUND_HALF_UP)
        prop_deduction = max(Decimal("0"), admissible - after_room)
        admissible = after_room
        warnings.append(
            f"Room-rent proportionate deduction applied ({_money2(room_ratio * Decimal('100'))}% admissible ratio because actual room ₹{_rupee(rr_act):,}/day exceeded policy cap ₹{_rupee(rr_lim):,}/day)."
        )

    # Step 3: Optional procedure/disease sub-limit cap
    sublimit_reduction = Decimal("0")
    if sublimit_cap is not None and _d(sublimit_cap) > Decimal("0"):
        sub_d = _d(sublimit_cap)
        if admissible > sub_d:
            sublimit_reduction = admissible - sub_d
            admissible = sub_d
            warnings.append(f"Disease/procedure sub-limit cap of ₹{_rupee(sub_d):,} applied.")

    # Step 4: Deductible
    deductible_applied = min(admissible, ded_d)
    after_deductible = max(Decimal("0"), admissible - deductible_applied)

    # Step 5: Co-pay percentage
    copay_amount = (after_deductible * copay_d / Decimal("100")).quantize(ONE_RS, rounding=ROUND_HALF_UP)
    after_copay = max(Decimal("0"), after_deductible - copay_amount)

    # Step 6: Sum insured & optional restoration mechanics
    base_covered = min(rem_si_d, after_copay)
    shortfall_after_base = max(Decimal("0"), after_copay - base_covered)
    restoration_used = Decimal("0")
    if restoration_available and shortfall_after_base > Decimal("0") and si_d > Decimal("0"):
        restoration_used = min(si_d, shortfall_after_base)
        warnings.append(
            f"Automatic restoration assumption used ₹{_rupee(restoration_used):,} (verify whether your exact policy wording allows restoration for same/related illness on the same hospitalization)."
        )

    conditional_insurer_share = base_covered + restoration_used
    if waiting_period_active:
        conditional_insurer_share = Decimal("0")
        restoration_used = Decimal("0")
        base_covered = Decimal("0")

    estimated_customer_oop = max(Decimal("0"), bill_d - conditional_insurer_share)
    sum_insured_exhausted = max(Decimal("0"), after_copay - conditional_insurer_share) if not waiting_period_active else Decimal("0")

    gst = classify_health_gst(policy_category=policy_category, as_of=as_of_date)
    unresolved_terms.append("Final claim admissibility depends on exact hospital network status, itemized tariff, and insurer/TPA adjudication.")

    return {
        "inputs": {
            "bill_amount": _rupee(bill_d),
            "sum_insured": _rupee(si_d),
            "remaining_sum_insured": _rupee(rem_si_d),
            "deductible": _rupee(ded_d),
            "copay_pct": float(copay_d),
            "non_payable_items": _rupee(non_pay_d),
            "room_rent_actual": _rupee(rr_act),
            "room_rent_limit": _rupee(rr_lim),
            "sublimit_cap": _rupee(_d(sublimit_cap)) if (sublimit_cap is not None and _d(sublimit_cap) > 0) else None,
            "restoration_available": restoration_available,
            "waiting_period_active": waiting_period_active,
        },
        "conditional_insurer_share": _rupee(conditional_insurer_share),
        "estimated_customer_oop": _rupee(estimated_customer_oop),
        "breakdown": {
            "non_payable_deducted": _rupee(non_pay_d),
            "room_rent_proportionate_deduction": _rupee(prop_deduction),
            "sublimit_reduction": _rupee(sublimit_reduction),
            "deductible_applied": _rupee(deductible_applied),
            "copay_amount": _rupee(copay_amount),
            "base_sum_insured_used": _rupee(base_covered),
            "restoration_used": _rupee(restoration_used),
            "sum_insured_exhausted_shortfall": _rupee(sum_insured_exhausted),
        },
        "gst_classification": {**gst, "gst_rate_pct": float(gst["gst_rate_pct"])},
        "warnings": warnings,
        "unresolved_terms": unresolved_terms,
        "disclaimer": (
            "Deterministic educational OOP simulation based on user-entered assumptions and standard Indian wording order. "
            "NOT an insurer claim guarantee or cashless pre-authorization."
        ),
    }


def project_future_health_budget(
    *,
    base_annual_premium: int | float = 15000,
    monthly_income: int | float | None = None,
    policy_category: str = "INDIVIDUAL",
    as_of_date: date | str | None = None,
    medical_inflation_pct: float = 12.0,
    premium_escalation_pct: float = 8.0,
    shock_bill_today: int = 500000,
) -> dict[str, Any]:
    """3-, 5-, and 10-year illustrative affordability & medical inflation scenarios with India effective-date GST."""
    gst = classify_health_gst(policy_category=policy_category, as_of=as_of_date)
    gst_mult = Decimal("1") + (gst["gst_rate_pct"] / Decimal("100"))
    base_d = max(Decimal("0"), _d(base_annual_premium))
    first_year_with_gst = (base_d * gst_mult).quantize(ONE_RS, rounding=ROUND_HALF_UP)

    prem_g = Decimal("1") + (_d(premium_escalation_pct) / Decimal("100"))
    med_g = Decimal("1") + (_d(medical_inflation_pct) / Decimal("100"))
    shock_d = max(Decimal("0"), _d(shock_bill_today))

    horizons = []
    for yrs in (3, 5, 10):
        proj_prem = (first_year_with_gst * (prem_g ** yrs)).quantize(ONE_RS, rounding=ROUND_HALF_UP)
        proj_bill = (shock_d * (med_g ** yrs)).quantize(ONE_RS, rounding=ROUND_HALF_UP)
        horizons.append({
            "years": yrs,
            "assumed_annual_premium": _rupee(proj_prem),
            "assumed_monthly_premium": _money2(proj_prem / Decimal("12")),
            "projected_hospital_bill_shock": _rupee(proj_bill),
            "note": f"Assumes {premium_escalation_pct:.0f}%/yr illustrative premium growth and {medical_inflation_pct:.0f}%/yr medical inflation (NOT a carrier rate guarantee).",
        })

    affordability_pct = None
    affordability_note = "Enter optional monthly income to evaluate premium share of household budget."
    if monthly_income and float(monthly_income) > 0:
        inc_d = _d(monthly_income)
        monthly_prem = first_year_with_gst / Decimal("12")
        affordability_pct = _money2((monthly_prem / inc_d) * Decimal("100"))
        if affordability_pct <= 5.0:
            affordability_note = f"Estimated monthly premium is {affordability_pct}% of declared monthly income (generally manageable range)."
        elif affordability_pct <= 10.0:
            affordability_note = f"Estimated monthly premium is {affordability_pct}% of declared monthly income — consider comparing higher deductible or a super-top-up pair."
        else:
            affordability_note = f"Estimated monthly premium exceeds 10% ({affordability_pct}%) of declared monthly income — review deductible / super-top-up trade-offs carefully."

    return {
        "base_annual_premium_ex_tax": _rupee(base_d),
        "first_year_annual_premium_with_gst": _rupee(first_year_with_gst),
        "first_year_monthly_premium": _money2(first_year_with_gst / Decimal("12")),
        "gst_classification": {**gst, "gst_rate_pct": float(gst["gst_rate_pct"])},
        "affordability_pct_of_income": affordability_pct,
        "affordability_note": affordability_note,
        "horizons": horizons,
        "super_topup_note": (
            "Pairing a base ₹5L–₹10L plan with a ₹25L–₹50L super-top-up (deductible matching base cover) "
            "can help buffer ₹10L–₹20L catastrophic bills; verify exact aggregate-deductible wording with the insurer."
        ),
        "disclaimer": "All multi-year projections are user-configurable planning assumptions, NOT binding insurer rates.",
    }


def critical_event_renewal_explainer(current_sum: int = 100000, suggested_sum: int = 150000) -> dict:
    """Explain future coverage adequacy after a verified critical event without making medical predictions."""
    return {
        "current_sum_insured": current_sum,
        "suggested_renewal_comparison": suggested_sum,
        "additional_buffer": max(0, suggested_sum - current_sum),
        "explanation": (
            f"Following a verified serious health event, reviewing whether ₹{current_sum:,} remains adequate "
            f"versus ₹{suggested_sum:,} at renewal helps plan for potential future hospitalization costs. "
            "InsuraLife does NOT predict that another cardiac event will occur, does NOT change your active "
            "policy or premium automatically, and cannot backdate new coverage to past events."
        ),
        "conditions": [
            "Existing active policy renewal cannot be refused solely due to an individual claim.",
            "Underwriting and product-specific waiting periods may apply strictly to the additional sum insured.",
            "Any binding offer requires authorized insurer underwriting and your explicit acceptance.",
        ],
    }
