"""End-to-End Tests for InsuraLife V8 Provisional Offline Baseline Unlock & Connected Workflow.

Covers the exact 13-step customer journey + the exact 3/4 categories (missing optional Lipid Profile)
scenario + strict negative blocking + logout/relogin & DB restart persistence.
"""
from __future__ import annotations

import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

_state = tempfile.TemporaryDirectory(prefix="insuralife-v8-unlock-test-")
os.environ["INSURALIFE_STATE_DIR"] = _state.name
os.environ["INSURALIFE_JWT_SECRET"] = "v8-baseline-unlock-test-jwt-secret-min-32-chars"

from fastapi.testclient import TestClient
import main
from tests.test_v8_4_all_labs_offline import (
    _make_all_black_pdf,
    _make_blank_white_pdf,
    _make_empty_docx,
    _make_lab_pdf,
)

client = TestClient(main.app)


def _register_and_login(username: str, display_name: str = "Ananya Sharma") -> dict:
    r = client.post(
        "/api/auth/register",
        json={
            "username": username,
            "password": "StrongPassword!2026",
            "display_name": display_name,
            "email": f"{username}@example.com",
            "age": 31,
            "consent_phi": True,
        },
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_exact_3_of_4_categories_missing_lipid_profile_unlocks_provisional_baseline_and_full_workflow():
    """Exact user screenshot scenario:
    - 3/4 categories covered: HEMATOLOGY, METABOLIC_GLYCEMIC, RENAL_URINALYSIS
    - Missing optional category: LIPID_PROFILE
    - Independent source provenance: Not independently verified
    Must unlock PROVISIONAL_OFFLINE_BASELINE, Risk Insights, Dynamic Decisions, InsuraFinance,
    Claims Pre-Check, InsuraBot, AND New Health Event reassessment while preserving original baseline!
    """
    hdr = _register_and_login("ananya_3of4", "Ananya Sharma")

    # 1. Upload readable 3/4-category report (Hematology + Metabolic Glycemic + Renal Urinalysis; NO Lipid Profile!)
    baseline_3of4 = _make_lab_pdf(
        header="METROPOLIS HEALTHCARE LTD",
        patient="Ananya Sharma",
        report_id="MTR-3OF4-2026",
        date_str="10-Nov-2026",
        rows=[
            ("Haemoglobin", "14.2", "g/dL", "12.0 - 16.0"),
            ("Total WBC Count", "6800", "cells/cu.mm", "4000 - 10000"),
            ("HbA1c", "5.5", "%", "4.0 - 5.6"),
            ("Serum Creatinine", "0.85", "mg/dL", "0.6 - 1.2"),
            ("Urine Albumin", "Absent", "", "Absent"),
        ],
        qr_url="https://lims.metropolisindia.com/verify?acc=MTR-3OF4-2026",
    )
    up1 = client.post(
        "/api/reports/upload",
        headers=hdr,
        data={"purpose": "baseline"},
        files={"file": ("metropolis_3of4.pdf", baseline_3of4, "application/pdf")},
    )
    assert up1.status_code == 200, up1.text
    b1 = up1.json()
    assert b1["verification"]["offline_verification"]["passed"] is True
    assert b1["verification"]["offline_verification"]["issuer_authenticated"] is False
    assert b1["document_baseline_eligibility"]["evidence_level"] == "PROVISIONAL_OFFLINE_BASELINE"
    assert b1["provisional_snapshot"] is not None
    assert b1["provisional_snapshot"]["is_baseline"] is True
    orig_baseline_id = b1["provisional_snapshot"]["id"]
    orig_baseline_score = b1["provisional_snapshot"]["score"]

    # 2. Check unified Dashboard eligibility & Baseline Readiness card contract
    dash1 = client.get("/api/dashboard", headers=hdr).json()
    elig = dash1["eligibility"]
    br = dash1["baseline_readiness"]

    assert elig["offline_checks_passed"] is True
    assert elig["provisional_baseline_unlocked"] is True
    assert elig["issuer_authenticated"] is False
    assert elig["baseline_evidence_level"] == "PROVISIONAL_OFFLINE_BASELINE"
    assert elig["baseline_status_headline"] == "PROVISIONAL BASELINE UNLOCKED — OFFLINE CHECKS PASSED"
    assert "Your provisional health baseline is ready" in elig["baseline_status_message"]
    assert elig["can_view_risk_insights"] is True
    assert elig["can_upload_health_event"] is True
    assert elig["can_compare_plans"] is True
    assert elig["can_prepare_claim"] is True

    # Exact 3/4 category check (Lipid Profile missing — does NOT block!)
    assert br["categories_satisfied_count"] == 3
    assert br["categories_total"] == 4
    assert "LIPID_PROFILE" in br["missing_optional_categories"]
    assert br["provisional_baseline_unlocked"] is True
    assert br["provenance_verified"] is False
    assert dash1["provisional_baseline"]["id"] == orig_baseline_id
    assert dash1["provisional_baseline"]["score"] == orig_baseline_score
    assert dash1["original_baseline"] is None  # Authoritative verified `risks` table stays untouched!

    # 3. InsuraFinance scenario calculation works seamlessly
    fin = client.get("/api/policy/compare?monthly_budget=2500", headers=hdr)
    assert fin.status_code == 200, fin.text
    assert len(fin.json()["options"]) >= 3

    # 4. InsuraBot explains the unlocked provisional baseline & missing optional Lipid Profile
    bot = client.post(
        "/api/chat",
        headers=hdr,
        json={"question": "Explain my current baseline status and missing lipid profile category"},
    )
    assert bot.status_code == 200, bot.text
    ans = bot.json()["answer"].lower()
    assert "provisional" in ans
    assert "3/4" in ans or "lipid" in ans

    # 5. Upload a NEW HEALTH EVENT (previously blocked with 409!) -> MUST SUCCEED and preserve original baseline!
    event_pdf = _make_lab_pdf(
        header="CITY CARDIAC DIAGNOSTICS",
        patient="Ananya Sharma",
        report_id="CCD-EVENT-9001",
        date_str="28-Nov-2026",
        rows=[
            ("Haemoglobin", "11.0", "g/dL", "12.0 - 16.0"),
            ("HbA1c", "7.1", "%", "4.0 - 5.6"),
            ("Serum Creatinine", "1.55", "mg/dL", "0.6 - 1.2"),
            ("LDL Cholesterol", "172", "mg/dL", "< 100"),
        ],
        extra_text="Discharge Summary: Acute cardiac event monitoring & glycemic elevation.",
    )
    up2 = client.post(
        "/api/reports/upload",
        headers=hdr,
        data={"purpose": "event"},
        files={"file": ("cardiac_followup_event.pdf", event_pdf, "application/pdf")},
    )
    assert up2.status_code == 200, up2.text
    b2 = up2.json()
    assert b2["provisional_snapshot"]["is_baseline"] is False
    assert b2["provisional_snapshot"]["evidence_level"] == "PROVISIONAL_OFFLINE_EVENT"
    assert b2["provisional_snapshot"]["score"] > orig_baseline_score
    comp = b2["provisional_comparison"]
    assert comp["baseline_score"] == orig_baseline_score
    assert comp["current_score"] == b2["provisional_snapshot"]["score"]
    assert comp["score_delta"] > 0
    matched_codes = {m["canonical_code"] for m in comp["matched_biomarker_changes"]}
    assert {"HB", "HBA1C", "CREATININE"}.issubset(matched_codes)
    assert any(n["canonical_code"] == "LDL" for n in comp["new_observations_in_event"])
    assert b2["provisional_decision"]["binding_offer"] is False

    # 6. Verify Original Baseline was NEVER overwritten & Claims Pre-Check works on the offline event report!
    dash2 = client.get("/api/dashboard", headers=hdr).json()
    assert len(dash2["provisional_history"]) == 2
    assert dash2["provisional_baseline"]["id"] == orig_baseline_id
    assert dash2["provisional_baseline"]["score"] == orig_baseline_score
    assert dash2["provisional_current"]["score"] > orig_baseline_score
    assert dash2["provisional_comparison"]["score_delta"] > 0

    clm = client.post(
        "/api/claims",
        headers=hdr,
        json={"document_id": b2["document_id"], "amount": 185000},
    )
    assert clm.status_code == 200, clm.text
    assert clm.json()["status"] == "PRELIMINARY_PRECHECK_NO_ACTIVE_POLICY"
    assert clm.json()["claim_paid"] is False
    assert clm.json()["issuer_authenticated"] is False

    # 7. Simulate fresh login + DB restart check: verify SQLite persisted both provisional snapshots & audit chain!
    relogin = client.post("/api/login", json={"username": "ananya_3of4", "password": "StrongPassword!2026"})
    assert relogin.status_code == 200, relogin.text
    hdr2 = {"Authorization": f"Bearer {relogin.json()['token']}"}
    dash_after = client.get("/api/dashboard", headers=hdr2).json()
    assert len(dash_after["provisional_history"]) == 2
    assert dash_after["provisional_baseline"]["id"] == orig_baseline_id

    # Subprocess cold-start SQLite verification against actual active DB file
    db_file = Path(main.SETTINGS.db_path)
    uid = dash_after["patient"]["user_id"]
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sqlite3; con = sqlite3.connect(r'" + str(db_file) + "'); "
                f"rows = con.execute('SELECT is_baseline, evidence_level, score FROM provisional_assessments WHERE user_id={int(uid)} ORDER BY created_at ASC').fetchall(); "
                "assert len(rows) == 2 and rows[0][0] == 1 and rows[0][1] == 'PROVISIONAL_OFFLINE_BASELINE' and rows[1][0] == 0, rows; "
                "print('DB_PERSIST_OK', rows)"
            ),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert probe.returncode == 0, probe.stderr + probe.stdout


