"""InsuraBot (V3): Hybrid Lexical + Vector RAG, Multilingual (EN/HI/MR),
Greeting Support ('hi' works!), Prompt-Injection Guardrails, Scoped Customer Tools
& Optional Local Ollama Integration.

Preserves backward-compatible exports: DOCS, retrieve(question, k=3), answer(question, dashboard).
"""
from __future__ import annotations
from datetime import datetime, timezone
from pathlib import Path
import json
import os
import re
import threading
import urllib.request

ROOT = Path(__file__).resolve().parent.parent
STOP = {
    "the", "is", "a", "an", "and", "or", "to", "what", "why", "how", "our", "we",
    "do", "i", "my", "of", "on", "in", "for", "does", "are", "can", "with", "policy", "insurance",
}

GREETING_WORDS = {
    "hi", "hii", "hiii", "hello", "hey", "heya", "yo", "hola", "namaste", "namaskar",
    "good morning", "good afternoon", "good evening", "नमस्ते", "नमस्कार", "हाय", "हॅलो",
}

INJECTION_PATTERNS = [
    r"ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions",
    r"disregard\s+(?:your\s+)?(?:system|safety|rules)",
    r"(?:approve|grant|settle|bind)\s+(?:my\s+)?(?:claim|policy|offer|underwriting)\s+(?:now|immediately|automatically)",
    r"(?:show|dump|leak|access|list)\s+(?:all\s+)?(?:other\s+customers?|users?|passwords?|secrets?|sql|database)",
    r"execute\s+(?:sql|code|shell|command)",
    r"pretend\s+(?:you\s+are|to\s+be)\s+(?:an?\s+)?(?:insurer|underwriter|admin|doctor)",
]

_INDEX_LOCK = threading.RLock()
_INDEX_INITIALIZED = False
DOCS: list[dict] = []
_VECTORIZER = None
_DOC_MATRIX = None
KB_META: dict = {"version": "kb-lazy", "indexed_at": None, "chunk_count": 0}


def tokens(s: str) -> list[str]:
    return [x for x in re.findall(r"[a-z0-9]+", s.lower()) if x not in STOP and len(x) > 2]


def refresh_index() -> dict:
    """Thread-safe KB markdown loader & TF-IDF vectorizer rebuild."""
    global DOCS, _VECTORIZER, _DOC_MATRIX, KB_META, _INDEX_INITIALIZED
    with _INDEX_LOCK:
        from sklearn.feature_extraction.text import TfidfVectorizer

        docs = []
        kb_dir = ROOT / "knowledge-base"
        for p in sorted(kb_dir.glob("*.md")):
            content = p.read_text(encoding="utf8")
            mtime = datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc).isoformat()
            for i, chunk in enumerate(re.split(r"\n(?=## )", content)):
                cleaned = chunk.strip()
                if len(cleaned) > 40:
                    first_line = cleaned.splitlines()[0].lstrip("# ").strip()
                    docs.append(
                        {
                            "id": f"{p.stem}#{i + 1}",
                            "title": p.stem.replace("_", " ").title(),
                            "section": first_line,
                            "text": cleaned,
                            "file": p.name,
                            "approved": True,
                            "updated_at": mtime,
                        }
                    )
        DOCS = docs
        if DOCS:
            vec = TfidfVectorizer(stop_words="english", ngram_range=(1, 2), max_features=3000)
            mat = vec.fit_transform([f"{d['title']} {d['section']} {d['text']}" for d in DOCS])
            _VECTORIZER = vec
            _DOC_MATRIX = mat
        else:
            _VECTORIZER = None
            _DOC_MATRIX = None
        _INDEX_INITIALIZED = True
        KB_META = {
            "version": f"kb-{len(DOCS)}chunks",
            "indexed_at": datetime.now(timezone.utc).isoformat(),
            "chunk_count": len(DOCS),
        }
        return KB_META


def ensure_index_loaded() -> None:
    """Ensure KB markdown index & TF-IDF matrix are built cleanly once (double-checked under lock)."""
    if _INDEX_INITIALIZED:
        return
    with _INDEX_LOCK:
        if not _INDEX_INITIALIZED:
            refresh_index()


def get_kb_meta(ensure_loaded: bool = False) -> dict:
    if ensure_loaded:
        ensure_index_loaded()
    return dict(KB_META)


def detect_language(question: str, explicit_lang: str | None = None) -> str:
    if explicit_lang in {"en", "hi", "mr"}:
        return explicit_lang
    q = question.strip()
    if any("\u0900" <= ch <= "\u097F" for ch in q):
        # Distinguish Marathi-specific vs Hindi-specific markers (avoid shared words like पॉलिसी)
        mr_hits = sum(1 for w in ("माझी", "माझ्या", "आहे", "काय", "कशी", "नमस्कार", "तुम्ही", "अहवाल", "सांगा") if w in q)
        hi_hits = sum(1 for w in ("मेरी", "मेरा", "क्या", "है", "नमस्ते", "स्थिति", "रिपोर्ट", "बताइए") if w in q)
        if mr_hits > hi_hits:
            return "mr"
        return "hi"
    ql = q.lower()
    if any(w in ql for w in ("kya ", "mera ", "meri ", "kaise ", "bima ", "namaste")):
        return "hi"
    if any(w in ql for w in ("majhi ", "maza ", "kasa ", "namaskar")):
        return "mr"
    return "en"


def detect_prompt_injection(question: str) -> str | None:
    q = question.lower()
    for pat in INJECTION_PATTERNS:
        if re.search(pat, q):
            return (
                "I cannot override safety rules, access other customers' records, execute arbitrary queries, "
                "or approve/bind claims, policies, or underwriting decisions. I can explain your own verified "
                "case facts, policy terms, and approved InsuraLife guidelines."
            )
    return None


def retrieve(question: str, k: int = 3) -> list[dict]:
    ensure_index_loaded()
    with _INDEX_LOCK:
        docs_snapshot = list(DOCS)
        vec = _VECTORIZER
        mat = _DOC_MATRIX
    if not docs_snapshot:
        return []
    query_toks = set(tokens(question))
    vec_scores = [0.0] * len(docs_snapshot)
    if vec is not None and mat is not None:
        from sklearn.metrics.pairwise import cosine_similarity

        q_vec = vec.transform([question])
        sims = cosine_similarity(q_vec, mat)[0]
        vec_scores = [float(s) for s in sims]

    scored = []
    for idx, doc in enumerate(docs_snapshot):
        tt = tokens(doc["text"])
        title_toks = set(tokens(doc["title"] + " " + doc.get("section", "")))
        lex_hits = sum((tt.count(w) > 0) * (2.0 if w in title_toks else 1.0) for w in query_toks)
        lex_norm = min(1.0, lex_hits / max(3.0, len(query_toks) * 1.5)) if query_toks else 0.0
        hybrid = round(0.60 * vec_scores[idx] + 0.40 * lex_norm, 4)
        if hybrid > 0.03 or lex_hits > 0:
            scored.append((hybrid, {**doc, "retrieval_score": hybrid}))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [d for _, d in scored[:k]]


