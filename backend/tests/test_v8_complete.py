"""InsuraLife V8 Comprehensive Regression & Security Test Suite.

Covers all V8 targeted Metropolis fixes & durable agentic guarantees:
1. Raster-logo-only Metropolis PDF with lims.metropolisindia.com QR -> claimed_issuer='Metropolis Healthcare',
   proof_level='CLAIMED_ISSUER', independently_verified=False, issuer_provenance=0/32 (NEVER SOURCE_VERIFIED!).
2. Forged lookalike QR domain (lims.metropolisindia.com.evil.example) -> REJECTED cleanly, NEVER claims Metropolis!
3. Non-Metropolis allowlisted lab QR (reports.lalpathlabs.com) -> generic brand resolution without Metropolis-only hardcoding.
4. All 5 absolute WBC differential rows (including 0.03 basophils vs 20-100 cells/cu.mm) + Unicode 10³/µL -> ZERO false LOW flags.
5. V8 finish_document_workflow() ProofLevel gate: CLAIMED_ISSUER -> PRELIMINARY_ONLY (never locks verified baseline);
   only SOURCE_VERIFIED + AUTHENTICATED_ISSUER -> VERIFIED_BASELINE_ELIGIBLE; wrong owner raises PermissionError.
6. scripts/setup_data.py --verify-licenses --verify-hashes exits 0 with all 4 UCI SHA-256 hashes verified.
"""
from __future__ import annotations
import asyncio
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient

import main
from agent_runtime import (
    AgentContext,
    Evidence,
    ProofLevel,
    VerificationStatus,
    finish_document_workflow,
)
from document_engine import _compute_abnormal_flag
from issuer_verification import resolve_claimed_issuer_from_qr
from tests.fixtures.make_redacted_fixtures import make_all

client = TestClient(main.app)


def test_v8_qr_claimed_issuer_generalization_and_lookalike_domain_rejection():
    # 1. Official Metropolis subdomain -> claimed Metropolis Healthcare (never authenticated)
    m = resolve_claimed_issuer_from_qr([{"host": "lims.metropolisindia.com", "page": 1}])
    assert m is not None
    assert m["claimed_name"] == "Metropolis Healthcare"
    assert m["evidence_kind"] == "QR_DOMAIN_CLAIM_ONLY_UNVERIFIED"
    assert m["authenticated_identity"] is False

    # 2. Other Indian lab subdomain (Dr Lal PathLabs) -> generalized!
    lal = resolve_claimed_issuer_from_qr([{"host": "reports.lalpathlabs.com", "page": 1}])
    assert lal is not None
    assert lal["claimed_name"] == "Dr Lal PathLabs"

    # 3. Forged lookalike QR domain MUST NEVER match!
    evil = resolve_claimed_issuer_from_qr([{"host": "lims.metropolisindia.com.evil.example", "page": 1}])
    assert evil is None
    evil2 = resolve_claimed_issuer_from_qr([{"host": "fakemetropolisindia.com", "page": 1}])
    assert evil2 is None


def test_v8_all_five_absolute_wbc_rows_and_unicode_units_zero_false_low():
    cases = [
        ("ABS_NEUTROPHILS", "3.70", 3.70, 2000.0, 7000.0, "2000-7000", "10³/µL", "NORMAL"),
        ("ABS_LYMPHOCYTES", "2.34", 2.34, 1000.0, 3000.0, "1000-3000", "10⁹/L", "NORMAL"),
        ("ABS_MONOCYTES", "0.42", 0.42, 200.0, 1000.0, "200-1000", "cells/cu.mm", "UNIT_AMBIGUOUS"),
        ("ABS_EOSINOPHILS", "0.14", 0.14, 40.0, 440.0, "40-440", "cells/cu.mm", "UNIT_AMBIGUOUS"),
        ("ABS_BASOPHILS", "0.03", 0.03, 20.0, 100.0, "20-100", "cells/cu.mm", "UNIT_AMBIGUOUS"),
    ]
    for code, raw, num, lo, hi, ref, unit, expected in cases:
        flag, _, _, _ = _compute_abnormal_flag("NUMERIC", raw, num, lo, hi, ref, unit, code)
        assert flag == expected, f"{code}: expected {expected}, got {flag}"
        assert flag != "LOW"


