"""Final Submission 17-Step End-to-End Presentation Journey & Security Verification Suite.

Exercises the complete live FastAPI workflow end to end:
  1-5.  Register (explicit consent) & login -> upload baseline lab report -> verify offline checks ->
        establish immutable original provisional baseline -> confirm screening-concern score & explanation.
  6-8.  Upload & confirm Aditya Birla Activ One Max sample policy -> verify CUSTOMER_REPORTED_ACTIVE ->
        inspect initial Dynamic Decisions recommendations.
  9-12. Upload DUPLICATE report (confirm zero fake delta) -> upload NEW fictional follow-up report with
        genuinely changed observations -> verify original baseline unchanged, current health updated,
        unit/date-aware comparisons, and policy recommendations + coverage gap refreshed without altering
        the existing Aditya Birla policy.
  13.   Verify InsuraFinance syncs with updated health score & recommended cover + deterministic OOP math.
  14-15. Upload ₹3,50,000 sample hospital bill -> run Claims Pre-Check -> verify Day-2 accident exception,
         expense breakdown & downloadable PDF.
  16.   Ask InsuraBot to explain latest health change & policy recommendations.
  17.   Re-login and confirm all records persist cleanly.
  +     Negative security tests: explicit PHI consent enforcement (403 without consent), cross-account
        isolation (403), patient mismatch isolation, and strict catalog product matching (no fuzzy guesses).
"""
from __future__ import annotations

from pathlib import Path
import sys
import uuid

import pymupdf
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main  # noqa: E402
from claims_intelligence import match_catalog_product  # noqa: E402

REAL_POLICY_PDF = Path(r"C:\Users\Prasheeta Bang\Downloads\InsuraLife_Sample_Aditya_Birla_Policy_Brochure_TEST_ONLY.pdf")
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


def _baseline_metropolis_style_pdf(patient_name: str = "Pravarchu Thool") -> bytes:
    return _make_pdf([[
        "METROPOLIS HEALTHCARE LTD — DIAGNOSTIC LABORATORY REPORT",
        "NABL Accredited Reference Laboratory, Pune",
        f"Patient Name: {patient_name}",
        "Age / Gender: 24 Years / Male",
        "Report Date: 2026-11-15",
        "COMPLETE BLOOD COUNT (CBC) & BIOCHEMISTRY",
        "Hemoglobin (Hb)                14.6 g/dL     (Ref: 13.0 - 17.0)",
        "Total WBC Count                7200 /cumm    (Ref: 4000 - 11000)",
        "Platelet Count                 260000 /cumm  (Ref: 150000 - 410000)",
        "Fasting Blood Glucose          92 mg/dL      (Ref: 70 - 100)",
        "HbA1c                          5.3 %         (Ref: 4.0 - 5.6)",
        "Serum Creatinine               0.88 mg/dL    (Ref: 0.7 - 1.3)",
    ]])


def _followup_elevated_health_pdf(patient_name: str = "Pravarchu Thool") -> bytes:
    return _make_pdf([[
        "METROPOLIS HEALTHCARE LTD — FOLLOW-UP CLINICAL LABORATORY REPORT",
        "NABL Accredited Reference Laboratory, Pune",
        f"Patient Name: {patient_name}",
        "Age / Gender: 24 Years / Male",
        "Report Date: 2026-12-03",
        "FOLLOW-UP METABOLIC & LIPID EVALUATION",
        "Hemoglobin (Hb)                10.2 g/dL     (Ref: 13.0 - 17.0)  LOW",
        "Fasting Blood Glucose          218 mg/dL     (Ref: 70 - 100)     HIGH",
        "HbA1c                          9.4 %         (Ref: 4.0 - 5.6)    HIGH",
        "Total Cholesterol              268 mg/dL     (Ref: < 200)        HIGH",
        "LDL Cholesterol                192 mg/dL     (Ref: < 100)        HIGH",
        "Serum Creatinine               1.85 mg/dL    (Ref: 0.7 - 1.3)    HIGH",
    ]])