def test_negative_files_never_unlock_provisional_baseline():
    """Blank PDF, empty DOCX, all-black scan, corrupted PDF, patient mismatch, and malicious QR
    MUST all keep provisional_baseline_unlocked == False and block event uploads!
    """
    hdr = _register_and_login("neg_unlock_guard", "Ananya Sharma")

    bad_files = [
        ("blank.pdf", _make_blank_white_pdf(), "application/pdf"),
        ("empty.docx", _make_empty_docx(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
        ("black.pdf", _make_all_black_pdf(), "application/pdf"),
        ("corrupt.pdf", b"%PDF-1.7\n%broken-body-no-xref", "application/pdf"),
        ("wrong_person.pdf", _make_lab_pdf(patient="Vikram Deshmukh"), "application/pdf"),
        (
            "evil_qr.pdf",
            _make_lab_pdf(
                header="METROPOLIS HEALTHCARE",
                patient="Ananya Sharma",
                report_id="MTR-1",
                qr_url="https://lims.metropolisindia.com.evil.example/v?acc=MTR-1",
            ),
            "application/pdf",
        ),
        (
            "tampered_sig.pdf",
            _make_lab_pdf(patient="Ananya Sharma") + b"\n% /Type /Sig /ByteRange [0 20 40 10] /Contents <deadbeef>\n",
            "application/pdf",
        ),
    ]

    for fname, blob, mime in bad_files:
        r = client.post(
            "/api/reports/upload",
            headers=hdr,
            data={"purpose": "baseline"},
            files={"file": (fname, blob, mime)},
        )
        assert r.status_code == 200, f"{fname}: {r.text}"
        body = r.json()
        assert body["document_baseline_eligibility"]["evidence_level"] == "BLOCKED", fname
        assert body["provisional_snapshot"] is None, fname

    dash = client.get("/api/dashboard", headers=hdr).json()
    assert dash["eligibility"]["provisional_baseline_unlocked"] is False
    assert dash["eligibility"]["issuer_authenticated"] is False
    assert dash["eligibility"]["baseline_evidence_level"] == "NONE"
    assert dash["provisional_baseline"] is None
    assert len(dash["provisional_history"]) == 0

    # Attempting to upload a health event without any unlocked baseline MUST still return 409!
    ev = client.post(
        "/api/reports/upload",
        headers=hdr,
        data={"purpose": "event"},
        files={"file": ("event.pdf", _make_lab_pdf(), "application/pdf")},
    )
    assert ev.status_code == 409
