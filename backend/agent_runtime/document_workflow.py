"""V6 Typed, Permissioned, Durable DocumentAgent Workflow.

Implements the exact V6 reference contract with concrete SQLite-backed adapters:
- AuthContext consent & tenant-ownership checks (server-side JWT only)
- Persisted idempotent workflow_runs + per-step workflow_steps (latency, tool, model version)
- Untrusted PDF prompt-injection sanitization
- Strict separation between VERIFIED baseline mutations and PRELIMINARY screening insights
"""
from __future__ import annotations
import json
import threading
import time
import uuid
from pathlib import Path
from typing import Protocol

from agent_runtime.context import AuthContext, AuthorityLevel
from agent_runtime.state import (
    AgentContext,
    Evidence,
    IssuerIdentityEvidence,
    Observation,
    ParsedReport,
    ProofLevel,
    SourceStatus,
    VerificationResult,
    VerificationStatus,
    WorkflowResult,
)
from agent_runtime.tools import sanitize_untrusted_document_text
from db import Database, now_iso
from engine import preliminary_screening_insight

_VERIFICATION_INIT_LOCK = threading.RLock()


def _lazy_inspect_document():
    with _VERIFICATION_INIT_LOCK:
        from verification import inspect_document
        return inspect_document


class Repo(Protocol):
    async def owns_document(self, *, user_id: str, tenant_id: str, document_id: str) -> bool: ...
    async def start_or_resume_run(self, *, document_id: str, key: str, user_id: str) -> str: ...
    async def save_extraction(self, *, trace_id: str, report: ParsedReport) -> None: ...
    async def save_verification(self, *, trace_id: str, result: VerificationResult) -> None: ...
    async def finish(self, *, trace_id: str, result: WorkflowResult) -> None: ...
    async def fail(self, *, trace_id: str, error_code: str) -> None: ...


class MedicalExtractor(Protocol):
    async def parse(self, document_id: str) -> ParsedReport: ...


class IssuerVerifier(Protocol):
    async def verify(self, report: ParsedReport) -> VerificationResult: ...


class RiskEngine(Protocol):
    async def assess(self, *, user_id: str, report: ParsedReport, verified: bool) -> str | None: ...


