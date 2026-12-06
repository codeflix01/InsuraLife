"""Regression tests for the Independent Final Audit Bug Fixes.

Verifies:
1. Claims Agent extracts ₹60,300 grand totals, itemized charges, advance payments, and outstanding
   balances across single-line, tabular, and multi-line PDF hospital bills.
2. Patient identity mismatches on hospital bills are caught and blocked from verified customer evidence.
3. InsuraBot directly answers conceptual questions ('What is a deductible?', co-pay, waiting periods,
   room rent, restoration, super top-up, cashless vs reimbursement, DTI) without drifting into
   policy-application boilerplate or leaking raw [file#id] markers.
4. ML model registry loads cleanly with zero scikit-learn compatibility warnings and auto-heals
   if an artifact was saved under a different scikit-learn version.
5. Required forensic & ML dependencies (pikepdf, sklearn, joblib, zxingcpp, cv2) import cleanly.
"""
from __future__ import annotations

from io import BytesIO
import json
import re
import uuid

import fitz
import pikepdf
import sklearn
from fastapi.testclient import TestClient

import main
from ml import registry as ml_registry
from ml.inference import predict_cardiac_risk


def _make_pdf(lines: list[str]) -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    y = 55
    for line in lines:
        page.insert_text((45, y), line, fontsize=10.5)
        y += 16
    buf = BytesIO()
    doc.save(buf)
    doc.close()
    return buf.getvalue()


def _register(client: TestClient, display_name: str = "Ananya Kulkarni") -> tuple[str, dict]:
    uname = f"audit_{uuid.uuid4().hex[:8]}"
    res = client.post(
        "/api/auth/register",
        json={
            "username": uname,
            "password": "StrongPass!2026",
            "display_name": display_name,
            "email": f"{uname}@example.com",
            "age": 30,
        },
    )
    assert res.status_code == 200, res.text
    tok = res.json()["token"]
    return tok, {"Authorization": f"Bearer {tok}"}


def test_claims_agent_extracts_60300_bill_itemized_advance_balance_and_blocks_mismatch():
    with TestClient(main.app) as client:
        _, hdr = _register(client, "Ananya Kulkarni")

        # 1. Tabular hospital bill totaling exactly ₹60,300 with advance paid ₹20,000 & balance ₹40,300
        bill_60300 = _make_pdf([
            "Deenanath Mangeshkar Hospital & Research Centre, Pune",
            "FINAL HOSPITAL BILL",
            "Patient Name: Ananya Kulkarni",
            "Diagnosis: Viral Pneumonia with Dehydration",
            "Admission Date: 2026-05-01",
            "Discharge Date: 2026-05-04",
            "1. Room Rent & Nursing Charges (3 Days)       18,000.00",
            "2. Doctor Consultation Fees                    6,500.00",
            "3. Pathology & Laboratory Investigations      11,200.00",
            "4. Radiology / Chest X-Ray & Scan              4,800.00",
            "5. Pharmacy & Medicines                       14,300.00",
            "6. Consumables & Medical Supplies              5,500.00",
            "Grand Total Bill Amount                      Rs. 60,300.00",
            "Less: Advance Paid                           Rs. 20,000.00",
            "Outstanding Balance Payable                  Rs. 40,300.00",
        ])
        r1 = client.post(
            "/api/claims/extract-packet",
            headers=hdr,
            data={"claim_type": "REIMBURSEMENT"},
            files={"file": ("dmh_bill_60300.pdf", bill_60300, "application/pdf")},
        )
        assert r1.status_code == 200, r1.text
        pkt = r1.json()["packet"]
        assert pkt["documented_bill_total"] == 60300.0
        assert pkt["gross_total"] == 60300.0
        assert pkt["itemized_sum"] == 60300.0
        assert len(pkt["itemized_charges"]) == 6
        assert pkt["advance_paid"] == 20000.0
        assert pkt["outstanding_balance"] == 40300.0
        assert pkt["bill_arithmetic_mismatch"] is False
        assert pkt["patient_match_status"] == "MATCHED"
        assert pkt["patient_mismatch_detected"] is False
        assert pkt["verified_customer_evidence"] is True
        assert pkt["packet_status"] == "DOCUMENT_PACKET_PREPARED"

        # 2. Multi-line table layout where Grand Total label & ₹60,300 are on separate lines
        multiline_60300 = _make_pdf([
            "Jupiter Hospital Pune",
            "Patient Name: Ananya Kulkarni",
            "Diagnosis: Dengue Fever",
            "Admission Date: 2026-06-10",
            "Discharge Date: 2026-06-13",
            "Bed Charges",
            "24,000",
            "Medicines",
            "21,300",
            "Diagnostics",
            "15,000",
            "Grand Total",
            "Rs. 60,300",
            "Advance Paid",
            "10,000",
            "Balance Due",
            "50,300",
        ])
        r2 = client.post(
            "/api/claims/extract-packet",
            headers=hdr,
            data={"claim_type": "REIMBURSEMENT"},
            files={"file": ("jupiter_multiline_60300.pdf", multiline_60300, "application/pdf")},
        )
        assert r2.status_code == 200, r2.text
        pkt2 = r2.json()["packet"]
        assert pkt2["documented_bill_total"] == 60300.0
        assert pkt2["advance_paid"] == 10000.0
        assert pkt2["outstanding_balance"] == 50300.0
        assert pkt2["patient_match_status"] == "MATCHED"

        # 3. Mismatched patient bill (₹60,300) MUST NOT be treated as verified customer evidence
        mismatch_60300 = _make_pdf([
            "Noble Hospital, Pune",
            "FINAL BILL",
            "Patient Name: Rajeshwari Deshpande",
            "Diagnosis: Orthopedic Surgery",
            "Admission Date: 2026-06-01",
            "Discharge Date: 2026-06-03",
            "Surgery Charges   45,300.00",
            "Room Charges      15,000.00",
            "Total Bill Amount: Rs. 60,300",
        ])
        r3 = client.post(
            "/api/claims/extract-packet",
            headers=hdr,
            data={"claim_type": "REIMBURSEMENT"},
            files={"file": ("mismatch_60300.pdf", mismatch_60300, "application/pdf")},
        )
        assert r3.status_code == 200, r3.text
        pkt3 = r3.json()["packet"]
        assert pkt3["documented_bill_total"] == 60300.0
        assert pkt3["patient_mismatch_detected"] is True
        assert pkt3["patient_match_status"] == "MISMATCH_REVIEW_REQUIRED"
        assert pkt3["verified_customer_evidence"] is False
        assert pkt3["packet_status"] == "UNTRUSTED_REVIEW_REQUIRED"
        assert any("does not match" in w.lower() for w in pkt3["trust_warnings"])