def test_complete_17_step_presentation_journey():
    with TestClient(main.app) as client:
        # 1. Register (explicit consent_phi=True) & Log in
        uname = f"pravarchu_sub_{uuid.uuid4().hex[:6]}"
        pwd = "StrongPass!2026"
        reg = client.post(
            "/api/auth/register",
            json={
                "username": uname,
                "password": pwd,
                "display_name": "Pravarchu Thool",
                "email": f"{uname}@example.com",
                "age": 24,
                "consent_phi": True,
            },
        )
        assert reg.status_code == 200, reg.text
        login = client.post("/api/login", json={"username": uname, "password": pwd})
        assert login.status_code == 200, login.text
        hdr = {"Authorization": f"Bearer {login.json()['token']}"}

        # 2-5. Upload baseline Metropolis-style lab report -> offline verification -> original provisional baseline
        base_pdf = _baseline_metropolis_style_pdf("Pravarchu Thool")
        up1 = client.post(
            "/api/reports/upload",
            headers=hdr,
            data={"purpose": "baseline"},
            files={"file": ("metropolis_baseline_pravarchu.pdf", base_pdf, "application/pdf")},
        )
        assert up1.status_code == 200, up1.text
        u1 = up1.json()
        assert u1["verification"]["offline_verification"]["passed"] is True
        assert u1["provisional_snapshot"]["is_baseline"] is True
        assert u1["duplicate_report_detected"] is False
        orig_score = u1["provisional_snapshot"]["score"]
        orig_snap_id = u1["provisional_snapshot"]["id"]

        dash_base = client.get("/api/dashboard", headers=hdr).json()
        assert dash_base["eligibility"]["provisional_baseline_unlocked"] is True
        assert dash_base["provisional_baseline"]["id"] == orig_snap_id
        assert dash_base["provisional_baseline"]["score"] == orig_score
        # Verify clear screening-concern score explanation (lower = less detected concern)
        expl = dash_base["provisional_risk"]["score_explanation"]
        assert "lower" in expl["scale"].lower()
        assert "not a clinical diagnosis" in expl["boundaries"].lower()

        # 6-7. Upload & confirm fictional Aditya Birla sample policy (preserves exact presentation workflow!)
        if REAL_POLICY_PDF.exists():
            pol_ext = client.post(
                "/api/policy/extract-document",
                headers=hdr,
                files={"file": (REAL_POLICY_PDF.name, REAL_POLICY_PDF.read_bytes(), "application/pdf")},
            )
            assert pol_ext.status_code == 200, pol_ext.text
            ex = pol_ext.json()["extracted"]
            assert "Aditya Birla" in ex["insurer_name"]
            assert "Activ One Max" in ex["plan_name"]
            assert ex["policyholder_name"] == "Pravarchu Thool"
            assert ex["sum_insured"] == 1000000
            assert ex["annual_premium"] == 14300
            assert ex["starts_on"] == "2026-12-01"
            assert ex["renewal_date"] == "2027-11-30"
            assert ex["waiting_period_months"] == 36
            assert ex["is_sample_test_document"] is True
        else:
            ex = {
                "insurer_name": "Aditya Birla Health Insurance",
                "plan_name": "Activ One Max",
                "policy_number": "ABHI/HLT/DEMO/2026/110245",
                "policyholder_name": "Pravarchu Thool",
                "sum_insured": 1000000,
                "annual_premium": 14300,
                "starts_on": "2026-12-01",
                "renewal_date": "2027-11-30",
                "waiting_period_months": 36,
                "is_sample_test_document": True,
            }

        conf = client.post(
            "/api/policy/confirm-import",
            headers=hdr,
            json={
                "insurer_name": ex["insurer_name"],
                "plan_name": ex["plan_name"],
                "policy_number": ex["policy_number"],
                "policyholder_name": ex["policyholder_name"],
                "sum_insured": ex["sum_insured"],
                "annual_premium": ex["annual_premium"],
                "starts_on": ex["starts_on"],
                "ends_on": ex["renewal_date"],
                "waiting_period_months": ex["waiting_period_months"],
                "is_sample_test_document": True,
                "customer_confirmed": True,
            },
        )
        assert conf.status_code == 200, conf.text
        dash_pol = client.get("/api/dashboard", headers=hdr).json()
        assert dash_pol["coverage_status"] == "CUSTOMER_REPORTED_ACTIVE"
        assert dash_pol["policy"]["sum_insured"] == 1000000
        assert dash_pol["policy"]["issuer_authenticated"] is False
        assert dash_pol["policy"]["is_sample_test_document"] is True

        # 8. Initial Dynamic Decisions recommendations (before follow-up change)
        assert dash_pol["provisional_decision"]["recommendation_changed"] is False
        assert dash_pol["provisional_decision"]["suggested_coverage"] == 1000000

        # 9. Upload DUPLICATE baseline report -> NO fake change, NO duplicate snapshot!
        up_dup = client.post(
            "/api/reports/upload",
            headers=hdr,
            data={"purpose": "event"},
            files={"file": ("metropolis_baseline_duplicate.pdf", base_pdf, "application/pdf")},
        )
        assert up_dup.status_code == 200, up_dup.text
        assert up_dup.json()["duplicate_report_detected"] is True
        dash_after_dup = client.get("/api/dashboard", headers=hdr).json()
        assert len(dash_after_dup["provisional_history"]) == 1
        assert dash_after_dup["provisional_current"]["score"] == orig_score

        # 10-12. Upload NEW fictional follow-up report with genuinely elevated observations!
        up2 = client.post(
            "/api/reports/upload",
            headers=hdr,
            data={"purpose": "event"},
            files={"file": ("metropolis_followup_elevated.pdf", _followup_elevated_health_pdf("Pravarchu Thool"), "application/pdf")},
        )
        assert up2.status_code == 200, up2.text
        assert up2.json()["duplicate_report_detected"] is False

        dash_ev = client.get("/api/dashboard", headers=hdr).json()
        # Original baseline MUST remain completely unchanged!
        assert dash_ev["provisional_baseline"]["id"] == orig_snap_id
        assert dash_ev["provisional_baseline"]["score"] == orig_score
        # Current health assessment MUST update upward!
        cur_score = dash_ev["provisional_current"]["score"]
        assert cur_score > orig_score
        assert dash_ev["provisional_current"]["id"] != orig_snap_id
        # Longitudinal comparison tracks matched biomarkers & units
        cmp_obj = dash_ev["provisional_comparison"]
        assert cmp_obj["score_delta"] == cur_score - orig_score
        assert cmp_obj["material_change"] is True
        assert len(cmp_obj["matched_biomarker_changes"]) >= 3
        # Policy recommendations REFRESH dynamically while keeping existing ₹10L policy UNCHANGED!
        pdec = dash_ev["provisional_decision"]
        assert pdec["recommendation_changed"] is True
        assert pdec["suggested_coverage"] > 1000000
        assert pdec["existing_policy_unchanged"] is True
        assert dash_ev["policy"]["sum_insured"] == 1000000  # Existing policy NEVER auto-changed!

        india_after = client.get(
            f"/api/india/products?target_sum_insured={pdec['suggested_coverage']}", headers=hdr
        ).json()
        assert india_after["evaluation_context"]["current_health_score"] == cur_score
        assert india_after["evaluation_context"]["target_sum_insured"] == pdec["suggested_coverage"]
        assert india_after["evaluation_context"]["existing_policy_unchanged"] is True

        # 13. InsuraFinance reflects updated health score & recommended sum insured + real OOP calculation
        fin_cmp = client.get("/api/policy/compare", headers=hdr).json()
        assert fin_cmp["current_health_score"] == cur_score
        assert fin_cmp["recommended_sum_insured"] == pdec["suggested_coverage"]
        assert fin_cmp["recommendation_changed"] is True
        assert fin_cmp["coverage_gap_explanation"]

        sim = client.post(
            "/api/finance/simulate",
            headers=hdr,
            json={"bill_amount": 1200000, "sum_insured": 1000000, "deductible": 0, "copay_pct": 0},
        ).json()
        assert sim["simulation"]["estimated_customer_oop"] == 200000

        # 14-15. Upload ₹3,50,000 hospital bill & run Claims Pre-Check + PDF report
        bill_bytes = REAL_BILL_350K.read_bytes() if REAL_BILL_350K.exists() else _make_pdf([[
            "SAMPLECARE TRAINING HOSPITAL | FICTIONAL TEST FACILITY",
            "TEST DOCUMENT - NOT A REAL HOSPITAL BILL",
            "Hospital name: SampleCare Training Hospital (Fictional)",
            "Patient name: Pravarchu Thool",
            "Admission date: 02 Dec 2026",
            "Discharge date: 03 Dec 2026",
            "Case type: Accidental injury / Emergency",
            "Operating theatre charges 268,000",
            "Medicines and surgical consumables 60,000",
            "Physiotherapy and follow-up assessment 12,000",
            "Ambulance charges 10,000",
            "GRAND TOTAL / TOTAL HOSPITAL BILL 350,000",
            "Advance payment received (TEST) 20,000",
            "OUTSTANDING BALANCE (TEST) 330,000",
            "DISCHARGE SUMMARY: Fictional emergency admission following an accidental fall with forearm fracture.",
        ]])
        bext = client.post(
            "/api/claims/extract-packet",
            headers=hdr,
            data={"claim_type": "REIMBURSEMENT"},
            files={"file": ("sample_bill_350k.pdf", bill_bytes, "application/pdf")},
        )
        assert bext.status_code == 200, bext.text
        pid = bext.json()["packet_id"]
        clm = client.post(
            "/api/claims",
            headers={**hdr, "Idempotency-Key": f"sub-{uuid.uuid4().hex[:8]}"},
            json={"evidence_type": "claim_packet", "claim_packet_id": pid, "amount": 350000},
        )
        assert clm.status_code == 200, clm.text
        cd = clm.json()
        assert cd["assessment"]["screening_outcome"] == "POTENTIAL COVERAGE ISSUE"
        assert cd["assessment"]["waiting_period_analysis"]["days_since_policy_start"] == 1
        assert cd["assessment"]["waiting_period_analysis"]["accident_documented"] is True
        assert cd["assessment"]["waiting_period_analysis"]["ped_triggered"] is False
        pdf_dl = client.get(f"/api/claims/{cd['claim_id']}/report.pdf", headers=hdr)
        assert pdf_dl.status_code == 200 and pdf_dl.content[:5] == b"%PDF-"

        # 16. Ask InsuraBot to explain latest health change & policy recommendations
        bot = client.post(
            "/api/chat",
            headers=hdr,
            json={"question": "Explain my latest health change and updated policy recommendations"},
        )
        assert bot.status_code == 200, bot.text
        bot_ans = bot.json()["answer"]
        assert str(orig_score) in bot_ans and str(cur_score) in bot_ans
        assert "unchanged" in bot_ans.lower() or "renewal" in bot_ans.lower()

        # 17. Log in again with fresh token -> confirm all records persist!
        relogin = client.post("/api/login", json={"username": uname, "password": pwd})
        assert relogin.status_code == 200
        hdr2 = {"Authorization": f"Bearer {relogin.json()['token']}"}
        dash_relogin = client.get("/api/dashboard", headers=hdr2).json()
        assert dash_relogin["provisional_baseline"]["id"] == orig_snap_id
        assert dash_relogin["provisional_current"]["score"] == cur_score
        assert dash_relogin["coverage_status"] == "CUSTOMER_REPORTED_ACTIVE"
        assert len(dash_relogin["claims"]) == 1
        assert len(dash_relogin["claim_packets"]) == 1


