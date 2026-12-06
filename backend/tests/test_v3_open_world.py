"""V3 Non-Negotiable Acceptance Tests (P0, P1, P2, P3, P4, P5, P8).

Covers:
- 7-page Metropolis-structure PDF full end-to-end HTTP upload, extraction, P1-P7 values,
  qualitative preservation, Page 7 instruction filtering, abnormal!=forgery, provenance pending
- Optional private real Metropolis PDF check if placed locally in private-test-fixtures/
- Unknown international lab (UK NHS) & clinical DOCX open-world extraction
- Real new registered customer starts in NO_POLICY (zero fake active policy) + onboarding + new-policy flow
- InsuraBot 'hi' greeting, Hindi & Marathi multilingual responses, SSE stream, voice STT honest fallback
- Audited ML (no fabricated LDL*1.45 cholesterol proxy), InsuraFinance rulebook & critical-event explainer
"""
from __future__ import annotations
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

_state = tempfile.TemporaryDirectory(prefix="insuralife-v3-test-")
os.environ["INSURALIFE_STATE_DIR"] = _state.name
os.environ["INSURALIFE_JWT_SECRET"] = "v3-acceptance-test-jwt-secret-at-least-32-chars"

from fastapi.testclient import TestClient
import main
from ml.inference import predict_cardiac_risk
from tests.fixtures.make_redacted_fixtures import make_all
from verification import inspect_document

client = TestClient(main.app)
FIXTURES = make_all()


