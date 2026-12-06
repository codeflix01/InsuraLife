"""Regression test suite for Policy Discovery, Real Purchase Handoff & InsuraBot Readability Fix.

Covers all 11 required guarantees:
1. Zero raw internal RAG markers (e.g. [01_medical_document_verification#4]) or .md filenames in visible InsuraBot answers.
2. Clean structured `sources` metadata (`title`, `source_type`, `as_of`, `source_url`, `internal_id`) preserved for traceability.
3. Versioned schema-validated `data/insurer_products.json` registry including Aditya Birla Activ One, UIN, CIS & quote links.
4. Strict allowlist + HTTPS + anti-PHI validation on every official insurer URL (rejects untrusted/phishing/PHI URLs).
5. `POST /api/india/products/quote-handoff` records `QUOTE_HANDOFF_STARTED` audit event and NEVER sets APPLICATION_SUBMITTED or POLICY_ACTIVE.
6. Existing issued policy upload saves as `CUSTOMER_PROVIDED_UNVERIFIED` (never `ACTIVE_ISSUED`) and enforces policyholder matching.
7. Zero fabricated live premiums, zero fake approvals, zero misleading 'AI eligible' labels.
8. Stale/unavailable insurer sources disclose `Confirm current offering` with graceful fallback to the official insurer site.
9. Regression coverage for `"How can I buy a new health insurance policy?"` & `"Get this policy for me"`.
10. InsuraFinance (`/api/policy/compare`) and Dynamic Decisions (`/api/india/products`) share the exact same single product registry.
"""
from __future__ import annotations

from io import BytesIO
import re
import uuid

import fitz
from fastapi.testclient import TestClient

import main
from india_rules_engine import (
    _compute_staleness,
    load_insurer_product_registry,
    match_indian_insurer_products,
    validate_official_insurer_url,
)


def _make_pdf(lines: list[str]) -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    y = 60
    for line in lines:
        page.insert_text((50, y), line, fontsize=11)
        y += 18
    buf = BytesIO()
    doc.save(buf)
    doc.close()
    return buf.getvalue()


def _register_user(client: TestClient, display_name: str = "Meera Joshi") -> tuple[str, dict]:
    uname = f"buyer_{uuid.uuid4().hex[:8]}"
    res = client.post(
        "/api/auth/register",
        json={
            "username": uname,
            "password": "StrongPass!2026",
            "display_name": display_name,
            "email": f"{uname}@example.com",
            "age": 29,
        },
    )
    assert res.status_code == 200, res.text
    token = res.json()["token"]
    return token, {"Authorization": f"Bearer {token}"}


def test_registry_schema_allowlist_and_aditya_birla_regression():
    reg = load_insurer_product_registry()
    assert reg.live_quote_feed_connected is False
    assert len(reg.products) >= 8

    # Every single product in the registry MUST pass strict allowlist & no-PHI validation
    for p in reg.products:
        assert p.live_quote_available is False
        assert p.pricing_status == "QUOTE_NEEDED_NO_LIVE_FEED"
        q_chk = validate_official_insurer_url(p.official_quote_url, p.allowed_hosts)
        assert q_chk["valid"], f"Quote URL failed allowlist for {p.product_id}: {q_chk}"
        c_chk = validate_official_insurer_url(p.official_cis_url, p.allowed_hosts)
        assert c_chk["valid"], f"CIS URL failed allowlist for {p.product_id}: {c_chk}"

    # Reject malicious / non-allowlisted / HTTP / PHI-bearing URLs
    assert not validate_official_insurer_url("https://evil-insurance-phish.example/quote")["valid"]
    assert not validate_official_insurer_url("http://www.hdfcergo.com/health-insurance")["valid"]
    assert not validate_official_insurer_url("https://www.hdfcergo.com/health-insurance?patient=Meera&hba1c=7.2")["valid"]

    # Aditya Birla Activ One regression check (from user screenshot)
    matched = match_indian_insurer_products(target_sum_insured=1000000)
    ab = next((x for x in matched["products"] if x["product_id"] == "ADITYA_BIRLA_ACTIV_ONE"), None)
    assert ab is not None
    assert "Aditya Birla" in ab["insurer"]
    assert ab["uin"] == "ADIHLIP24097V012324"
    assert ab["official_cis_url"].startswith("https://www.adityabirlacapital.com/")
    assert ab["official_quote_url"].startswith("https://www.adityabirlacapital.com/")
    assert ab["fit_label"] == "Educational fit check"
    assert "ai eligible" not in str(ab).lower()