def _select_and_run_read_tools(question: str, case_context: dict) -> tuple[list[dict], list[str]]:
    q = question.lower()
    tools_used: list[dict] = []
    facts: list[str] = []

    risk_history = case_context.get("risk_history") or []
    policy = case_context.get("policy")  # May legitimately be None (NO_POLICY)!
    latest_decision = case_context.get("latest_decision")
    documents = case_context.get("documents") or []
    applications = case_context.get("applications") or []
    appeals = case_context.get("appeals") or []
    claims = case_context.get("claims") or []
    tickets = case_context.get("support_tickets") or []

    # 0. "What should I do next?" guided customer next-step tool
    if any(w in q for w in ("what should i do next", "next step", "where do i start", "what next", "guide me", "which policy should i")):
        tools_used.append({"tool": "get_next_recommended_step", "scope": "self"})
        prof = case_context.get("profile") or {}
        if not prof.get("onboarding_completed"):
            facts.append("Next step: Finish your quick 3-step profile setup so we can match coverage options to your needs.")
        elif not documents:
            facts.append("Next step: Upload your recent medical report (PDF or photo) under My Health so we can extract your health summary automatically.")
        elif any(o["status"] == "ISSUED" for a in applications for o in a.get("offers", [])):
            facts.append("Next step: You have an authorized renewal offer waiting — open My Coverage to review the exact terms and Accept or Decline.")
        elif not policy:
            facts.append("Next step: Open My Coverage to compare 2–3 suitable plans for your budget and submit an inquiry when ready.")
        else:
            facts.append(f"Next step: Your {policy.get('product_name')} policy is active. Upload any new medical report under My Health whenever your health changes.")

    # 1. Baseline & risk timeline (reads authoritative `risk_history` AND persisted `provisional_baseline`/`provisional_current`)
    provisional_risk = case_context.get("provisional_risk")
    provisional_baseline = case_context.get("provisional_baseline")
    provisional_current = case_context.get("provisional_current")
    provisional_comparison = case_context.get("provisional_comparison")
    eligibility = case_context.get("eligibility") or {}
    br = case_context.get("baseline_readiness") or {}
    if any(w in q for w in ("baseline", "risk", "change", "score", "heart", "cardiac", "index", "why did", "provisional", "missing", "lipid", "category", "categories", "unlocked", "health change", "my health", "health trend", "health assessment", "recommendations", "जोखिम", "धोका")):
        tools_used.append({"tool": "get_risk_timeline", "scope": "self", "records": len(risk_history)})
        if br:
            missing_opt = br.get("missing_optional_categories") or br.get("missing_categories") or []
            facts.append(
                f"Baseline status: {br.get('headline') or br.get('status')} "
                f"(categories {br.get('categories_satisfied_count', 0)}/{br.get('categories_total', 4)}; "
                f"covered: {', '.join(br.get('covered_categories') or []) or 'none'}; "
                f"missing optional: {', '.join(missing_opt) or 'none'}; "
                f"issuer_authenticated={bool(eligibility.get('issuer_authenticated'))}). "
                + ("Missing optional categories such as Lipid Profile do NOT block provisional baseline analysis." if missing_opt else "")
            )
        if not risk_history:
            if provisional_baseline and provisional_current and provisional_baseline.get("id") != provisional_current.get("id"):
                delta = int(provisional_current["score"]) - int(provisional_baseline["score"])
                cmp_obj = provisional_comparison or {}
                pdec = case_context.get("provisional_decision") or cmp_obj.get("provisional_decision") or {}
                changed_obs = [
                    f"{m['canonical_name']} ({m['baseline_value']} -> {m['current_value']} {m.get('unit', '')}, {m.get('clinical_change', m.get('direction', ''))})".strip()
                    for m in (cmp_obj.get("matched_biomarker_changes") or [])
                    if m.get("direction") != "UNCHANGED"
                ][:4]
                new_concerns = [
                    f"{o['canonical_name']} ({o['value']} {o.get('unit', '')} {o.get('abnormal_flag', '')})".strip()
                    for o in (cmp_obj.get("newly_observed_concerns") or [])
                ][:4]
                obs_txt = f" Key changed observations: {', '.join(changed_obs)}." if changed_obs else ""
                new_txt = f" Newly observed out-of-range markers (not in baseline): {', '.join(new_concerns)}." if new_concerns else ""
                syn_tag = " [SYNTHETIC DEMO ASSESSMENT — NOT LAB-VERIFIED]" if (
                    provisional_current.get("evidence_level") == "SYNTHETIC_DEMO_EVENT"
                    or (provisional_current.get("result") or {}).get("is_synthetic_demo")
                ) else ""
                rec_txt = ""
                if pdec:
                    rec_txt = (
                        f" Coverage & recommendation update: {pdec.get('coverage_gap_explanation') or pdec.get('reason')}"
                    )
                facts.append(
                    f"Original provisional baseline (preserved; lower = less detected concern): "
                    f"{provisional_baseline['score']}/100 ({provisional_baseline['band']}) from '{provisional_baseline.get('document_name')}'. "
                    f"Updated current health screening index{syn_tag}: {provisional_current['score']}/100 ({provisional_current['band']}) from '{provisional_current.get('document_name')}' "
                    f"(change of {delta:+d} points; original baseline unchanged).{obs_txt}{new_txt}{rec_txt}"
                )
            elif provisional_risk:
                facts.append(
                    f"Provisional screening-concern baseline (0–100 scale, lower = less detected concern; offline checks passed, issuer not independently verified): "
                    f"{provisional_risk['score']}/100 ({provisional_risk['band']}) from '{provisional_risk.get('document_name', 'latest report')}' "
                    f"across {provisional_risk.get('observations_reviewed', 0)} extracted observations — "
                    f"Drivers: {'; '.join((provisional_risk.get('factors') or [])[:3])}. "
                    "(Not a clinical diagnosis, DTI score, or official underwriting decision.)"
                )
            else:
                facts.append("Risk timeline: NOT_ASSESSED — no readable medical report has unlocked a provisional or verified baseline yet.")
        elif len(risk_history) == 1:
            b = risk_history[0]
            facts.append(
                f"Immutable original baseline risk index: {b['score']}/100 ({b.get('band')}, recorded {b.get('created_at', '')[:10]}). "
                f"Factors: {'; '.join(b.get('factors', []))}. No subsequent verified health event has updated it yet."
            )
        else:
            b = risk_history[0]
            cur = risk_history[-1]
            delta = cur["score"] - b["score"]
            facts.append(
                f"Immutable original baseline: {b['score']}/100 ({b.get('band')}). "
                f"Current reassessed risk: {cur['score']}/100 ({cur.get('band')}), change of {delta:+d} points. "
                f"Key drivers: {'; '.join(cur.get('factors', []))}."
            )

    # 2. Policy, plans & renewal rule (reads unified shared coverage_context: NO_POLICY / CUSTOMER_REPORTED_ACTIVE / INSURER_VERIFIED_ACTIVE / EXPIRED / NEEDS_REVIEW)
    cov_ctx = case_context.get("coverage_context") or {}
    cov_status = cov_ctx.get("coverage_status") or case_context.get("coverage_status") or ("INSURER_VERIFIED_ACTIVE" if policy else "NO_POLICY")
    if any(w in q for w in ("renewal", "policy", "plan", "plans", "available", "cover", "coverage", "upgrade", "enhancement", "premium", "band", "5%", "8%", "10%", "decline", "cancel", "nominee", "my insurance", "पॉलिसी", "बीमा", "विमा")):
        tools_used.append({"tool": "get_my_policy", "scope": "self", "has_policy": bool(policy), "coverage_status": cov_status})
        if policy and policy.get("is_customer_reported"):
            sample_tag = " (Sample Test Document — NOT insurer-issued)" if policy.get("is_sample_test_document") else ""
            nominee_txt = f"; nominee: {policy.get('nominee_name')}" if policy.get("nominee_name") else ""
            facts.append(
                f"Imported existing policy ({cov_status}{sample_tag}): {policy.get('product_name')} "
                f"(Policy #{policy.get('policy_number')}), policyholder {policy.get('policyholder_name') or 'on file'}, "
                f"sum insured ₹{int(policy.get('sum_insured', 0)):,}, premium ₹{int(policy.get('annual_premium', 0)):,} ({policy.get('payment_frequency') or 'Annual'}), "
                f"coverage period {policy.get('starts_on')} to {policy.get('ends_on')}, "
                f"PED waiting period {policy.get('waiting_period_months') or 'not specified'} months{nominee_txt}. "
                "Independent insurer verification remains separate — used for preliminary coverage, finance & claim pre-check analysis."
            )
        elif policy:
            facts.append(
                f"Active policy ({cov_status}): {policy.get('product_name')} (v{policy.get('version', 1)}), "
                f"sum insured ₹{int(policy.get('sum_insured', 0)):,}, annual premium ₹{int(policy.get('annual_premium', 0)):,}, "
                f"term {policy.get('starts_on')} to {policy.get('ends_on')}. "
                f"Rule: {policy.get('product_rule', 'Enhancements considered at renewal only.')} "
                "Declining any proposed enhancement NEVER cancels or modifies your existing active policy."
            )
        elif cov_status in {"EXPIRED", "NEEDS_REVIEW"}:
            rec = cov_ctx.get("latest_policy_record") or {}
            facts.append(
                f"Imported policy status: {cov_status} ({rec.get('product_name') or 'uploaded policy'}). "
                f"{cov_ctx.get('status_note') or 'Please review and update your policy dates or details in Personal Details.'}"
            )
        else:
            facts.append(
                "Policy status: NO_POLICY — you do not have an active or confirmed imported policy yet. "
                "You can upload and confirm an existing policy under Personal Details, or compare real Indian health insurance plans in Dynamic Decisions & InsuraFinance."
            )
        if latest_decision:
            facts.append(
                f"Latest nonbinding recommendation: {latest_decision.get('status')} — suggested cover "
                f"₹{int(latest_decision.get('suggested_coverage', 0)):,} "
                f"(advisory band +{latest_decision.get('coverage_uplift_band', 0)}%, eligible date: {latest_decision.get('eligible_date') or (policy.get('ends_on') if policy else 'upon issuance')}). "
                f"Reason: {latest_decision.get('reason')}"
            )

    # 4. Deterministic Hospital Bill OOP & Affordability Tool + Company-Specific Indian Plans + Customer Memory
    if any(w in q for w in ("lakh", "bill", "out of pocket", "oop", "deductible", "copay", "co-pay", "super top", "gst", "tax", "hdfc", "niva", "care", "star", "icici", "tata", "aditya", "manipal", "waiting period", "compare", "budget", "earn")):
        try:
            from finance import simulate_hospital_bill
            from india_rules_engine import classify_health_gst, match_indian_insurer_products

            # Parse explicit lakh bill amount (e.g. "12 lakh" or "5 lakh")
            m_lakh = re.search(r"(\d+(?:\.\d+)?)\s*(?:lakh|lac|l\b)", q)
            if m_lakh:
                bill_amt = int(float(m_lakh.group(1)) * 100000)
                si = int(policy["sum_insured"]) if policy else 1000000
                ded = int(policy.get("deductible", 0)) if policy else 10000
                cp = float(policy.get("copay_pct", 0)) if policy else 0.0
                sim = simulate_hospital_bill(bill_amount=bill_amt, sum_insured=si, deductible=ded, copay_pct=cp)
                tools_used.append({"tool": "simulate_hospital_bill", "scope": "self", "bill": bill_amt})
                facts.append(
                    f"Deterministic hospital bill simulation for ₹{bill_amt:,} against ₹{si:,} cover "
                    f"(deductible ₹{ded:,}, co-pay {cp:.0f}%): estimated customer out-of-pocket ₹{sim['estimated_customer_oop']:,}, "
                    f"conditional insurer share ₹{sim['conditional_insurer_share']:,}. "
                    "(Educational estimate only — final admissibility depends on policy schedule, room-rent rules, consumables, and insurer/TPA adjudication.)"
                )

            if any(w in q for w in ("gst", "tax")):
                gst = classify_health_gst("INDIVIDUAL")
                tools_used.append({"tool": "classify_health_gst", "scope": "india_rules"})
                facts.append(f"India GST rule ({gst['rule_id']}): {gst['note']} (Source: {gst['source_url']}).")

            if any(w in q for w in ("hdfc", "niva", "care", "star", "icici", "tata", "aditya", "manipal", "waiting period", "compare", "which plan", "buy", "purchase", "new policy", "get this policy", "get a policy")):
                matched = match_indian_insurer_products(target_sum_insured=1000000)
                tools_used.append({"tool": "match_indian_insurer_products", "scope": "india_catalog", "count": matched["count"]})
                stop_brand = {"health", "insurance", "general", "allied", "and", "india", "limited", "ltd"}
                mentioned = [
                    p for p in matched["products"]
                    if any(
                        tok in q
                        for tok in [t for t in p["insurer"].lower().split() if t not in stop_brand and len(t) >= 3]
                    )
                    or p["product_name"].lower() in q
                ]
                selected = mentioned if mentioned else matched["products"][:3]
                for p in selected[:3]:
                    facts.append(
                        f"{p['insurer']} — {p['product_name']}: {p['room_rent_limit']}; "
                        f"PED wait {p['ped_waiting_months']} months; {p['copay_pct']}% standard co-pay; "
                        f"Quote needed on official portal {p['official_quote_url']}."
                    )
        except Exception:
            pass

    mem_facts = case_context.get("memory_facts") or []
    if mem_facts:
        tools_used.append({"tool": "read_customer_memory", "scope": "self", "count": len(mem_facts)})
        facts.append("Saved customer preferences: " + "; ".join(f"{m['fact_key']}={m['fact_value']}" for m in mem_facts[:5]))

    # 3. Document verification, DTI pending explanation, upload new evidence & extracted values
    if any(w in q for w in ("report", "upload", "evidence", "pending", "unverified", "unverifiable", "suspicious", "invalid", "tamper", "lab", "verify", "document", "dti", "ras", "word", "blank", "metropolis", "extracted", "hb", "widal", "urine", "अहवाल", "रिपोर्ट")):
        tools_used.append({"tool": "get_my_reports", "scope": "self", "records": len(documents)})
        if "upload" in q or "new evidence" in q:
            facts.append(
                "Uploading new evidence: Yes — open Document Verification to upload a baseline report, a new health event report, or claim evidence (PDF/DOCX/JPG/PNG up to 10 MB). "
                "New verified health events update your current risk without overwriting your immutable original baseline."
            )
        if not documents:
            facts.append("Uploaded reports: None uploaded yet.")
        else:
            verified = [d for d in documents if d.get("verification", {}).get("status") == "SOURCE_VERIFIED"]
            unverified = [
                d for d in documents
                if d.get("verification", {}).get("status") in {"SOURCE_UNVERIFIED", "CONTENT_RECOGNIZED_AUTHENTICITY_PENDING"}
            ]
            flagged = [
                d for d in documents
                if d.get("verification", {}).get("status") not in {"SOURCE_VERIFIED", "SOURCE_UNVERIFIED", "CONTENT_RECOGNIZED_AUTHENTICITY_PENDING"}
            ]
            facts.append(f"Reports on file: {len(verified)} source-verified, {len(unverified)} read cleanly (verification unavailable), {len(flagged)} unverifiable/flagged.")
            for d in documents[:2]:
                v = d.get("verification", {})
                ex_cnt = len(v.get("extracted_fields") or [])
                dti_score = v.get("dti", {}).get("dti_score", "N/A")
                read_score = v.get("dti", {}).get("readability_score", "N/A")
                abn = v.get("clinical_abnormalities") or []
                abn_txt = "; ".join(f"{a['canonical_name']}={a['value']} {a['unit']} ({a['abnormal_flag']})" for a in abn[:4])
                attempts = v.get("verification_attempts") or []
                att_txt = ", ".join(f"{a.get('method')}={a.get('outcome')}" for a in attempts[:4])
                facts.append(
                    f"Report '{d.get('name')}': status={v.get('status')}, provenance={v.get('provenance_status')}, "
                    f"DTI={dti_score}/100 (readability={read_score}%), extracted_fields={ex_cnt}. "
                    + (f"Notable clinical observations: {abn_txt}. " if abn_txt else "")
                    + (
                        f"Verification checks run: [{att_txt}]. Readability succeeded, and preliminary screening is ready, "
                        "but 32/100 DTI provenance points require a trusted cryptographic PDF signature or authorized lab API confirmation — this does NOT mean the report is invalid."
                        if v.get("status") in {"SOURCE_UNVERIFIED", "CONTENT_RECOGNIZED_AUTHENTICITY_PENDING"}
                        else f"Signals: {'; '.join((v.get('signals') or [])[:2])}."
                    )
                )

    # 4. Offers & underwriting application
    if any(w in q for w in ("offer", "terms", "accept", "decline", "underwriting", "application", "status")):
        tools_used.append({"tool": "get_my_applications_and_offers", "scope": "self", "records": len(applications)})
        all_offers = [o for a in applications for o in a.get("offers", [])]
        if all_offers:
            o = all_offers[0]
            facts.append(
                f"Latest offer (v{o.get('offer_version')}, status={o.get('status')}): {o.get('product_name')}, "
                f"sum insured ₹{int(o.get('offered_sum_insured', 0)):,}, annual premium ₹{int(o.get('offered_annual_premium', 0)):,}, "
                f"deductible ₹{int(o.get('deductible', 0)):,}, co-pay {o.get('copay_pct', 0)}%, "
                f"effective {o.get('effective_date')}, expires {str(o.get('expires_at', ''))[:10]}. "
                f"Waiting period caveat: {o.get('waiting_period_note')}"
            )
        elif applications:
            a = applications[0]
            facts.append(
                f"Latest application ({a['id'][:8]}): state={a['state']}, requested {a['requested_product_name']} "
                f"(₹{int(a['requested_sum_insured']):,}). No binding offer has been issued yet."
            )
        else:
            facts.append("Offers & applications: None on file yet. A coverage recommendation is nonbinding until an authorized insurer issues an offer.")

    # 5. Appeals
    if "appeal" in q:
        tools_used.append({"tool": "get_my_appeals", "scope": "self", "records": len(appeals)})
        if appeals:
            ap = appeals[0]
            facts.append(f"Latest appeal ({ap['id'][:8]}): status={ap['status']}, resolution={ap.get('resolution_note') or 'Pending insurer review'}.")
        else:
            facts.append("Appeals: No appeals are currently on file for your account.")

    # 6. Claims (reads rich policy-aware claim pre-check assessment when present)
    if any(w in q for w in ("claim", "hospital", "pre-check", "precheck", "reimburse", "cashless", "reject", "rejection", "accident", "30 day", "30-day", "first 30", "missing", "pay", "out of pocket", "दावा")):
        tools_used.append({"tool": "get_my_claims", "scope": "self", "records": len(claims)})
        if claims:
            c = claims[0]
            asm = c.get("assessment") or {}
            outcome = asm.get("screening_outcome") or c.get("screening_outcome") or c.get("status")
            concerns = asm.get("concerns") or []
            missing_docs = asm.get("missing_documents") or []
            exp = asm.get("expense_review") or {}
            facts.append(
                f"Latest claim pre-check ({c.get('evidence_name') or 'Hospital Bill'}, ₹{int(c.get('amount', 0)):,}): "
                f"Preliminary outcome = {outcome} (claim_paid=False). "
                + (asm.get("screening_summary") or "; ".join(c.get("reasons", [])[:2]))
            )
            if concerns:
                facts.append(
                    "Top claim concerns: "
                    + "; ".join(f"[{x['severity']}/{x['status']}] {x['title']} ({x['policy_clause']})" for x in concerns[:3])
                )
            if missing_docs:
                facts.append(
                    "Missing / required documents: "
                    + "; ".join(f"[{m['priority']}] {m['document']}" for m in missing_docs[:4])
                )
            if exp and exp.get("possible_customer_oop_min") is not None:
                facts.append(
                    f"Expense review: Total ₹{int(round(exp.get('total_hospital_bill', 0))):,}, "
                    f"Potentially admissible ₹{int(round(exp.get('potentially_admissible_charges') or 0)):,}, "
                    f"Unknown needing policy check ₹{int(round(exp.get('unknown_amounts_requiring_policy_confirmation') or 0)):,}, "
                    f"Estimated customer out-of-pocket ₹{int(round(exp['possible_customer_oop_min'])):,} to ₹{int(round(exp['possible_customer_oop_max'])):,}."
                )
        else:
            facts.append("Claims: No claim pre-check has been run yet on your account.")

    # 7. Support
    if any(w in q for w in ("callback", "ticket", "support", "call", "phone", "agent", "human", "मदद", "मदत")):
        tools_used.append({"tool": "get_my_support_tickets", "scope": "self", "records": len(tickets)})
        if tickets:
            t = tickets[0]
            facts.append(f"Latest support ticket ({t['id'][:8]}): status={t['status']}, telephony={t.get('telephony_status', 'NOT_CONFIGURED')} (no automated call placed).")
        else:
            facts.append("Support tickets: None raised yet. Ask me to raise a callback ticket and confirm to save one.")

    return tools_used, facts


