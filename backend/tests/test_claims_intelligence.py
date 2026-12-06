"""Comprehensive positive & negative tests for the Policy-Aware Claims Intelligence Engine,
Real Expense Review, PDF Pre-Check Report Export, and InsuraBot Claim Q&A.

Tests calculations, policy clause interpretations, waiting-period logic, expense breakdowns,
and plain-English explanations — not merely HTTP status codes.
"""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
import sys
import uuid

import pymupdf
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main  # noqa: E402
from claims_intelligence import (  # noqa: E402
    OUTCOME_COVERAGE_ISSUE,
    OUTCOME_EXCLUSION_CONFLICT,
    OUTCOME_INSUFFICIENT_POLICY,
    OUTCOME_NEEDS_DOCS,
    OUTCOME_NO_ISSUES,
    evaluate_claim_precheck,
)

REAL_BILL_350K = Path(r"C:\Users\Prasheeta Bang\Downloads\InsuraLife_Claims_Sample_Hospital_Bill_350000_TEST_ONLY.pdf")


def _make_pdf(pages: list[list[str]]) -> bytes:
    doc = pymupdf.open()
    for lines in pages:
        page = doc.new_page(width=595, height=842)
        y = 48
        for ln in lines:
            page.insert_text((42, y), ln, fontsize=10)
            y += 15
    data = doc.tobytes()
    doc.close()
    return data


def _register(client: TestClient, display_name: str = "Pravarchu Thool") -> tuple[str, dict]:
    uname = f"ci_{uuid.uuid4().hex[:8]}"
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


def _confirm_aditya_birla_policy(
    client: TestClient,
    hdr: dict,
    *,
    starts_on: str = "2026-12-01",
    ends_on: str = "2027-11-30",
    sum_insured: int = 1000000,
    deductible: int = 0,
    copay_pct: int = 0,
    is_sample: bool = True,
) -> None:
    r = client.post(
        "/api/policy/confirm-import",
        headers=hdr,
        json={
            "insurer_name": "Aditya Birla Health Insurance",
            "plan_name": "Activ One Max",
            "policy_number": "ABHI/HLT/DEMO/2026/110245",
            "policyholder_name": "Pravarchu Thool",
            "sum_insured": sum_insured,
            "annual_premium": 14300,
            "deductible": deductible,
            "copay_pct": copay_pct,
            "starts_on": starts_on,
            "ends_on": ends_on,
            "waiting_period_months": 36,
            "is_sample_test_document": is_sample,
            "customer_confirmed": True,
        },
    )
    assert r.status_code == 200, r.text


def _extract_and_precheck(
    client: TestClient,
    hdr: dict,
    pdf_bytes: bytes,
    filename: str = "hospital_bill.pdf",
    amount: int | None = None,
    claim_type: str = "REIMBURSEMENT",
    prior_utilized_sum_insured: int = 0,
) -> tuple[dict, dict]:
    ext = client.post(
        "/api/claims/extract-packet",
        headers=hdr,
        data={"claim_type": claim_type},
        files={"file": (filename, pdf_bytes, "application/pdf")},
    )
    assert ext.status_code == 200, ext.text
    ed = ext.json()
    pid = ed["packet_id"]
    bill_amt = amount if amount is not None else max(1, int(round(ed["packet"]["documented_bill_total"])))
    clm = client.post(
        "/api/claims",
        headers={**hdr, "Idempotency-Key": f"ci-{uuid.uuid4().hex[:10]}"},
        json={
            "evidence_type": "claim_packet",
            "claim_packet_id": pid,
            "amount": bill_amt,
            "prior_utilized_sum_insured": prior_utilized_sum_insured,
        },
    )
    assert clm.status_code == 200, clm.text
    return ed, clm.json()


