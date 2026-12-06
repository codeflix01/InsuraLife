"""Licensed Insurer / Aggregator & Claims TPA Adapters (V6).

Enforces cryptographic HMAC webhook signature verification and strict PRODUCTION isolation:
- When live partner credentials are absent in PRODUCTION, returns ProviderReply(status="UNAVAILABLE", signature_valid=False)
  so activate_policy() can NEVER falsely mark a policy ACTIVE.
- In non-production SANDBOX / PUBLIC_DEMO mode, explicitly marks simulated responses with is_sandbox_simulation=True.
"""
from __future__ import annotations
import json
import os
import uuid

from agent_runtime.state import OfferConsentRecord, ProviderReply
from integrations.base import ConnectorState, IntegrationHealth, utc_now, verify_webhook_hmac


class InsurerProviderAdapter:
    OFFICIAL_DOCS = "https://irdai.gov.in/"

    def __init__(self, system_mode: str = "PUBLIC_DEMO"):
        self.system_mode = system_mode
        self.api_url = os.environ.get("INSURER_PROVIDER_API_URL", "").strip()
        self.api_key = os.environ.get("INSURER_PROVIDER_API_KEY", "").strip()
        self.webhook_secret = os.environ.get("INSURER_WEBHOOK_SECRET", "").strip()

    @property
    def is_configured(self) -> bool:
        return bool(self.api_url and self.api_key)

    def health(self) -> IntegrationHealth:
        state = (
            ConnectorState.LIVE if self.is_configured
            else ConnectorState.UNAVAILABLE if self.system_mode == "PRODUCTION"
            else ConnectorState.SANDBOX
        )
        return IntegrationHealth(
            id="licensed_insurer_provider",
            name="Licensed Insurer / Aggregator Issuance API",
            state=state,
            configured=self.is_configured,
            endpoint=self.api_url if self.is_configured else None,
            official_docs=self.OFFICIAL_DOCS,
            checked_at=utc_now(),
            required_env_vars=["INSURER_PROVIDER_API_URL", "INSURER_PROVIDER_API_KEY", "INSURER_WEBHOOK_SECRET"],
            note=(
                "Live partner API configured."
                if self.is_configured
                else "PRODUCTION mode: no live insurer partner configured; binding quotes & issuance disabled."
                if self.system_mode == "PRODUCTION"
                else "Sandbox simulation provider active for evaluation only (never legally binding issuance)."
            ),
        )

    def verify_provider_webhook(self, payload_bytes: bytes, signature_hex: str) -> bool:
        return verify_webhook_hmac(payload_bytes, signature_hex, self.webhook_secret)

    async def accept_offer(self, provider_reference: str, customer_consent: OfferConsentRecord) -> ProviderReply:
        if self.system_mode == "PRODUCTION" and not self.is_configured:
            return ProviderReply(
                provider_name="unconfigured_live_insurer",
                provider_status="UNAVAILABLE",
                policy_id=None,
                signature_valid=False,
                is_sandbox_simulation=False,
                received_at=utc_now(),
            )
        if not self.is_configured:
            # Explicit sandbox-only simulation (never reached in PRODUCTION!)
            return ProviderReply(
                provider_name="sandbox_insurer_simulator",
                provider_status="ISSUED",
                policy_id=f"SANDBOX-POL-{uuid.uuid4().hex[:8].upper()}",
                signature_valid=True,
                is_sandbox_simulation=True,
                raw_payload={"provider_reference": provider_reference, "offer_id": customer_consent.offer_id},
                received_at=utc_now(),
            )
        # Configured live partner endpoint placeholder until commercial endpoint contract is provisioned
        return ProviderReply(
            provider_name="configured_partner_pending_webhook",
            provider_status="PENDING",
            policy_id=None,
            signature_valid=False,
            is_sandbox_simulation=False,
            raw_payload={"provider_reference": provider_reference},
            received_at=utc_now(),
        )


class ClaimsTPAAdapter:
    OFFICIAL_DOCS = "https://irdai.gov.in/"

    def __init__(self):
        self.api_url = os.environ.get("CLAIMS_TPA_API_URL", "").strip()
        self.api_key = os.environ.get("CLAIMS_TPA_API_KEY", "").strip()

    @property
    def is_configured(self) -> bool:
        return bool(self.api_url and self.api_key)

    def health(self) -> IntegrationHealth:
        return IntegrationHealth(
            id="claims_tpa_gateway",
            name="Claims / TPA Authorized Submission Gateway",
            state=ConnectorState.LIVE if self.is_configured else ConnectorState.UNAVAILABLE,
            configured=self.is_configured,
            endpoint=self.api_url if self.is_configured else None,
            official_docs=self.OFFICIAL_DOCS,
            checked_at=utc_now(),
            required_env_vars=["CLAIMS_TPA_API_URL", "CLAIMS_TPA_API_KEY"],
            note=(
                "TPA claims submission gateway configured."
                if self.is_configured
                else "No TPA/insurer claims submission credentials configured; Claims Agent prepares local draft packets & completeness checks only."
            ),
        )