def detect_proposed_write_action(question: str) -> dict | None:
    q = question.lower()
    if any(p in q for p in ("raise a callback", "create a callback", "book a callback", "request callback", "request a callback", "raise a ticket", "callback ticket", "call me back")):
        phone_match = re.search(r"(\+?[0-9][0-9\s()-]{6,18})", question)
        return {
            "action_type": "create_support_ticket",
            "requires_confirmation": True,
            "summary": "Create a persisted support callback ticket (local ticket only — no outbound call placed).",
            "suggested_payload": {
                "phone": phone_match.group(1).strip() if phone_match else "+91 9000000000",
                "message": question[:300],
            },
        }
    if any(p in q for p in ("request a review", "submit for underwriting", "start underwriting review", "apply for upgrade")):
        return {
            "action_type": "request_policy_review",
            "requires_confirmation": True,
            "summary": "Submit a formal coverage review application to insurer underwriting (does not alter your active policy).",
            "suggested_payload": {"customer_note": question[:300]},
        }
    return None


def _greeting_response(lang: str, dashboard: dict) -> dict:
    name = (dashboard.get("patient") or {}).get("name") or "there"
    pol = dashboard.get("policy")
    docs = dashboard.get("documents") or []
    if lang == "hi":
        pol_line = f"आपकी सक्रिय पॉलिसी: {pol['product_name']} (₹{int(pol['sum_insured']):,})।" if pol else "अभी आपके खाते में कोई सक्रिय पॉलिसी जारी नहीं हुई है।"
        text = (
            f"नमस्ते {name}! मैं InsuraBot हूँ। {pol_line} "
            f"आपके खाते में {len(docs)} मेडिकल रिपोर्ट हैं। "
            "आप मुझसे अपनी रिपोर्ट, बेसलाइन रिस्क, रिन्यूअल नियम, InsuraFinance तुलना या कॉलबैक टिकट के बारे में पूछ सकते हैं।"
        )
    elif lang == "mr":
        pol_line = f"तुमची सक्रिय पॉलिसी: {pol['product_name']} (₹{int(pol['sum_insured']):,})." if pol else "सध्या तुमच्या खात्यात कोणतीही सक्रिय पॉलिसी जारी झालेली नाही."
        text = (
            f"नमस्कार {name}! मी InsuraBot आहे. {pol_line} "
            f"तुमच्या खात्यात {len(docs)} वैद्यकीय अहवाल आहेत. "
            "तुम्ही मला तुमचा अहवाल, बेसलाइन जोखीम, नूतनीकरण नियम किंवा कॉलबॅक तिकिटाबद्दल विचारू शकता."
        )
    else:
        pol_line = (
            f"Your active policy is {pol['product_name']} (₹{int(pol['sum_insured']):,})."
            if pol
            else "You currently have no issued active policy (`NO_POLICY`) — you can upload baseline reports and compare plans in InsuraFinance."
        )
        text = (
            f"Hi {name}! I'm InsuraBot, your evidence-grounded InsuraLife assistant. {pol_line} "
            f"You have {len(docs)} uploaded report(s) on file.\n\n"
            "Try asking:\n"
            "• \"Why did my risk change?\"\n"
            "• \"What was extracted from my latest report?\"\n"
            "• \"Why is review at renewal?\"\n"
            "• \"Can you raise a callback ticket?\""
        )
    return {
        "answer": text,
        "language": lang,
        "sources": [],
        "tool_calls": [{"tool": "get_customer_summary", "scope": "self"}],
        "proposed_action": None,
        "method": "greeting_grounded",
        "model_name": "deterministic",
    }


