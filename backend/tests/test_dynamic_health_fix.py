"""Mandatory End-to-End Tests A–H for the Dynamic Health Analysis Fix & Isolated Synthetic Demo Pathway.

Verifies:
  Test A: Original baseline established (18/100 profile); current equals baseline.
  Test B: Eligible follow-up deterioration updates current assessment & graph while preserving baseline.
  Test C: Eligible follow-up improvement lowers score honestly (18 -> 12) & identifies normalized markers.
  Test D: Real fictional PDF `InsuraLife_Second_Medical_Report_New_Health_Event_TEST_ONLY.pdf`:
          - Real `verification.py` STILL blocks `/EmbeddedFile` (HTTP 400, NOT weakened!).
          - Isolated `POST /api/demo/synthetic-health-event` assesses observations (18 -> 65),
            detects improvements (Urine Specific Gravity, Urine Crystals) & newly observed concerns
            (Fasting Glucose 139, HbA1c 6.8%, LDL 176) without comparing missing baseline to zero,
            marks `is_synthetic_demo=True`, `offline_checks_passed=False`, `issuer_authenticated=False`.
  Test E: Unchanged observations -> duplicate skipped, no artificial risk jump.
  Test F: Policy recommendations refresh dynamically against Aditya Birla ₹10L policy (10L -> 20L at renewal)
          while keeping existing policy unchanged; remain stable when no material risk increase occurs.
  Test G: Persistence across re-login & fresh client instance (simulated server reload).
  Test H: Regression (unchanged SHA-256 of all 5 verification files, Aditya Birla policy, InsuraFinance,
          Claims Pre-Check, InsuraBot latest assessment retrieval, and cross-account isolation).
"""
from __future__ import annotations

import hashlib
from pathlib import Path
import sys
import uuid

import pymupdf
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main  # noqa: E402

REAL_SECOND_REPORT = Path(r"C:\Users\Prasheeta Bang\Downloads\InsuraLife_Second_Medical_Report_New_Health_Event_TEST_ONLY.pdf")
REAL_ADITYA_POLICY = Path(r"C:\Users\Prasheeta Bang\Downloads\InsuraLife_Sample_Aditya_Birla_Policy_Brochure_TEST_ONLY.pdf")
REAL_BILL_350K = Path(r"C:\Users\Prasheeta Bang\Downloads\InsuraLife_Claims_Sample_Hospital_Bill_350000_TEST_ONLY.pdf")


def _make_pdf(lines: list[str]) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    y = 44
    for ln in lines:
        page.insert_text((40, y), ln, fontsize=10)
        y += 15
    data = doc.tobytes()
    doc.close()
    return data


def _baseline_18_pdf(patient: str = "Pravarchu Thool") -> bytes:
    """Reproduces the exact July 2026 18/100 Metropolis baseline profile (2 mild urine flags, no lipids/glucose)."""
    return _make_pdf([
        "METROPOLIS HEALTHCARE LTD — DIAGNOSTIC LABORATORY REPORT",
        "NABL Accredited Reference Laboratory, Pune",
        f"Patient Name: {patient}",
        "Age / Gender: 18 Years / Male",
        "Report Date: 2026-07-14",
        "COMPLETE BLOOD COUNT (CBC) & URINE ROUTINE",
        "Haemoglobin (Hb)               15.2 g/dL       (Ref: 13.5 - 17.5)",
        "Total WBC Count                6970 /cumm      (Ref: 4300 - 10300)",
        "Platelet Count                 319 10^3/uL     (Ref: 140 - 440)",
        "Specific Gravity               1.030 ratio     (Ref: 1.005 - 1.025)",
        "Urine Crystals                 4 /hpf          (Ref: 0 - 1.36)",
    ])


