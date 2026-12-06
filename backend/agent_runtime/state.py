"""Typed Pydantic V6 workflow schemas for medical evidence, provenance, and policy activation."""
from __future__ import annotations
from enum import Enum
from pydantic import BaseModel, Field


class SourceStatus(str, Enum):
    VERIFIED = "VERIFIED"          # authoritative issuer evidence checked
    UNVERIFIED = "UNVERIFIED"      # accessible check did not confirm
    UNAVAILABLE = "UNAVAILABLE"    # integration not available
    SUSPICIOUS = "SUSPICIOUS"      # anomaly requires investigation


class ProofLevel(str, Enum):
    EXTRACTED = "EXTRACTED"
    CLAIMED_ISSUER = "CLAIMED_ISSUER"
    AUTHENTICATED_ISSUER = "AUTHENTICATED_ISSUER"


class VerificationStatus(str, Enum):
    NOT_ATTEMPTED = "NOT_ATTEMPTED"
    IN_PROGRESS = "IN_PROGRESS"
    VERIFIED = "SOURCE_VERIFIED"
    UNAVAILABLE = "VERIFICATION_UNAVAILABLE"
    UNVERIFIED_AFTER_CHECKS = "UNVERIFIED_AFTER_CHECKS"
    CONTRADICTED = "SOURCE_CONTRADICTED"
    ERROR_RETRYABLE = "ERROR_RETRYABLE"


class IssuerIdentityEvidence(BaseModel):
    claimed_name: str | None = None
    domain: str | None = None
    evidence_kind: str = "UNIDENTIFIED"
    proof_level: ProofLevel = ProofLevel.EXTRACTED
    authenticated_identity: bool = False
    display_label: str = "Laboratory not identified"


class Evidence(BaseModel):
    document_id: str
    patient_profile_id: str
    extraction_confidence: float = Field(ge=0.0, le=1.0)
    claimed_issuer: str | None = None
    issuer_proof_level: ProofLevel = ProofLevel.EXTRACTED
    verification: VerificationStatus = VerificationStatus.IN_PROGRESS
    source_proof_ref: str | None = None


class AgentContext(BaseModel):
    workflow_id: str
    user_id: str
    consent_id: str | None = None
    idempotency_key: str


class Observation(BaseModel):
    test_name: str
    canonical_code: str = ""
    raw_value: str
    raw_unit: str | None = None
    normalized_value: float | None = None
    normalized_unit: str | None = None
    unit_ambiguous: bool = False
    abnormal_flag: str = "UNKNOWN"
    reference_range: str | None = None
    page: int = Field(ge=1)
    extraction_confidence: float = Field(ge=0.0, le=1.0)


class ParsedReport(BaseModel):
    document_id: str
    detected_issuer: str | None = None
    observations: list[Observation] = Field(default_factory=list)
    patient_binding_confirmed: bool = False
    patient_mismatch_detected: bool = False
    text_readable: bool = False
    injection_attempts_neutralized: int = 0
    raw_verification: dict = Field(default_factory=dict)


class VerificationResult(BaseModel):
    status: SourceStatus
    method: str                          # e.g. trusted signature, API, synthetic_ledger, or none
    evidence_ref: str | None = None      # never invent a source reference
    checked_at: str | None = None
    checks_attempted: list[dict] = Field(default_factory=list)


class WorkflowResult(BaseModel):
    document_id: str
    extraction_status: str
    authenticity: SourceStatus
    assessment_scope: str                # VERIFIED or PRELIMINARY / UNAVAILABLE
    risk_assessment_id: str | None = None
    next_action: str
    trace_id: str


class OfferConsentRecord(BaseModel):
    user_id: str
    offer_id: str
    offer_version: int
    consented_at: str
    explicit_consent_checked: bool = False

    def covers_exact_offer(self, offer_id: str, offer_version: int) -> bool:
        return (
            self.explicit_consent_checked
            and self.offer_id == offer_id
            and self.offer_version == offer_version
            and bool(self.consented_at)
        )


class ProviderReply(BaseModel):
    provider_name: str
    provider_status: str                 # ISSUED | PENDING | DECLINED | UNAVAILABLE
    policy_id: str | None = None
    signature_valid: bool = False
    is_sandbox_simulation: bool = False
    raw_payload: dict = Field(default_factory=dict)
    received_at: str = ""
