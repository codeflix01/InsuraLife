"""Tests for single-URL React SPA + FastAPI serving and Render deployment configuration."""
from __future__ import annotations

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
    assert "${PORT:-10000}" in dockerfile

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
