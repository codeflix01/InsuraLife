"""Comprehensive verification suite for the Final Complete India Agentic Health Insurance platform.

Covers:
1. Effective-dated India GST rules (18% before 2025-09-22, 0% individual/family floater from 2025-09-22, 18% group).
2. Deterministic Decimal Hospital Bill Out-of-Pocket Simulator (exact rupee conservation, deductibles, co-pay,
   non-payables, room-rent proportionate deduction, sub-limit cap, restoration, waiting period) & 3/5/10-year projections.
3. InsuraFinance non-empty table recovery on low budget + persisted saved scenarios.
4. Sourced Indian company-specific policy intelligence (8 insurers, UINs, official CIS links, honest Quote needed) + shortlist persistence.
5. Claims packet extraction WITH NO ACTIVE POLICY (DOCUMENT_PACKET_PREPARED + COVERAGE_NOT_ASSESSED_NO_POLICY),
   duplicate SHA-256 detection, untrusted document review flagging, JSON export & tenant isolation.
6. InsuraBot deterministic tools (₹12L hospital bill simulation, GST, Indian insurer comparison) & per-user consented memory CRUD + isolation.
7. Talk to InsuraLife (DEMO_CALL_SIMULATION transparent banner, persisted call transcripts & confirmed escalation ticket).
"""
from __future__ import annotations

import uuid
from decimal import Decimal
from io import BytesIO

import fitz
import pytest
from fastapi.testclient import TestClient

import main
from finance import project_future_health_budget, simulate_hospital_bill
from india_rules_engine import classify_health_gst, get_india_rules_summary, match_indian_insurer_products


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


def _register_and_login(client: TestClient, prefix: str = "indiauser", name: str = "Aarav Deshmukh") -> tuple[str, str]:
    uname = f"{prefix}_{uuid.uuid4().hex[:8]}"
    pw = "StrongPass!2026"
    r = client.post(
        "/api/auth/register",
        json={"username": uname, "password": pw, "display_name": name, "email": f"{uname}@example.com", "age": 31},
    )
    assert r.status_code == 200, r.text
    return r.json()["token"], uname


# -------------------------- 1. India GST Effective-Date & Rules Unit Tests --------------------------

def test_india_gst_effective_date_classification():
    before = classify_health_gst("INDIVIDUAL", as_of="2025-09-21")
    assert before["gst_rate_pct"] == Decimal("18")
    assert before["gst_status"] == "HISTORICAL_18_PCT_PRE_EXEMPTION"

    on_date = classify_health_gst("INDIVIDUAL", as_of="2025-09-22")
    assert on_date["gst_rate_pct"] == Decimal("0")
    assert on_date["gst_status"] == "EXEMPT_0_PCT"
    assert on_date["effective_date_evaluated"] == "2025-09-22"

    floater = classify_health_gst("FAMILY_FLOATER", as_of="2026-05-01")
    assert floater["gst_rate_pct"] == Decimal("0")
    assert floater["gst_status"] == "EXEMPT_0_PCT"

    group = classify_health_gst("GROUP", as_of="2026-05-01")
    assert group["gst_rate_pct"] == Decimal("18")
    assert group["gst_status"] == "GROUP_POLICY_VERIFY_INVOICE_18_PCT"


def test_india_rules_and_sourced_insurer_catalog():
    rules = get_india_rules_summary("INDIVIDUAL", as_of="2026-06-01")
    assert float(rules["gst_classification"]["gst_rate_pct"]) == 0.0
    assert any("36 months" in r["summary"] for r in rules["rules"])
    assert any("60 months" in r["summary"] for r in rules["rules"])

    matched = match_indian_insurer_products(target_sum_insured=1000000, declared_conditions=["Diabetes"], provisional_score=48)
    products = matched["products"]
    assert len(products) >= 8
    insurer_text = " | ".join(p["insurer"] for p in products)
    for expected in ["HDFC ERGO", "Care Health", "Niva Bupa", "Star Health", "ICICI Lombard", "Tata AIG"]:
        assert expected in insurer_text
    for p in products:
        assert p["uin"]
        assert p["official_cis_url"].startswith("https://")
        assert p["pricing_status"] == "QUOTE_NEEDED_NO_LIVE_FEED"
        assert p["live_quote_available"] is False