def _sample_350k_bill_bytes() -> bytes:
    if REAL_BILL_350K.exists():
        return REAL_BILL_350K.read_bytes()
    return _make_pdf([
        [
            "SAMPLECARE TRAINING HOSPITAL | FICTIONAL TEST FACILITY",
            "TEST DOCUMENT - NOT A REAL HOSPITAL BILL OR INSURANCE CLAIM",
            "SAMPLE - TEST ONLY",
            "INPATIENT HOSPITAL BILL",
            "Hospital name: SampleCare Training Hospital (Fictional)",
            "Invoice number: DEMO-INV-2026-1204",
            "Patient name: Pravarchu Thool",
            "Admission date: 02 Dec 2026",
            "Discharge date: 03 Dec 2026",
            "Case type: Accidental injury / Emergency",
            "Emergency admission & assessment        15,000",
            "Room and nursing (2 days)               30,000",
            "Operating theatre charges               85,000",
            "Orthopedic surgeon fees                 65,000",
            "Anaesthesia services                    25,000",
            "Imaging and diagnostics                 28,000",
            "Medicines and surgical consumables      60,000",
            "Laboratory investigations               20,000",
            "Physiotherapy and follow-up assessment  12,000",
            "Ambulance charges                       10,000",
            "GRAND TOTAL / TOTAL HOSPITAL BILL       350,000",
            "Advance payment received (TEST)         20,000",
            "OUTSTANDING BALANCE (TEST)              330,000",
        ],
        [
            "DISCHARGE SUMMARY - TEST RECORD",
            "Patient name: Pravarchu Thool",
            "Admission date: 02 Dec 2026",
            "Discharge date: 03 Dec 2026",
            "Admission type: Emergency - accidental injury",
            "Illustrative admission reason: Fictional emergency admission following an accidental fall with an example forearm fracture.",
            "Discharge instructions: Follow-up with orthopedic clinic in 7 days.",
        ],
    ])


# ---------------------------------------------------------------------------
# 1. Exact Customer Scenario: Pravarchu Thool + Aditya Birla Activ One Max +
#    ₹3,50,000 Day-2 Accidental Injury Bill + PDF Export + InsuraBot Q&A
# ---------------------------------------------------------------------------

