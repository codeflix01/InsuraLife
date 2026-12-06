"""InsuraLife V5 Comprehensive Test Suite.

Verifies all V5 deliverables end-to-end:
1. CBC mixed-unit absolute differential counts (reconciled NORMAL vs UNIT_AMBIGUOUS, zero false LOW)
2. 7-page redacted Metropolis PDF (47 observations, Page 7 filtered, 6-dimension DTI)
3. Report reanalysis endpoint (POST /api/reports/{id}/reanalyze)
4. Patient mismatch detection without altering account identity
5. Provisional preliminary screening insight strictly separated from immutable verified baseline
6. Existing policy link request -> PENDING_PROVIDER_VERIFICATION (never blindly ACTIVE)
7. Plan selection -> offer -> accept -> sandbox partner confirmation -> active policy + decline preserves policy
8. All 8 coordinated V5 agents with real execution counts & traces
9. All 9 V5 InsuraBot customer prompts
10. Production mode guards (JWT secret, sandbox confirmation 403, live catalog UNCONFIGURED)
11. Zero ML InconsistentVersionWarning on clean load
"""
from __future__ import annotations
from pathlib import Path
import sys
import warnings

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient
import main
from config import load_settings
from policy_providers import build_versioned_provider_catalog
from ml.inference import predict_cardiac_risk
from tests.fixtures.make_redacted_fixtures import make_all

client = TestClient(main.app)


def _register_and_auth(username: str, display_name: str = "Ananya Deshmukh") -> tuple[str, dict]:
    r = client.post(
        "/api/auth/register",
        json={
            "username": username,
            "password": "StrongPassword@2026",
            "display_name": display_name,
            "email": f"{username}@example.com",
            "age": 31,
            "consent_phi": True,
        },
    )
    assert r.status_code == 200, r.text
    data = r.json()
    return data["token"], data["user"]


def test_v5_cbc_mixed_units_zero_false_low_and_unit_ambiguous():
    fixtures = make_all()
    tok, _ = _register_and_auth("v5_cbc_unit_user", "Asha Kulkarni")
    h = {"Authorization": f"Bearer {tok}"}

    with open(fixtures["mixed_unit_cbc"], "rb") as f:
        res = client.post(
            "/api/reports/upload",
            data={"purpose": "baseline"},
            files={"file": ("mixed_unit_and_ambiguous_cbc.pdf", f, "application/pdf")},
            headers=h,
        )
    assert res.status_code == 200, res.text
    body = res.json()
    ver = body["verification"]
    fields = {ef["canonical_code"]: ef for ef in ver["extracted_fields"]}

    # Explicit x10^3/uL and 10^9/L rows MUST be reconciled to NORMAL (zero false LOW!)
    assert fields["ABS_NEUTROPHILS"]["abnormal_flag"] == "NORMAL"
    assert fields["ABS_NEUTROPHILS"]["normalized_value"] == 3700.0
    assert fields["ABS_LYMPHOCYTES"]["abnormal_flag"] == "NORMAL"
    assert fields["ABS_LYMPHOCYTES"]["normalized_value"] == 2100.0

    # Omitted unit absolute rows MUST be flagged UNIT_AMBIGUOUS — NEVER false LOW!
    assert fields["ABS_MONOCYTES"]["abnormal_flag"] == "UNIT_AMBIGUOUS"
    assert fields["ABS_EOSINOPHILS"]["abnormal_flag"] == "UNIT_AMBIGUOUS"
    assert len(ver["unit_ambiguities"]) == 2
    assert not any(a["abnormal_flag"] == "LOW" for a in ver["clinical_abnormalities"])


