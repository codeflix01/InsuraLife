"""Mandatory V6 Policy Activation Security Invariant.

A fake local callback, model prediction, customer click, or unverified provider payload
may NEVER mark a policy ACTIVE. Both exact-offer customer consent AND a cryptographically
verified authoritative provider response with status ISSUED are strictly required.
"""
from __future__ import annotations
from datetime import datetime, timezone
from typing import Any, Protocol

from agent_runtime.state import OfferConsentRecord, ProviderReply


class OfferContract(Protocol):
    id: str
    version: int
    provider_reference: str
    is_current_and_from_authorized_provider: bool


class InsurerClientContract(Protocol):
    async def accept_offer(self, provider_reference: str, customer_consent: OfferConsentRecord) -> ProviderReply: ...


class PolicyActivationRepository(Protocol):
    async def record_provider_reply(self, offer_id: str, reply: ProviderReply) -> None: ...
    async def activate_from_authoritative_reply(self, offer_id: str, reply: ProviderReply) -> None: ...


async def activate_policy(
    offer: Any,
    customer_consent: OfferConsentRecord,
    insurer_client: InsurerClientContract,
    repository: PolicyActivationRepository,
) -> dict:
    """Enforce exact-offer customer consent + valid provider offer + signature-verified ISSUED reply."""
    if not customer_consent.covers_exact_offer(offer.id, offer.version):
        return {
            "status": "CUSTOMER_CONSENT_REQUIRED",
            "reason": "Explicit customer consent covering this exact offer ID and version is required.",
        }
    if not getattr(offer, "is_current_and_from_authorized_provider", False):
        return {
            "status": "OFFER_INVALID_OR_EXPIRED",
            "reason": "Offer is expired, superseded, or lacks authorized provider provenance.",
        }
    reply = await insurer_client.accept_offer(offer.provider_reference, customer_consent)
    if not reply.signature_valid or reply.provider_status != "ISSUED" or not reply.policy_id:
        await repository.record_provider_reply(offer.id, reply)
        return {
            "status": "AWAITING_PROVIDER_CONFIRMATION",
            "provider_status": reply.provider_status,
            "signature_valid": reply.signature_valid,
            "reason": "Provider has not returned a signature-verified ISSUED confirmation.",
        }
    await repository.activate_from_authoritative_reply(offer.id, reply)
    return {
        "status": "ACTIVE",
        "provider_policy_id": reply.policy_id,
        "is_sandbox_simulation": reply.is_sandbox_simulation,
        "activated_at": datetime.now(timezone.utc).isoformat(),
    }
