"""Common interface & signed webhook verification for InsuraLife external integrations."""
from __future__ import annotations
from datetime import datetime, timezone
from enum import Enum
import hashlib
import hmac
from pydantic import BaseModel


class ConnectorState(str, Enum):
    LIVE = "LIVE"
    SANDBOX = "SANDBOX"
    UNAVAILABLE = "UNAVAILABLE"
    FAILED = "FAILED"
    STALE = "STALE"


class IntegrationHealth(BaseModel):
    id: str
    name: str
    state: ConnectorState
    configured: bool
    endpoint: str | None = None
    official_docs: str = ""
    checked_at: str = ""
    required_env_vars: list[str] = []
    note: str = ""


def verify_webhook_hmac(payload_bytes: bytes, signature_hex: str, secret: str) -> bool:
    """Constant-time HMAC-SHA256 webhook signature verification."""
    if not secret or not signature_hex:
        return False
    expected = hmac.new(secret.encode("utf-8"), payload_bytes, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_hex.strip().lower())


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()