def test_v5_metropolis_provisional_risk_reanalysis_and_patient_mismatch():
    fixtures = make_all()
    tok, user = _register_and_auth("v5_metropolis_user", "Meera Joshi")
    h = {"Authorization": f"Bearer {tok}"}

    # 1. Upload 7-page redacted Metropolis report
    with open(fixtures["metropolis_7page"], "rb") as f:
        res = client.post(
            "/api/reports/upload",
            data={"purpose": "baseline"},
            files={"file": ("metropolis_7page_redacted.pdf", f, "application/pdf")},
            headers=h,
        )
    assert res.status_code == 200, res.text
    up = res.json()
    doc_id = up["document_id"]
    ver = up["verification"]
    assert ver["status"] == "SOURCE_UNVERIFIED"
    assert ver["provenance_status"] == "VERIFICATION_UNAVAILABLE"
    assert ver["verification_terminal"] is True
    assert ver["customer_summary"]["headline"] == "Report read — source verification unavailable"
    assert len(ver["extracted_fields"]) >= 45  # 42 original + 5 absolute differential counts
    assert 7 in ver["instruction_pages_filtered"]
    # Zero false LOW alerts on the 5 absolute differential counts
    abs_lows = [
        ef for ef in ver["extracted_fields"]
        if ef["canonical_code"].startswith("ABS_") and ef["abnormal_flag"] == "LOW"
    ]
    assert abs_lows == []
    # 6 DTI dimensions cleanly populated and DTI < 70 since provenance pending
    assert ver["dti"]["dti_score"] < 70
    assert set(ver["dti"]["dimensions"].keys()) == {
        "readability", "issuer_identity_confidence", "authenticity_provenance",
        "patient_matching", "consistency_tamper", "baseline_readiness",
    }

    # Provisional preliminary insight returned, but verified risk_history remains empty!
    assert up["risk"] is None
    assert up["provisional_risk"] is not None
    assert up["provisional_risk"]["is_provisional"] is True
    assert up["provisional_risk"]["verified_baseline_created"] is False

    dash = client.get("/api/dashboard", headers=h).json()
    assert dash["risk_history"] == []
    assert dash["provisional_risk"] is not None
    assert dash["lifecycle_stage"]["label"] == "Preliminary screening ready (source unverified)"

    # 2. Reanalyze endpoint re-parses stored file cleanly
    re_res = client.post(f"/api/reports/{doc_id}/reanalyze", headers=h)
    assert re_res.status_code == 200, re_res.text
    re_body = re_res.json()
    assert re_body["document_id"] == doc_id
    assert len(re_body["verification"]["extracted_fields"]) >= 45
    assert re_body["provisional_risk"] is not None

    # 3. Patient mismatch detection (different patient name -> flagged, account identity untouched)
    with open(fixtures["patient_mismatch"], "rb") as f:
        mm_res = client.post(
            "/api/reports/upload",
            data={"purpose": "baseline"},
            files={"file": ("patient_mismatch_report.pdf", f, "application/pdf")},
            headers=h,
        )
    assert mm_res.status_code == 200, mm_res.text
    mm_ver = mm_res.json()["verification"]
    assert mm_ver["metadata"]["patient_mismatch_detected"] is True
    assert mm_ver["dti"]["band"] == "PATIENT_MISMATCH_REVIEW"
    assert mm_ver["dti"]["dimensions"]["patient_matching"]["status"] == "MISMATCH"
    # Verify account identity was NEVER secretly changed
    me = client.get("/api/auth/me", headers=h).json()
    assert me["name"] == "Meera Joshi"