def test_security_explicit_consent_isolation_mismatch_and_strict_catalog_match():
    with TestClient(main.app) as client:
        # 1. Explicit PHI consent MUST NOT be auto-enabled!
        uname = f"noconsent_{uuid.uuid4().hex[:6]}"
        reg = client.post(
            "/api/auth/register",
            json={
                "username": uname,
                "password": "StrongPass!2026",
                "display_name": "Pravarchu Thool",
                "email": f"{uname}@example.com",
                "age": 24,
            },
        )
        assert reg.status_code == 200, reg.text
        hdr = {"Authorization": f"Bearer {reg.json()['token']}"}
        me = client.get("/api/auth/me", headers=hdr).json()
        assert me["consent_phi"] is False

        # Uploading a medical report WITHOUT explicit consent MUST be blocked (403)!
        blocked = client.post(
            "/api/reports/upload",
            headers=hdr,
            data={"purpose": "baseline"},
            files={"file": ("baseline.pdf", _baseline_metropolis_style_pdf("Pravarchu Thool"), "application/pdf")},
        )
        assert blocked.status_code == 403
        assert "consent" in blocked.json()["detail"].lower()

        # Once user explicitly grants consent -> upload succeeds!
        grant = client.post("/api/auth/consent", headers=hdr, json={"consent_phi": True})
        assert grant.status_code == 200 and grant.json()["consent_phi"] is True
        ok_up = client.post(
            "/api/reports/upload",
            headers=hdr,
            data={"purpose": "baseline"},
            files={"file": ("baseline.pdf", _baseline_metropolis_style_pdf("Pravarchu Thool"), "application/pdf")},
        )
        assert ok_up.status_code == 200
        doc_id = ok_up.json()["document_id"]

        # 2. Patient mismatch report MUST NOT alter user's baseline!
        mismatch_up = client.post(
            "/api/reports/upload",
            headers=hdr,
            data={"purpose": "event"},
            files={"file": ("other_person.pdf", _followup_elevated_health_pdf("Rajesh Deshmukh"), "application/pdf")},
        )
        assert mismatch_up.status_code == 200
        dash = client.get("/api/dashboard", headers=hdr).json()
        assert len(dash["provisional_history"]) == 1  # Unchanged by mismatched patient!

        # 3. Cross-account isolation: User B cannot access User A's report receipt or download!
        uname_b = f"userb_{uuid.uuid4().hex[:6]}"
        reg_b = client.post(
            "/api/auth/register",
            json={
                "username": uname_b,
                "password": "StrongPass!2026",
                "display_name": "Other User",
                "email": f"{uname_b}@example.com",
                "age": 30,
                "consent_phi": True,
            },
        )
        hdr_b = {"Authorization": f"Bearer {reg_b.json()['token']}"}
        assert client.get(f"/api/reports/{doc_id}/receipt", headers=hdr_b).status_code == 403
        assert client.get(f"/api/reports/{doc_id}/download", headers=hdr_b).status_code == 403

    # 4. Strict catalog matching: approximate insurer-only keyword MUST NOT match unrelated product!
    assert match_catalog_product({"insurer_name": "Aditya Birla Health Insurance", "plan_name": "Unknown Custom Corporate Plan"}) is None
    matched_ab = match_catalog_product({"insurer_name": "Aditya Birla Health Insurance", "plan_name": "Activ One Max"})
    assert matched_ab is not None and matched_ab["uin"] == "ADIHLIP24097V012324"
