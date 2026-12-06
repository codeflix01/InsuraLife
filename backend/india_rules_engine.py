"""India Health Insurance Effective-Dated Rules Engine & Schema-Validated Company Policy Registry.

Provides:
  1. Effective-dated Indian regulatory rules (IRDAI 2024 PED 36-month cap, 60-month moratorium,
     30-day free-look, 1-hour cashless pre-auth / 3-hour final discharge insurer service standards,
     Bima Bharosa grievance resource, DPDP phased commencement, and Department of Financial Services
     GST exemption on individual/family-floater health policies effective 22 September 2025).
  2. Pydantic-validated Indian health-insurance product registry loaded from `backend/data/insurer_products.json`
     citing official insurer wording, Customer Information Sheet (CIS) portals, verified allowlisted quote entry URLs,
     UIN/version metadata, room-rent/sub-limit/PED/restoration rules, stale/unavailable handling, and explicit
     `QUOTE_NEEDED_NO_LIVE_FEED` pricing status (NEVER invents live insurer quotes).
  3. Strict official domain allowlist & safe-redirect verification (`validate_official_insurer_url`) + controlled
     source refresh with retry/backoff (`refresh_insurer_product_sources`) without bypassing WAF/CAPTCHA.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
import json
from pathlib import Path
import ssl
import time
from typing import Any, Literal
import urllib.error
import urllib.parse
import urllib.request

from pydantic import BaseModel, Field

GST_EXEMPTION_EFFECTIVE_DATE = date(2025, 9, 22)
REGISTRY_PATH = Path(__file__).resolve().parent / "data" / "insurer_products.json"
STALE_AFTER_DAYS = 90

# Strict allowlist of official Indian insurer hosts — blocks malicious redirect substitution & arbitrary URLs
OFFICIAL_INSURER_ALLOWED_HOSTS: set[str] = {
    "www.hdfcergo.com",
    "hdfcergo.com",
    "www.nivabupa.com",
    "nivabupa.com",
    "www.careinsurance.com",
    "careinsurance.com",
    "www.starhealth.in",
    "starhealth.in",
    "www.adityabirlacapital.com",
    "adityabirlacapital.com",
    "www.adityabirlahealthinsurance.com",
    "adityabirlahealthinsurance.com",
    "www.icicilombard.com",
    "icicilombard.com",
    "www.tataaig.com",
    "tataaig.com",
    "www.manipalcigna.com",
    "manipalcigna.com",
}

PHI_QUERY_KEYS = {"name", "patient", "email", "phone", "mobile", "dob", "aadhaar", "pan", "abha", "diagnosis", "disease", "hba1c", "report"}


class InsurerProductRecord(BaseModel):
    insurer_id: str
    insurer: str
    product_id: str
    product_name: str
    uin: str
    variant: str = ""
    wording_version: str
    effective_date: str
    source_updated_at: str
    last_checked_at: str
    source_url: str
    official_wording_url: str
    official_cis_url: str
    official_quote_url: str
    allowed_hosts: list[str] = Field(default_factory=list)
    quote_link_scope: Literal["product_specific", "insurer_quote_portal", "insurer_general"] = "insurer_general"
    quote_cta_label: str = "Visit insurer to get a quote"
    url_verification_status: str = "UNVERIFIED_OFFLINE_SNAPSHOT"
    discovery_status: Literal["ACTIVE_REFERENCE", "CONFIRM_CURRENT_OFFERING", "STALE_CONFIRM_ON_SITE", "UNAVAILABLE"] = "ACTIVE_REFERENCE"
    sum_insured_options: list[int]
    default_sum_insured: int
    room_rent_limit: str
    room_rent_cap_pct: float | None = None
    ped_waiting_months: int
    specific_disease_waiting_months: int
    initial_waiting_days: int
    copay_pct: int = 0
    deductible_options: list[int] = Field(default_factory=lambda: [0])
    default_deductible: int = 0
    restoration: str
    day_care: str
    pre_post_hospitalization_days: str
    ayush_cover: str
    opd_maternity_note: str
    portability_migration: str
    exclusions_summary: list[str] = Field(default_factory=list)
    unknown_fields: list[str] = Field(default_factory=list)
    data_provenance: str
    pricing_status: str = "QUOTE_NEEDED_NO_LIVE_FEED"
    live_quote_available: bool = False
    policy_category: str = "INDIVIDUAL"


class InsurerProductRegistry(BaseModel):
    schema_version: str
    registry_updated_at: str
    jurisdiction: str = "India"
    live_quote_feed_connected: bool = False
    provenance_note: str
    products: list[InsurerProductRecord]


def validate_official_insurer_url(url: str, allowed_hosts: list[str] | set[str] | None = None) -> dict[str, Any]:
    """Validate that a quote or CIS URL is HTTPS, on an allowlisted official insurer domain, and carries no PHI query params."""
    if not url or not isinstance(url, str):
        return {"valid": False, "reason": "Empty URL", "host": ""}
    parsed = urllib.parse.urlparse(url.strip())
    if parsed.scheme != "https":
        return {"valid": False, "reason": "Only HTTPS official insurer URLs are permitted", "host": parsed.hostname or ""}
    host = (parsed.hostname or "").lower()
    permitted = {h.lower() for h in (allowed_hosts or OFFICIAL_INSURER_ALLOWED_HOSTS)}
    # Also enforce global allowlist so a single bad JSON edit cannot sneak in a phishing domain
    effective_allowed = permitted.intersection(OFFICIAL_INSURER_ALLOWED_HOSTS)
    if host not in effective_allowed:
        return {"valid": False, "reason": f"Host '{host}' is not on the official Indian insurer allowlist", "host": host}
    qs_keys = {k.lower() for k in urllib.parse.parse_qs(parsed.query).keys()}
    phi_found = qs_keys.intersection(PHI_QUERY_KEYS)
    if phi_found:
        return {"valid": False, "reason": f"Quote URL must not contain customer PHI query parameters: {sorted(phi_found)}", "host": host}
    return {"valid": True, "reason": "Allowlisted official HTTPS insurer host", "host": host, "url": url.strip()}


def load_insurer_product_registry(path: Path | None = None) -> InsurerProductRegistry:
    reg_file = path or REGISTRY_PATH
    raw = json.loads(reg_file.read_text(encoding="utf-8"))
    registry = InsurerProductRegistry.model_validate(raw)
    # Enforce URL allowlist invariant on every loaded product
    for p in registry.products:
        q_check = validate_official_insurer_url(p.official_quote_url, p.allowed_hosts)
        if not q_check["valid"]:
            raise ValueError(f"Invalid official_quote_url for {p.product_id}: {q_check['reason']}")
        c_check = validate_official_insurer_url(p.official_cis_url, p.allowed_hosts)
        if not c_check["valid"]:
            raise ValueError(f"Invalid official_cis_url for {p.product_id}: {c_check['reason']}")
    return registry


def _compute_staleness(last_checked_at: str, discovery_status: str) -> tuple[bool, str | None]:
    if discovery_status in {"UNAVAILABLE", "STALE_CONFIRM_ON_SITE", "CONFIRM_CURRENT_OFFERING"}:
        return True, "Confirm current offering and latest UIN directly on the insurer website."
    try:
        dt = datetime.fromisoformat(last_checked_at.replace("Z", "+00:00"))
        age_days = (datetime.now(timezone.utc) - dt).days
        if age_days > STALE_AFTER_DAYS:
            return True, f"Reference snapshot is {age_days} days old — confirm current offering on insurer website."
    except Exception:
        return True, "Snapshot check date unavailable — confirm current offering on insurer website."
    return False, None


_CACHED_REGISTRY: InsurerProductRegistry = load_insurer_product_registry()
INDIA_INSURER_PRODUCTS: list[dict[str, Any]] = [p.model_dump() for p in _CACHED_REGISTRY.products]


def get_product_by_id(product_id: str) -> dict[str, Any] | None:
    reg = load_insurer_product_registry()
    for p in reg.products:
        if p.product_id == product_id:
            return p.model_dump()
    return None


def refresh_insurer_product_sources(timeout_seconds: int = 6, max_retries: int = 2) -> dict[str, Any]:
    """Controlled, polite source-URL verification job with retry/backoff & redirect-host validation.

    Does NOT scrape protected quote pages, submit forms, or bypass login/WAF/CAPTCHA.
    Records honest status for every official quote URL and updates `last_checked_at`.
    """
    reg = load_insurer_product_registry()
    ctx = ssl.create_default_context()
    checked_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    results: list[dict[str, Any]] = []

    for prod in reg.products:
        status_label = "UNVERIFIED_OFFLINE_SNAPSHOT"
        final_host = ""
        http_code: int | None = None
        note = ""
        for attempt in range(max_retries):
            try:
                req = urllib.request.Request(
                    prod.official_quote_url,
                    method="GET",
                    headers={"User-Agent": "InsuraLife-PolicyRegistry-Verifier/1.0 (+official-url-check)"},
                )
                with urllib.request.urlopen(req, timeout=timeout_seconds, context=ctx) as resp:
                    http_code = resp.status
                    final_url = resp.geturl()
                    chk = validate_official_insurer_url(final_url, prod.allowed_hosts)
                    final_host = chk["host"]
                    if chk["valid"] and 200 <= http_code < 400:
                        status_label = "HTTP_200_VERIFIED"
                        prod.discovery_status = "ACTIVE_REFERENCE"
                        note = f"Verified HTTP {http_code} on allowlisted host {final_host}"
                    else:
                        status_label = "REDIRECT_HOST_REJECTED"
                        prod.discovery_status = "CONFIRM_CURRENT_OFFERING"
                        note = f"Redirected to non-allowlisted host ({final_host}); blocked for safety."
                    break
            except urllib.error.HTTPError as exc:
                http_code = exc.code
                final_host = urllib.parse.urlparse(exc.geturl() or prod.official_quote_url).hostname or ""
                if exc.code in {401, 403, 429, 503}:
                    status_label = "JS_OR_WAF_PROTECTED_OFFICIAL_HOST"
                    prod.discovery_status = "ACTIVE_REFERENCE"
                    note = f"Official host returned HTTP {exc.code} (JS/WAF protected — not bypassed)."
                    break
                status_label = f"HTTP_{exc.code}_CONFIRM_ON_SITE"
                prod.discovery_status = "CONFIRM_CURRENT_OFFERING"
                note = f"Returned HTTP {exc.code}; confirm current offering on insurer website."
                break
            except Exception as exc:
                if attempt + 1 < max_retries:
                    time.sleep(0.5 * (attempt + 1))
                    continue
                status_label = "TIMEOUT_CONFIRM_ON_INSURER_SITE"
                prod.discovery_status = "CONFIRM_CURRENT_OFFERING"
                note = f"Verification check could not complete ({type(exc).__name__}); confirm current offering on insurer website."

        prod.url_verification_status = status_label
        prod.last_checked_at = checked_at
        results.append({
            "product_id": prod.product_id,
            "insurer": prod.insurer,
            "official_quote_url": prod.official_quote_url,
            "http_code": http_code,
            "final_host": final_host,
            "url_verification_status": status_label,
            "discovery_status": prod.discovery_status,
            "note": note,
        })

    reg.registry_updated_at = checked_at
    REGISTRY_PATH.write_text(json.dumps(reg.model_dump(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {
        "refreshed_at": checked_at,
        "checked_count": len(results),
        "results": results,
        "notice": "Official insurer domain availability checked politely without scraping or bypassing anti-bot controls.",
    }


INDIA_RULES_REGISTRY: list[dict[str, Any]] = [
    {
        "rule_id": "INDIA_GST_HEALTH_EXEMPTION_2025",
        "title": "GST Exemption on Individual & Family Floater Health Insurance",
        "jurisdiction": "India",
        "effective_date": "2025-09-22",
        "applies_to": ["INDIVIDUAL", "FAMILY_FLOATER", "SENIOR_CITIZEN_INDIVIDUAL"],
        "summary": (
            "Individual and family floater health insurance premiums are GST exempt (0%) effective "
            "22 September 2025. Group / employer-sponsored health insurance policies may follow different "
            "GST treatment (verify current CBIC notification and insurer invoice)."
        ),
        "source_url": "https://financialservices.gov.in/exemption-gst-all-individual-life-insurance-and-health-insurance-policies",
        "retrieved_date": "2026-12-03",
        "confidence": "OFFICIAL_GOV_NOTICE",
    },
    {
        "rule_id": "IRDAI_PED_WAIT_36M_2024",
        "title": "Pre-Existing Disease (PED) Waiting Period Cap (36 Months)",
        "jurisdiction": "India",
        "effective_date": "2024-04-01",
        "applies_to": ["INDIVIDUAL", "FAMILY_FLOATER"],
        "summary": (
            "Under the IRDAI (Insurance Products) Regulations, 2024 framework, the maximum PED waiting "
            "period is capped at 36 months of continuous coverage (some products offer shorter 24/36-month terms "
            "or PED-reduction riders; older pre-2024 policy schedules must be checked individually)."
        ),
        "source_url": "https://irdai.gov.in/",
        "retrieved_date": "2026-12-03",
        "confidence": "OFFICIAL_REGULATOR",
    },
    {
        "rule_id": "IRDAI_MORATORIUM_60M_2024",
        "title": "60-Month Health Insurance Moratorium Period",
        "jurisdiction": "India",
        "effective_date": "2024-04-01",
        "applies_to": ["INDIVIDUAL", "FAMILY_FLOATER"],
        "summary": (
            "After 60 months of continuous coverage (including portability/migration continuity credits), "
            "no health policy/claim may be contested on grounds of non-disclosure or misrepresentation "
            "except for established fraud."
        ),
        "source_url": "https://irdai.gov.in/",
        "retrieved_date": "2026-12-03",
        "confidence": "OFFICIAL_REGULATOR",
    },
    {
        "rule_id": "IRDAI_FREE_LOOK_30D_2024",
        "title": "30-Day Free-Look Cancellation Period",
        "jurisdiction": "India",
        "effective_date": "2024-04-01",
        "applies_to": ["INDIVIDUAL", "FAMILY_FLOATER"],
        "summary": (
            "Policyholders receive a 30-day free-look period from receipt of the policy document to review "
            "terms and request cancellation with eligible refund adjustments."
        ),
        "source_url": "https://irdai.gov.in/",
        "retrieved_date": "2026-12-03",
        "confidence": "OFFICIAL_REGULATOR",
    },
    {
        "rule_id": "IRDAI_CASHLESS_SLA_2024",
        "title": "Insurer Cashless Turnaround Service Standards (1 Hr Pre-Auth / 3 Hr Discharge)",
        "jurisdiction": "India",
        "effective_date": "2024-05-29",
        "applies_to": ["INDIVIDUAL", "FAMILY_FLOATER", "GROUP"],
        "summary": (
            "IRDAI Master Circular on Health Insurance Business sets insurer-facing turnaround standards: "
            "decision on cashless authorization within 1 hour and final discharge authorization within 3 hours "
            "from hospital request. InsuraLife is a preparation companion and cannot approve cashless claims itself."
        ),
        "source_url": "https://irdai.gov.in/",
        "retrieved_date": "2026-12-03",
        "confidence": "OFFICIAL_REGULATOR",
    },
    {
        "rule_id": "IRDAI_BIMA_BHAROSA_GRIEVANCE",
        "title": "Bima Bharosa & Insurance Ombudsman Grievance Escalation",
        "jurisdiction": "India",
        "effective_date": "2024-09-05",
        "applies_to": ["ALL"],
        "summary": (
            "If an insurer fails to resolve a claim/servicing grievance within regulatory timelines, "
            "policyholders may escalate via the official IRDAI Bima Bharosa portal or Insurance Ombudsman."
        ),
        "source_url": "https://bimabharosa.irdai.gov.in/Home/FAQ",
        "retrieved_date": "2026-12-03",
        "confidence": "OFFICIAL_REGULATOR",
    },
    {
        "rule_id": "INDIA_DPDP_PRIVACY_FRAMEWORK",
        "title": "Digital Personal Data Protection (DPDP) Act & Phased Rules Notice",
        "jurisdiction": "India",
        "effective_date": "2025-11-13",
        "applies_to": ["ALL"],
        "summary": (
            "Health documents require explicit, granular customer consent, data minimization, access/correction/erasure "
            "controls, and strict security safeguards aligned with phased DPDP Act/Rules commencement."
        ),
        "source_url": "https://www.meity.gov.in/",
        "retrieved_date": "2026-12-03",
        "confidence": "OFFICIAL_GOV_PORTAL",
    },
]


def classify_health_gst(
    policy_category: str = "INDIVIDUAL",
    as_of: date | str | None = None,
) -> dict[str, Any]:
    """Effective-date Indian GST classification for health insurance premiums."""
    if isinstance(as_of, str) and as_of.strip():
        try:
            ref_date = date.fromisoformat(as_of.strip()[:10])
        except ValueError:
            ref_date = date.today()
    elif isinstance(as_of, date):
        ref_date = as_of
    else:
        ref_date = date.today()

    cat = (policy_category or "INDIVIDUAL").strip().upper()
    if cat in {"INDIVIDUAL", "FAMILY_FLOATER", "SENIOR_CITIZEN_INDIVIDUAL"}:
        if ref_date >= GST_EXEMPTION_EFFECTIVE_DATE:
            return {
                "policy_category": cat,
                "effective_date_evaluated": ref_date.isoformat(),
                "gst_rate_pct": Decimal("0"),
                "gst_status": "EXEMPT_0_PCT",
                "rule_id": "INDIA_GST_HEALTH_EXEMPTION_2025",
                "source_url": "https://financialservices.gov.in/exemption-gst-all-individual-life-insurance-and-health-insurance-policies",
                "note": "Individual/family floater health insurance premium is GST exempt (0%) effective 22 September 2025.",
            }
        return {
            "policy_category": cat,
            "effective_date_evaluated": ref_date.isoformat(),
            "gst_rate_pct": Decimal("18"),
            "gst_status": "HISTORICAL_18_PCT_PRE_EXEMPTION",
            "rule_id": "INDIA_GST_HEALTH_EXEMPTION_2025",
            "source_url": "https://financialservices.gov.in/exemption-gst-all-individual-life-insurance-and-health-insurance-policies",
            "note": "Date precedes 22 September 2025 exemption; historical 18% GST rate applied.",
        }

    if cat in {"GROUP", "CORPORATE_GROUP"}:
        return {
            "policy_category": cat,
            "effective_date_evaluated": ref_date.isoformat(),
            "gst_rate_pct": Decimal("18"),
            "gst_status": "GROUP_POLICY_VERIFY_INVOICE_18_PCT",
            "rule_id": "INDIA_GST_HEALTH_EXEMPTION_2025",
            "source_url": "https://financialservices.gov.in/exemption-gst-all-individual-life-insurance-and-health-insurance-policies",
            "note": "Group health policies are not covered by the individual/family-floater exemption; verify exact insurer tax invoice.",
        }

    return {
        "policy_category": cat,
        "effective_date_evaluated": ref_date.isoformat(),
        "gst_rate_pct": Decimal("0"),
        "gst_status": "VERIFY_PRODUCT_TAX_CATEGORY",
        "rule_id": "INDIA_GST_HEALTH_EXEMPTION_2025",
        "source_url": "https://financialservices.gov.in/exemption-gst-all-individual-life-insurance-and-health-insurance-policies",
        "note": "Confirm tax category against insurer quote/invoice for specialized or hybrid riders.",
    }


def get_india_rules_summary(policy_category: str = "INDIVIDUAL", as_of: date | str | None = None) -> dict[str, Any]:
    gst = classify_health_gst(policy_category=policy_category, as_of=as_of)
    return {
        "jurisdiction": "India",
        "effective_date_evaluated": gst["effective_date_evaluated"],
        "gst_classification": {
            **gst,
            "gst_rate_pct": float(gst["gst_rate_pct"]),
        },
        "contract_dominance_hierarchy": [
            "1. Individual Issued Policy Schedule & Endorsements (highest priority)",
            "2. Exact Product Policy Wording & Customer Information Sheet (CIS) for the issued UIN/version",
            "3. Applicable IRDAI Regulations & Ministry of Finance / DFS Notifications by effective date",
        ],
        "rules": INDIA_RULES_REGISTRY,
        "disclaimer": (
            "Informational regulatory & product reference compiled from official Indian portals. "
            "InsuraLife is NOT an IRDAI-licensed insurer or broker; verify exact UIN wording, live quotes, "
            "and current circulars before purchasing or filing a binding claim."
        ),
    }


def match_indian_insurer_products(
    *,
    target_sum_insured: int = 1000000,
    prefer_zero_copay: bool = True,
    prefer_no_room_cap: bool = True,
    declared_conditions: list[str] | None = None,
    provisional_score: int | None = None,
    policy_category: str = "INDIVIDUAL",
) -> dict[str, Any]:
    """Match schema-validated Indian health-insurance products transparently without fabricating quotes."""
    registry = load_insurer_product_registry()
    gst = classify_health_gst(policy_category=policy_category)
    has_ped_or_elevated = bool(declared_conditions) or (provisional_score is not None and provisional_score >= 35)

    ranked: list[dict[str, Any]] = []
    for rec in registry.products:
        prod = rec.model_dump()
        reasons: list[str] = []
        fit_score = 50
        if target_sum_insured in prod["sum_insured_options"]:
            fit_score += 15
            reasons.append(f"Offers ₹{target_sum_insured // 100000}L sum insured tier.")
        elif any(si >= target_sum_insured for si in prod["sum_insured_options"]):
            fit_score += 8
            reasons.append(f"Supports higher cover tiers up to ₹{max(prod['sum_insured_options']) // 100000}L.")
        if prefer_zero_copay and prod["copay_pct"] == 0:
            fit_score += 12
            reasons.append("0% standard co-pay in base wording.")
        if prefer_no_room_cap and prod["room_rent_cap_pct"] is None:
            fit_score += 12
            reasons.append("No room-rent percentage cap (helps avoid proportionate deductions).")
        else:
            reasons.append(f"Room-rent note: {prod['room_rent_limit']}")
        if has_ped_or_elevated:
            note_l = f"{prod.get('opd_maternity_note', '')} {prod.get('restoration', '')}".lower()
            if any(k in note_l for k in ("chronic", "jumpstart", "instant cover", "unlimited")):
                fit_score += 6
                reasons.append(
                    f"Updated health-profile match (screening concern {provisional_score}/100): offers restoration / chronic-care rider options worth comparing on official portal."
                    if provisional_score is not None
                    else "Offers restoration / chronic-care rider options worth comparing on official portal."
                )
            reasons.append(
                f"Standard PED waiting period: {prod['ped_waiting_months']} months (confirm exact underwriting with {prod['insurer']})."
            )
        is_stale, staleness_notice = _compute_staleness(prod["last_checked_at"], prod["discovery_status"])
        url_check = validate_official_insurer_url(prod["official_quote_url"], prod["allowed_hosts"])
        cta_label = (
            "Get Official Quote"
            if prod["quote_link_scope"] in {"product_specific", "insurer_quote_portal"}
            else "Visit insurer to get a quote"
        )
        ranked.append({
            **prod,
            "gst_rate_pct": float(gst["gst_rate_pct"]),
            "gst_status": gst["gst_status"],
            "fit_label": "Educational fit check",
            "fit_score": min(99, fit_score),
            "why_matched": reasons,
            "premium_display": "Official quote needed",
            "quote_cta_label": cta_label,
            "quote_url_verified_allowlist": url_check["valid"],
            "quote_destination_host": url_check["host"],
            "needs_site_confirmation": is_stale,
            "staleness_notice": staleness_notice,
            "source_verification_note": (
                f"Reference clauses from {prod['insurer']} official portal ({prod['wording_version']}, UIN {prod['uin']}). "
                "Live premium is not connected — get your exact quote directly on the insurer website."
            ),
        })

    ranked.sort(key=lambda x: (-x["fit_score"], x["insurer"]))
    return {
        "schema_version": registry.schema_version,
        "registry_updated_at": registry.registry_updated_at,
        "products": ranked,
        "count": len(ranked),
        "gst_classification": {**gst, "gst_rate_pct": float(gst["gst_rate_pct"])},
        "live_quote_feed_connected": False,
        "buying_steps": [
            "Choose covered members and city/location on the insurer website",
            "Complete the insurer's official quote & proposal form",
            "Disclose your medical history accurately",
            "Review the Customer Information Sheet (CIS) and policy wording",
            "Pay the insurer directly only if you accept their official offer",
            "Download your issued policy PDF and upload it back to InsuraLife",
        ],
        "disclosure": (
            "These are real Indian health insurance products compiled from official insurer portals for comparison. "
            "InsuraLife is NOT an IRDAI-licensed broker or insurer and has no live quote feed — clicking Get Official Quote takes you directly to the insurer's website."
        ),
    }
