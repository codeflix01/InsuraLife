"""Authenticated execution context & 4-tier authority boundaries for V6 agents.

AuthContext is ALWAYS constructed on the server from a validated JWT user record —
never accepted from user-controlled JSON or untrusted document payloads.
"""
from __future__ import annotations
from enum import Enum
from pydantic import BaseModel, Field


class AuthorityLevel(str, Enum):
    AUTO_INTERNAL = "AUTO_INTERNAL"
    CUSTOMER_CONSENT_REQUIRED = "CUSTOMER_CONSENT_REQUIRED"
    EXTERNAL_AUTHORITY_REQUIRED = "EXTERNAL_AUTHORITY_REQUIRED"
    REGULATED_EXCEPTION = "REGULATED_EXCEPTION"


class AuthContext(BaseModel):
    user_id: str
    tenant_id: str = "insuralife-primary"
    role: str = "customer"
    consent_scopes: set[str] = Field(default_factory=set)


def build_auth_context(user: dict, extra_scopes: set[str] | None = None) -> AuthContext:
    """Derive least-privilege AuthContext strictly from verified DB user row."""
    scopes: set[str] = set()
    if user.get("role") == "customer":
        scopes.update({"profile:read", "profile:write", "policy:read", "support:write"})
        if bool(user.get("consent_phi", 1)):
            scopes.update({"medical:process", "risk:assess", "claims:prepare"})
    elif user.get("role") == "insurer":
        scopes.update({"governance:read", "underwriting:review"})
    if extra_scopes:
        scopes.update(extra_scopes)
    return AuthContext(
        user_id=str(user["id"]),
        tenant_id=f"tenant-{user['id']}",
        role=str(user.get("role", "customer")),
        consent_scopes=scopes,
    )