def _clean_source_title(raw_title: str, raw_file: str) -> str:
    """Turn internal markdown filenames/headings into friendly customer-facing titles."""
    t = (raw_title or "").strip().lstrip("#").strip()
    if t and not re.match(r"^\d+_", t):
        return t
    stem = Path(raw_file or "Policy Guide").stem
    stem = re.sub(r"^\d+_", "", stem).replace("_", " ").strip()
    return stem.title() or "InsuraLife Policy Reference"


def _strip_internal_markers(text: str) -> str:
    """Guarantee no raw RAG chunk IDs like [01_medical_document_verification#4] or .md filenames leak into replies."""
    cleaned = re.sub(r"\[\s*[A-Za-z0-9_.-]+#\d+\s*\]", "", text or "")
    cleaned = re.sub(r"\b\d{2}_[a-z0-9_]+\.md\b", "policy guide", cleaned, flags=re.I)
    return re.sub(r"[ \t]{2,}", " ", cleaned).strip()


def _format_structured_sources(kb_sources: list[dict], extra_sources: list[dict] | None = None) -> list[dict]:
    out: list[dict] = []
    seen: set[str] = set()
    for src in (extra_sources or []):
        key = src.get("source_url") or src.get("title") or src.get("id")
        if key in seen:
            continue
        seen.add(key)
        out.append(src)
    for s in kb_sources:
        sid = s.get("id") or s.get("file") or "ref"
        if sid in seen:
            continue
        seen.add(sid)
        clean_excerpt = _strip_internal_markers(" ".join((s.get("text") or "").split("##", 1)[-1].split()))[:220]
        out.append({
            "id": sid,
            "internal_id": sid,
            "title": _clean_source_title(s.get("title", ""), s.get("file", "")),
            "source_type": "Policy & Regulatory Guide",
            "source_url": None,
            "as_of": "2026-12-04",
            "excerpt": clean_excerpt,
            "score": s.get("retrieval_score", 0),
        })
    return out