def register_new_customer(username: str, display_name: str = "Ananya Sharma") -> dict:
    r = client.post(
        "/api/auth/register",
        json={
            "username": username,
            "password": "StrongPassword!2026",
            "display_name": display_name,
            "email": f"{username}@example.com",
            "age": 28,
            "consent_phi": True,
        },
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def insurer_headers() -> dict:
    r = client.post("/api/login", json={"username": "insurer", "password": "Demo@123"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_metropolis_7page_end_to_end_http_persistence_and_exact_fields():
    hdr = register_new_customer("ananya_metro")

    # 1. Upload 7-page Metropolis PDF through real HTTP API
    pdf_path = FIXTURES["metropolis_7page"]
    with pdf_path.open("rb") as fh:
        up = client.post(
            "/api/reports/upload",
            headers=hdr,
            data={"purpose": "baseline"},
            files={"file": (pdf_path.name, fh, "application/pdf")},
        )
    assert up.status_code == 200, up.text
    body = up.json()
    ver = body["verification"]

    # Must NEVER be INVALID_DOCUMENT and NEVER falsely SOURCE_VERIFIED or SUSPICIOUS
    assert ver["status"] == "SOURCE_UNVERIFIED"
    assert ver["provenance_status"] == "VERIFICATION_UNAVAILABLE"
    # V6.1 transparent readability / extraction / authenticity / DTI / readiness separation
    assert ver["report_readability"]["status"] == "READ"
    assert ver["report_readability"]["score"] >= 85
    assert ver["issuer_authenticity"]["status"] == "VERIFICATION_UNAVAILABLE"
    assert ver["customer_summary"]["headline"] == "Report read — source verification unavailable"
    assert ver["customer_summary"]["results_extracted_count"] == 47
    assert ver["metadata"]["page_count"] == 7
    assert ver["metadata"]["multipage_continuity_verified"] is True
    assert ver["metadata"]["qr_or_embedded_images_detected"] is True
    assert ver["metadata"]["pathologist_signoff_detected"] is True
    assert "METROPOLIS" in (ver["metadata"]["detected_issuer_name"] or "").upper()
    assert ver["instruction_pages_filtered"] == [7]

    # Verify exact P1-P6 observations & qualitative preservation
    by_key = {(f["page"], f["canonical_code"]): f for f in ver["extracted_fields"]}
    assert by_key[(1, "HB")]["value"] == "15.2" and "gm/dL" in by_key[(1, "HB")]["source_unit"]
    assert by_key[(1, "RBC")]["value"] == "4.77"
    assert by_key[(1, "WBC")]["value"] == "6970"
    assert by_key[(2, "PLATELETS")]["value"] == "319"
    assert by_key[(2, "MPV")]["value"] == "9.6"
    assert by_key[(3, "CALCIUM")]["value"] == "9.20"
    assert by_key[(3, "HBA1C")]["value"] == "5.5"
    assert by_key[(4, "ESR")]["value"] == "3"
    assert by_key[(4, "MALARIA_VIVAX")]["value"] == "Absent" and by_key[(4, "MALARIA_VIVAX")]["result_type"] == "QUALITATIVE"
    assert by_key[(5, "WIDAL_TYPHI_O")]["value"] == "No Agglutination" and by_key[(5, "WIDAL_TYPHI_O")]["result_type"] == "QUALITATIVE"
    assert by_key[(6, "URINE_PH")]["value"] == "5.5"
    assert by_key[(6, "URINE_SPECIFIC_GRAVITY")]["value"] == "1.030" and by_key[(6, "URINE_SPECIFIC_GRAVITY")]["abnormal_flag"] == "HIGH"
    assert by_key[(6, "URINE_CRYSTALS")]["value"] == "4" and by_key[(6, "URINE_CRYSTALS")]["abnormal_flag"] == "HIGH"
    assert by_key[(6, "URINE_ALBUMIN")]["value"] == "Absent"

    # Zero observations should come from Page 7 explanatory instructions
    assert all(f["page"] != 7 for f in ver["extracted_fields"])

    # Verify persistence & retrieval via /api/dashboard + baseline readiness satisfied across all 4 categories!
    dash = client.get("/api/dashboard", headers=hdr).json()
    assert len(dash["documents"]) == 1
    assert dash["baseline_readiness"]["categories_satisfied_count"] == 4
    assert dash["baseline_readiness"]["provenance_verified"] is False

    # Customer submits a parsing correction while original immutable extraction stays intact
    corr = client.post(
        f"/api/reports/{body['document_id']}/corrections",
        headers=hdr,
        json={"field_code": "URINE_CRYSTALS", "page": 6, "original_value": "4", "corrected_value": "4.0", "reason": "Confirmed decimal formatting"},
    )
    assert corr.status_code == 200, corr.text
    dash2 = client.get("/api/dashboard", headers=hdr).json()
    assert len(dash2["documents"][0]["corrections"]) == 1


def test_private_local_metropolis_pdf_if_present():
    """If the user places their real private Metropolis PDF in private-test-fixtures/, test it without logging PHI."""
    priv_dir = Path(__file__).resolve().parents[2] / "private-test-fixtures"
    pdfs = sorted(priv_dir.glob("*.pdf")) if priv_dir.exists() else []
    if not pdfs:
        return  # Cleanly skipped in shareable CI when private PHI fixture is absent
    res = inspect_document(pdfs[0].read_bytes(), pdfs[0].name)
    assert res["status"] != "INVALID_DOCUMENT"
    assert res["status"] != "SOURCE_VERIFIED"
    assert len(res["extracted_fields"]) >= 5


def test_unknown_international_lab_and_clinical_docx():
    hdr = register_new_customer("rohan_intl")
    for key, mime in [("uk_unknown_lab", "application/pdf"), ("clinical_docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")]:
        p = FIXTURES[key]
        with p.open("rb") as fh:
            r = client.post("/api/reports/upload", headers=hdr, data={"purpose": "baseline"}, files={"file": (p.name, fh, mime)})
        assert r.status_code == 200, r.text
        v = r.json()["verification"]
        assert v["status"] == "SOURCE_UNVERIFIED"
        assert v["provenance_status"] == "VERIFICATION_UNAVAILABLE"
        assert len(v["extracted_fields"]) >= 4


def test_real_new_customer_starts_no_policy_and_completes_onboarding():
    hdr = register_new_customer("meera_new", "Meera Joshi")
    dash = client.get("/api/dashboard", headers=hdr).json()
    # NO fake active policy!
    assert dash["policy_status"] == "NO_POLICY"
    assert dash["policy"] is None
    assert dash["risk_assessment_status"] == "NOT_ASSESSED"

    # Update progressive onboarding profile
    upd = client.put(
        "/api/profile",
        headers=hdr,
        json={
            "dob": "1996-05-14",
            "pin_code": "411001",
            "city": "Pune",
            "state": "Maharashtra",
            "insurance_intent": "NEW_POLICY",
            "annual_budget": 24000,
            "onboarding_step": 3,
            "onboarding_completed": True,
            "baseline_categories": ["HEMATOLOGY", "METABOLIC_GLYCEMIC", "LIPID_PROFILE"],
        },
    )
    assert upd.status_code == 200, upd.text
    assert upd.json()["profile"]["onboarding_completed"] is True

    # New-policy application flow works cleanly from NO_POLICY -> UNDERWRITER_REVIEW -> OFFERED -> ACCEPTED -> ACTIVE
    app_r = client.post("/api/applications/request-review", headers=hdr, json={"requested_product_code": "CARE_PLUS_V1"})
    assert app_r.status_code == 200, app_r.text
    aid = app_r.json()["application"]["id"]
    off_r = client.post(
        f"/api/insurer/applications/{aid}/issue-offer",
        headers=insurer_headers(),
        json={"product_code": "CARE_PLUS_V1", "effective_date": "2026-12-10"},
    )
    assert off_r.status_code == 200, off_r.text
    oid = off_r.json()["application"]["active_offer"]["id"]
    dec_r = client.post(f"/api/offers/{oid}/decide", headers=hdr, json={"choice": "ACCEPTED", "reason": "Accepting new policy offer"})
    assert dec_r.status_code == 200, dec_r.text
    act_r = client.post(f"/api/insurer/applications/{aid}/activate", headers=insurer_headers(), json={})
    assert act_r.status_code == 200, act_r.text
    assert act_r.json()["active_policy"]["version"] == 1
    assert act_r.json()["active_policy"]["sum_insured"] == 1000000


def test_insurabot_hi_multilingual_voice_and_audited_ml_finance():
    hdr = register_new_customer("kabir_chat", "Kabir Patel")

    # 1. Short greeting "hi" + everyday guidance "What should I do next?" MUST work!
    hi = client.post("/api/chat", headers=hdr, json={"question": "hi"})
    assert hi.status_code == 200, hi.text
    assert hi.json()["method"] == "greeting_grounded"
    assert "NO_POLICY" in hi.json()["answer"]

    nxt = client.post("/api/chat", headers=hdr, json={"question": "What should I do next?"})
    assert nxt.status_code == 200 and "Next step" in nxt.json()["answer"]

    # 2. Hindi & Marathi grounded responses
    hi_in = client.post("/api/chat", headers=hdr, json={"question": "नमस्ते, मेरी पॉलिसी की स्थिति क्या है?"})
    assert hi_in.status_code == 200 and hi_in.json()["language"] == "hi"
    mr_in = client.post("/api/chat", headers=hdr, json={"question": "नमस्कार, माझ्या अहवालाची माहिती सांगा"})
    assert mr_in.status_code == 200 and mr_in.json()["language"] == "mr"

    # 3. Honest voice STT fallback when no STT provider configured
    stt = client.post("/api/voice/transcribe", headers=hdr, files={"file": ("clip.webm", b"fake-audio-bytes", "audio/webm")})
    assert stt.status_code == 200
    assert stt.json()["status"] == "STT_PROVIDER_NOT_CONFIGURED"

    # 4. Audited ML MUST NOT invent chol from LDL * 1.45
    pred = predict_cardiac_risk({"age": 52, "SBP": 140, "LDL": 150})
    assert pred["status"] == "OK" and pred["mode"] == "PARTIAL_LAB_SUBSET_MODEL"
    chol_attr = next(a for a in pred["top_feature_attributions"] if a["feature"] == "chol")
    assert chol_attr["value"] is None and chol_attr["imputed"] is True

    # 5. InsuraFinance critical-event explainer & multi-lab benchmark endpoint
    ce = client.get("/api/finance/critical-event-explainer?current_sum=100000&suggested_sum=150000", headers=hdr)
    assert ce.status_code == 200 and ce.json()["additional_buffer"] == 50000
    ev = client.get("/api/ml/doc-eval", headers=hdr)
    assert ev.status_code == 200 and ev.json()["available"] is True and ev.json()["false_invalid_rate_on_real_docs"] == 0.0