def _improved_12_pdf(patient: str = "Pravarchu Thool") -> bytes:
    """Follow-up where both urine abnormalities normalized (no new abnormal markers -> 12/100)."""
    return _make_pdf([
        "METROPOLIS HEALTHCARE LTD — FOLLOW-UP LABORATORY REPORT",
        "NABL Accredited Reference Laboratory, Pune",
        f"Patient Name: {patient}",
        "Age / Gender: 18 Years / Male",
        "Report Date: 2026-10-12",
        "COMPLETE BLOOD COUNT (CBC) & URINE ROUTINE",
        "Haemoglobin (Hb)               14.9 g/dL       (Ref: 13.5 - 17.5)",
        "Total WBC Count                6850 /cumm      (Ref: 4300 - 10300)",
        "Platelet Count                 305 10^3/uL     (Ref: 140 - 440)",
        "Specific Gravity               1.017 ratio     (Ref: 1.005 - 1.025)",
        "Urine Crystals                 0 /hpf          (Ref: 0 - 1.36)",
    ])


def _deteriorated_eligible_pdf(patient: str = "Pravarchu Thool") -> bytes:
    """Clean eligible follow-up PDF with genuinely elevated HbA1c, Fasting Glucose & LDL."""
    return _make_pdf([
        "METROPOLIS HEALTHCARE LTD — FOLLOW-UP LABORATORY REPORT",
        "NABL Accredited Reference Laboratory, Pune",
        f"Patient Name: {patient}",
        "Age / Gender: 18 Years / Male",
        "Report Date: 2026-11-28",
        "CBC, GLYCEMIC & LIPID PROFILE",
        "Haemoglobin (Hb)               14.1 g/dL       (Ref: 13.5 - 17.5)",
        "Total WBC Count                8120 /cumm      (Ref: 4300 - 10300)",
        "Platelet Count                 288 10^3/uL     (Ref: 140 - 440)",
        "Fasting Blood Glucose          139 mg/dL       (Ref: 70 - 99)",
        "HbA1c                          6.8 %           (Ref: 4.0 - 5.6)",
        "LDL Cholesterol                176 mg/dL       (Ref: 0 - 100)",
        "Specific Gravity               1.017 ratio     (Ref: 1.005 - 1.025)",
        "Urine Crystals                 0 /hpf          (Ref: 0 - 1.36)",
    ])


def _register_and_login(client: TestClient, display_name: str = "Pravarchu Thool") -> tuple[str, str, dict]:
    uname = f"dyn_{uuid.uuid4().hex[:7]}"
    pwd = "StrongPass!2026"
    r = client.post(
        "/api/auth/register",
        json={
            "username": uname,
            "password": pwd,
            "display_name": display_name,
            "email": f"{uname}@example.com",
            "age": 18,
            "consent_phi": True,
        },
    )
    assert r.status_code == 200, r.text
    return uname, pwd, {"Authorization": f"Bearer {r.json()['token']}"}