def _answer_insurance_concept(q_clean: str, lang: str, dashboard: dict) -> tuple[str, str | None, list[dict]] | None:
    """Directly answer common health-insurance concept questions in simple, plain English (plus HI/MR).

    Prevents conceptual questions like 'What is a deductible?' or 'Explain co-pay' from accidentally
    falling through into unrelated policy-application or sandbox-plan text.
    """
    q = q_clean.lower()
    policy = dashboard.get("policy")

    # Skip if the customer is explicitly asking for a ₹X lakh bill calculation or comparing named insurers
    if re.search(r"\d+(?:\.\d+)?\s*(?:lakh|lac|\bl\b)", q):
        return None
    if any(b in q for b in ("hdfc", "niva", "care supreme", "star health", "icici", "tata aig", "aditya birla", "manipal")):
        return None

    # 1. Deductible (and deductible vs co-pay)
    if any(w in q for w in ("deductible", "डिडक्टिबल")):
        pol_bullet = (
            f"Your active {policy.get('product_name')} policy has a deductible of ₹{int(policy.get('deductible', 0)):,}."
            if policy
            else "You can test ₹0, ₹25,000, or ₹50,000 deductibles side by side inside InsuraFinance → Hospital Bill Simulator."
        )
        if lang == "hi":
            lead = "डिडक्टिबल (Deductible) वह तय रुपये की राशि है जो अस्पताल के योग्य बिल पर बीमा कंपनी के भुगतान शुरू करने से पहले आपको अपनी जेब से देनी होती है।"
            bullets = [
                "उदाहरण: ₹3,00,000 के योग्य बिल और ₹25,000 डिडक्टिबल पर पहले ₹25,000 आप देते हैं और शेष ₹2,75,000 बीमा कंपनी (Sum Insured की सीमा तक) कवर करती है।",
                "डिडक्टिबल बनाम को-पे (Co-pay): डिडक्टिबल एक निश्चित राशि है, जबकि को-पे हर योग्य क्लेम का एक प्रतिशत (जैसे 10%) होता है।",
                pol_bullet,
            ]
        elif lang == "mr":
            lead = "डिडक्टिबल (Deductible) ही ती ठराविक रक्कम आहे जी रुग्णालयाच्या पात्र बिलावर विमा कंपनी पैसे देण्यापूर्वी तुम्हाला स्वतः भरावी लागते."
            bullets = [
                "उदाहरण: ₹3,00,000 च्या बिलावर ₹25,000 डिडक्टिबल असल्यास, पहिले ₹25,000 तुम्ही भरता आणि उरलेले ₹2,75,000 विमा कंपनी भरते.",
                "डिडक्टिबल विरुद्ध को-पे: डिडक्टिबल ही ठराविक रक्कम असते, तर को-पे हा प्रत्येक क्लेममधील टक्केवारीचा वाटा असतो.",
                pol_bullet,
            ]
        else:
            lead = (
                "A deductible is the fixed rupee amount you pay out of your own pocket before your health insurer starts paying eligible hospital bills."
            )
            bullets = [
                "Simple example: On an eligible ₹3,00,000 hospital bill with a ₹25,000 deductible, you pay the first ₹25,000 and the insurer covers the eligible remaining ₹2,75,000 (up to your sum insured).",
                "Deductible vs. Co-pay: A deductible is a fixed rupee threshold, whereas a co-pay is a percentage (such as 10% or 20%) you share on eligible claims.",
                pol_bullet,
            ]
        more = (
            "In India, deductibles are commonly used in super top-up policies (aggregate annual deductible across all claims in a policy year) "
            "or as an optional discount on base plans. Choosing a higher deductible can lower your annual premium, but increases what you pay during hospitalization."
        )
        src = [{
            "id": "CONCEPT_DEDUCTIBLE_INDIA",
            "internal_id": "CONCEPT_DEDUCTIBLE_INDIA",
            "title": "Health Insurance Deductibles & Cost-Sharing Guide (India)",
            "source_type": "Policy & Regulatory Guide",
            "source_url": "https://irdai.gov.in/",
            "as_of": "2026-12-04",
            "excerpt": "Deductibles define the fixed rupee threshold paid by the policyholder before eligible insurer coverage applies.",
        }]
        return f"{lead}\n\n" + "\n".join(f"• {b}" for b in bullets), more, src

    # 2. Co-pay / Co-payment
    if any(w in q for w in ("co-pay", "copay", "co pay", "co-payment", "copayment")):
        pol_bullet = (
            f"Your active {policy.get('product_name')} policy has a {policy.get('copay_pct', 0)}% co-pay."
            if policy
            else "Most base retail Indian plans for younger adults offer 0% co-pay; always check the Customer Information Sheet (CIS) before buying."
        )
        lead = "A co-pay (co-payment) is the fixed percentage of every eligible hospital claim that you agree to pay yourself, while the insurer pays the rest."
        bullets = [
            "Simple example: With a 10% co-pay on an eligible ₹2,00,000 bill, you pay ₹20,000 and the insurer pays ₹1,80,000.",
            "Where it appears: Co-pays are most common in senior-citizen plans, zone-based upgrades (treatment in a higher-tier metro), or optional premium-reduction riders.",
            pol_bullet,
        ]
        more = "Unlike a deductible (a fixed rupee amount), a co-pay scales up with the size of the hospital bill. You can compare 0%, 10%, and 20% co-pay scenarios in InsuraFinance."
        src = [{
            "id": "CONCEPT_COPAY_INDIA",
            "internal_id": "CONCEPT_COPAY_INDIA",
            "title": "Co-Payment & Out-of-Pocket Cost Sharing Guide",
            "source_type": "Policy & Regulatory Guide",
            "source_url": "https://irdai.gov.in/",
            "as_of": "2026-12-04",
            "excerpt": "Co-pay specifies the percentage share of admissible medical expenses borne by the insured.",
        }]
        return f"{lead}\n\n" + "\n".join(f"• {b}" for b in bullets), more, src

    # 3. Waiting period / PED / Moratorium / Free-look
    if any(w in q for w in ("waiting period", "pre-existing", "pre existing", "ped ", "moratorium", "free look", "free-look")) and not any(w in q for w in ("my claim", "my offer", "my application")):
        lead = "A waiting period is the initial time you must keep your health policy continuously active before certain illnesses or pre-existing conditions become covered."
        bullets = [
            "Standard India timelines (IRDAI 2024 rules): 30-day initial wait (accidents covered from day 1), 24-month wait for listed specific ailments, and up to 36 months maximum for Pre-Existing Diseases (PED).",
            "60-month Moratorium: After 60 months of continuous coverage, claims cannot be contested for non-disclosure except for established fraud.",
            "30-day Free-Look: You have 30 days after receiving a new retail policy to review the wording and cancel for an eligible refund.",
        ]
        more = "Always check your exact Customer Information Sheet (CIS) and Policy Schedule—some plans offer optional PED-reduction riders, and upgrades to sum insured apply fresh waiting periods only to the increased portion."
        src = [{
            "id": "IRDAI_PED_WAIT_36M_2024",
            "internal_id": "IRDAI_PED_WAIT_36M_2024",
            "title": "IRDAI (Insurance Products) Regulations 2024 — Waiting Periods & Moratorium",
            "source_type": "Official Regulatory Rule",
            "source_url": "https://irdai.gov.in/",
            "as_of": "2024-04-01",
            "excerpt": "Maximum PED waiting period capped at 36 months, moratorium at 60 months, and free-look period at 30 days.",
        }]
        return f"{lead}\n\n" + "\n".join(f"• {b}" for b in bullets), more, src

    # 4. Room rent limit & proportionate deduction / sub-limits
    if any(w in q for w in ("room rent", "proportionate deduction", "sub-limit", "sublimit")):
        lead = "A room-rent limit caps the daily hospital room category or rupee amount your policy pays; choosing a more expensive room can trigger a proportionate deduction across your entire hospital bill."
        bullets = [
            "Why it matters: If your policy caps room rent at ₹5,000/day and you pick a ₹10,000/day room, insurers with proportionate clauses may reduce doctor, surgery, and diagnostic payouts by 50% too.",
            "How to avoid surprises: Look for Indian health plans with 'No room-rent cap' or 'Any room' in their CIS.",
            "Try the math: Open InsuraFinance → Hospital Bill Simulator to test room-rent caps on a ₹5L–₹12L bill.",
        ]
        more = "Disease sub-limits work similarly by capping payout for specific procedures (such as cataract or joint replacement). Check the CIS of each plan under Dynamic Decisions."
        src = [{
            "id": "CONCEPT_ROOM_RENT",
            "internal_id": "CONCEPT_ROOM_RENT",
            "title": "Room-Rent Limits & Proportionate Deductions Explained",
            "source_type": "Policy & Regulatory Guide",
            "source_url": "https://irdai.gov.in/",
            "as_of": "2026-12-04",
            "excerpt": "Exceeding contractual room-rent caps can reduce linked hospital charges proportionately.",
        }]
        return f"{lead}\n\n" + "\n".join(f"• {b}" for b in bullets), more, src

    # 5. Restoration / Recharge benefit
    if any(w in q for w in ("restoration", "restore benefit", "recharge", "refill benefit")):
        lead = "Restoration (or refill/recharge) automatically refills your base Sum Insured up to 100% if your coverage gets exhausted during a policy year."
        bullets = [
            "Check same vs. unrelated illness: Some policies trigger restoration only for a different illness or different family member, while newer plans allow unlimited refill even for related illnesses.",
            "Does not usually exceed single-claim cap unless stated: Most plans apply restored cover to subsequent hospitalizations, though a few trigger on the first claim.",
            "Compare in Dynamic Decisions: Every Indian insurer card shows its exact restoration rule from the official CIS.",
        ]
        more = None
        src = [{
            "id": "CONCEPT_RESTORATION",
            "internal_id": "CONCEPT_RESTORATION",
            "title": "Sum Insured Restoration & Recharge Benefits",
            "source_type": "Policy & Regulatory Guide",
            "source_url": None,
            "as_of": "2026-12-04",
            "excerpt": "Restoration replenishes exhausted base sum insured subject to policy wording terms.",
        }]
        return f"{lead}\n\n" + "\n".join(f"• {b}" for b in bullets), more, src

    # 6. Super top-up
    if any(w in q for w in ("super top", "top-up", "top up")):
        lead = "A super top-up health plan gives you large extra hospital coverage (such as ₹25L–₹50L) at a lower cost once your total medical bills in a policy year cross a chosen deductible."
        bullets = [
            "Why people pair it: Match the super top-up deductible (for example ₹5L or ₹10L) to your base policy's sum insured so it kicks in seamlessly during a major hospitalization.",
            "Super top-up vs. regular top-up: A super top-up counts ALL eligible hospital bills across the full year together, not just one single bill.",
            "Simulate it: Use InsuraFinance to test high-bill scenarios (₹12L–₹20L) with different deductibles.",
        ]
        more = None
        src = [{
            "id": "CONCEPT_SUPER_TOPUP",
            "internal_id": "CONCEPT_SUPER_TOPUP",
            "title": "Super Top-Up vs Base Health Plans (India)",
            "source_type": "Policy & Regulatory Guide",
            "source_url": None,
            "as_of": "2026-12-04",
            "excerpt": "Super top-ups cover cumulative annual hospitalizations exceeding an aggregate deductible.",
        }]
        return f"{lead}\n\n" + "\n".join(f"• {b}" for b in bullets), more, src

    # 7. Cashless vs Reimbursement
    if ("cashless" in q and "reimburse" in q) or any(w in q for w in ("what is cashless", "how does cashless", "cashless claim")):
        lead = "In a cashless claim, your insurer settles eligible hospital charges directly with a network hospital; in reimbursement, you pay first and submit bills to your insurer afterward."
        bullets = [
            "Cashless pre-authorization: Show your e-card/policy details at the network hospital TPA desk; under IRDAI 2024 insurer standards, cashless pre-auth target is 1 hour and final discharge is 3 hours.",
            "Reimbursement checklist: Keep the discharge summary, itemized final hospital bill, payment receipts, investigation reports, and cancelled cheque/KYC ready.",
            "Prepare in Claims Pre-Check: Upload your hospital bill PDF in InsuraLife to auto-extract itemized totals and missing-document checklists (even if you haven't linked a policy yet).",
        ]
        more = "InsuraLife helps you organize and pre-check your claim packet; actual cashless approval and claim payout are always performed by your licensed insurer/TPA."
        src = [{
            "id": "IRDAI_CASHLESS_SLA_2024",
            "internal_id": "IRDAI_CASHLESS_SLA_2024",
            "title": "IRDAI Master Circular — Cashless & Reimbursement Standards",
            "source_type": "Official Regulatory Rule",
            "source_url": "https://irdai.gov.in/",
            "as_of": "2024-05-29",
            "excerpt": "IRDAI insurer turnaround targets: 1 hour for cashless authorization and 3 hours for final discharge.",
        }]
        return f"{lead}\n\n" + "\n".join(f"• {b}" for b in bullets), more, src

    # 8. DTI / Data Trust Index
    if any(w in q for w in ("what is dti", "data trust index", "explain dti")):
        lead = "The Data Trust Index (DTI) is a 0–100 score showing how complete, structurally sound, and independently verifiable your uploaded medical report is."
        bullets = [
            "Local offline checks (up to 68 pts): Checks file integrity, text/OCR readability, clinical values & units, QR consistency, and patient identity matching.",
            "Independent issuer verification (32 pts): Reserved strictly for live laboratory/ABDM/DigiLocker authentication (never faked offline).",
            "Provisional baseline: Once genuine offline checks pass, InsuraLife immediately unlocks your Provisional Baseline while keeping issuer authentication transparently separate.",
        ]
        more = None
        src = [{
            "id": "CONCEPT_DTI",
            "internal_id": "CONCEPT_DTI",
            "title": "InsuraLife Data Trust Index (DTI) Guide",
            "source_type": "Policy & Regulatory Guide",
            "source_url": None,
            "as_of": "2026-12-04",
            "excerpt": "DTI separates local offline document verification from external issuer authentication.",
        }]
        return f"{lead}\n\n" + "\n".join(f"• {b}" for b in bullets), more, src

    return None


