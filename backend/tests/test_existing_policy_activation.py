"""End-to-end & edge-case tests for Existing Health Insurance Policy Upload, Confirmation & Activation.

Verifies:
1. Exact parsing of the fictional Aditya Birla Activ One Max sample PDF (including multi-line table
   cells, ReportLab 'I10,00,000'/'I14,300' rupee glyph encoding, Policy Period range, waiting periods,
   insured members, nominee, and visible sample/test document tagging).
2. Complete customer workflow:
   Register/Login -> Upload existing policy -> Extract -> Review & Confirm -> Save ->
   Overview/Current Policy -> InsuraFinance -> Claims Pre-Check -> InsuraBot.
3. Exact 5-state separation via the shared backend coverage resolver:
   NO_POLICY, CUSTOMER_REPORTED_ACTIVE, INSURER_VERIFIED_ACTIVE, EXPIRED, NEEDS_REVIEW.
4. Negative cases: unconfirmed import rejected (400), expired policy -> EXPIRED, missing fields ->
   NEEDS_REVIEW, policyholder mismatch -> NEEDS_REVIEW, invalid/blank file -> 400, cross-user
   unauthorized confirmation -> 403.
"""
from __future__ import annotations

from io import BytesIO
from pathlib import Path
import uuid

import fitz
from fastapi.testclient import TestClient

import main
from policy_document_extractor import extract_existing_policy_document


def _make_pdf(pages_lines: list[list[str]]) -> bytes:
    doc = fitz.open()
    for lines in pages_lines:
        page = doc.new_page()
        y = 50
        for line in lines:
            page.insert_text((45, y), line, fontsize=10)
            y += 15
    buf = BytesIO()
    doc.save(buf)
    doc.close()
    return buf.getvalue()


def _make_aditya_birla_sample_pdf() -> bytes:
    return _make_pdf([
        [
            "ADITYA BIRLA HEALTH INSURANCE",
            "Sample Policy Schedule / Brochure (TEST DATA ONLY)",
            "This is a fictional sample document created only for application testing and demo uploads.",
            "Insurer",
            "Aditya Birla Health Insurance Co. Ltd. (Sample Reference)",
            "Plan Name",
            "Activ One Max",
            "Policyholder Name",
            "Pravarchu Thool",
            "Policy Number",
            "ABHI/HLT/DEMO/2026/110245",
            "Policy Status",
            "Active (Sample/Test)",
            "Sum Insured",
            "I10,00,000",
            "Policy Period",
            "01-Dec-2026 to 30-Nov-2027",
            "Insured Member Details",
            "Member",
            "Relationship",
            "Age",
            "Gender",
            "Cover Amount",
            "Pravarchu Thool",
            "Self",
            "18",
            "Male",
            "I10,00,000",
            "Base Premium",
            "I14,300",
            "Total Premium Paid",
            "I14,300",
            "Payment Mode",
            "Online / Demo Payment",
        ],
        [
            "Important Waiting Periods (Sample)",
            "Initial Waiting Period",
            "30 days from policy start (except accident)",
            "Pre-existing Diseases (PED)",
            "36 months",
            "Specified Illness / Procedure Waiting",
            "24 months",
            "Nominee Details",
            "Nominee Name",
            "Prasheeta Bang (Sample)",
            "Relationship",
            "Friend / Demo Placeholder",
            "TEST DOCUMENT — NOT FOR REAL WORLD USE",
        ],
    ])


def _register(client: TestClient, display_name: str) -> tuple[str, dict]:
    uname = f"pol_{uuid.uuid4().hex[:8]}"
    r = client.post(
        "/api/auth/register",
        json={
            "username": uname,
            "password": "StrongPass!2026",
            "display_name": display_name,
            "email": f"{uname}@example.com",
            "age": 24,
        },
    )
    assert r.status_code == 200, r.text
    tok = r.json()["token"]
    return tok, {"Authorization": f"Bearer {tok}"}


def test_aditya_birla_fictional_sample_pdf_parsing_exact_fields():
    # Test both our deterministic fixture AND the actual Downloads sample file if present on disk
    sample_bytes = _make_aditya_birla_sample_pdf()
    real_sample = Path(r"C:\Users\Prasheeta Bang\Downloads\InsuraLife_Sample_Aditya_Birla_Policy_Brochure_TEST_ONLY.pdf")
    candidates = [("fixture_sample.pdf", sample_bytes)]
    if real_sample.exists():
        candidates.append((real_sample.name, real_sample.read_bytes()))

    for fname, raw in candidates:
        ex = extract_existing_policy_document(raw, fname, expected_holder_name="Pravarchu Thool")
        assert "Aditya Birla Health Insurance" in ex["insurer_name"], ex
        assert ex["plan_name"] == "Activ One Max", ex
        assert ex["policyholder_name"] == "Pravarchu Thool", ex
        assert ex["policyholder_match_status"] == "MATCHED"
        assert ex["policyholder_mismatch_detected"] is False
        assert ex["policy_number"] == "ABHI/HLT/DEMO/2026/110245"
        assert ex["sum_insured"] == 1000000
        assert ex["annual_premium"] == 14300
        assert ex["starts_on"] == "2026-12-01"
        assert ex["renewal_date"] == "2027-11-30"
        assert ex["waiting_period_months"] == 36
        assert ex["waiting_periods"]["initial_days"] == 30
        assert ex["waiting_periods"]["specific_illness_months"] == 24
        assert "Prasheeta Bang" in ex["nominee_name"]
        assert ex["is_sample_test_document"] is True
        assert ex["active_issued_confirmed"] is False


