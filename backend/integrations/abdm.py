"""ABDM / ABHA Health Information User (HIU) Consent Adapter (V6).

Follows the official ABDM Sandbox/Production HIE-CM v3 consent-request contract.
Requires approved ABDM Sandbox/Production client_id & client_secret; honestly reports
UNAVAILABLE when unconfigured and NEVER accesses records without patient ABHA consent.
"""
from __future__ import annotations
import os
import uuid
from integrations.base import ConnectorState, IntegrationHealth, utc_now


class ABDMHIUAdapter:
    SANDBOX_BASE = "https://dev.abdm.gov.in/api/hiecm/consent/v3"
    OFFICIAL_DOCS = "https://sandbox.abdm.gov.in/"

    def __init__(self):
        self.client_id = os.environ.get("ABDM_CLIENT_ID", "").strip()
        self.client_secret = os.environ.get("ABDM_CLIENT_SECRET", "").strip()
        self.base_url = os.environ.get("ABDM_BASE_URL", self.SANDBOX_BASE).strip().rstrip("/")
        self.env = os.environ.get("ABDM_ENV", "sandbox").strip().lower()

    @property
    def is_configured(self) -> bool:
        return bool(self.client_id and self.client_secret)

    def health(self) -> IntegrationHealth:
        state = (
            ConnectorState.LIVE if (self.is_configured and self.env == "production")
            else ConnectorState.SANDBOX if self.is_configured
            else ConnectorState.UNAVAILABLE
        )
        return IntegrationHealth(
            id="abdm_abha_hiu",
            name="ABDM / ABHA HIE-CM (HIU Consent Exchange)",
            state=state,
            configured=self.is_configured,
            endpoint=self.base_url if self.is_configured else None,
            official_docs=self.OFFICIAL_DOCS,
            checked_at=utc_now(),
            required_env_vars=["ABDM_CLIENT_ID", "ABDM_CLIENT_SECRET", "ABDM_ENV"],
            note=(
                f"Configured in {self.env.upper()} mode for explicit patient-consented FHIR DiagnosticReport exchange."
                if self.is_configured
                else "Requires NHA ABDM Sandbox/Production HIU onboarding & Milestone 3 approval. Never fetches records without patient consent."
            ),
        )

    def build_consent_request_payload(self, abha_address: str, hi_types: list[str] | None = None) -> dict:
        if not self.is_configured:
            return {
                "status": ConnectorState.UNAVAILABLE.value,
                "payload": None,
                "note": "ABDM HIU credentials are not configured.",
            }
        return {
            "status": "CONSENT_REQUEST_PREPARED",
            "endpoint": f"{self.base_url}/consent-requests/init",
            "payload": {
                "requestId": str(uuid.uuid4()),
                "timestamp": utc_now(),
                "consent": {
                    "purpose": {"text": "Insurance Health Baseline Verification", "code": "CAREMGT"},
                    "patient": {"id": abha_address},
                    "hiTypes": hi_types or ["DiagnosticReport", "DischargeSummary"],
                    "permission": {"accessMode": "VIEW"},
                },
            },
        }