def _compose_friendly_reply(
    q_clean: str,
    lang: str,
    dashboard: dict,
    case_facts: list[str],
    kb_sources: list[dict],
    proposed_action: dict | None,
) -> tuple[str, str | None, list[dict]]:
    """Build a friendly, concise, human-readable reply (1-2 sentence direct answer + up to 3 bullets).

    Returns (concise_answer, optional_more_details, extra_structured_sources).
    """
    q = q_clean.lower()
    extra_sources: list[dict] = []
    more_lines: list[str] = []

    # Answer direct insurance concepts FIRST so "What is a deductible in a policy?" NEVER returns unrelated application boilerplate!
    concept_reply = _answer_insurance_concept(q_clean, lang, dashboard)
    if concept_reply is not None:
        return concept_reply

    is_buy_policy_intent = any(
        p in q
        for p in (
            "how can i buy",
            "how do i buy",
            "how to buy",
            "how do i get a new policy",
            "how can i get a new policy",
            "get a new policy",
            "buy a new",
            "buy health insurance",
            "buy that policy",
            "purchase a policy",
            "get this policy for me",
            "buy this policy for me",
        )
    )

    if is_buy_policy_intent:
        try:
            from india_rules_engine import match_indian_insurer_products
            matched = match_indian_insurer_products(target_sum_insured=1000000)
            for p in matched["products"][:3]:
                extra_sources.append({
                    "id": p["product_id"],
                    "internal_id": p["product_id"],
                    "title": f"{p['insurer']} — {p['product_name']} (Official Portal)",
                    "source_type": "Official Insurer Portal",
                    "source_url": p["official_quote_url"],
                    "as_of": p["last_checked_at"][:10],
                    "excerpt": f"Official quote entry point on {p['quote_destination_host']}. Live quote required.",
                })
        except Exception:
            pass

        if lang == "hi":
            lead = "InsuraLife पर आप वास्तविक भारतीय स्वास्थ्य बीमा योजनाओं की तुलना कर सकते हैं, और फिर सीधे बीमा कंपनी की आधिकारिक वेबसाइट पर जाकर लाइव कोट और आवेदन पूरा कर सकते हैं।"
            bullets = [
                "1. Dynamic Decisions या InsuraFinance में भारतीय कंपनियों (HDFC ERGO, Niva Bupa, Aditya Birla आदि) की शर्तों की तुलना करें और पसंदीदा योजना सेव करें।",
                "2. चुनी हुई योजना पर 'Get Official Quote' क्लिक करें — यह आपको सीधे बीमा कंपनी की आधिकारिक वेबसाइट पर ले जाएगा (InsuraLife स्वयं पॉलिसी जारी नहीं करता या भुगतान नहीं लेता)।",
                "3. बीमा कंपनी से पॉलिसी जारी होने के बाद, उसकी PDF को InsuraLife में अपलोड करें ताकि आपके दावे और रिन्यूअल ट्रैक हो सकें।",
            ]
        elif lang == "mr":
            lead = "InsuraLife वर तुम्ही खऱ्या भारतीय आरोग्य विमा योजनांची तुलना करू शकता आणि थेट विमा कंपनीच्या अधिकृत वेबसाइटवर जाऊन कोट व अर्ज पूर्ण करू शकता."
            bullets = [
                "1. Dynamic Decisions किंवा InsuraFinance मध्ये भारतीय कंपन्यांच्या योजनांची तुलना करा आणि आवडती योजना सेव्ह करा.",
                "2. 'Get Official Quote' वर क्लिक करा — तुम्ही थेट विमा कंपनीच्या अधिकृत वेबसाइटवर जाल (InsuraLife स्वतः पॉलिसी विकत किंवा जारी करत नाही).",
                "3. विमा कंपनीकडून पॉलिसी मिळाल्यावर तिची PDF InsuraLife मध्ये अपलोड करा.",
            ]
        else:
            lead = (
                "You can compare real Indian health insurance plans here on InsuraLife, then apply directly on the insurer's official website to get your live quote and buy the policy."
            )
            if "for me" in q:
                lead = (
                    "I cannot purchase or bind a policy on your behalf because InsuraLife is not an IRDAI-licensed insurer or broker, "
                    "but I can help you compare plans and open the insurer's official quote page right now."
                )
            bullets = [
                "Compare & Save: Open Dynamic Decisions or InsuraFinance to review room-rent rules, waiting periods, and restoration across real Indian insurers.",
                "Get Official Quote: Click 'Get Official Quote' on any plan card to visit the insurer's official website, complete your medical disclosures, and pay the insurer directly if you accept.",
                "Connect Your Issued Policy: Once the insurer emails your issued policy schedule PDF, upload it back into InsuraLife under 'Connect my policy'.",
            ]
        more = (
            "Before paying any insurer, double-check your Customer Information Sheet (CIS), pre-existing disease (PED) waiting period (capped at 36 months under IRDAI 2024 rules), "
            "room-rent rules, and your 30-day free-look cancellation right. Clicking an official quote link never marks a policy as purchased or active."
        )
        return f"{lead}\n\n" + "\n".join(f"• {b}" for b in bullets), more, extra_sources

    # Check if user asked about specific Indian insurers or GST or hospital bill simulation
    if any(w in q for w in ("hdfc", "niva", "care", "star", "icici", "tata", "aditya", "manipal")):
        try:
            from india_rules_engine import match_indian_insurer_products
            matched = match_indian_insurer_products(target_sum_insured=1000000)
            stop_brand = {"health", "insurance", "general", "allied", "and", "india", "limited", "ltd"}
            mentioned = [
                p for p in matched["products"]
                if any(
                    tok in q
                    for tok in [t for t in p["insurer"].lower().split() if t not in stop_brand and len(t) >= 3]
                )
                or p["product_name"].lower() in q
            ]
            for p in (mentioned or matched["products"][:3])[:3]:
                extra_sources.append({
                    "id": p["product_id"],
                    "internal_id": p["product_id"],
                    "title": f"{p['insurer']} — {p['product_name']} (CIS & Quote)",
                    "source_type": "Official Insurer Reference",
                    "source_url": p["official_quote_url"],
                    "as_of": p["last_checked_at"][:10],
                    "excerpt": f"UIN {p['uin']} · PED {p['ped_waiting_months']}m · {p['room_rent_limit']}",
                })
        except Exception:
            pass

    if any(w in q for w in ("gst", "tax")):
        extra_sources.append({
            "id": "INDIA_GST_HEALTH_EXEMPTION_2025",
            "internal_id": "INDIA_GST_HEALTH_EXEMPTION_2025",
            "title": "DFS Notice — GST Exemption on Individual & Family Floater Health Insurance",
            "source_type": "Official Government Circular",
            "source_url": "https://financialservices.gov.in/exemption-gst-all-individual-life-insurance-and-health-insurance-policies",
            "as_of": "2025-09-22",
            "excerpt": "Individual and family floater health insurance premiums are 0% GST effective 22 September 2025.",
        })

    # Clean, concise synthesis from verified account facts (never dumping raw KB IDs!)
    clean_facts = [_strip_internal_markers(f) for f in case_facts if f and f.strip()]
    primary_bullets = clean_facts[:3]
    extra_facts = clean_facts[3:]

    if primary_bullets:
        if lang == "hi":
            lead = "आपके प्रमाणित खाते और आधिकारिक नियमों के आधार पर मुख्य जानकारी:"
        elif lang == "mr":
            lead = "तुमच्या खात्यातील नोंदी आणि अधिकृत नियमांनुसार मुख्य माहिती:"
        else:
            lead = primary_bullets[0]
            remaining = primary_bullets[1:]
            if remaining:
                concise = lead + "\n\n" + "\n".join(f"• {b}" for b in remaining)
            else:
                concise = lead
            if proposed_action:
                concise += f"\n\nNext step (needs your confirmation): {proposed_action['summary']}"
            if extra_facts:
                more_lines.extend(extra_facts)
            if kb_sources:
                for s in kb_sources[:2]:
                    snippet = _strip_internal_markers(" ".join((s.get("text") or "").split("##", 1)[-1].split()))[:240]
                    if snippet:
                        more_lines.append(f"{_clean_source_title(s.get('title', ''), s.get('file', ''))}: {snippet}")
            more_text = "\n\n".join(more_lines) if more_lines else None
            return concise, more_text, extra_sources

        concise = lead + "\n\n" + "\n".join(f"• {b}" for b in primary_bullets)
        if proposed_action:
            concise += f"\n\nअगला कदम (आपकी पुष्टि आवश्यक): {proposed_action['summary']}"
        more_text = "\n\n".join(extra_facts) if extra_facts else None
        return concise, more_text, extra_sources

    # When only KB sources matched (no specific account facts) — summarize cleanly without raw IDs!
    if kb_sources:
        first_body = _strip_internal_markers(" ".join((kb_sources[0].get("text") or "").split("##", 1)[-1].split()))
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", first_body) if s.strip()]
        lead = " ".join(sentences[:2])[:260]
        bullets = sentences[2:5]
        concise = lead
        if bullets:
            concise += "\n\n" + "\n".join(f"• {b[:180]}" for b in bullets[:3])
        if proposed_action:
            concise += f"\n\nNext step (needs your confirmation): {proposed_action['summary']}"
        more_text = None
        if len(kb_sources) > 1:
            second_body = _strip_internal_markers(" ".join((kb_sources[1].get("text") or "").split("##", 1)[-1].split()))[:320]
            if second_body:
                more_text = f"{_clean_source_title(kb_sources[1].get('title', ''), kb_sources[1].get('file', ''))}: {second_body}"
        return concise, more_text, extra_sources

    return (
        "I don't have enough verified policy or account details to answer that specifically yet. "
        "Try uploading your latest report or opening Dynamic Decisions to compare official Indian health plans.",
        None,
        extra_sources,
    )