class SQLiteDocumentRepo:
    """Concrete SQLite persistence adapter for durable DocumentAgent workflow runs & steps."""

    def __init__(self, database: Database):
        self.db = database

    async def owns_document(self, *, user_id: str, tenant_id: str, document_id: str) -> bool:
        if tenant_id != f"tenant-{user_id}":
            return False
        with self.db.connect() as con:
            row = con.execute(
                "SELECT id FROM documents WHERE id=? AND user_id=?",
                (document_id, int(user_id)),
            ).fetchone()
        return row is not None

    async def start_or_resume_run(self, *, document_id: str, key: str, user_id: str) -> str:
        ts = now_iso()
        with self.db.connect() as con:
            existing = con.execute(
                "SELECT id FROM workflow_runs WHERE user_id=? AND workflow_type='DOCUMENT_AGENT' AND idempotency_key=?",
                (int(user_id), key),
            ).fetchone()
            if existing:
                return existing["id"]
            run_id = str(uuid.uuid4())
            con.execute(
                """
                INSERT INTO workflow_runs(
                    id, user_id, tenant_id, workflow_type, entity_id, idempotency_key,
                    state, authority_level, payload_json, created_at, updated_at
                ) VALUES (?,?,?,'DOCUMENT_AGENT',?,?,'STARTED',?,?,?,?)
                """,
                (
                    run_id, int(user_id), f"tenant-{user_id}", document_id, key,
                    AuthorityLevel.AUTO_INTERNAL.value, "{}", ts, ts,
                ),
            )
            return run_id

    def record_step(
        self,
        *,
        run_id: str,
        step_order: int,
        agent_role: str,
        tool_name: str,
        authority_level: AuthorityLevel,
        status: str,
        duration_ms: int,
        model_version: str = "",
        output: dict | None = None,
        error: str = "",
    ):
        with self.db.connect() as con:
            con.execute(
                """
                INSERT INTO workflow_steps(
                    id, run_id, step_order, agent_role, tool_name, authority_level,
                    status, attempts, duration_ms, model_version, output_json, error, created_at
                ) VALUES (?,?,?,?,?,?,?,1,?,?,?,?,?)
                """,
                (
                    str(uuid.uuid4()), run_id, step_order, agent_role, tool_name,
                    authority_level.value, status, duration_ms, model_version,
                    json.dumps(output or {}, default=str), error[:300], now_iso(),
                ),
            )

    async def save_extraction(self, *, trace_id: str, report: ParsedReport) -> None:
        ts = now_iso()
        with self.db.connect() as con:
            con.execute(
                "UPDATE workflow_runs SET state='EXTRACTED', extraction_status=?, updated_at=? WHERE id=?",
                ("EXTRACTED" if report.text_readable else "INSUFFICIENT_CONTENT", ts, trace_id),
            )
        self.record_step(
            run_id=trace_id,
            step_order=1,
            agent_role="Medical Document Agent",
            tool_name="extract_and_normalize_medical_document",
            authority_level=AuthorityLevel.AUTO_INTERNAL,
            status="COMPLETED" if report.text_readable else "INSUFFICIENT_CONTENT",
            duration_ms=0,
            model_version="document_engine_v6",
            output={
                "detected_issuer": report.detected_issuer,
                "observations_count": len(report.observations),
                "unit_ambiguous_count": sum(1 for o in report.observations if o.unit_ambiguous),
                "injection_attempts_neutralized": report.injection_attempts_neutralized,
            },
        )

    async def save_verification(self, *, trace_id: str, result: VerificationResult) -> None:
        ts = now_iso()
        with self.db.connect() as con:
            con.execute(
                "UPDATE workflow_runs SET state='PROVENANCE_CHECKED', authenticity_status=?, updated_at=? WHERE id=?",
                (result.status.value, ts, trace_id),
            )
        self.record_step(
            run_id=trace_id,
            step_order=2,
            agent_role="Provenance & Trust Agent",
            tool_name="verify_document_provenance",
            authority_level=AuthorityLevel.EXTERNAL_AUTHORITY_REQUIRED,
            status=result.status.value,
            duration_ms=0,
            model_version="dti_v6",
            output={
                "method": result.method,
                "evidence_ref": result.evidence_ref,
                "checks_attempted": result.checks_attempted,
            },
        )

    async def finish(self, *, trace_id: str, result: WorkflowResult) -> None:
        ts = now_iso()
        with self.db.connect() as con:
            con.execute(
                """
                UPDATE workflow_runs
                SET state='COMPLETED', extraction_status=?, authenticity_status=?,
                    assessment_scope=?, risk_assessment_id=?, next_action=?,
                    payload_json=?, updated_at=?
                WHERE id=?
                """,
                (
                    result.extraction_status,
                    result.authenticity.value,
                    result.assessment_scope,
                    result.risk_assessment_id or "",
                    result.next_action,
                    result.model_dump_json(),
                    ts,
                    trace_id,
                ),
            )
        self.record_step(
            run_id=trace_id,
            step_order=3,
            agent_role="Compliance & Quality Agent",
            tool_name="finalize_audited_workflow",
            authority_level=AuthorityLevel.AUTO_INTERNAL,
            status="COMPLETED",
            duration_ms=0,
            model_version="guardrails_v6",
            output={
                "assessment_scope": result.assessment_scope,
                "next_action": result.next_action,
            },
        )

    async def fail(self, *, trace_id: str, error_code: str) -> None:
        with self.db.connect() as con:
            con.execute(
                "UPDATE workflow_runs SET state='FAILED', error_code=?, updated_at=? WHERE id=?",
                (error_code, now_iso(), trace_id),
            )

    def list_runs(self, user_id: int | None = None, limit: int = 20) -> list[dict]:
        with self.db.connect() as con:
            if user_id is not None:
                runs = con.execute(
                    "SELECT * FROM workflow_runs WHERE user_id=? ORDER BY created_at DESC LIMIT ?",
                    (user_id, limit),
                ).fetchall()
            else:
                runs = con.execute(
                    "SELECT * FROM workflow_runs ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            out = []
            for r in runs:
                d = dict(r)
                d["payload"] = json.loads(d.pop("payload_json", "{}"))
                steps = con.execute(
                    "SELECT * FROM workflow_steps WHERE run_id=? ORDER BY step_order ASC, created_at ASC",
                    (r["id"],),
                ).fetchall()
                d["steps"] = [
                    {**dict(s), "output": json.loads(s["output_json"])}
                    for s in steps
                ]
                out.append(d)
        return out


class OpenWorldMedicalExtractor:
    """Concrete MedicalExtractor reading stored document bytes + neutralizing embedded prompt injections."""

    def __init__(self, database: Database):
        self.db = database

    async def parse(self, document_id: str) -> ParsedReport:
        with self.db.connect() as con:
            doc = con.execute("SELECT * FROM documents WHERE id=?", (document_id,)).fetchone()
            if not doc:
                raise FileNotFoundError(f"Document {document_id} not found")
            user = con.execute("SELECT patient_id, display_name FROM users WHERE id=?", (doc["user_id"],)).fetchone()

        fp = Path(doc["filepath"])
        if doc["verification"]:
            ver = json.loads(doc["verification"])
        elif fp.exists():
            inspect_fn = _lazy_inspect_document()
            ver = inspect_fn(
                fp.read_bytes(),
                doc["filename"],
                expected_patient=(user["patient_id"] if user else "DEMO-24") or "DEMO-24",
                expected_patient_name=(user["display_name"] if user else "") or "",
            )
        else:
            raise FileNotFoundError(f"Document file missing: {fp}")

        # Scan extracted strings for prompt-injection attempts (PDFs are ALWAYS untrusted data!)
        joined_text = " ".join(
            [str(ef.get("original_text", "")) for ef in (ver.get("extracted_fields") or [])]
            + [str(v) for v in (ver.get("fields") or {}).values()]
        )
        _, neutralized = sanitize_untrusted_document_text(joined_text)

        observations: list[Observation] = []
        for ef in ver.get("extracted_fields") or []:
            observations.append(
                Observation(
                    test_name=ef.get("canonical_name", "Unknown"),
                    canonical_code=ef.get("canonical_code", ""),
                    raw_value=str(ef.get("value", "")),
                    raw_unit=ef.get("source_unit") or None,
                    normalized_value=ef.get("normalized_value"),
                    normalized_unit=ef.get("normalized_unit") or None,
                    unit_ambiguous=(ef.get("abnormal_flag") == "UNIT_AMBIGUOUS"),
                    abnormal_flag=ef.get("abnormal_flag", "UNKNOWN"),
                    reference_range=ef.get("reference_interval") or None,
                    page=max(1, int(ef.get("page", 1))),
                    extraction_confidence=min(1.0, max(0.0, float(ef.get("extraction_confidence", 0.0)))),
                )
            )
        # Also represent verified synthetic canonical fixture fields cleanly as observations
        if not observations and ver.get("fields"):
            for k in ("HB", "HBA1C", "LDL", "SBP"):
                if k in ver["fields"]:
                    try:
                        nv = float(ver["fields"][k])
                    except (TypeError, ValueError):
                        nv = None
                    observations.append(
                        Observation(
                            test_name=k,
                            canonical_code=k,
                            raw_value=str(ver["fields"][k]),
                            normalized_value=nv,
                            page=1,
                            extraction_confidence=0.95,
                        )
                    )

        meta = ver.get("metadata") or {}
        is_verified_fixture = ver.get("status") == "SOURCE_VERIFIED"
        readable = (ver.get("status") != "INVALID_DOCUMENT") and (len(observations) > 0 or is_verified_fixture)
        patient_ok = is_verified_fixture or (
            bool(meta.get("patient_name_matched")) and not bool(meta.get("patient_mismatch_detected"))
        )

        return ParsedReport(
            document_id=document_id,
            detected_issuer=(ver.get("issuer") or {}).get("name") or meta.get("detected_issuer_name"),
            observations=observations,
            patient_binding_confirmed=patient_ok,
            patient_mismatch_detected=bool(meta.get("patient_mismatch_detected")),
            text_readable=readable,
            injection_attempts_neutralized=len(neutralized),
            raw_verification=ver,
        )


class ProvenanceIssuerVerifier:
    """Concrete IssuerVerifier evaluating cryptographic / configured external provenance honestly."""

    async def verify(self, report: ParsedReport) -> VerificationResult:
        ver = report.raw_verification or {}
        st = ver.get("status", "UNVERIFIABLE")
        ts = ver.get("checked_at") or now_iso()
        attempts = ver.get("verification_attempts") or []
        checks = [
            {
                "check": a.get("method"),
                "adapter": a.get("adapter"),
                "outcome": a.get("outcome"),
                "duration_ms": a.get("duration_ms", 0),
                "detail": a.get("detail", ""),
            }
            for a in attempts
        ] or [
            {"check": "configured_issuer_ledger_hmac", "outcome": "MATCHED" if st == "SOURCE_VERIFIED" else "NOT_MATCHED"},
        ]
        if st == "SOURCE_VERIFIED":
            return VerificationResult(
                status=SourceStatus.VERIFIED,
                method=ver.get("provenance_adapter", "synthetic_local_ledger"),
                evidence_ref=ver.get("evidence_ref") or ver.get("fields", {}).get("REPORT_ID"),
                checked_at=ts,
                checks_attempted=checks,
            )
        if st == "SUSPICIOUS":
            return VerificationResult(
                status=SourceStatus.SUSPICIOUS,
                method=ver.get("provenance_adapter", "integrity_and_ledger_mismatch"),
                evidence_ref=ver.get("evidence_ref"),
                checked_at=ts,
                checks_attempted=checks,
            )
        if st in {"SOURCE_UNVERIFIED", "CONTENT_RECOGNIZED_AUTHENTICITY_PENDING"}:
            return VerificationResult(
                status=SourceStatus.UNAVAILABLE,
                method=ver.get("provenance_adapter", "verification_unavailable"),
                evidence_ref=ver.get("evidence_ref"),
                checked_at=ts,
                checks_attempted=checks,
            )
        return VerificationResult(
            status=SourceStatus.UNVERIFIED,
            method="issuer_not_confirmed",
            evidence_ref=ver.get("evidence_ref"),
            checked_at=ts,
            checks_attempted=checks,
        )


class GuardedRiskEngine:
    """Concrete RiskEngine enforcing strict separation: verified=False NEVER mutates immutable verified baseline."""

    def __init__(self, database: Database):
        self.db = database

    async def assess(self, *, user_id: str, report: ParsedReport, verified: bool) -> str | None:
        if verified:
            with self.db.connect() as con:
                row = con.execute(
                    "SELECT id FROM risks WHERE user_id=? AND document_id=? ORDER BY created_at DESC LIMIT 1",
                    (int(user_id), report.document_id),
                ).fetchone()
            return row["id"] if row else None
        # Provisional preliminary screening ONLY — strictly never inserts into verified `risks` table!
        ver = report.raw_verification or {}
        provisional = preliminary_screening_insight(
            ver.get("extracted_fields") or [],
            metadata=ver.get("metadata") or {},
        )
        return f"provisional-{report.document_id[:8]}" if provisional else None


class DocumentAgent:
    """Typed, permissioned, idempotent V6 DocumentAgent matching the reference implementation contract."""

    def __init__(
        self,
        repo: Repo,
        extractor: MedicalExtractor,
        issuer: IssuerVerifier,
        risk: RiskEngine,
    ):
        self.repo = repo
        self.extractor = extractor
        self.issuer = issuer
        self.risk = risk

    async def run(self, auth: AuthContext, document_id: str, idempotency_key: str) -> WorkflowResult:
        if "medical:process" not in auth.consent_scopes:
            raise PermissionError("Medical processing consent is missing")
        if not await self.repo.owns_document(
            user_id=auth.user_id, tenant_id=auth.tenant_id, document_id=document_id
        ):
            raise PermissionError("Document does not belong to authenticated customer")

        trace_id = await self.repo.start_or_resume_run(
            document_id=document_id, key=idempotency_key, user_id=auth.user_id
        )
        try:
            parsed = await self.extractor.parse(document_id)
            await self.repo.save_extraction(trace_id=trace_id, report=parsed)

            if not parsed.text_readable or not parsed.observations:
                verdict = VerificationResult(status=SourceStatus.UNAVAILABLE, method="not_checked")
                result = WorkflowResult(
                    document_id=document_id,
                    extraction_status="INSUFFICIENT_CONTENT",
                    authenticity=verdict.status,
                    assessment_scope="UNAVAILABLE",
                    next_action="Upload a legible medical report",
                    trace_id=trace_id,
                )
                await self.repo.finish(trace_id=trace_id, result=result)
                return result

            verdict = await self.issuer.verify(parsed)
            await self.repo.save_verification(trace_id=trace_id, result=verdict)
            verified = (
                verdict.status is SourceStatus.VERIFIED
                and parsed.patient_binding_confirmed
                and bool(parsed.observations)
            )
            risk_id = await self.risk.assess(
                user_id=auth.user_id, report=parsed, verified=verified
            )
            next_action = (
                "Review updated verified health assessment"
                if verified
                else "Patient mismatch detected — verify patient ownership before baseline use"
                if parsed.patient_mismatch_detected
                else "Report read; independent issuer verification is currently unavailable"
            )
            result = WorkflowResult(
                document_id=document_id,
                extraction_status="EXTRACTED",
                authenticity=verdict.status,
                assessment_scope="VERIFIED" if verified else "PRELIMINARY",
                risk_assessment_id=risk_id,
                next_action=next_action,
                trace_id=trace_id,
            )
            await self.repo.finish(trace_id=trace_id, result=result)
            return result
        except Exception:
            await self.repo.fail(trace_id=trace_id, error_code="DOCUMENT_WORKFLOW_FAILED")
            raise


async def finish_document_workflow(
    ctx: AgentContext,
    evidence: Evidence,
    database: Database,
) -> dict:
    """V8 type-safe finalization boundary enforcing ownership + ProofLevel before baseline lock.

    NEVER silently promotes EXTRACTED or CLAIMED_ISSUER evidence into an immutable verified baseline.
    Only SOURCE_VERIFIED + AUTHENTICATED_ISSUER is eligible to lock/update the verified baseline.
    """
    with database.connect() as con:
        doc = con.execute(
            "SELECT id, user_id, verification FROM documents WHERE id=? AND user_id=?",
            (evidence.document_id, int(ctx.user_id)),
        ).fetchone()
        if not doc:
            raise PermissionError("Ownership check failed: document does not belong to authenticated user")
        if str(doc["user_id"]) != str(evidence.patient_profile_id):
            raise PermissionError("Patient profile ownership mismatch: cannot update primary baseline")

        database.append_audit(
            con,
            int(ctx.user_id),
            "V8_WORKFLOW_FINALIZED",
            {
                "workflow_id": ctx.workflow_id,
                "document_id": evidence.document_id,
                "issuer_proof_level": evidence.issuer_proof_level.value,
                "verification": evidence.verification.value,
                "idempotency_key": ctx.idempotency_key,
            },
        )
        ver = json.loads(doc["verification"])

    if (
        evidence.verification == VerificationStatus.VERIFIED
        and evidence.issuer_proof_level == ProofLevel.AUTHENTICATED_ISSUER
    ):
        return {
            "workflow_id": ctx.workflow_id,
            "outcome": "VERIFIED_BASELINE_ELIGIBLE",
            "baseline_locked": True,
            "source_proof_ref": evidence.source_proof_ref,
        }

    # Unverified or CLAIMED_ISSUER evidence -> strictly preliminary nonbinding insight only!
    provisional = preliminary_screening_insight(
        ver.get("extracted_fields") or [],
        metadata=ver.get("metadata") or {},
    )
    return {
        "workflow_id": ctx.workflow_id,
        "outcome": "PRELIMINARY_ONLY",
        "baseline_locked": False,
        "provisional_screening": provisional,
    }