def test_v8_finish_document_workflow_proof_level_and_ownership_gate():
    fixtures = make_all()
    reg = client.post(
        "/api/auth/register",
        json={
            "username": "v8_wf_user",
            "password": "StrongPassword@2026",
            "display_name": "Priya Deshmukh",
            "email": "priya.v8@example.com",
            "age": 29,
            "consent_phi": True,
        },
    )
    assert reg.status_code == 200
    tok = reg.json()["token"]
    uid = str(reg.json()["user"]["id"])

    with open(fixtures["metropolis_7page"], "rb") as fh:
        up = client.post(
            "/api/reports/upload",
            data={"purpose": "baseline"},
            files={"file": ("metropolis_7page_redacted.pdf", fh, "application/pdf")},
            headers={"Authorization": f"Bearer {tok}"},
        )
    assert up.status_code == 200
    doc_id = up.json()["document_id"]
    ver = up.json()["verification"]
    assert ver["issuer"]["proof_level"] == "CLAIMED_ISSUER"
    assert "not independently authenticated" in ver["issuer"]["display_label"]

    # 1. CLAIMED_ISSUER + VERIFICATION_UNAVAILABLE -> strictly PRELIMINARY_ONLY (never locks verified baseline!)
    ctx = AgentContext(workflow_id="wf-v8-1", user_id=uid, consent_id="c-1", idempotency_key="ik-1")
    ev_unauth = Evidence(
        document_id=doc_id,
        patient_profile_id=uid,
        extraction_confidence=0.95,
        claimed_issuer="Metropolis Healthcare",
        issuer_proof_level=ProofLevel.CLAIMED_ISSUER,
        verification=VerificationStatus.UNAVAILABLE,
    )
    r_prelim = asyncio.run(finish_document_workflow(ctx, ev_unauth, main.DATABASE))
    assert r_prelim["outcome"] == "PRELIMINARY_ONLY"
    assert r_prelim["baseline_locked"] is False

    # 2. SOURCE_VERIFIED + AUTHENTICATED_ISSUER -> VERIFIED_BASELINE_ELIGIBLE
    ev_auth = Evidence(
        document_id=doc_id,
        patient_profile_id=uid,
        extraction_confidence=0.95,
        claimed_issuer="Metropolis Healthcare",
        issuer_proof_level=ProofLevel.AUTHENTICATED_ISSUER,
        verification=VerificationStatus.VERIFIED,
        source_proof_ref="MTR-2026-0098412",
    )
    r_ok = asyncio.run(finish_document_workflow(ctx, ev_auth, main.DATABASE))
    assert r_ok["outcome"] == "VERIFIED_BASELINE_ELIGIBLE"
    assert r_ok["baseline_locked"] is True

    # 3. Cross-user ownership mismatch -> PermissionError
    ctx_wrong = AgentContext(workflow_id="wf-v8-bad", user_id="999999", idempotency_key="ik-bad")
    try:
        asyncio.run(finish_document_workflow(ctx_wrong, ev_auth, main.DATABASE))
        assert False, "Expected PermissionError for non-owner"
    except PermissionError:
        pass


def test_v8_dataset_manifest_license_and_sha256_verification_cli():
    proc = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "setup_data.py"), "--verify-licenses", "--verify-hashes"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
    assert '"errors": []' in proc.stdout
    assert '"sha256_matched": true' in proc.stdout


def test_v8_raster_logo_metropolis_pdf_with_lab_id_header_and_basophil_row():
    """End-to-end proof for real-world PDF where 'METROPOLIS' is raster artwork (absent from text),
    'Lab ID : MTR-V8-0042' appears on Page 1, QR points to lims.metropolisindia.com, and
    Absolute Basophil Count is 0.03 cells/cu.mm vs 20 - 100.
    """
    import io
    import qrcode
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas
    from verification import inspect_document

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    w, h = A4
    qr = qrcode.make("https://lims.metropolisindia.com/verify?acc=MTR-V8-0042")
    c.drawImage(ImageReader(qr.convert("RGB")), w - 100, h - 110, 64, 64)
    c.setFont("Helvetica-Bold", 10)
    c.drawString(42, h - 60, "Patient Name : REDACTED PATIENT V8")
    c.drawString(290, h - 60, "Lab ID : MTR-V8-0042")
    c.setFont("Helvetica", 9)
    c.drawString(42, h - 76, "Collected : 28-Nov-2026   |   Reported : 28-Nov-2026")
    rows = [
        ("Test Description", "Observed Value", "Unit", "Reference Interval"),
        ("Haemoglobin (Hb)", "14.6", "gm/dL", "13.0 - 17.0"),
        ("Absolute Neutrophil Count", "3.70", "x10^3/uL", "2000 - 7000"),
        ("Absolute Basophil Count", "0.03", "cells/cu.mm", "20 - 100"),
    ]
    y = h - 120
    for idx, (t, v, u, r) in enumerate(rows):
        c.setFont("Helvetica-Bold" if idx == 0 else "Helvetica", 9)
        c.drawString(42, y, t)
        c.drawString(245, y, v)
        c.drawString(335, y, u)
        c.drawString(425, y, r)
        y -= 18
    c.drawString(42, 48, "Dr. Meera Deshmukh, MD (Pathology) | Page 1 of 1")
    c.showPage()
    c.save()

    res = inspect_document(buf.getvalue(), "raster_metropolis.pdf", expected_patient_name="Priya Deshmukh")
    assert res["status"] == "SOURCE_UNVERIFIED"
    assert res["provenance_status"] == "VERIFICATION_UNAVAILABLE"
    assert res["issuer"]["name"] == "Metropolis Healthcare"
    assert res["issuer"]["display_label"] == "Metropolis Healthcare (displayed on document — not independently authenticated)"
    assert res["issuer"]["identity_basis"] == "QR_DOMAIN_CLAIM_ONLY_UNVERIFIED"
    assert res["issuer"]["independently_verified"] is False
    assert res["dti"]["factors"]["issuer_provenance"]["score"] == 0
    baso = next(f for f in res["extracted_fields"] if f["canonical_code"] == "ABS_BASOPHILS")
    assert baso["abnormal_flag"] == "UNIT_AMBIGUOUS"
    assert not any(f["abnormal_flag"] == "LOW" for f in res["extracted_fields"])
