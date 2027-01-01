"""Tests for single-URL React SPA + FastAPI serving and Render deployment configuration."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
import yaml

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main  # noqa: E402


def test_render_yaml_and_dockerfile_configuration():
    dockerfile = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "FROM node:22-slim AS frontend-build" in dockerfile
    assert "FROM python:3.12-slim-bookworm AS runtime" in dockerfile
    assert "tesseract-ocr" in dockerfile
    assert "npm run build" in dockerfile
    assert "python -m ml.train" in dockerfile
    assert "${PORT:-10000}" in dockerfile
    assert "--timeout-keep-alive 65" in dockerfile

    render_cfg = yaml.safe_load((REPO_ROOT / "render.yaml").read_text(encoding="utf-8"))
    svc = render_cfg["services"][0]
    assert svc["type"] == "web"
    assert svc["runtime"] == "docker"
    assert svc["plan"] == "free"
    assert svc["healthCheckPath"] == "/api/health"
    env_map = {e["key"]: e for e in svc["envVars"]}
    assert env_map["INSURALIFE_JWT_SECRET"].get("generateValue") is True
    assert env_map["INSURALIFE_STATE_DIR"]["value"] == "/tmp/insuralife_demo_state"


def test_single_url_spa_and_api_routing():
    with TestClient(main.app) as client:
        # Health API still works
        h = client.get("/api/health")
        assert h.status_code == 200
        assert h.json()["ok"] is True

        # Unknown /api/* route MUST return 404 JSON (never HTML fallback!)
        missing_api = client.get("/api/nonexistent-endpoint-check")
        assert missing_api.status_code == 404
        assert "application/json" in missing_api.headers.get("content-type", "")

        # Root & SPA deep route work cleanly (serves HTML if frontend/dist is built)
        root_r = client.get("/")
        assert root_r.status_code == 200
        if (REPO_ROOT / "frontend" / "dist" / "index.html").is_file():
            assert "text/html" in root_r.headers.get("content-type", "")
            assert "<div id=\"root\">" in root_r.text
            deep_r = client.get("/dynamic-decisions")
            assert deep_r.status_code == 200
            assert "<div id=\"root\">" in deep_r.text


def test_health_readiness_checks_and_503_on_failure(monkeypatch):
    with TestClient(main.app) as client:
        res = client.get("/api/health")
        assert res.status_code == 200
        body = res.json()
        assert body["ok"] is True
        assert body["ready"] is True
        assert isinstance(body["uptime_seconds"], (int, float))
        checks = body["checks"]
        assert checks["database"] == "ok"
        assert checks["state_dir"] == "ok"
        assert checks["frontend_spa"] in {"ready", "not_built"}
        assert checks["ml_registry"] in {"ok", "unavailable"}
        assert checks["knowledge_base"] in {"lazy", "indexed"}

        def broken_connect():
            raise RuntimeError("simulated database outage")

        monkeypatch.setattr(main.DATABASE, "connect", broken_connect)
        fail_res = client.get("/api/health")
        assert fail_res.status_code == 503
        fail_body = fail_res.json()
        assert fail_body["ok"] is False
        assert fail_body["ready"] is False
        assert fail_body["checks"]["database"].startswith("error:")
        assert client.head("/api/health").status_code == 503


def test_concurrent_lazy_ml_retrieval_and_ocr_loaders():
    from agent_runtime.document_workflow import _lazy_inspect_document
    from ml.inference import predict_cardiac_risk
    from ml.registry import load_active_bundle
    from retrieval import retrieve

    def worker(idx: int):
        bundle, err = load_active_bundle()
        pred = predict_cardiac_risk({"age": 45 + idx, "SBP": 124, "TOTAL_CHOLESTEROL": 192})
        hits = retrieve("cashless claim waiting period", k=2)
        inspect_a = main._get_inspect_document()
        inspect_b = _lazy_inspect_document()
        policy_fn, claim_fn = main._get_policy_extractors()
        return {
            "has_bundle": bundle is not None and err is None,
            "pred_ok": pred.get("status") in {"OK", "INSUFFICIENT_EVIDENCE"} or pred.get("probability") is not None,
            "hit_count": len(hits),
            "same_inspect": inspect_a is inspect_b and callable(inspect_a),
            "extractors_ok": callable(policy_fn) and callable(claim_fn),
        }

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(worker, range(6)))

    assert len(results) == 6
    for row in results:
        assert row["has_bundle"] is True
        assert row["pred_ok"] is True
        assert row["hit_count"] >= 1
        assert row["same_inspect"] is True
        assert row["extractors_ok"] is True


def test_uptime_workflow_hardening():
    wf = yaml.safe_load((REPO_ROOT / ".github" / "workflows" / "insuralife-uptime.yml").read_text(encoding="utf-8"))
    # PyYAML parses bare `on:` as boolean True unless quoted
    triggers = wf.get("on") or wf.get(True)
    assert triggers and "schedule" in triggers and "workflow_dispatch" in triggers
    crons = [item["cron"] for item in triggers["schedule"]]
    assert "17 */2 1-16 1 *" in crons
    step_env = wf["jobs"]["check"]["steps"][0]["env"]
    assert step_env["BASE_URL"] == "https://insuralife-production.up.railway.app"
    assert step_env["BACKUP_URL"] == "https://insuralife-us.onrender.com"
    assert step_env["MONITOR_UNTIL_UTC"] >= "2027-01-15T00:00:00Z"
    timeout_min = int(wf["jobs"]["check"]["timeout-minutes"])
    assert timeout_min == 22
    script = wf["jobs"]["check"]["steps"][0]["run"]
    assert "check_health_with_backoff" in script
    assert "10 20 40 60 90" in script
    assert "--max-time 60" in script
    assert "-D /tmp/insuralife-health.headers" in script
    assert "verify_endpoint" in script
    assert 'd.get("ready") is True' in script
    assert 'c.get("database") == "ok"' in script
    # Enforce mathematical consistency: worst-case retries + backoff must stay inside job timeout-minutes
    worst_case_sec = (6 * 60 + sum([10, 20, 40, 60, 90])) + (4 * 60 + sum([10, 20, 40])) + 3 * (3 * 30 + sum([5, 10]))
    assert worst_case_sec < timeout_min * 60