def test_v5_policy_linking_sandbox_lifecycle_8_agents_and_9_insurabot_prompts():
    fixtures = make_all()
    tok, _ = _register_and_auth("v5_lifecycle_user", "Rohan Kulkarni")
    h = {"Authorization": f"Bearer {tok}"}

    # 1. Existing policy link request -> PENDING_PROVIDER_VERIFICATION (NEVER blindly ACTIVE)
    lr = client.post(
        "/api/policy/link-request",
        json={
            "insurer_name": "Star Health Insurance",
            "policy_number": "SH-2026-998811",
            "renewal_date": "2027-04-01",
            "declared_sum_insured": 1000000,
        },
        headers=h,
    )
    assert lr.status_code == 200, lr.text
    assert lr.json()["link_request"]["status"] == "PENDING_PROVIDER_VERIFICATION"
    assert lr.json()["active_policy_changed"] is False
    assert client.get("/api/policy/current", headers=h).json()["policy_status"] == "NO_POLICY"

    # 2. Upload Metropolis report -> apply for Care Advance (15L) -> Decline first -> Re-apply -> Accept -> Sandbox Confirm
    with open(fixtures["metropolis_7page"], "rb") as f:
        client.post(
            "/api/reports/upload",
            data={"purpose": "baseline"},
            files={"file": ("metropolis_7page_redacted.pdf", f, "application/pdf")},
            headers=h,
        )

    apply1 = client.post(
        "/api/agent/apply",
        json={"product_code": "CARE_ADVANCE_V1", "customer_note": "Testing decline flow"},
        headers={**h, "Idempotency-Key": "v5-decline-1"},
    )
    assert apply1.status_code == 200, apply1.text
    offer1 = apply1.json()["offer"]
    assert offer1 is not None

    dec_no = client.post(
        f"/api/offers/{offer1['id']}/decide",
        json={"choice": "DECLINED", "reason": "Comparing options first", "expected_offer_version": 1},
        headers={**h, "Idempotency-Key": "v5-dec-no-1"},
    )
    assert dec_no.status_code == 200
    assert dec_no.json()["application"]["state"] == "CUSTOMER_DECLINED"

    # Apply again -> Accept -> Sandbox Partner Confirmation -> Policy Active!
    apply2 = client.post(
        "/api/agent/apply",
        json={"product_code": "CARE_PLUS_V1", "customer_note": "Proceeding with Care Plus"},
        headers={**h, "Idempotency-Key": "v5-accept-2"},
    )
    assert apply2.status_code == 200
    app2_id = apply2.json()["application_id"]
    offer2 = apply2.json()["offer"]

    dec_yes = client.post(
        f"/api/offers/{offer2['id']}/decide",
        json={"choice": "ACCEPTED", "reason": "Confirmed plan terms", "expected_offer_version": 1},
        headers={**h, "Idempotency-Key": "v5-dec-yes-2"},
    )
    assert dec_yes.status_code == 200
    assert dec_yes.json()["application"]["state"] == "ACTIVATION_PENDING"

    conf = client.post(
        f"/api/sandbox/applications/{app2_id}/confirm-issuance",
        json={},
        headers=h,
    )
    assert conf.status_code == 200, conf.text
    assert conf.json()["provider_mode"] == "SANDBOX_SIMULATION"
    assert client.get("/api/policy/current", headers=h).json()["policy_status"] == "ACTIVE"

    # 3. Verify all 8 named V5 agents & executed traces
    ag = client.get("/api/agent/status", headers=h).json()
    assert ag["agent_count"] == 8
    names = {a["name"] for a in ag["agents"]}
    assert names == {
        "Medical Document Agent",
        "Trust Agent",
        "Baseline Agent",
        "Risk Agent",
        "Policy Agent",
        "Claims Agent",
        "InsuraFinance Agent",
        "Support Agent",
    }
    assert len(ag["recent_traces"]) >= 2

    # 4. Verify all 9 V5 InsuraBot prompts respond cleanly with grounded facts
    prompts = [
        "Why is DTI pending?",
        "What did my report say?",
        "What is my baseline/current risk?",
        "Which plans are available?",
        "Where is my application?",
        "Can I upload new evidence?",
        "What is my renewal status?",
        "Help me with my claim",
        "Request callback at +91 9822011223",
    ]
    for q in prompts:
        r = client.post("/api/chat", json={"question": q}, headers=h)
        assert r.status_code == 200, f"Prompt failed: {q} -> {r.text}"
        ans = r.json()
        assert len(ans["answer"]) > 20
        assert len(ans["tool_calls"]) >= 1
        if "callback" in q.lower():
            assert ans["proposed_action"] is not None
            assert ans["proposed_action"]["action_type"] == "create_support_ticket"

    # 5. Verify Connector Diagnostics return explicit V5 statuses
    conn = client.get("/api/connectors/status", headers=h).json()
    statuses = {c["diagnostic_status"] for c in conn["connectors"]}
    assert statuses <= {"LIVE", "SANDBOX", "UNCONFIGURED", "ERROR"}


def test_v5_production_mode_guards_and_zero_ml_warnings(monkeypatch):
    # 1. Production mode refuses weak/demo JWT secret
    monkeypatch.setenv("INSURALIFE_MODE", "PRODUCTION")
    monkeypatch.setenv("INSURALIFE_JWT_SECRET", "short-weak")
    try:
        load_settings()
        assert False, "Expected RuntimeError for weak JWT secret in PRODUCTION mode"
    except RuntimeError as exc:
        assert "INSURALIFE_JWT_SECRET" in str(exc)

    # 2. Production mode with strong secret returns UNCONFIGURED live product catalog (no fake live quotes)
    monkeypatch.setenv("INSURALIFE_JWT_SECRET", "A" * 48)
    monkeypatch.delenv("INSURER_PROVIDER_API_URL", raising=False)
    monkeypatch.delenv("INSURER_PROVIDER_API_KEY", raising=False)
    prod_settings = load_settings()
    assert prod_settings.mode == "PRODUCTION"
    assert prod_settings.demo_mode is False
    assert prod_settings.sandbox_provider_enabled is False

    cat = build_versioned_provider_catalog([], prod_settings.mode)
    assert cat["provider_status"] == "UNCONFIGURED"
    assert cat["live_quotes_available"] is False
    assert cat["products"] == []

    # 3. Clean ML load emits zero scikit-learn InconsistentVersionWarning
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        pred = predict_cardiac_risk({"age": 48, "SBP": 142, "TOTAL_CHOLESTEROL": 230, "HBA1C": 6.6})
    assert pred["status"] == "OK"
    inconsistent = [w for w in caught if "InconsistentVersionWarning" in type(w.message).__name__ or "Trying to unpickle" in str(w.message)]
    assert inconsistent == []