# -------------------------- 2. Deterministic Decimal Hospital Bill Simulator --------------------------

@pytest.mark.parametrize(
    "kwargs,expected_insurer,expected_oop",
    [
        # Clean ₹5L bill inside ₹10L SI, zero deductible/copay/non-payables
        (dict(bill_amount=500000, sum_insured=1000000, deductible=0, copay_pct=0, non_payable_items=0), 500000, 0),
        # Deductible larger than bill -> insurer pays 0
        (dict(bill_amount=40000, sum_insured=500000, deductible=100000, copay_pct=10, non_payable_items=0), 0, 40000),
        # ₹5L bill, ₹50k non-payables, ₹50k deductible, 10% copay on ₹4L (₹40k) -> insurer ₹3.6L, OOP ₹1.4L
        (dict(bill_amount=500000, sum_insured=1000000, deductible=50000, copay_pct=10, non_payable_items=50000), 360000, 140000),
        # Room-rent proportionate deduction (actual ₹10k vs limit ₹8k -> 80% admissible) -> insurer ₹4L, OOP ₹1L
        (dict(bill_amount=500000, sum_insured=1000000, deductible=0, copay_pct=0, non_payable_items=0, room_rent_actual=10000, room_rent_limit=8000), 400000, 100000),
        # Sub-limit cap ₹3L on ₹5L bill -> insurer ₹3L, OOP ₹2L
        (dict(bill_amount=500000, sum_insured=1000000, deductible=0, copay_pct=0, non_payable_items=0, sublimit_cap=300000), 300000, 200000),
        # ₹12L bill on ₹10L SI WITHOUT restoration -> insurer ₹10L, OOP ₹2L
        (dict(bill_amount=1200000, sum_insured=1000000, deductible=0, copay_pct=0, non_payable_items=0, restoration_available=False), 1000000, 200000),
        # ₹12L bill on ₹10L SI WITH restoration -> insurer ₹12L, OOP ₹0
        (dict(bill_amount=1200000, sum_insured=1000000, deductible=0, copay_pct=0, non_payable_items=0, restoration_available=True), 1200000, 0),
        # Waiting period active -> insurer ₹0, OOP ₹5L
        (dict(bill_amount=500000, sum_insured=1000000, deductible=0, copay_pct=0, non_payable_items=0, waiting_period_active=True), 0, 500000),
    ],
)
def test_hospital_bill_simulator_exact_conservation(kwargs, expected_insurer, expected_oop):
    res = simulate_hospital_bill(**kwargs)
    assert res["conditional_insurer_share"] == expected_insurer
    assert res["estimated_customer_oop"] == expected_oop
    assert res["conditional_insurer_share"] + res["estimated_customer_oop"] == res["inputs"]["bill_amount"]


def test_future_health_budget_projections_3_5_10_years():
    proj = project_future_health_budget(
        base_annual_premium=20000,
        monthly_income=80000,
        policy_category="INDIVIDUAL",
        as_of_date="2026-06-01",
        medical_inflation_pct=12.0,
        premium_escalation_pct=8.0,
        shock_bill_today=500000,
    )
    assert proj["gst_classification"]["gst_rate_pct"] == 0.0
    assert [h["years"] for h in proj["horizons"]] == [3, 5, 10]
    assert proj["horizons"][0]["projected_hospital_bill_shock"] > 500000
    assert proj["horizons"][2]["projected_hospital_bill_shock"] > proj["horizons"][1]["projected_hospital_bill_shock"]
    assert proj["affordability_pct_of_income"] > 0


# -------------------------- 3. Full API Integration Tests --------------------------

