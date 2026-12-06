"""Regression & End-to-End Tests for InsuraLife V6.1 Real Issuer Verification Pipeline.

Proves every requirement of the permanent-pending bug fix:
1. Local QR decoding (zxing-cpp) extracts report IDs from Metropolis PDFs & blocks untrusted domains (SSRF defense).
2. Real PDF cryptographic signature check rejects visual-only footers & catches tampered /ByteRange signatures.
3. Unconfigured labs terminate cleanly as SOURCE_UNVERIFIED / VERIFICATION_UNAVAILABLE (NEVER stuck pending forever!).
4. Authorized Metropolis & generic non-Metropolis lab API responses promote to SOURCE_VERIFIED and organically recalculate DTI (65 -> 97).
5. Tampered issuer API responses transition to SUSPICIOUS (DTI <= 30).
6. Patient-mismatched reports request an authorized dependent profile (POST /api/dependents + assign-dependent) without touching primary baseline.
"""
from __future__ import annotations
import io
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient
import httpx
import qrcode
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

import main
from issuer_verification import decode_qr_and_barcodes, inspect_pdf_digital_signature
from tests.fixtures.make_redacted_fixtures import make_all
from verification import inspect_document

client = TestClient(main.app)


def _reg(username: str, display_name: str = "Ananya Sharma") -> dict:
    r = client.post(
        "/api/auth/register",
        json={
            "username": username,
            "password": "StrongPassword@2026",
            "display_name": display_name,
            "email": f"{username}@example.com",
            "age": 30,
            "consent_phi": True,
        },
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_qr_decoding_and_ssrf_untrusted_domain_blocking():
    fixtures = make_all()
    metro_bytes = fixtures["metropolis_7page"].read_bytes()

    # 1. Metropolis PDF embedded QR decoded locally -> extracts acc=MTR-2026-0098412!
    qr_info = decode_qr_and_barcodes(metro_bytes, "pdf")
    assert qr_info["decoder_available"] is True
    assert len(qr_info["codes"]) >= 1
    assert "MTR-2026-0098412" in qr_info["extracted_ids"]

    # 2. Untrusted/private QR URL MUST be blocked (never fetched!)
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    qr = qrcode.make("https://169.254.169.254/latest/meta-data/?id=EVIL-1")
    c.drawImage(ImageReader(qr.convert("RGB")), 80, 500, 120, 120)
    c.drawString(80, 450, "UNKNOWN LAB REPORT | Haemoglobin 13.5 g/dL")
    c.showPage()
    c.save()
    evil_qr = decode_qr_and_barcodes(buf.getvalue(), "pdf")
    assert evil_qr["untrusted_qr_blocked"] is True
    assert evil_qr["official_qr_detected"] is False


def test_pdf_digital_signature_visual_vs_tampered():
    fixtures = make_all()
    metro_bytes = fixtures["metropolis_7page"].read_bytes()
    sig = inspect_pdf_digital_signature(metro_bytes, "pdf")
    assert sig["status"] == "NO_CRYPTOGRAPHIC_SIGNATURE"
    assert sig["has_cryptographic_signature"] is False

    # Tampered /ByteRange that does not cover full PDF length -> SIGNATURE_TAMPERED -> SUSPICIOUS
    fake_sig_pdf = metro_bytes + b"\n% /Type /Sig /ByteRange [0 100 200 50] /Contents <deadbeef>\n"
    sig_bad = inspect_pdf_digital_signature(fake_sig_pdf, "pdf")
    assert sig_bad["status"] == "SIGNATURE_TAMPERED"


def test_metropolis_terminates_cleanly_as_source_unverified_and_promotes_when_issuer_api_confirms(monkeypatch):
    fixtures = make_all()
    metro_path = fixtures["metropolis_7page"]
    metro_bytes = metro_path.read_bytes()

    # A. Without live issuer API -> MUST terminate honestly as SOURCE_UNVERIFIED / VERIFICATION_UNAVAILABLE (NEVER pending forever!)
    monkeypatch.delenv("METROPOLIS_VERIFY_API_URL", raising=False)
    monkeypatch.delenv("METROPOLIS_VERIFY_API_KEY", raising=False)
    monkeypatch.delenv("EXTERNAL_ISSUER_API_URL", raising=False)
    monkeypatch.delenv("EXTERNAL_ISSUER_API_KEY", raising=False)

    unverified = inspect_document(metro_bytes, metro_path.name, expected_patient_name="Ananya Sharma")
    assert unverified["status"] == "SOURCE_UNVERIFIED"
    assert unverified["provenance_status"] == "VERIFICATION_UNAVAILABLE"
    assert unverified["verification_terminal"] is True
    assert unverified["customer_summary"]["headline"] == "Report read — source verification unavailable"
    assert unverified["dti"]["dti_score"] == 65  # Honest: 0/32 provenance points, NO hardcoded inflation!
    assert unverified["dti"]["readability_score"] == 96
    methods = [a["method"] for a in unverified["verification_attempts"]]
    assert "pdf_cryptographic_signature" in methods
    assert "qr_code_decode_and_allowlist" in methods
    assert "metropolis_authorized_api" in methods

    # B. With an authorized Metropolis API returning confirmed issuance -> SOURCE_VERIFIED + DTI organically rises 65 -> 97!
    monkeypatch.setenv("METROPOLIS_VERIFY_API_URL", "https://api.metropolisindia.example/v1/verify")
    monkeypatch.setenv("METROPOLIS_VERIFY_API_KEY", "test-authorized-partner-key")

    def metro_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("Authorization") == "Bearer test-authorized-partner-key"
        body = json.loads(request.content.decode())
        assert "MTR-2026-0098412" in body["report_ids"]
        return httpx.Response(
            200,
            json={
                "verified": True,
                "report_id": "MTR-2026-0098412",
                "issuer_name": "METROPOLIS HEALTHCARE LTD",
                "message": "Accession MTR-2026-0098412 confirmed by Metropolis issuer registry.",
            },
        )

    verified = inspect_document(
        metro_bytes,
        metro_path.name,
        expected_patient_name="Ananya Sharma",
        http_transport=httpx.MockTransport(metro_handler),
    )
    assert verified["status"] == "SOURCE_VERIFIED"
    assert verified["provenance_status"] == "SOURCE_VERIFIED"
    assert verified["provenance_adapter"] == "metropolis_authorized_api"
    assert verified["evidence_ref"] == "MTR-2026-0098412"
    assert verified["dti"]["dti_score"] == 97  # 65 + 32 provenance points recalculated organically!
    assert verified["issuer"]["independently_verified"] is True

    # C. Tampered issuer response -> SUSPICIOUS & DTI capped <= 30
    def tampered_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"verified": False, "tampered": True, "report_id": "MTR-2026-0098412", "reason": "Hash mismatch"})

    flagged = inspect_document(
        metro_bytes,
        metro_path.name,
        expected_patient_name="Ananya Sharma",
        http_transport=httpx.MockTransport(tampered_handler),
    )
    assert flagged["status"] == "SUSPICIOUS"
    assert flagged["dti"]["dti_score"] <= 30