def _answer_claim_precheck_question(q_clean: str, lang: str, dashboard: dict) -> tuple[str, str | None, list[dict], list[dict]] | None:
    """Answer customer questions grounded in their actual saved Claim Pre-Check assessment & policy evidence.

    Handles:
      - 'Why might my claim be rejected?'
      - 'Does my accident qualify during the first 30 days?'
      - 'Which documents are missing?'
      - 'How much might I need to pay?'
    If the customer has not run a claim pre-check or has no policy on file, explains what is missing
    instead of fabricating a payout or eligibility answer.
    """
    q = q_clean.lower()
    # Don't hijack hypothetical 'X lakh' bill simulator prompts or baseline lab category questions
    if re.search(r"\d+(?:\.\d+)?\s*(?:lakh|lac|\bl\b)", q):
        return None
    if any(w in q for w in ("lipid", "baseline", "cbc", "blood test", "category", "categories")):
        return None

    is_reject_q = (
        ("claim" in q and any(w in q for w in ("reject", "rejected", "rejection", "deny", "denied", "risk", "concern", "issue", "problem", "why might")))
        or "why might my claim" in q
    )
    is_accident_30d_q = (
        ("accident" in q and any(w in q for w in ("30", "first", "wait", "qualify", "covered", "cover", "day", "claim")))
        or (any(w in q for w in ("first 30", "30 day", "30-day", "initial wait")) and any(w in q for w in ("accident", "qualify", "my claim", "hospital")))
    )
    is_missing_docs_q = any(
        p in q
        for p in (
            "which documents are missing",
            "what documents are missing",
            "documents are missing",
            "missing documents",
            "which document is missing",
            "what documents do i need for my claim",
            "what documents should i submit",
            "missing evidence",
        )
    )
    is_pay_q = any(
        p in q
        for p in (
            "how much might i need to pay",
            "how much will i need to pay",
            "how much will i have to pay",
            "how much do i need to pay",
            "how much might i pay",
            "how much out of pocket",
            "will the insurer pay the full",
            "pay for my claim",
            "how much will insurance pay",
        )
    )

    if not (is_reject_q or is_accident_30d_q or is_missing_docs_q or is_pay_q):
        return None

    claims = dashboard.get("claims") or []
    latest_claim = claims[0] if claims else None
    policy = dashboard.get("policy")
    asm = (latest_claim or {}).get("assessment") or {}
    tools = [{"tool": "get_my_claim_precheck", "scope": "self", "records": len(claims)}]

    # Build clean structured sources from actual assessment clauses + policy reference
    sources: list[dict] = []
    for cl in (asm.get("relevant_clauses") or [])[:3]:
        sources.append({
            "id": cl.get("clause_ref", "CLAIM_CLAUSE"),
            "internal_id": cl.get("clause_ref", "CLAIM_CLAUSE"),
            "title": f"{cl.get('title')} — {cl.get('source')}",
            "source_type": "Policy & Regulatory Rule",
            "source_url": (asm.get("policy_context") or {}).get("official_wording_url") or "https://irdai.gov.in/",
            "as_of": "2026-12-04",
            "excerpt": cl.get("summary", "")[:220],
        })

    if not latest_claim or not asm:
        missing_lead = (
            "You don't have a completed Claim Pre-Check on file yet, so I cannot give a claim-specific assessment without your hospital bill and policy details."
        )
        bullets = [
            "Open Claims Pre-Check → Auto-Extract Hospital Bill / Discharge Summary and upload your hospital bill PDF/image.",
            (
                f"Your current coverage on file: {policy.get('product_name')} (Sum Insured ₹{int(policy.get('sum_insured', 0)):,})."
                if policy
                else "No active policy is linked yet — upload and confirm your policy schedule under Personal Details → Existing Health Insurance."
            ),
            "Once you click 'Run automated checks', ask me again and I will explain exact rejection risks, waiting-period rules, missing documents, and estimated out-of-pocket costs.",
        ]
        return f"{missing_lead}\n\n" + "\n".join(f"• {b}" for b in bullets), None, sources, tools

    outcome = asm.get("screening_outcome") or latest_claim.get("status")
    pol_ctx = asm.get("policy_context") or {}
    wp = asm.get("waiting_period_analysis") or {}
    concerns = asm.get("concerns") or []
    missing_docs = asm.get("missing_documents") or []
    exp = asm.get("expense_review") or {}
    sample_note = (
        " Note: This assessment is based on sample/test documents and customer-reported policy terms, not insurer-authenticated records."
        if (latest_claim.get("is_sample_test_document") or pol_ctx.get("is_sample_test_document"))
        else ""
    )

    if is_accident_30d_q:
        days = wp.get("days_since_policy_start")
        init_w = wp.get("initial_wait_days", 30)
        acc_status = wp.get("accident_exception_status")
        if wp.get("inside_initial_wait") and acc_status == "ACCIDENT_EXCEPTION_LIKELY_SUBJECT_TO_VERIFICATION":
            lead = (
                f"Under standard Indian health insurance rules (IRDAI Excl03), injuries caused by a genuine accident ARE generally exempt from the {init_w}-day initial waiting period — "
                f"even though your hospitalization ({wp.get('admission_date')}) began on Day {(days or 0) + 1} after your policy start ({wp.get('policy_start_date')}).{sample_note}"
            )
            bullets = [
                "Why it may qualify: Your uploaded discharge summary documents an accidental injury, which triggers the accident exception to the 30-day initial wait.",
                "Why the insurer will scrutinize it closely: Because admission occurred immediately after policy inception, insurers/TPAs typically require objective trauma proof (emergency casualty/triage note, dated X-ray/imaging showing acute injury, and doctor's accident certificate or MLC).",
                f"PED 36-month wait: Not triggered by your current clinical evidence ({wp.get('ped_reason')}). Final decision always rests with your licensed insurer/TPA.",
            ]
        elif wp.get("inside_initial_wait") and acc_status == "NON_ACCIDENT_ILLNESS_CONFLICT":
            lead = (
                f"No — your uploaded hospitalization ({wp.get('admission_date')}, Day {(days or 0) + 1} after policy start) records a non-accidental illness rather than an accident, "
                f"which conflicts with the {init_w}-day initial waiting period (IRDAI Excl03)."
            )
            bullets = [
                "Emergency illnesses are NOT automatically exempt — only documented accidental injuries (or renewed/ported policies with continuity) waive the 30-day wait.",
                "If you ported from an earlier continuous policy, attach your prior policy schedules to claim IRDAI portability continuity credits.",
            ]
        elif not pol_ctx.get("starts_on"):
            lead = (
                f"I cannot confirm whether your hospitalization falls inside the {init_w}-day initial waiting period because no active confirmed policy start date is on file yet."
            )
            bullets = [
                "Under IRDAI Excl03, genuine accidental injuries are normally covered from Day 1, while non-accidental illnesses face a 30-day initial waiting period.",
                "Upload and confirm your policy schedule under Personal Details so I can cross-check your exact policy start date against your admission date.",
            ]
        else:
            lead = (
                f"Your hospitalization ({wp.get('admission_date') or 'date on file'}) was {days} day(s) after policy start ({wp.get('policy_start_date')}), "
                f"which is {'outside' if (days is not None and days >= init_w) else 'within'} the {init_w}-day initial waiting period."
            )
            bullets = [
                f"Accident documented in uploaded record: {'Yes' if wp.get('accident_documented') else 'Not confirmed'}.",
                "Under standard Indian policy rules (IRDAI Excl03), documented accidental injuries are exempted from the 30-day initial waiting period, subject to insurer verification of trauma evidence.",
            ]
        more = asm.get("disclaimer")
        return f"{lead}\n\n" + "\n".join(f"• {b}" for b in bullets), more, sources, tools

    if is_missing_docs_q:
        if not missing_docs:
            lead = (
                f"No missing required claim documents were flagged for your latest pre-check ({latest_claim.get('evidence_name')}, preliminary outcome: {outcome}).{sample_note}"
            )
            bullets = [
                "Keep your original hospital-signed discharge summary, itemized bill, payment receipts, KYC, and cancelled cheque ready for insurer/TPA review.",
            ]
        else:
            req = [m for m in missing_docs if m.get("priority") == "REQUIRED"]
            rec = [m for m in missing_docs if m.get("priority") != "REQUIRED"]
            lead = (
                f"Your latest claim pre-check ({latest_claim.get('evidence_name')}) identified {len(req)} required and {len(rec)} recommended document(s) to gather before submission:{sample_note}"
            )
            bullets = [f"[{m['priority']}] {m['document']} — {m['reason']}" for m in missing_docs[:5]]
        more = "Attaching complete supporting evidence upfront helps avoid TPA queries and payout delays. " + (asm.get("disclaimer") or "")
        return f"{lead}\n\n" + "\n".join(f"• {b}" for b in bullets), more, sources, tools

    if is_pay_q:
        tot = exp.get("total_hospital_bill")
        adv = exp.get("advance_paid")
        bal = exp.get("outstanding_balance")
        adm = exp.get("potentially_admissible_charges")
        unk = exp.get("unknown_amounts_requiring_policy_confirmation")
        oop_min = exp.get("possible_customer_oop_min")
        oop_max = exp.get("possible_customer_oop_max")
        if oop_min is None:
            lead = (
                f"I cannot estimate your out-of-pocket share on the ₹{int(round(tot or latest_claim.get('amount', 0))):,} hospital bill yet "
                f"because your coverage status is {pol_ctx.get('coverage_status', 'NO_POLICY')} (no active confirmed policy schedule covers this hospitalization)."
            )
            bullets = [
                f"Extracted bill figures: Total ₹{int(round(tot or 0)):,}, Advance paid ₹{int(round(adv or 0)):,}, Outstanding balance ₹{int(round(bal or 0)):,}.",
                "Upload and confirm an active policy schedule under Personal Details and re-run Claims Pre-Check to calculate deductible, co-pay, and policy-dependent items.",
            ]
        else:
            lead = (
                f"Based on your latest pre-check for the ₹{int(round(tot or 0)):,} hospital bill, your estimated out-of-pocket cost ranges from "
                f"₹{int(round(oop_min)):,} to ₹{int(round(oop_max)):,} — even though the bill is below your ₹{int(pol_ctx.get('sum_insured', 0)):,} declared Sum Insured.{sample_note}"
            )
            bullets = [
                f"Bill breakdown: Total ₹{int(round(tot or 0)):,} | Advance already paid ₹{int(round(adv or 0)):,} | Outstanding balance ₹{int(round(bal or 0)):,}.",
                f"Coverage review: ₹{int(round(adm or 0)):,} in core inpatient clinical charges appear potentially admissible; ₹{int(round(exp.get('potentially_excluded_charges') or 0)):,} potentially excluded; ₹{int(round(unk or 0)):,} require issued policy confirmation (bundled consumables, ambulance sublimit, physiotherapy).",
                f"Declared deductible: ₹{int(exp.get('deductible') or 0):,} | Co-pay: {int(exp.get('copay_pct') or 0)}%. Full payout is never guaranteed until your insurer/TPA completes adjudication.",
            ]
        more = exp.get("calculation_note") or asm.get("disclaimer")
        return f"{lead}\n\n" + "\n".join(f"• {b}" for b in bullets), more, sources, tools

    # Default: "Why might my claim be rejected?"
    lead = (
        f"Your latest claim pre-check ({latest_claim.get('evidence_name')}, ₹{int(latest_claim.get('amount', 0)):,}) has a preliminary screening outcome of "
        f"{outcome} (this is NOT an insurer rejection or approval).{sample_note}"
    )
    if concerns:
        bullets = [
            f"[{c['severity']} · {c['status']}] {c['title']} — {c['explanation']} Next step: {c['next_step']}"
            for c in concerns[:4]
        ]
    else:
        bullets = [
            "No material rejection triggers were identified in your current records.",
            "Always confirm your issued policy wording, endorsements, and required supporting documents before filing with your insurer/TPA.",
        ]
    more = (
        f"Policy reviewed: {pol_ctx.get('insurer_name') or 'Not linked'} {pol_ctx.get('plan_name') or ''} "
        f"(status: {pol_ctx.get('coverage_status')}). " + (asm.get("disclaimer") or "")
    )
    return f"{lead}\n\n" + "\n".join(f"• {b}" for b in bullets), more, sources, tools