def _confirm_aditya_birla(client: TestClient, hdr: dict) -> None:
    r = client.post(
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
    assert r.status_code == 200, r.text


# ---------------------------------------------------------------------------
# Tests A, C, E: Baseline 18/100 -> Same Observations (No Change) -> Improvement (18 -> 12)
# ---------------------------------------------------------------------------

def test_a_c_e_baseline_duplicate_unchanged_and_improvement():
    with TestClient(main.app) as client:
        _, _, hdr = _register_and_login(client)
        _confirm_aditya_birla(client, hdr)

        # Test A — Original baseline (18/100)
        b_pdf = _baseline_18_pdf()
        r_base = client.post(
            "/api/reports/upload",
            headers=hdr,
            data={"purpose": "baseline"},
            files={"file": ("metropolis_july_baseline.pdf", b_pdf, "application/pdf")},
        )
        assert r_base.status_code == 200, r_base.text
        d_base = client.get("/api/dashboard", headers=hdr).json()
        assert d_base["provisional_baseline"]["score"] == 18
        assert d_base["provisional_current"]["score"] == 18
        assert len(d_base["provisional_history"]) == 1
        assert d_base["provisional_decision"]["suggested_coverage"] == 1000000
        assert d_base["provisional_decision"]["recommendation_changed"] is False

        # Test E — Same observations -> NO artificial risk change!
        r_same = client.post(
            "/api/reports/upload",
            headers=hdr,
            data={"purpose": "event"},
            files={"file": ("metropolis_same_copy.pdf", b_pdf, "application/pdf")},
        )
        assert r_same.status_code == 200, r_same.text
        assert r_same.json()["duplicate_report_detected"] is True
        d_same = client.get("/api/dashboard", headers=hdr).json()
        assert len(d_same["provisional_history"]) == 1
        assert d_same["provisional_current"]["score"] == 18

        # Test C — Follow-up improvement (Specific Gravity & Crystals normalized -> 18 -> 12!)
        r_imp = client.post(
            "/api/reports/upload",
            headers=hdr,
            data={"purpose": "event"},
            files={"file": ("metropolis_improved.pdf", _improved_12_pdf(), "application/pdf")},
        )
        assert r_imp.status_code == 200, r_imp.text
        d_imp = client.get("/api/dashboard", headers=hdr).json()
        assert d_imp["provisional_baseline"]["score"] == 18  # Original baseline untouched!
        assert d_imp["provisional_current"]["score"] == 12   # Honestly recalculated lower!
        assert len(d_imp["provisional_history"]) == 2
        cmp_imp = d_imp["provisional_comparison"]
        assert cmp_imp["score_delta"] == -6
        imp_codes = {x["canonical_code"] for x in cmp_imp["improvements"]}
        assert "URINE_SPECIFIC_GRAVITY" in imp_codes
        assert "URINE_CRYSTALS" in imp_codes
        # Policy recommendations stay stable (no unnecessary increase on improvement!)
        assert d_imp["provisional_decision"]["recommendation_changed"] is False
        assert d_imp["provisional_decision"]["suggested_coverage"] == 1000000


# ---------------------------------------------------------------------------
# Test B: Eligible Follow-Up Deterioration
# ---------------------------------------------------------------------------

def test_b_eligible_followup_deterioration_updates_current_and_recommendations():
    with TestClient(main.app) as client:
        _, _, hdr = _register_and_login(client)
        _confirm_aditya_birla(client, hdr)

        client.post(
            "/api/reports/upload",
            headers=hdr,
            data={"purpose": "baseline"},
            files={"file": ("baseline_18.pdf", _baseline_18_pdf(), "application/pdf")},
        )
        r_det = client.post(
            "/api/reports/upload",
            headers=hdr,
            data={"purpose": "event"},
            files={"file": ("followup_deteriorated.pdf", _deteriorated_eligible_pdf(), "application/pdf")},
        )
        assert r_det.status_code == 200, r_det.text
        d = client.get("/api/dashboard", headers=hdr).json()
        assert d["provisional_baseline"]["score"] == 18
        assert d["provisional_current"]["score"] == 59  # 12 + 18(HbA1c) + 15(LDL) + 14(FBS)
        assert d["provisional_comparison"]["score_delta"] == 41
        assert len(d["provisional_history"]) == 2
        assert d["provisional_decision"]["recommendation_changed"] is True
        assert d["provisional_decision"]["suggested_coverage"] == 2000000
        assert d["policy"]["sum_insured"] == 1000000  # Existing Aditya Birla policy unchanged!


# ---------------------------------------------------------------------------
# Tests D, F, G, H: Real Fictional Second Report PDF, Isolated Synthetic Demo Pathway,
#                   Recommendation Refresh, Persistence, InsuraBot & Regression
# ---------------------------------------------------------------------------

def test_d_f_g_h_real_second_report_synthetic_pathway_persistence_and_regressions():
    # Test H1 — Verify all 5 medical verification & policy extractor files are byte-for-byte unchanged!
    expected_hashes = {
        "verification.py": "7a8796f22f6cad6623073905c684dc7a99a24bd52038ef7f05b0409c366bff2b",
        "document_engine.py": "2cbd03eab6246bf452c260679366d81e98ab9c462237de7ae4b110f2fd48cd0d",
        "offline_forensics.py": "a49e160bb2d513dece5be7fb7350942dae0828c3e0faeb5d1d87e18bcc63f6e1",
        "issuer_verification.py": "852ee517b27f667ad77dfbf39cfa747e2af6f00861c89947f78607fa7a2f9815",
        "policy_document_extractor.py": "7fd45493413bffb1e1e33f32f44e24a21121bf5f36341d49a5969edc6a9eea1d",
    }
    for fname, exp_sha in expected_hashes.items():
        raw_lf = (BACKEND_DIR / fname).read_bytes().replace(b"\r\n", b"\n")
        actual_sha = hashlib.sha256(raw_lf).hexdigest()
        assert actual_sha == exp_sha, f"FORBIDDEN CHANGE DETECTED IN {fname}!"

    with TestClient(main.app) as client:
        uname, pwd, hdr = _register_and_login(client, "Pravarchu Thool")
        _, _, hdr_other = _register_and_login(client, "Other Account")
        _confirm_aditya_birla(client, hdr)

        # Establish 18/100 baseline
        up_base = client.post(
            "/api/reports/upload",
            headers=hdr,
            data={"purpose": "baseline"},
            files={"file": ("metropolis_baseline.pdf", _baseline_18_pdf(), "application/pdf")},
        )
        assert up_base.status_code == 200, up_base.text
        base_doc_id = up_base.json()["document_id"]

        # Test D — Real fictional second medical report PDF
        if REAL_SECOND_REPORT.exists():
            sec_bytes = REAL_SECOND_REPORT.read_bytes()
            # 1. Real verification MUST STILL BLOCK `/EmbeddedFile` (NOT weakened!)
            blocked_real = client.post(
                "/api/reports/upload",
                headers=hdr,
                data={"purpose": "event"},
                files={"file": (REAL_SECOND_REPORT.name, sec_bytes, "application/pdf")},
            )
            assert blocked_real.status_code == 400
            bj = blocked_real.json()
            assert "/EmbeddedFile" in bj["detail"]
            assert bj["verification_blocked"] is True
            assert bj["synthetic_demo_available"] is True
        else:
            sec_bytes = _make_pdf([
                "SYNTHETIC TEST DATA",
                "FICTIONAL FOLLOW-UP LAB REPORT",
                "Patient Name: Mr. PRAVARCHU THOOL",
                "Collected On: 03/12/2026",
                "Haemoglobin (Hb)", "14.1", "g/dL", "13.5 - 17.5", "NORMAL",
                "Total Leucocytes (WBC) Count", "8120", "cells/cu.mm", "4300 - 10300", "NORMAL",
                "Platelet count", "288", "10^3/µL", "140 - 440", "NORMAL",
                "Fasting Blood Glucose", "139", "mg/dL", "70 - 99", "HIGH",
                "HbA1c (Glycated Haemoglobin)", "6.8", "%", "Below 5.7", "HIGH",
                "Total Cholesterol", "248", "mg/dL", "Below 200", "HIGH",
                "LDL Cholesterol", "176", "mg/dL", "Below 100", "HIGH",
                "Triglycerides", "188", "mg/dL", "Below 150", "HIGH",
                "Specific Gravity", "1.017", "ratio", "1.005 - 1.025", "NORMAL",
                "Crystals", "0", "Avg/hpf", "0 - 1.36", "NORMAL",
            ])

        # 2. Isolated Synthetic Demo pathway MUST reject non-synthetic files!
        non_syn_rej = client.post(
            "/api/demo/synthetic-health-event",
            headers=hdr,
            files={"file": ("real_looking.pdf", _deteriorated_eligible_pdf(), "application/pdf")},
        )
        assert non_syn_rej.status_code == 400

        # 3. Isolated Synthetic Demo pathway assesses the explicitly marked fictional report cleanly!
        syn_res = client.post(
            "/api/demo/synthetic-health-event",
            headers=hdr,
            files={"file": ("InsuraLife_Second_Medical_Report_New_Health_Event_TEST_ONLY.pdf", sec_bytes, "application/pdf")},
        )
        assert syn_res.status_code == 200, syn_res.text
        sj = syn_res.json()
        assert sj["is_synthetic_demo"] is True
        assert sj["evidence_level"] == "SYNTHETIC_DEMO_EVENT"
        assert sj["offline_checks_passed"] is False
        assert sj["issuer_authenticated"] is False
        assert sj["provisional_snapshot"]["score"] == 65

        # 4. Duplicate synthetic upload does NOT create a third fake point!
        syn_dup = client.post(
            "/api/demo/synthetic-health-event",
            headers=hdr,
            files={"file": ("dup_second.pdf", sec_bytes, "application/pdf")},
        )
        assert syn_dup.status_code == 200 and syn_dup.json()["duplicate_report_detected"] is True

        dash = client.get("/api/dashboard", headers=hdr).json()
        assert len(dash["risk_history"]) == 0  # NEVER pollutes authoritative verified risks!
        assert dash["provisional_baseline"]["score"] == 18
        assert dash["provisional_current"]["score"] == 65
        assert dash["provisional_current"]["is_synthetic_demo"] is True
        assert len(dash["provisional_history"]) == 2

        cmp_s = dash["provisional_comparison"]
        assert cmp_s["score_delta"] == 47
        assert cmp_s["is_synthetic_demo"] is True
        imp_codes = {x["canonical_code"] for x in cmp_s["improvements"]}
        assert "URINE_SPECIFIC_GRAVITY" in imp_codes and "URINE_CRYSTALS" in imp_codes
        new_codes = {x["canonical_code"] for x in cmp_s["newly_observed_concerns"]}
        assert {"GLUCOSE_FASTING", "HBA1C", "LDL", "TOTAL_CHOLESTEROL", "TRIGLYCERIDES"}.issubset(new_codes)
        assert all(x["baseline_status"] == "Not available in baseline" for x in cmp_s["newly_observed_concerns"])

        # Test F — Recommendations & InsuraFinance refreshed cleanly while keeping Aditya Birla ₹10L unchanged!
        pdec = dash["provisional_decision"]
        assert pdec["recommendation_changed"] is True
        assert pdec["suggested_coverage"] == 2000000
        assert dash["policy"]["sum_insured"] == 1000000
        assert dash["coverage_status"] == "CUSTOMER_REPORTED_ACTIVE"

        india = client.get(f"/api/india/products?target_sum_insured={pdec['suggested_coverage']}", headers=hdr).json()
        assert india["evaluation_context"]["current_health_score"] == 65
        assert india["evaluation_context"]["target_sum_insured"] == 2000000

        fin = client.get("/api/policy/compare", headers=hdr).json()
        assert fin["current_health_score"] == 65
        assert fin["recommended_sum_insured"] == 2000000
        assert fin["recommendation_changed"] is True

        # Test H — InsuraBot explains latest change (18 -> 65, Synthetic Demo, HbA1c/LDL) + cross-account isolation!
        bot = client.post(
            "/api/chat",
            headers=hdr,
            json={"question": "Explain my latest health change and updated policy recommendations"},
        ).json()
        assert "18/100" in bot["answer"] and "65/100" in bot["answer"]
        assert "synthetic demo" in bot["answer"].lower()
        assert client.get(f"/api/reports/{base_doc_id}/receipt", headers=hdr_other).status_code == 403

    # Test G — Persistence across fresh TestClient (simulated server restart) & fresh login!
    with TestClient(main.app) as fresh_client:
        relog = fresh_client.post("/api/login", json={"username": uname, "password": pwd})
        assert relog.status_code == 200
        hdr2 = {"Authorization": f"Bearer {relog.json()['token']}"}
        dash2 = fresh_client.get("/api/dashboard", headers=hdr2).json()
        assert dash2["provisional_baseline"]["score"] == 18
        assert dash2["provisional_current"]["score"] == 65
        assert len(dash2["provisional_history"]) == 2
        assert dash2["coverage_status"] == "CUSTOMER_REPORTED_ACTIVE"