def test_reusable_generic_lab_adapter_verifies_unfamiliar_uk_nhs_report(monkeypatch):
    fixtures = make_all()
    uk_path = fixtures["uk_unknown_lab"]
    uk_bytes = uk_path.read_bytes()

    monkeypatch.setenv("EXTERNAL_ISSUER_API_URL", "https://verify.nhs-pathology.example/v1/check")
    monkeypatch.setenv("EXTERNAL_ISSUER_API_KEY", "nhs-partner-secret")

    def uk_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        assert "TVCP-UK-884120" in body["report_ids"]
        return httpx.Response(200, json={"verified": True, "report_id": "TVCP-UK-884120"})

    res = inspect_document(uk_bytes, uk_path.name, http_transport=httpx.MockTransport(uk_handler))
    assert res["status"] == "SOURCE_VERIFIED"
    assert res["provenance_adapter"] == "generic_external_lab_api"
    assert res["dti"]["dti_score"] >= 90


def test_mismatched_patient_report_requests_dependent_profile_and_protects_primary_baseline():
    fixtures = make_all()
    h = _reg("v61_dep_user", "Meera Joshi")

    # Upload report belonging to Vikramaditya Deshpande -> MUST NOT alter Meera's baseline!
    with open(fixtures["patient_mismatch"], "rb") as fh:
        up = client.post(
            "/api/reports/upload",
            data={"purpose": "baseline"},
            files={"file": ("patient_mismatch_report.pdf", fh, "application/pdf")},
            headers=h,
        )
    assert up.status_code == 200, up.text
    body = up.json()
    doc_id = body["document_id"]
    ver = body["verification"]
    assert ver["metadata"]["patient_mismatch_detected"] is True
    assert ver["baseline_owner_action"] == "DEPENDENT_PROFILE_REQUIRED"
    assert body["risk"] is None
    assert body["provisional_risk"] is None  # Mismatched third-party report does NOT contaminate primary user's provisional insight!

    # Create authorized dependent profile & assign report cleanly
    dep = client.post(
        "/api/dependents",
        json={"full_name": "Vikramaditya Deshpande", "relationship": "Parent", "consent_confirmed": True},
        headers=h,
    )
    assert dep.status_code == 200, dep.text
    dep_id = dep.json()["dependent"]["id"]

    assign = client.post(
        f"/api/reports/{doc_id}/assign-dependent",
        json={"dependent_id": dep_id},
        headers=h,
    )
    assert assign.status_code == 200, assign.text
    assert assign.json()["primary_baseline_unchanged"] is True

    dash = client.get("/api/dashboard", headers=h).json()
    assert dash["risk_history"] == []
    assert len(dash["dependents"]) == 1
    assert dash["documents"][0]["dependent_id"] == dep_id