def test_pravarchu_aditya_birla_day2_accident_expense_review_pdf_and_insurabot():
    with TestClient(main.app) as client:
        _, hdr = _register(client, "Pravarchu Thool")
        _, hdr_other = _register(client, "Other Customer")
        _confirm_aditya_birla_policy(client, hdr, starts_on="2026-12-01", ends_on="2027-11-30", sum_insured=1000000)

        _, clm = _extract_and_precheck(
            client, hdr, _sample_350k_bill_bytes(), filename="InsuraLife_Claims_Sample_Hospital_Bill_350000_TEST_ONLY.pdf", amount=350000
        )

        # Preliminary non-binding & sample honesty invariants
        assert clm["claim_paid"] is False
        assert clm["issuer_authenticated"] is False
        assert clm["is_sample_test_document"] is True
        asm = clm["assessment"]
        assert asm["screening_outcome"] == OUTCOME_COVERAGE_ISSUE

        # Waiting-period analysis: Day 2 inside 30-day wait, documented accident exception, PED NOT triggered!
        wp = asm["waiting_period_analysis"]
        assert wp["policy_start_date"] == "2026-12-01"
        assert wp["admission_date"] == "2026-12-02"
        assert wp["days_since_policy_start"] == 1
        assert wp["inside_initial_wait"] is True
        assert wp["accident_documented"] is True
        assert wp["accident_exception_status"] == "ACCIDENT_EXCEPTION_LIKELY_SUBJECT_TO_VERIFICATION"
        assert wp["ped_triggered"] is False
        assert wp["specific_disease_triggered"] is False

        concern_ids = {c["id"] for c in asm["concerns"]}
        assert "INITIAL_WAIT_DAY_PROXIMITY_ACCIDENT_SCRUTINY" in concern_ids
        assert "PED_WAITING_PERIOD_CONFLICT" not in concern_ids
        assert "SAMPLE_TEST_DOCUMENT" in concern_ids
        assert "AMBULANCE_SUBLIMIT_CHECK" in concern_ids
        assert "CONSUMABLES_DEDUCTION_RISK" in concern_ids

        # Every concern carries structured issue, severity, certainty, evidence, policy clause, and next step
        for c in asm["concerns"]:
            assert c["severity"] in {"CRITICAL", "HIGH", "MEDIUM", "LOW"}
            assert c["status"] in {"CONFIRMED", "UNCERTAIN"}
            assert c["evidence"] and c["policy_clause"] and c["next_step"]

        # Real claim expense review: NEVER assumes 100% payout just because ₹3.5L < ₹10L!
        exp = asm["expense_review"]
        assert exp["total_hospital_bill"] == 350000.0
        assert exp["advance_paid"] == 20000.0
        assert exp["outstanding_balance"] == 330000.0
        # 15k + 30k + 85k + 65k + 25k + 28k + 20k = 268,000 clearly clinical inpatient charges
        # 60k (medicines & surgical consumables) + 12k (physiotherapy) + 10k (ambulance) = 82,000 policy-dependent
        assert exp["potentially_admissible_charges"] == 268000.0
        assert exp["unknown_amounts_requiring_policy_confirmation"] == 82000.0
        assert exp["possible_customer_oop_min"] == 0.0
        assert exp["possible_customer_oop_max"] == 82000.0
        assert len(exp["itemized_breakdown"]) == 10

        # Download Pre-Check Report PDF (and verify cross-user 403!)
        cid = clm["claim_id"]
        pdf_res = client.get(f"/api/claims/{cid}/report.pdf", headers=hdr)
        assert pdf_res.status_code == 200
        assert pdf_res.headers["content-type"].startswith("application/pdf")
        assert pdf_res.content[:5] == b"%PDF-"
        parsed_pdf = pymupdf.open(stream=pdf_res.content, filetype="pdf")
        pdf_text = "\n".join(p.get_text("text") for p in parsed_pdf)
        parsed_pdf.close()
        assert "Pravarchu Thool" in pdf_text
        assert "350,000" in pdf_text
        assert "FICTIONAL SAMPLE" in pdf_text
        assert "POTENTIAL COVERAGE ISSUE" in pdf_text

        assert client.get(f"/api/claims/{cid}/report.pdf", headers=hdr_other).status_code == 403

        # InsuraBot connected to customer's actual Claim Pre-Check!
        q1 = client.post("/api/chat", headers=hdr, json={"question": "Why might my claim be rejected?"}).json()
        assert q1["method"] == "claim_precheck_grounded"
        assert "POTENTIAL COVERAGE ISSUE" in q1["answer"]
        assert "30-day" in q1["answer"].lower() or "day 2" in q1["answer"].lower() or "accident" in q1["answer"].lower()
        assert "[" not in q1["answer"] or "[HIGH" in q1["answer"] or "[MEDIUM" in q1["answer"]

        q2 = client.post("/api/chat", headers=hdr, json={"question": "Does my accident qualify during the first 30 days?"}).json()
        assert q2["method"] == "claim_precheck_grounded"
        assert "exempt" in q2["answer"].lower() and "accident" in q2["answer"].lower()
        assert "proof" in q2["answer"].lower() or "triage" in q2["answer"].lower()

        q3 = client.post("/api/chat", headers=hdr, json={"question": "Which documents are missing?"}).json()
        assert q3["method"] == "claim_precheck_grounded"
        assert "receipt" in q3["answer"].lower() or "accident" in q3["answer"].lower() or "claim form" in q3["answer"].lower()

        q4 = client.post("/api/chat", headers=hdr, json={"question": "How much might I need to pay?"}).json()
        assert q4["method"] == "claim_precheck_grounded"
        assert "82,000" in q4["answer"]
        assert "350,000" in q4["answer"] or "3,50,000" in q4["answer"]

        # Brand-new user with NO claim pre-check -> InsuraBot honestly explains what's missing!
        q_empty = client.post("/api/chat", headers=hdr_other, json={"question": "Why might my claim be rejected?"}).json()
        assert q_empty["method"] == "claim_precheck_grounded"
        assert "don't have a completed claim pre-check" in q_empty["answer"].lower()


# ---------------------------------------------------------------------------
# 2. Covered Hospitalization with Complete Evidence (Past Waiting Period)
# ---------------------------------------------------------------------------

def test_covered_hospitalization_past_waiting_period_complete_evidence():
    with TestClient(main.app) as client:
        _, hdr = _register(client, "Pravarchu Thool")
        _confirm_aditya_birla_policy(client, hdr, starts_on="2026-01-01", ends_on="2027-01-01", sum_insured=1000000, is_sample=False)

        bill = _make_pdf([
            [
                "Apollo Hospitals Pune",
                "FINAL INPATIENT HOSPITAL BILL & PAYMENT RECEIPT",
                "Receipt No: RCPT-2026-8841",
                "Patient Name: Pravarchu Thool",
                "Final Diagnosis: Acute Appendicitis (Laparoscopic Appendectomy)",
                "Admission Date: 2026-06-15",
                "Discharge Date: 2026-06-18",
                "Room and nursing (3 days)         36,000",
                "Operating theatre charges         45,000",
                "Surgeon consultation fees         34,000",
                "Anaesthesia services              15,000",
                "Grand Total Bill Amount          130,000",
                "Advance Paid                      20,000",
                "Outstanding Balance              110,000",
            ],
            [
                "DISCHARGE SUMMARY",
                "Patient Name: Pravarchu Thool",
                "Course in hospital: Uneventful laparoscopic appendectomy completed.",
                "Condition at discharge: Stable.",
            ],
        ])
        _, clm = _extract_and_precheck(client, hdr, bill, filename="apollo_clean.pdf", amount=130000, claim_type="CASHLESS")
        asm = clm["assessment"]
        assert asm["screening_outcome"] == OUTCOME_NO_ISSUES
        assert asm["waiting_period_analysis"]["inside_initial_wait"] is False
        assert asm["waiting_period_analysis"]["ped_triggered"] is False
        assert asm["expense_review"]["potentially_admissible_charges"] == 130000.0
        assert asm["expense_review"]["possible_customer_oop_min"] == 0.0
        assert asm["expense_review"]["possible_customer_oop_max"] == 0.0


