"""Regression coverage for HEAD checks on the public submission URL."""
from pathlib import Path
import sys

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main  # noqa: E402


def test_head_root_serves_same_metadata_without_body(tmp_path, monkeypatch):
    index = tmp_path / "index.html"
    index.write_text('<html><div id="root"></div></html>', encoding="utf-8")
    monkeypatch.setattr(main, "FRONTEND_DIST", tmp_path)
    with TestClient(main.app) as client:
        get = client.get("/")
        head = client.head("/")
        assert get.status_code == head.status_code == 200
        assert "text/html" in head.headers["content-type"]
        assert head.headers["content-length"] == get.headers["content-length"]
        assert head.content == b""
        assert '<div id="root">' in get.text


def test_head_health_and_unknown_api_get(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "FRONTEND_DIST", tmp_path)
    with TestClient(main.app) as client:
        health = client.get("/api/health")
        head = client.head("/api/health")
        assert health.status_code == head.status_code == 200
        assert health.json()["ok"] is True
        assert head.content == b""
        assert "application/json" in head.headers["content-type"]
        assert client.get("/api/nonexistent-endpoint-check").status_code == 404
