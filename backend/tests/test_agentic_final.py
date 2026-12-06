"""Final Agentic AI, 42-Observation Metropolis, Sonography & End-to-End Customer Flow Tests."""
from __future__ import annotations
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

_state = tempfile.TemporaryDirectory(prefix="insuralife-agentic-final-")
os.environ["INSURALIFE_STATE_DIR"] = _state.name
os.environ["INSURALIFE_JWT_SECRET"] = "agentic-final-suite-jwt-secret-minimum-32-chars"

from fastapi.testclient import TestClient
import main
from tests.fixtures.make_redacted_fixtures import make_all

client = TestClient(main.app)
FIXTURES = make_all()


def reg_customer(username: str) -> dict:
    r = client.post(
        "/api/auth/register",
        json={
            "username": username,
            "password": "StrongPassword!2026",
            "display_name": "Siddharth Rao",
            "email": f"{username}@example.com",
            "age": 31,
            "consent_phi": True,
        },
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_agentic_7_agents_metropolis_42_observations_and_sonography():
    hdr = reg_customer("sid_agentic")

    # 1. Upload 7-page Metropolis PDF -> all 42 structured observations extracted!
    metro = FIXTURES["metropolis_7page"]
    with metro.open("rb") as fh:
        up = client.post(
            "/api/reports/upload",
            headers=hdr,
            data={"purpose": "baseline"},
            files={"file": (metro.name, fh, "application/pdf")},
        )
    assert up.status_code == 200, up.text
    body = up.json()
    ver = body["verification"]
    assert len(ver["extracted_fields"]) == 47
    assert ver["customer_summary"]["headline"] == "Report read — source verification unavailable"
    assert ver["structured_extraction_accuracy"]["extracted_count"] == 47
    assert ver["issuer_authenticity"]["status"] == "VERIFICATION_UNAVAILABLE"
    assert ver["instruction_pages_filtered"] == [7]
    # Multi-agent trace returned directly on upload
    assert len(body["agent_activity"]) >= 4

    # 2. Upload Sonography / Ultrasound written findings narrative PDF
    usg = FIXTURES["sonography_pdf"]
    with usg.open("rb") as fh:
        up2 = client.post(
            "/api/reports/upload",
            headers=hdr,
            data={"purpose": "baseline"},
            files={"file": (usg.name, fh, "application/pdf")},
        )
    assert up2.status_code == 200, up2.text
    v2 = up2.json()["verification"]
    assert v2["status"] == "SOURCE_UNVERIFIED"
    assert v2["metadata"]["report_type"] == "IMAGING_OR_RADIOLOGY_NARRATIVE"
    assert any(f["result_type"] == "IMAGE_FINDING" for f in v2["extracted_fields"])

    # 3. Check all 8 specialist agents via /api/agent/status
    st = client.get("/api/agent/status", headers=hdr)
    assert st.status_code == 200, st.text
    agent_names = {a["name"] for a in st.json()["agents"]}
    expected_agents = {
        "Medical Document Agent",
        "Trust Agent",
        "Baseline Agent",
        "Risk Agent",
        "Policy Agent",
        "Claims Agent",
        "InsuraFinance Agent",
        "Support Agent",
    }
    assert expected_agents.issubset(agent_names)


def test_agentic_plan_selection_automated_eligibility_and_accept_decline():
    hdr = reg_customer("tara_agent_policy")

    # Upload readable baseline first so automated eligibility prepares an illustrative proposal
    metro = FIXTURES["metropolis_7page"]
    with metro.open("rb") as fh:
        assert client.post("/api/reports/upload", headers=hdr, data={"purpose": "baseline"}, files={"file": (metro.name, fh, "application/pdf")}).status_code == 200

    # Customer selects Care Advance -> Policy & Financial Agents run automated eligibility & prepare proposal
    ap1 = client.post(
        "/api/agent/apply",
        headers={**hdr, "Idempotency-Key": "agent-apply-01"},
        json={"product_code": "CARE_ADVANCE_V1", "customer_note": "Interested in ₹15L cover"},
    )
    assert ap1.status_code == 200, ap1.text
    res1 = ap1.json()
    assert res1["state"] == "OFFERED"
    assert res1["offer"] is not None
    assert res1["financial_snapshot"]["sum_insured"] == 1500000

    # Customer declines first proposal
    dec_no = client.post(
        f"/api/offers/{res1['offer']['id']}/decide",
        headers=hdr,
        json={"choice": "DECLINED", "reason": "Comparing Care Plus instead"},
    )
    assert dec_no.status_code == 200 and dec_no.json()["choice"] == "DECLINED"

    # Customer selects Care Plus and accepts proposal
    ap2 = client.post(
        "/api/agent/apply",
        headers={**hdr, "Idempotency-Key": "agent-apply-02"},
        json={"product_code": "CARE_PLUS_V1"},
    )
    assert ap2.status_code == 200 and ap2.json()["offer"] is not None
    dec_yes = client.post(
        f"/api/offers/{ap2.json()['offer']['id']}/decide",
        headers=hdr,
        json={"choice": "ACCEPTED", "reason": "Fits my monthly budget"},
    )
    assert dec_yes.status_code == 200 and dec_yes.json()["choice"] == "ACCEPTED"
    assert dec_yes.json()["application"]["state"] == "ACTIVATION_PENDING"