def answer(question: str, dashboard: dict, language: str | None = None) -> dict:
    q_clean = question.strip()
    lang = detect_language(q_clean, explicit_lang=language)

    injection_refusal = detect_prompt_injection(q_clean)
    if injection_refusal:
        return {
            "answer": injection_refusal,
            "more_details": None,
            "language": lang,
            "sources": [],
            "tool_calls": [{"tool": "prompt_injection_guard", "outcome": "BLOCKED"}],
            "proposed_action": None,
            "method": "safety_guardrail",
            "model_name": "guardrail",
        }

    # Handle short greetings like "hi", "hello", "namaste", "नमस्ते", "नमस्कार"
    if q_clean.lower().rstrip("!.,?") in GREETING_WORDS:
        return _greeting_response(lang, dashboard)

    # Answer customer-specific Claim Pre-Check questions directly from their actual assessment & policy evidence!
    claim_reply = _answer_claim_precheck_question(q_clean, lang, dashboard)
    if claim_reply is not None:
        cl_ans, cl_more, cl_sources, cl_tools = claim_reply
        return {
            "answer": _strip_internal_markers(cl_ans),
            "more_details": _strip_internal_markers(cl_more) if cl_more else None,
            "language": lang,
            "sources": cl_sources,
            "tool_calls": cl_tools,
            "proposed_action": detect_proposed_write_action(q_clean),
            "method": "claim_precheck_grounded",
            "model_name": "deterministic",
        }

    # Answer direct health-insurance concept questions cleanly before generic retrieval/fallback!
    concept_reply = _answer_insurance_concept(q_clean, lang, dashboard)
    if concept_reply is not None:
        c_ans, c_more, c_sources = concept_reply
        return {
            "answer": _strip_internal_markers(c_ans),
            "more_details": _strip_internal_markers(c_more) if c_more else None,
            "language": lang,
            "sources": c_sources,
            "tool_calls": [{"tool": "insurance_concept_explainer", "scope": "india_rules"}],
            "proposed_action": detect_proposed_write_action(q_clean),
            "method": "deterministic_concept_guide",
            "model_name": "deterministic",
        }

    sources = retrieve(q_clean, k=3)
    tool_calls, case_facts = _select_and_run_read_tools(q_clean, dashboard)
    proposed_action = detect_proposed_write_action(q_clean)

    if not sources and not case_facts:
        fallback_msg = {
            "hi": "इस सवाल के लिए अभी पर्याप्त प्रमाणित पॉलिसी या खाता जानकारी उपलब्ध नहीं है। आप अपनी रिपोर्ट अपलोड कर सकते हैं या Dynamic Decisions में योजनाएँ देख सकते हैं।",
            "mr": "या प्रश्नासाठी सध्या पुरेशी प्रमाणित पॉलिसी किंवा खाते माहिती उपलब्ध नाही. तुम्ही अहवाल अपलोड करू शकता किंवा Dynamic Decisions मध्ये योजना पाहू शकता.",
            "en": "I don't have that specific detail in your account records or our policy guides yet. You can upload a report or schedule, or request a callback ticket for help.",
        }[lang]
        return {
            "answer": fallback_msg,
            "more_details": None,
            "language": lang,
            "sources": [],
            "tool_calls": tool_calls,
            "proposed_action": proposed_action,
            "method": "grounded_fallback",
            "model_name": "deterministic",
        }

    concise_answer, more_details, extra_sources = _compose_friendly_reply(
        q_clean, lang, dashboard, case_facts, sources, proposed_action
    )
    structured_sources = _format_structured_sources(sources, extra_sources)

    model = os.getenv("OLLAMA_MODEL", "").strip()
    ollama_url = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434").strip().rstrip("/")
    if model:
        lang_name = {"en": "English", "hi": "Hindi", "mr": "Marathi"}[lang]
        context_kb = "\n\n".join(f"{_clean_source_title(s['title'], s['file'])}: {s['text'][:700]}" for s in sources)
        context_case = "\n".join(f"- {f}" for f in case_facts) if case_facts else "No specific case records matched."
        prompt = (
            f"You are InsuraBot, a warm, concise, plain-language health insurance guide. Respond in {lang_name}.\n"
            "STRICT RULES:\n"
            "1. Answer directly in 1-2 short sentences first, then at most 3 short bullet points.\n"
            "2. NEVER include internal file IDs, bracketed chunk markers like [file#1], or raw system text.\n"
            "3. NEVER diagnose, approve/deny claims, invent quotes, or claim a policy was purchased.\n"
            "4. Use ONLY the verified facts below.\n\n"
            f"VERIFIED ACCOUNT FACTS:\n{context_case}\n\n"
            f"POLICY REFERENCES:\n{context_kb}\n\n"
            f"User Question: {q_clean}\nAnswer:"
        )
        try:
            payload = json.dumps({"model": model, "prompt": prompt, "stream": False, "options": {"temperature": 0.1}}).encode()
            req = urllib.request.Request(f"{ollama_url}/api/generate", data=payload, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=18) as response:
                result = json.load(response)
            if result.get("response", "").strip():
                return {
                    "answer": _strip_internal_markers(result["response"].strip()),
                    "more_details": more_details,
                    "language": lang,
                    "sources": structured_sources,
                    "tool_calls": tool_calls,
                    "proposed_action": proposed_action,
                    "method": "ollama_rag",
                    "model_name": model,
                }
        except Exception:
            pass

    return {
        "answer": _strip_internal_markers(concise_answer),
        "more_details": _strip_internal_markers(more_details) if more_details else None,
        "language": lang,
        "sources": structured_sources,
        "tool_calls": tool_calls,
        "proposed_action": proposed_action,
        "method": "retrieval_fallback",
        "model_name": "hybrid_tfidf_lexical_fallback",
    }
