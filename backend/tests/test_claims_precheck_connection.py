"""End-to-end & security tests connecting Claim Packets to Start a Claim Pre-Check.

Verifies:
1. Exact extraction of `InsuraLife_Claims_Sample_Hospital_Bill_350000_TEST_ONLY.pdf`:
   - Patient: Pravarchu Thool (MATCHED)
   - Hospital bill total: ₹3,50,000 (NOT confused with ₹3,30,000 balance)
   - Advance payment: ₹20,000
   - Outstanding balance: ₹3,30,000
   - Fictional sample test document visibly tagged (`is_sample_test_document=True`)
2. Complete connected workflow:
   Upload bill -> Extract & persist `claim_packets` -> Return real `packet_id` -> Appears in
   `/api/dashboard` `claim_packets` -> `POST /api/claims` with `evidence_type="claim_packet"`
   and `claim_packet_id` -> Persists in Claim History -> Survives reload (`/api/dashboard`).
3. Security & edge cases:
   - Unauthorized cross-user packet ID -> 403
   - Unknown packet ID -> 404
   - Blank/corrupted/invalid PDF -> 400
   - Patient identity mismatch -> UNTRUSTED_REVIEW_REQUIRED (never approved/settled)
   - Missing policy (NO_POLICY) -> PRELIMINARY_PRECHECK_NO_ACTIVE_POLICY
   - Confirmed customer-reported policy -> PRELIMINARY_PRECHECK_CUSTOMER_REPORTED_POLICY
   - Expired policy -> POLICY_EXPIRED_REVIEW_REQUIRED
   - Duplicate retry with same Idempotency-Key -> prevents duplicate claim records!
"""
from __future__ import annotations

from io import BytesIO
from pathlib import Path
import uuid

import fitz
from fastapi.testclient import TestClient

import main
from policy_document_extractor import extract_claim_evidence_packet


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


def _make_350k_sample_bill_pdf(patient_name: str = "Pravarchu Thool") -> bytes:
    return _make_pdf([
        [
            "SAMPLECARE TRAINING HOSPITAL | FICTIONAL TEST FACILITY",
            "TEST DOCUMENT - NOT A REAL HOSPITAL BILL OR INSURANCE CLAIM",
            "SAMPLE - TEST ONLY",
            "INPATIENT HOSPITAL BILL",
            "Hospital name",
            "SampleCare Training Hospital (Fictional)",
            "Patient name",
            patient_name,
            "Admission date",
            "02 Dec 2026",
            "Discharge date",
            "03 Dec 2026",
            "Case type",
            "Accidental injury / Emergency",
            "Emergency admission & assessment",
            "15,000",
            "Room and nursing (2 days)",
            "30,000",
            "Operating theatre charges",
            "85,000",
            "Orthopedic surgeon fees",
            "65,000",
            "Anaesthesia services",
            "25,000",
            "Imaging and diagnostics",
            "28,000",
            "Medicines and surgical consumables",
            "60,000",
            "Laboratory investigations",
            "20,000",
            "Physiotherapy and follow-up assessment",
            "12,000",
            "Ambulance charges",
            "10,000",
            "GRAND TOTAL / TOTAL HOSPITAL BILL",
            "350,000",
            "Advance payment received (TEST)",
            "20,000",
            "OUTSTANDING BALANCE (TEST)",
            "330,000",
            "Machine-readable test fields: Total Hospital Bill: INR 350000. Grand Total: INR 350000. Advance Paid: INR 20000. Balance Due: INR 330000. Claimed Amount: INR 350000.",
        ],
    ])


def _register(client: TestClient, display_name: str) -> tuple[str, dict]:
    uname = f"clm_{uuid.uuid4().hex[:8]}"
    r = client.post(
        "/api/auth/register",
        json={
            "username": uname,
            "password": "StrongPass!2026",
            "display_name": display_name,
            "email": f"{uname}@example.com",
            "age": 22,
        },
    )
    assert r.status_code == 200, r.text
    tok = r.json()["token"]
    return tok, {"Authorization": f"Bearer {tok}"}