# ---------------------------------------------------------------------------
# 3. Non-Accident Emergency Inside First 30 Days -> Initial Wait Conflict!
# ---------------------------------------------------------------------------

def test_non_accident_emergency_within_30_days_is_not_treated_as_accident():
    with TestClient(main.app) as client:
        _, hdr = _register(client, "Pravarchu Thool")
        _confirm_aditya_birla_policy(client, hdr, starts_on="2026-12-01", ends_on="2027-11-30", is_sample=False)

        bill = _make_pdf([[
            "Ruby Hall Clinic Pune",
            "INPATIENT HOSPITAL BILL",
            "Patient Name: Pravarchu Thool",
            "Admission Type: Emergency",
            "Final Diagnosis: Acute Viral Pneumonia with High Fever",
            "Admission Date: 2026-12-06",
            "Discharge Date: 2026-12-09",
            "Room and nursing (3 days)         30,000",
            "Doctor consultation fees          15,000",
            "Medicines                         25,000",
            "Grand Total                       70,000",
            "DISCHARGE SUMMARY: Admitted in emergency for viral pneumonia.",
        ]])
        _, clm = _extract_and_precheck(client, hdr, bill, filename="viral_day6.pdf", amount=70000)
        asm = clm["assessment"]
        assert asm["screening_outcome"] == OUTCOME_EXCLUSION_CONFLICT
        wp = asm["waiting_period_analysis"]
        assert wp["inside_initial_wait"] is True
        assert wp["emergency_mentioned"] is True
        assert wp["accident_documented"] is False
        assert wp["accident_exception_status"] == "NON_ACCIDENT_ILLNESS_CONFLICT"
        assert any(c["id"] == "INITIAL_30_DAY_WAITING_PERIOD_CONFLICT" for c in asm["concerns"])
        assert asm["expense_review"]["potentially_excluded_charges"] == 70000.0


# ---------------------------------------------------------------------------
# 4. PED Waiting Period Applicable (Chronic Known History) vs Specific Disease
# ---------------------------------------------------------------------------

def test_ped_waiting_period_applicable_and_excluded_procedure():
    with TestClient(main.app) as client:
        _, hdr = _register(client, "Pravarchu Thool")
        _confirm_aditya_birla_policy(client, hdr, starts_on="2026-01-01", ends_on="2027-01-01", is_sample=False)

        # A. PED triggered: known case of diabetes for 6 years in month 5
        ped_bill = _make_pdf([[
            "Sahyadri Hospital Pune",
            "INPATIENT HOSPITAL BILL",
            "Patient Name: Pravarchu Thool",
            "Final Diagnosis: Diabetic Ketoacidosis — known case of Type 2 Diabetes Mellitus for 6 years",
            "Admission Date: 2026-05-20",
            "Discharge Date: 2026-05-24",
            "Room and nursing (4 days)         40,000",
            "Doctor consultation fees          20,000",
            "Grand Total                       60,000",
            "DISCHARGE SUMMARY: Chronic uncontrolled diabetes mellitus history for 6 years.",
        ]])
        _, c_ped = _extract_and_precheck(client, hdr, ped_bill, filename="ped_case.pdf", amount=60000)
        assert c_ped["assessment"]["waiting_period_analysis"]["ped_triggered"] is True
        assert c_ped["assessment"]["screening_outcome"] == OUTCOME_EXCLUSION_CONFLICT
        assert any(c["id"] == "PED_WAITING_PERIOD_CONFLICT" for c in c_ped["assessment"]["concerns"])

        # B. Excluded procedure: Elective cosmetic rhinoplasty
        cos_bill = _make_pdf([[
            "City Aesthetic Centre",
            "INPATIENT HOSPITAL BILL",
            "Patient Name: Pravarchu Thool",
            "Final Diagnosis: Elective Cosmetic Rhinoplasty Procedure",
            "Admission Date: 2026-07-10",
            "Discharge Date: 2026-07-11",
            "Operating theatre charges         80,000",
            "Surgeon fees                      70,000",
            "Grand Total                      150,000",
            "DISCHARGE SUMMARY: Elective cosmetic surgery completed.",
        ]])
        _, c_cos = _extract_and_precheck(client, hdr, cos_bill, filename="cosmetic.pdf", amount=150000)
        assert c_cos["assessment"]["screening_outcome"] == OUTCOME_EXCLUSION_CONFLICT
        assert any(c["category"] == "POLICY_EXCLUSION" for c in c_cos["assessment"]["concerns"])
        assert c_cos["assessment"]["expense_review"]["potentially_excluded_charges"] == 150000.0