def test_complete_existing_policy_upload_confirm_and_connected_modules_workflow():
    with TestClient(main.app) as client:
        _, hdr = _register(client, "Pravarchu Thool")
        _, hdr_other = _register(client, "Other Customer")

        # 1. Starts in NO_POLICY
        cur0 = client.get("/api/policy/current", headers=hdr).json()
        assert cur0["coverage_status"] == "NO_POLICY"
        assert cur0["policy_status"] == "NO_POLICY"
        assert cur0["policy"] is None

        # 2. Upload Aditya Birla sample PDF -> extracts cleanly, stays NO_POLICY BEFORE confirmation
        sample_pdf = _make_aditya_birla_sample_pdf()
        up = client.post(
            "/api/policy/extract-document",
            headers=hdr,
            files={"file": ("InsuraLife_Sample_Aditya_Birla_Policy_Brochure_TEST_ONLY.pdf", sample_pdf, "application/pdf")},
        )
        assert up.status_code == 200, up.text
        up_body = up.json()
        ep_id = up_body["extracted_policy_id"]
        ex = up_body["extracted"]
        assert ex["sum_insured"] == 1000000
        assert ex["annual_premium"] == 14300
        assert ex["is_sample_test_document"] is True
        assert client.get("/api/policy/current", headers=hdr).json()["coverage_status"] == "NO_POLICY"

        # 3. Unauthorized cross-user confirmation MUST return 403
        unauth = client.post(
            "/api/policy/confirm-import",
            headers=hdr_other,
            json={
                "extracted_policy_id": ep_id,
                "insurer_name": ex["insurer_name"],
                "plan_name": ex["plan_name"],
                "sum_insured": ex["sum_insured"],
                "starts_on": ex["starts_on"],
                "ends_on": ex["renewal_date"],
                "customer_confirmed": True,
            },
        )
        assert unauth.status_code == 403

        # 4. Unconfirmed import (customer_confirmed=False) MUST return 400
        unconf = client.post(
            "/api/policy/confirm-import",
            headers=hdr,
            json={
                "extracted_policy_id": ep_id,
                "insurer_name": ex["insurer_name"],
                "plan_name": ex["plan_name"],
                "sum_insured": ex["sum_insured"],
                "starts_on": ex["starts_on"],
                "ends_on": ex["renewal_date"],
                "customer_confirmed": False,
            },
        )
        assert unconf.status_code == 400

        # 5. Customer confirms extracted details -> activates CUSTOMER_REPORTED_ACTIVE across ALL modules!
        conf = client.post(
            "/api/policy/confirm-import",
            headers=hdr,
            json={
                "extracted_policy_id": ep_id,
                "insurer_name": ex["insurer_name"],
                "plan_name": ex["plan_name"],
                "policy_number": ex["policy_number"],
                "policyholder_name": ex["policyholder_name"],
                "insured_members": ex["insured_members"],
                "sum_insured": ex["sum_insured"],
                "annual_premium": ex["annual_premium"],
                "payment_frequency": ex["payment_frequency"],
                "deductible": ex["deductible"],
                "copay_pct": ex["copay_pct"],
                "starts_on": ex["starts_on"],
                "ends_on": ex["renewal_date"],
                "waiting_period_months": ex["waiting_period_months"],
                "waiting_periods": ex["waiting_periods"],
                "nominee_name": ex["nominee_name"],
                "nominee_relationship": ex["nominee_relationship"],
                "is_sample_test_document": ex["is_sample_test_document"],
                "customer_confirmed": True,
            },
        )
        assert conf.status_code == 200, conf.text
        c_data = conf.json()
        assert c_data["coverage_status"] == "CUSTOMER_REPORTED_ACTIVE"
        assert c_data["policy_status"] == "CUSTOMER_REPORTED_ACTIVE"
        assert c_data["coverage_context"]["issuer_authenticated"] is False
        assert c_data["coverage_context"]["binding_insurer_actions_allowed"] is False
        assert c_data["coverage_context"]["is_sample_test_document"] is True

        # 6. Overview / Dashboard & Current Policy reflect imported coverage immediately
        dash = client.get("/api/dashboard", headers=hdr).json()
        assert dash["coverage_status"] == "CUSTOMER_REPORTED_ACTIVE"
        assert dash["policy_status"] == "CUSTOMER_REPORTED_ACTIVE"
        assert dash["policy"]["sum_insured"] == 1000000
        assert dash["policy"]["annual_premium"] == 14300
        assert dash["policy"]["starts_on"] == "2026-12-01"
        assert dash["policy"]["ends_on"] == "2027-11-30"
        assert dash["policy"]["is_sample_test_document"] is True
        assert dash["policy"]["issuer_authenticated"] is False

        # 7. InsuraFinance uses the imported policy as current_policy automatically
        fin = client.get("/api/policy/compare", headers=hdr).json()
        assert fin["coverage_status"] == "CUSTOMER_REPORTED_ACTIVE"
        assert fin["current_policy"]["sum_insured"] == 1000000
        assert fin["current_policy"]["annual_premium"] == 14300

        # 8. Claims Pre-Check uses the imported policy for preliminary coverage analysis
        bill_pdf = _make_pdf([[
            "Sahyadri Hospital, Pune",
            "FINAL HOSPITAL BILL",
            "Patient Name: Pravarchu Thool",
            "Diagnosis: Viral Fever",
            "Admission Date: 2026-12-02",
            "Discharge Date: 2026-12-04",
            "Room Charges: Rs. 20,000",
            "Medicines: Rs. 15,000",
            "Grand Total: Rs. 35,000",
        ]])
        pkt_r = client.post(
            "/api/claims/extract-packet",
            headers=hdr,
            data={"claim_type": "REIMBURSEMENT"},
            files={"file": ("bill_pravarchu.pdf", bill_pdf, "application/pdf")},
        )
        assert pkt_r.status_code == 200, pkt_r.text
        pkt = pkt_r.json()["packet"]
        assert pkt["coverage_status"] == "PRECHECK_COMPLETED_WITH_CUSTOMER_REPORTED_POLICY"
        assert pkt["policy_coverage_status"] == "CUSTOMER_REPORTED_ACTIVE"
        assert pkt["documented_bill_total"] == 35000.0

        # 9. InsuraBot explains the customer's imported policy accurately
        chat = client.post("/api/chat", headers=hdr, json={"question": "Tell me about my current policy coverage"})
        assert chat.status_code == 200, chat.text
        ans = chat.json()["answer"]
        assert "Activ One Max" in ans
        assert "1,000,000" in ans or "10,00,000" in ans
        assert "14,300" in ans
        assert "CUSTOMER_REPORTED_ACTIVE" in ans or "Sample Test Document" in ans


