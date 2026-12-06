"""DigiLocker / API Setu Requester OAuth 2.0 + OIDC + PKCE Adapter (V6).

Implements the documented API Setu Requester authorization URL & PKCE challenge generator
when DIGILOCKER_CLIENT_ID and DIGILOCKER_REDIRECT_URI are configured. Honestly reports
UNAVAILABLE when partner credentials are absent — never fabricates issued documents.
"""
from __future__ import annotations
import base64
import hashlib
import os
import secrets
from urllib.parse import urlencode

from integrations.base import ConnectorState, IntegrationHealth, utc_now


class DigiLockerAdapter:
    OFFICIAL_AUTH_BASE = "https://digilocker.meripehchaan.gov.in/public/oauth2/1/authorize"
    OFFICIAL_DOCS = "https://apisetu.gov.in/"

    def __init__(self):
        self.client_id = os.environ.get("DIGILOCKER_CLIENT_ID", "").strip()
        self.client_secret = os.environ.get("DIGILOCKER_CLIENT_SECRET", "").strip()
        self.redirect_uri = os.environ.get("DIGILOCKER_REDIRECT_URI", "").strip()
        self.auth_url = os.environ.get("DIGILOCKER_AUTH_URL", self.OFFICIAL_AUTH_BASE).strip()

    @property
    def is_configured(self) -> bool:
        return bool(self.client_id and self.client_secret and self.redirect_uri)

    def health(self) -> IntegrationHealth:
        return IntegrationHealth(
            id="digilocker_api_setu",
            name="DigiLocker / API Setu Requester (OAuth2 + PKCE)",
            state=ConnectorState.LIVE if self.is_configured else ConnectorState.UNAVAILABLE,
            configured=self.is_configured,
            endpoint=self.auth_url if self.is_configured else None,
            official_docs=self.OFFICIAL_DOCS,
            checked_at=utc_now(),
            required_env_vars=["DIGILOCKER_CLIENT_ID", "DIGILOCKER_CLIENT_SECRET", "DIGILOCKER_REDIRECT_URI"],
            note=(
                "Configured for user-consented issuer-signed document retrieval."
                if self.is_configured
                else "Requires API Setu Requester partner onboarding & approved OAuth credentials. Not all private lab/policy docs exist in DigiLocker."
            ),
        )

    def build_pkce_authorize_request(self, state: str | None = None) -> dict:
        if not self.is_configured:
            return {
                "status": ConnectorState.UNAVAILABLE.value,
                "authorize_url": None,
                "note": "DigiLocker Requester credentials are not configured.",
            }
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        req_state = state or secrets.token_urlsafe(24)
        qs = urlencode(
            {
                "response_type": "code",
                "client_id": self.client_id,
                "redirect_uri": self.redirect_uri,
                "state": req_state,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            }
        )
        return {
            "status": "READY_FOR_USER_CONSENT_REDIRECT",
            "authorize_url": f"{self.auth_url}?{qs}",
            "state": req_state,
            "code_verifier_sha256": hashlib.sha256(verifier.encode()).hexdigest(),
        }