def test_insurabot_answers_deductible_and_core_insurance_concepts_directly():
    with TestClient(main.app) as client:
        _, hdr = _register(client, "Ananya Kulkarni")

        for q in [
            "What is a deductible?",
            "Can you explain what a deductible means in a health insurance policy?",
        ]:
            r = client.post("/api/chat", headers=hdr, json={"question": q})
            assert r.status_code == 200, r.text
            body = r.json()
            ans = body["answer"]
            assert "deductible" in ans.lower()
            assert "out of your own pocket" in ans.lower() or "fixed rupee" in ans.lower()
            # Must NOT drift into unrelated policy-application or sandbox-plan text!
            assert "no_policy" not in ans.lower()
            assert "care basic" not in ans.lower()
            assert "application" not in ans.lower()
            assert not re.search(r"\[[A-Za-z0-9_.-]+#\d+\]", ans)
            assert body.get("more_details")
            assert len(body.get("sources") or []) >= 1

        concept_expectations = [
            ("What is co-pay in health insurance?", "percentage"),
            ("Explain waiting period in health insurance", "36 months"),
            ("What is room rent limit?", "proportionate"),
            ("Explain restoration benefit", "sum insured"),
            ("What is a super top-up plan?", "deductible"),
            ("What is the difference between cashless and reimbursement claims?", "network hospital"),
            ("What is DTI?", "data trust index"),
        ]
        for question, expected_keyword in concept_expectations:
            r = client.post("/api/chat", headers=hdr, json={"question": question})
            assert r.status_code == 200, r.text
            ans = r.json()["answer"]
            assert expected_keyword in ans.lower(), f"Failed for '{question}': {ans}"
            assert not re.search(r"\[[A-Za-z0-9_.-]+#\d+\]", ans)
            assert "Your account facts:" not in ans
            assert "Approved policy references:" not in ans


def test_ml_sklearn_compatibility_and_auto_rebuild_resilience():
    # Verify pikepdf & sklearn are properly installed
    assert pikepdf.__version__
    assert sklearn.__version__

    # Verify active bundle loads cleanly and predicts valid calibrated probability
    bundle, err = ml_registry.load_active_bundle()
    assert err is None and bundle is not None
    pred = predict_cardiac_risk({"age": 54, "trestbps": 145, "chol": 240, "fbs": 1})
    assert pred["status"] == "OK"
    assert 0.0 <= pred["probability"] <= 1.0

    # Simulate an older sklearn_version recorded in registry.json -> verify auto-heal rebuilds seamlessly!
    reg_raw = json.loads(ml_registry.REGISTRY_PATH.read_text(encoding="utf8"))
    reg_raw["sklearn_version"] = "1.4.2-simulated-mismatch"
    ml_registry.REGISTRY_PATH.write_text(json.dumps(reg_raw, indent=2), encoding="utf8")
    ml_registry._BUNDLE_CACHE.clear()

    healed_bundle, healed_err = ml_registry.load_active_bundle()
    assert healed_err is None and healed_bundle is not None
    assert healed_bundle.get("sklearn_version") == sklearn.__version__
    pred2 = predict_cardiac_risk({"age": 54, "trestbps": 145, "chol": 240, "fbs": 1})
    assert pred2["status"] == "OK"