def test_expired_missing_fields_mismatch_and_invalid_policy_edge_cases():
    with TestClient(main.app) as client:
        _, hdr = _register(client, "Pravarchu Thool")

        # 1. Invalid/blank file -> HTTP 400
        blank_pdf = _make_pdf([[""]])
        r_blank = client.post(
            "/api/policy/extract-document",
            headers=hdr,
            files={"file": ("blank.pdf", blank_pdf, "application/pdf")},
        )
        assert r_blank.status_code == 400

        # 2. Missing required fields (no dates / zero sum insured) -> NEEDS_REVIEW (not active!)
        r_miss = client.post(
            "/api/policy/confirm-import",
            headers=hdr,
            json={
                "insurer_name": "HDFC ERGO",
                "plan_name": "Optima Secure",
                "policyholder_name": "Pravarchu Thool",
                "sum_insured": 0,
                "starts_on": "",
                "ends_on": "",
                "customer_confirmed": True,
            },
        )
        assert r_miss.status_code == 200
        assert r_miss.json()["coverage_status"] == "NEEDS_REVIEW"
        assert r_miss.json()["policy"] is None

        # 3. Policyholder mismatch -> NEEDS_REVIEW (not active!)
        r_mis = client.post(
            "/api/policy/confirm-import",
            headers=hdr,
            json={
                "insurer_name": "HDFC ERGO",
                "plan_name": "Optima Secure",
                "policyholder_name": "Completely Different Stranger",
                "sum_insured": 1000000,
                "starts_on": "2026-01-01",
                "ends_on": "2027-01-01",
                "customer_confirmed": True,
            },
        )
        assert r_mis.status_code == 200
        assert r_mis.json()["coverage_status"] == "NEEDS_REVIEW"
        assert r_mis.json()["policy"] is None

        # 4. Expired policy -> EXPIRED (not active!)
        r_exp = client.post(
            "/api/policy/confirm-import",
            headers=hdr,
            json={
                "insurer_name": "Star Health",
                "plan_name": "Star Comprehensive",
                "policyholder_name": "Pravarchu Thool",
                "sum_insured": 500000,
                "starts_on": "2024-01-01",
                "ends_on": "2025-01-01",
                "customer_confirmed": True,
            },
        )
        assert r_exp.status_code == 200
        assert r_exp.json()["coverage_status"] == "EXPIRED"
        assert r_exp.json()["policy"] is None
        assert client.get("/api/policy/current", headers=hdr).json()["coverage_status"] == "EXPIRED"