def test_stale_and_unavailable_source_disclosure():
    stale, msg = _compute_staleness("2024-01-01T00:00:00Z", "ACTIVE_REFERENCE")
    assert stale is True
    assert msg and "confirm current offering" in msg.lower()

    unavail, msg2 = _compute_staleness("2026-12-04T00:00:00Z", "UNAVAILABLE")
    assert unavail is True
    assert msg2 and "confirm current offering" in msg2.lower()

    matched = match_indian_insurer_products(target_sum_insured=1000000)
    star = next((x for x in matched["products"] if x["product_id"] == "STAR_HEALTH_COMPREHENSIVE"), None)
    assert star is not None
    assert star["needs_site_confirmation"] is True
    assert "confirm current offering" in (star["staleness_notice"] or "").lower()


def test_insurabot_clean_readability_no_raw_rag_markers_and_buy_policy_flow():
    with TestClient(main.app) as client:
        _, hdr = _register_user(client, "Meera Joshi")

        # 1. Policy-buying regression question
        r_buy = client.post(
            "/api/chat",
            headers=hdr,
            json={"question": "How can I buy a new health insurance policy?"},
        )
        assert r_buy.status_code == 200, r_buy.text
        body = r_buy.json()
        ans = body["answer"]
        assert not re.search(r"\[[A-Za-z0-9_.-]+#\d+\]", ans), f"Raw RAG ID leaked: {ans}"
        assert "Your account facts:" not in ans
        assert "Approved policy references:" not in ans
        assert "official" in ans.lower()
        assert "upload" in ans.lower() or "connect" in ans.lower()
        assert body.get("more_details")
        assert len(body.get("sources") or []) >= 1
        # Traceability preserved in structured sources metadata
        for src in body["sources"]:
            assert src.get("title")
            assert src.get("source_type")
            assert src.get("internal_id")

        # 2. "Get this policy for me" must explain external handoff & NEVER claim purchase
        r_buy_me = client.post(
            "/api/chat",
            headers=hdr,
            json={"question": "Get this policy for me"},
        )
        assert r_buy_me.status_code == 200
        ans_me = r_buy_me.json()["answer"]
        assert not re.search(r"\[[A-Za-z0-9_.-]+#\d+\]", ans_me)
        assert "cannot purchase" in ans_me.lower() or "official" in ans_me.lower()
        assert "purchased successfully" not in ans_me.lower()

        # 3. Medical verification / pending report query must NOT expose [01_medical_document_verification#4]
        r_doc = client.post(
            "/api/chat",
            headers=hdr,
            json={"question": "Why is my medical report pending verification?"},
        )
        assert r_doc.status_code == 200
        ans_doc = r_doc.json()["answer"]
        assert not re.search(r"\[[A-Za-z0-9_.-]+#\d+\]", ans_doc), f"Raw RAG marker leaked: {ans_doc}"
        assert ".md" not in ans_doc