def test_sample_350000_hospital_bill_exact_extraction():
    fixture_bytes = _make_350k_sample_bill_pdf()
    real_pdf = Path(r"C:\Users\Prasheeta Bang\Downloads\InsuraLife_Claims_Sample_Hospital_Bill_350000_TEST_ONLY.pdf")
    candidates = [("fixture_350k.pdf", fixture_bytes)]
    if real_pdf.exists():
        candidates.append((real_pdf.name, real_pdf.read_bytes()))

    for fname, raw in candidates:
        pkt = extract_claim_evidence_packet(raw, fname, expected_patient_name="Pravarchu Thool")
        assert pkt["patient_name"] == "Pravarchu Thool", pkt
        assert pkt["patient_match_status"] == "MATCHED", pkt
        assert pkt["patient_mismatch_detected"] is False
        assert pkt["documented_bill_total"] == 350000.0, pkt
        assert pkt["gross_total"] == 350000.0
        assert pkt["itemized_sum"] == 350000.0, pkt["itemized_charges"]
        assert len(pkt["itemized_charges"]) == 10
        assert pkt["advance_paid"] == 20000.0, pkt
        assert pkt["outstanding_balance"] == 330000.0, pkt
        assert pkt["is_sample_test_document"] is True


def test_connected_claim_packet_to_precheck_history_dedup_and_security():
    with TestClient(main.app) as client:
        _, hdr = _register(client, "Pravarchu Thool")
        _, hdr_other = _register(client, "Unauthorized User")

        # 1. Invalid / blank / corrupted PDFs rejected cleanly (400)
        r_corrupt = client.post(
            "/api/claims/extract-packet",
            headers=hdr,
            data={"claim_type": "REIMBURSEMENT"},
            files={"file": ("corrupt.pdf", b"not a real pdf", "application/pdf")},
        )
        assert r_corrupt.status_code == 400

        # 2. Extract 350,000 hospital bill -> persists in claim_packets & returns real packet_id
        bill_bytes = _make_350k_sample_bill_pdf("Pravarchu Thool")
        ext = client.post(
            "/api/claims/extract-packet",
            headers=hdr,
            data={"claim_type": "REIMBURSEMENT"},
            files={"file": ("InsuraLife_Claims_Sample_Hospital_Bill_350000_TEST_ONLY.pdf", bill_bytes, "application/pdf")},
        )
        assert ext.status_code == 200, ext.text
        packet_id = ext.json()["packet_id"]
        pkt = ext.json()["packet"]
        assert packet_id
        assert pkt["documented_bill_total"] == 350000.0
        assert pkt["advance_paid"] == 20000.0
        assert pkt["outstanding_balance"] == 330000.0
        assert pkt["is_sample_test_document"] is True

        # Confirm dashboard returns the saved claim_packet for the Pre-Check dropdown
        dash0 = client.get("/api/dashboard", headers=hdr).json()
        assert any(p["id"] == packet_id for p in dash0["claim_packets"])

        # 3. Unauthorized cross-user access to packet_id MUST return 403
        r_403 = client.post(
            "/api/claims",
            headers=hdr_other,
            json={"evidence_type": "claim_packet", "claim_packet_id": packet_id, "amount": 350000},
        )
        assert r_403.status_code == 403

        # 4. Unknown packet_id MUST return 404
        r_404 = client.post(
            "/api/claims",
            headers=hdr,
            json={"evidence_type": "claim_packet", "claim_packet_id": "nonexistent-id", "amount": 350000},
        )
        assert r_404.status_code == 404

        # 5. Run claim pre-check using the saved claim_packet_id with NO_POLICY + Idempotency-Key
        idem_key = f"claim-idem-{uuid.uuid4().hex[:8]}"
        r_no_pol = client.post(
            "/api/claims",
            headers={**hdr, "Idempotency-Key": idem_key},
            json={"evidence_type": "claim_packet", "claim_packet_id": packet_id, "amount": 350000},
        )
        assert r_no_pol.status_code == 200, r_no_pol.text
        c1 = r_no_pol.json()
        assert c1["status"] == "PRELIMINARY_PRECHECK_NO_ACTIVE_POLICY"
        assert c1["claim_paid"] is False
        assert c1["evidence_type"] == "claim_packet"
        assert c1["evidence_id"] == packet_id
        assert c1["documented_bill_total"] == 350000.0
        assert c1["advance_paid"] == 20000.0
        assert c1["outstanding_balance"] == 330000.0
        assert c1["is_sample_test_document"] is True

        # Retry with the same Idempotency-Key -> prevented duplicate claim record!
        r_retry = client.post(
            "/api/claims",
            headers={**hdr, "Idempotency-Key": idem_key},
            json={"evidence_type": "claim_packet", "claim_packet_id": packet_id, "amount": 350000},
        )
        assert r_retry.status_code == 200
        assert r_retry.json()["duplicate_prevented"] is True
        assert r_retry.json()["claim_id"] == c1["claim_id"]

        # Reload dashboard -> saved claim persists in Claim History with NO duplicate!
        dash1 = client.get("/api/dashboard", headers=hdr).json()
        assert len(dash1["claims"]) == 1
        assert dash1["claims"][0]["amount"] == 350000
        assert dash1["claims"][0]["evidence_type"] == "claim_packet"

        # 6. Activate customer-reported policy -> re-run pre-check with fresh Idempotency-Key
        conf = client.post(
            "/api/policy/confirm-import",
            headers=hdr,
            json={
                "insurer_name": "Aditya Birla Health Insurance",
                "plan_name": "Activ One Max",
                "policy_number": "ABHI/HLT/DEMO/2026/110245",
                "policyholder_name": "Pravarchu Thool",
                "sum_insured": 1000000,
                "annual_premium": 14300,
                "starts_on": "2026-12-01",
                "ends_on": "2027-11-30",
                "waiting_period_months": 36,
                "is_sample_test_document": True,
                "customer_confirmed": True,
            },
        )
        assert conf.status_code == 200

        r_with_pol = client.post(
            "/api/claims",
            headers={**hdr, "Idempotency-Key": f"claim-pol-{uuid.uuid4().hex[:8]}"},
            json={"evidence_type": "claim_packet", "claim_packet_id": packet_id, "amount": 350000},
        )
        assert r_with_pol.status_code == 200, r_with_pol.text
        c2 = r_with_pol.json()
        assert c2["status"] == "PRELIMINARY_PRECHECK_CUSTOMER_REPORTED_POLICY"
        assert c2["claim_paid"] is False
        assert c2["issuer_authenticated"] is False
        assert c2["is_sample_test_document"] is True
        assert any("within" in r.lower() for r in c2["reasons"])

        # 7. Patient mismatch bill -> UNTRUSTED_REVIEW_REQUIRED on claim pre-check!
        bad_bill = _make_350k_sample_bill_pdf("Completely Different Person")
        ext_bad = client.post(
            "/api/claims/extract-packet",
            headers=hdr,
            data={"claim_type": "REIMBURSEMENT"},
            files={"file": ("mismatch_350k.pdf", bad_bill, "application/pdf")},
        )
        assert ext_bad.status_code == 200
        bad_pid = ext_bad.json()["packet_id"]
        r_mis = client.post(
            "/api/claims",
            headers={**hdr, "Idempotency-Key": f"claim-mis-{uuid.uuid4().hex[:8]}"},
            json={"evidence_type": "claim_packet", "claim_packet_id": bad_pid, "amount": 350000},
        )
        assert r_mis.status_code == 200
        assert r_mis.json()["status"] == "UNTRUSTED_REVIEW_REQUIRED"
        assert r_mis.json()["claim_paid"] is False

        # 8. Expired policy -> POLICY_EXPIRED_REVIEW_REQUIRED on claim pre-check!
        client.post(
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
        r_exp = client.post(
            "/api/claims",
            headers={**hdr, "Idempotency-Key": f"claim-exp-{uuid.uuid4().hex[:8]}"},
            json={"evidence_type": "claim_packet", "claim_packet_id": packet_id, "amount": 350000},
        )
        assert r_exp.status_code == 200
        assert r_exp.json()["status"] == "POLICY_EXPIRED_REVIEW_REQUIRED"
        assert r_exp.json()["claim_paid"] is False