# ---------------------------------------------------------------------------
# 5. Missing Discharge Summary, Patient Mismatch, Expired Policy,
#    Insufficient Remaining Coverage, Duplicate Line Item, Bill Arithmetic
#    Mismatch, and Missing Policy Wording (NO_POLICY)
# ---------------------------------------------------------------------------

def test_negative_scenarios_missing_docs_mismatch_expired_low_si_duplicate_arithmetic_and_no_policy():
    with TestClient(main.app) as client:
        # 5A. Missing Policy Wording (NO_POLICY) -> INSUFFICIENT POLICY INFORMATION, no invented OOP!
        _, hdr_nopol = _register(client, "Pravarchu Thool")
        _, c_nopol = _extract_and_precheck(client, hdr_nopol, _sample_350k_bill_bytes(), filename="nopol_350k.pdf", amount=350000)
        assert c_nopol["assessment"]["screening_outcome"] == OUTCOME_INSUFFICIENT_POLICY
        assert c_nopol["assessment"]["expense_review"]["potentially_admissible_charges"] is None
        assert c_nopol["assessment"]["expense_review"]["possible_customer_oop_min"] is None

        # 5B. Missing Discharge Summary -> NEEDS MORE DOCUMENTS + explicit concern
        _, hdr = _register(client, "Pravarchu Thool")
        _confirm_aditya_birla_policy(client, hdr, starts_on="2026-01-01", ends_on="2027-01-01", sum_insured=1000000, is_sample=False)
        no_ds_bill = _make_pdf([[
            "Jupiter Hospital Pune",
            "FINAL HOSPITAL BILL",
            "Patient Name: Pravarchu Thool",
            "Diagnosis: Acute Gastroenteritis",
            "Admission Date: 2026-06-01",
            "Discharge Date: 2026-06-03",
            "Room and nursing (2 days)         20,000",
            "Doctor consultation fees          10,000",
            "Grand Total                       30,000",
        ]])
        _, c_nods = _extract_and_precheck(client, hdr, no_ds_bill, filename="bill_only.pdf", amount=30000, claim_type="CASHLESS")
        assert c_nods["assessment"]["screening_outcome"] == OUTCOME_NEEDS_DOCS
        assert any(c["id"] == "MISSING_DISCHARGE_SUMMARY" for c in c_nods["assessment"]["concerns"])
        assert any("discharge summary" in m["document"].lower() for m in c_nods["assessment"]["missing_documents"])

        # 5C. Insufficient remaining Sum Insured (₹4,00,000 claim vs ₹2,00,000 remaining after ₹8,00,000 prior claims)
        big_bill = _make_pdf([[
            "Kokilaben Hospital Mumbai",
            "INPATIENT HOSPITAL BILL & PAYMENT RECEIPT",
            "Patient Name: Pravarchu Thool",
            "Diagnosis: Orthopedic Reconstruction",
            "Admission Date: 2026-07-01",
            "Discharge Date: 2026-07-05",
            "Operating theatre charges        200,000",
            "Surgeon fees                     150,000",
            "Room and nursing (4 days)         50,000",
            "Grand Total                      400,000",
            "DISCHARGE SUMMARY: Inpatient surgical treatment completed.",
        ]])
        _, c_lowsi = _extract_and_precheck(
            client, hdr, big_bill, filename="high_claim.pdf", amount=400000, prior_utilized_sum_insured=800000
        )
        assert c_lowsi["assessment"]["screening_outcome"] == OUTCOME_COVERAGE_ISSUE
        assert any(c["id"] == "INSUFFICIENT_REMAINING_COVERAGE" for c in c_lowsi["assessment"]["concerns"])
        assert c_lowsi["assessment"]["expense_review"]["excess_over_sum_insured"] == 200000.0
        assert c_lowsi["assessment"]["expense_review"]["possible_customer_oop_min"] == 200000.0

        # 5D. Duplicate bill line item
        dup_item_bill = _make_pdf([[
            "Fortis Hospital",
            "INPATIENT HOSPITAL BILL",
            "Patient Name: Pravarchu Thool",
            "Diagnosis: Acute Pneumonia",
            "Admission Date: 2026-08-01",
            "Discharge Date: 2026-08-03",
            "Room and nursing (2 days)         20,000",
            "Laboratory investigations         15,000",
            "Laboratory investigations         15,000",
            "Grand Total                       50,000",
            "DISCHARGE SUMMARY: Inpatient care completed.",
        ]])
        _, c_dup = _extract_and_precheck(client, hdr, dup_item_bill, filename="dup_item.pdf", amount=50000)
        assert c_dup["assessment"]["screening_outcome"] == OUTCOME_COVERAGE_ISSUE
        assert any(c["id"] == "DUPLICATE_BILL_LINE_ITEM" for c in c_dup["assessment"]["concerns"])
        assert c_dup["assessment"]["expense_review"]["potentially_excluded_charges"] == 15000.0

        # 5E. Incorrect hospital-bill total (arithmetic mismatch: items sum to ₹40,000, Grand Total states ₹65,000)
        bad_math_bill = _make_pdf([[
            "Manipal Hospital",
            "INPATIENT HOSPITAL BILL",
            "Patient Name: Pravarchu Thool",
            "Diagnosis: Acute Bronchitis",
            "Admission Date: 2026-08-10",
            "Discharge Date: 2026-08-12",
            "Room and nursing (2 days)         25,000",
            "Doctor consultation fees          15,000",
            "Grand Total                       65,000",
            "DISCHARGE SUMMARY: Discharged stable.",
        ]])
        _, c_math = _extract_and_precheck(client, hdr, bad_math_bill, filename="bad_math.pdf", amount=65000)
        assert c_math["assessment"]["screening_outcome"] == OUTCOME_COVERAGE_ISSUE
        assert any(c["id"] == "BILL_ARITHMETIC_MISMATCH" for c in c_math["assessment"]["concerns"])

        # 5F. Patient mismatch
        mis_bill = _make_pdf([[
            "Apollo Hospital",
            "INPATIENT HOSPITAL BILL",
            "Patient Name: Rajesh Deshmukh",
            "Diagnosis: Acute Fever",
            "Admission Date: 2026-08-15",
            "Discharge Date: 2026-08-17",
            "Room and nursing (2 days)         20,000",
            "Grand Total                       20,000",
            "DISCHARGE SUMMARY: Discharged.",
        ]])
        _, c_mis = _extract_and_precheck(client, hdr, mis_bill, filename="wrong_patient.pdf", amount=20000)
        assert c_mis["status"] == "UNTRUSTED_REVIEW_REQUIRED"
        assert c_mis["assessment"]["screening_outcome"] == OUTCOME_COVERAGE_ISSUE
        assert any(c["id"] == "PATIENT_IDENTITY_MISMATCH" for c in c_mis["assessment"]["concerns"])

        # 5G. Expired policy
        _, hdr_exp = _register(client, "Pravarchu Thool")
        past_end = (date.today() - timedelta(days=20)).isoformat()
        past_start = (date.today() - timedelta(days=385)).isoformat()
        _confirm_aditya_birla_policy(client, hdr_exp, starts_on=past_start, ends_on=past_end, is_sample=False)
        _, c_exp = _extract_and_precheck(client, hdr_exp, no_ds_bill, filename="expired_pol.pdf", amount=30000)
        assert c_exp["status"] == "POLICY_EXPIRED_REVIEW_REQUIRED"
        assert c_exp["assessment"]["screening_outcome"] == OUTCOME_COVERAGE_ISSUE
        assert any(c["id"] == "POLICY_EXPIRED" for c in c_exp["assessment"]["concerns"])