def test_end_to_end_india_finance_claims_memory_and_voice_simulation():
    with TestClient(main.app) as client:
        tok_a, _ = _register_and_login(client, "usera", "Aarav Deshmukh")
        tok_b, _ = _register_and_login(client, "userb", "Priya Kulkarni")
        hdr_a = {"Authorization": f"Bearer {tok_a}"}
        hdr_b = {"Authorization": f"Bearer {tok_b}"}

        # 3A. InsuraFinance low budget NEVER 422s & returns non-empty catalog + India insurers
        cmp_low = client.get("/api/policy/compare?monthly_budget=100", headers=hdr_a)
        assert cmp_low.status_code == 200, cmp_low.text
        cmp_body = cmp_low.json()
        assert len(cmp_body["options"]) >= 3
        assert len(cmp_body["india_insurer_products"]) >= 8
        assert cmp_body.get("budget_warning")
        assert cmp_body["gst_classification"]["gst_rate_pct"] == 0.0

        # 3B. Save a Hospital Bill simulation scenario & verify persistence
        sim_resp = client.post(
            "/api/finance/simulate",
            headers=hdr_a,
            json={
                "title": "₹12L Cardiac Hospitalization",
                "bill_amount": 1200000,
                "sum_insured": 1000000,
                "deductible": 25000,
                "copay_pct": 10,
                "non_payable_items": 50000,
                "room_rent_actual": 8000,
                "room_rent_limit": 8000,
                "policy_category": "INDIVIDUAL",
                "base_annual_premium": 18000,
                "monthly_income": 75000,
                "save_scenario": True,
            },
        )
        assert sim_resp.status_code == 200, sim_resp.text
        sim_data = sim_resp.json()
        assert sim_data["scenario_id"]
        assert sim_data["simulation"]["conditional_insurer_share"] + sim_data["simulation"]["estimated_customer_oop"] == 1200000
        scen_list = client.get("/api/finance/scenarios", headers=hdr_a).json()["scenarios"]
        assert any(s["id"] == sim_data["scenario_id"] for s in scen_list)
        # Tenant isolation: user B cannot see user A's scenarios
        assert len(client.get("/api/finance/scenarios", headers=hdr_b).json()["scenarios"]) == 0

        # 3C. India insurer product shortlist persistence
        ind_prods = client.get("/api/india/products?target_sum_insured=1000000", headers=hdr_a)
        assert ind_prods.status_code == 200
        first_prod = ind_prods.json()["products"][0]
        save_plan = client.post(
            "/api/india/products/save",
            headers=hdr_a,
            json={
                "product_id": first_prod["product_id"],
                "insurer": first_prod["insurer"],
                "product_name": first_prod["product_name"],
                "uin": first_prod["uin"],
                "status": "SHORTLISTED",
                "note": "Shortlisted for comparison",
            },
        )
        assert save_plan.status_code == 200
        dash_a = client.get("/api/dashboard", headers=hdr_a).json()
        assert any(sp["product_id"] == first_prod["product_id"] for sp in dash_a["saved_plans"])

        # 3D. Claims Packet Extraction WITH NO ACTIVE POLICY + Duplicate SHA-256 + Export + Tenant Isolation
        bill_pdf = _make_pdf([
            "Sahyadri Super Speciality Hospital, Pune",
            "FINAL HOSPITAL BILL & DISCHARGE SUMMARY",
            "Patient Name: Aarav Deshmukh",
            "Diagnosis: Acute Appendicitis - Laparoscopic Appendectomy",
            "Admission Date: 2026-04-10",
            "Discharge Date: 2026-04-13",
            "Room Charges: Rs. 36,000",
            "Surgeon & OT Charges: Rs. 1,10,000",
            "Pharmacy & Consumables: Rs. 24,000",
            "Grand Total Bill Amount: Rs. 1,70,000",
        ])
        pkt_r1 = client.post(
            "/api/claims/extract-packet",
            headers=hdr_a,
            data={"claim_type": "REIMBURSEMENT"},
            files={"file": ("sahyadri_bill.pdf", bill_pdf, "application/pdf")},
        )
        assert pkt_r1.status_code == 200, pkt_r1.text
        pkt1_id = pkt_r1.json()["packet_id"]
        pkt1 = pkt_r1.json()["packet"]
        assert pkt1["packet_status"] == "DOCUMENT_PACKET_PREPARED"
        assert pkt1["coverage_status"] == "COVERAGE_NOT_ASSESSED_NO_POLICY"
        assert pkt1["documented_bill_total"] >= 170000
        assert pkt1["duplicate_invoice_detected"] is False

        # Re-upload exact same bill -> duplicate SHA-256 flagged!
        pkt_r2 = client.post(
            "/api/claims/extract-packet",
            headers=hdr_a,
            data={"claim_type": "REIMBURSEMENT"},
            files={"file": ("sahyadri_bill_copy.pdf", bill_pdf, "application/pdf")},
        )
        assert pkt_r2.status_code == 200
        pkt2 = pkt_r2.json()["packet"]
        assert pkt2["duplicate_invoice_detected"] is True
        assert any("Duplicate invoice detected" in w for w in pkt2["trust_warnings"])

        # Export packet JSON (own user OK, other user 403)
        exp_a = client.get(f"/api/claims/packets/{pkt1_id}/export", headers=hdr_a)
        assert exp_a.status_code == 200
        assert exp_a.json()["packet"]["documented_bill_total"] >= 170000
        exp_b = client.get(f"/api/claims/packets/{pkt1_id}/export", headers=hdr_b)
        assert exp_b.status_code == 403

        # Untrusted claim bill (different patient name) -> UNTRUSTED_REVIEW_REQUIRED
        mismatch_bill = _make_pdf([
            "Apollo Diagnostics Hospital",
            "FINAL HOSPITAL BILL",
            "Patient Name: Completely Different Person",
            "Diagnosis: Elective Procedure",
            "Total Payable: Rs. 2,50,000",
        ])
        pkt_bad = client.post(
            "/api/claims/extract-packet",
            headers=hdr_a,
            data={"claim_type": "REIMBURSEMENT"},
            files={"file": ("mismatch_bill.pdf", mismatch_bill, "application/pdf")},
        )
        assert pkt_bad.status_code == 200
        assert pkt_bad.json()["packet"]["packet_status"] == "UNTRUSTED_REVIEW_REQUIRED"
        assert len(pkt_bad.json()["packet"]["trust_warnings"]) >= 1

        # 3E. InsuraBot Memory CRUD + Tenant Isolation + Deterministic Financial & India Policy Tools
        m_save = client.post(
            "/api/memory",
            headers=hdr_a,
            json={"fact_key": "preferred_city", "fact_value": "Pune", "consent_retained": True},
        )
        assert m_save.status_code == 200
        assert any(f["fact_key"] == "preferred_city" and f["fact_value"] == "Pune" for f in m_save.json()["facts"])
        assert len(client.get("/api/memory", headers=hdr_b).json()["facts"]) == 0

        chat_bill = client.post("/api/chat", headers=hdr_a, json={"question": "Estimate a ₹12 lakh hospital bill"})
        assert chat_bill.status_code == 200, chat_bill.text
        ans_bill = chat_bill.json()["answer"]
        assert "12,00,000" in ans_bill or "1,200,000" in ans_bill
        assert "out-of-pocket" in ans_bill.lower()

        chat_gst = client.post("/api/chat", headers=hdr_a, json={"question": "What is the GST rate on individual health insurance in India?"})
        assert chat_gst.status_code == 200
        ans_gst = chat_gst.json()["answer"]
        assert "0%" in ans_gst or "0.0%" in ans_gst
        assert "2025" in ans_gst or "September" in ans_gst

        chat_ins = client.post("/api/chat", headers=hdr_a, json={"question": "Compare HDFC ERGO vs Niva Bupa health policies"})
        assert chat_ins.status_code == 200
        ans_ins = chat_ins.json()["answer"]
        assert "HDFC ERGO" in ans_ins
        assert "Niva Bupa" in ans_ins
        assert "Quote needed" in ans_ins

        m_del = client.delete("/api/memory/preferred_city", headers=hdr_a)
        assert m_del.status_code == 200
        assert len(client.get("/api/memory", headers=hdr_a).json()["facts"]) == 0

        # 3F. Talk to InsuraLife — Demo Call Simulation + Persisted Transcript + Confirmed Escalation Ticket
        call_r = client.post(
            "/api/voice/call-session",
            headers=hdr_a,
            json={
                "mode": "DEMO_CALL_SIMULATION",
                "utterance": "My claim is pending. What do I do?",
                "language": "en",
                "confirm_escalation": True,
                "phone": "+91 98200 11223",
            },
        )
        assert call_r.status_code == 200, call_r.text
        call_data = call_r.json()
        assert call_data["mode_disclosure"] == "Demo call simulation — no actual phone connection"
        assert call_data["answer"]
        assert call_data["support_ticket_id"]

        sessions_a = client.get("/api/voice/call-sessions", headers=hdr_a).json()["sessions"]
        assert any(s["id"] == call_data["session_id"] for s in sessions_a)
        assert len(client.get("/api/voice/call-sessions", headers=hdr_b).json()["sessions"]) == 0