def test_quote_handoff_audit_only_policy_connect_matching_and_registry_consistency():
    with TestClient(main.app) as client:
        _, hdr = _register_user(client, "Meera Joshi")

        # 1. InsuraFinance & Dynamic Decisions share the EXACT same Indian insurer registry
        fin = client.get("/api/policy/compare", headers=hdr).json()
        dec = client.get("/api/india/products", headers=hdr).json()
        fin_ids = {p["product_id"]: p["uin"] for p in fin["india_insurer_products"]}
        dec_ids = {p["product_id"]: p["uin"] for p in dec["products"]}
        assert fin_ids == dec_ids
        assert len(fin_ids) >= 8

        # 2. Quote handoff logs QUOTE_HANDOFF_STARTED and NEVER creates an application or active policy
        ho = client.post(
            "/api/india/products/quote-handoff",
            headers=hdr,
            json={"product_id": "ADITYA_BIRLA_ACTIV_ONE", "confirmed_leaving_insuralife": True},
        )
        assert ho.status_code == 200, ho.text
        ho_data = ho.json()
        assert ho_data["event"] == "QUOTE_HANDOFF_STARTED"
        assert ho_data["disclosure"] == "You are leaving InsuraLife and applying directly with the insurer."
        assert ho_data["application_submitted"] is False
        assert ho_data["quote_received"] is False
        assert ho_data["policy_active"] is False
        assert ho_data["destination_host"] in {"www.adityabirlacapital.com", "www.adityabirlahealthinsurance.com"}

        # Confirm audit event logged & NO application/policy created
        dash = client.get("/api/dashboard", headers=hdr).json()
        assert dash["policy_status"] == "NO_POLICY"
        assert len(dash["applications"]) == 0
        timeline = client.get("/api/audit/timeline", headers=hdr).json()
        assert any(e["action"] == "QUOTE_HANDOFF_STARTED" for e in timeline["events"])

        # 3. Upload issued policy schedule -> CUSTOMER_PROVIDED_UNVERIFIED + policyholder matching!
        matched_pol = _make_pdf([
            "Aditya Birla Health Insurance",
            "Policy Schedule — Activ One Max",
            "Policyholder Name: Meera Joshi",
            "Policy Number: ABHI-2026-445512",
            "IRDAI UIN: ADIHLIP24097V012324",
            "Sum Insured: Rs. 10,00,000",
            "Annual Premium: Rs. 14,800",
            "Policy Start: 2026-04-01",
            "Renewal Date: 2027-03-31",
            "Pre-Existing Disease Waiting Period: 36 months",
        ])
        r_ok = client.post(
            "/api/policy/extract-document",
            headers=hdr,
            files={"file": ("abhi_policy.pdf", matched_pol, "application/pdf")},
        )
        assert r_ok.status_code == 200, r_ok.text
        ex_ok = r_ok.json()["extracted"]
        assert ex_ok["policy_record_status"] == "CUSTOMER_PROVIDED_UNVERIFIED"
        assert ex_ok["active_issued_confirmed"] is False
        assert ex_ok["uin"] == "ADIHLIP24097V012324"
        assert ex_ok["policyholder_match_status"] == "MATCHED"
        assert ex_ok["policyholder_mismatch_detected"] is False
        assert r_ok.json()["active_policy_changed"] is False

        # Mismatched policyholder name on uploaded policy MUST be flagged!
        other_pol = _make_pdf([
            "HDFC ERGO General Insurance",
            "Policy Schedule — Optima Secure",
            "Policyholder Name: Unrelated Stranger",
            "Policy Number: HDFC-2026-991100",
            "Sum Insured: Rs. 15,00,000",
        ])
        r_bad = client.post(
            "/api/policy/extract-document",
            headers=hdr,
            files={"file": ("other_policy.pdf", other_pol, "application/pdf")},
        )
        assert r_bad.status_code == 200, r_bad.text
        ex_bad = r_bad.json()["extracted"]
        assert ex_bad["policy_record_status"] == "CUSTOMER_PROVIDED_UNVERIFIED"
        assert ex_bad["policyholder_match_status"] == "MISMATCH_REVIEW_REQUIRED"
        assert ex_bad["policyholder_mismatch_detected"] is True
        assert client.get("/api/dashboard", headers=hdr).json()["policy_status"] == "NO_POLICY"
