"""InsuraLife — Trust-First Dynamic Health Insurance Decision-Support Platform.

FastAPI application integrating:
- Auto-loaded .env config & production security enforcement (config.py)
- Safe incremental SQLite migrations & SHA-256 hash-chained audit log (db.py)
- Complete policy decision state machine with optimistic locking, idempotency,
  renewal-only rules, separate insurer authorization & customer accept/decline/appeals (policy_workflow.py)
- Document intelligence, file hygiene, unit normalization, RAS + DTI decomposition & investigator queue (verification.py)
- Reproducible UCI Heart Disease calibrated ML registry/inference/rollback + labeled teaching fallback (ml/, engine.py)
- InsuraAI hybrid RAG, persisted conversations, SSE streaming, prompt-injection guardrails & scoped customer tools (retrieval.py)
- Deterministic auditable workflow orchestrator (orchestrator.py)
- Financial comparison & out-of-pocket scenario calculator (finance.py)
- Lawful external connector freshness/status registry (connectors.py)

Synthetic demo boundary preserved: no live insurer authority, medical diagnosis,
actuarial premium quote, live NABL verification, or automated claim settlement.
"""
from __future__ import annotations
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
import hashlib
import json
import os
import re
import secrets
import threading
import time
import uuid

import jwt
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from agent_runtime import (
    BackgroundJobQueue,
    DocumentAgent,
    GuardedRiskEngine,
    OpenWorldMedicalExtractor,
    ProvenanceIssuerVerifier,
    SQLiteDocumentRepo,
    build_auth_context,
)
from agents import InsuraLifeAgentEngine
from baseline_eligibility import (
    build_provisional_snapshot,
    build_screening_score_explanation,
    compare_provisional_snapshots,
    evaluate_account_eligibility,
    evaluate_document_baseline_eligibility,
    find_duplicate_provisional_snapshot,
)
from claims_intelligence import evaluate_claim_precheck, generate_claim_precheck_pdf
from synthetic_demo_analysis import extract_synthetic_demo_report, is_explicitly_marked_synthetic_pdf
from config import BACKEND_ROOT, PROJECT_ROOT, load_settings
from connectors import get_connectors_status
from coverage_resolver import (
    check_policyholder_match,
    evaluate_imported_policy_status,
    resolve_customer_coverage,
)
from db import DEFAULT_DEMO_POLICY, Database, check_password, hash_password, now_iso
from engine import (
    DEMO_PRODUCTS,
    claim_triage,
    coverage_decision,
    evaluate_longitudinal_triggers,
    initial_recommendation,
    preliminary_screening_insight,
    risk_from_evidence,
)
from finance import (
    compare_policy_options,
    critical_event_renewal_explainer,
    project_future_health_budget,
    simulate_hospital_bill,
)
from india_rules_engine import (
    classify_health_gst,
    get_india_rules_summary,
    get_product_by_id,
    match_indian_insurer_products,
    refresh_insurer_product_sources,
    validate_official_insurer_url,
)
_BOOT_MONO = time.monotonic()
_DOC_LOAD_LOCK = threading.RLock()
_RAPID_OCR_WARMED = False
_INSPECT_DOCUMENT_FN = None
_EXTRACT_EXISTING_POLICY_FN = None
_EXTRACT_CLAIM_PACKET_FN = None


def _get_inspect_document():
    """Thread-safe lazy loader for document verification & offline OCR singletons."""
    global _INSPECT_DOCUMENT_FN, _RAPID_OCR_WARMED
    if _INSPECT_DOCUMENT_FN is not None and _RAPID_OCR_WARMED:
        return _INSPECT_DOCUMENT_FN
    with _DOC_LOAD_LOCK:
        if _INSPECT_DOCUMENT_FN is None:
            from verification import inspect_document as _inspect_fn

            _INSPECT_DOCUMENT_FN = _inspect_fn
        if not _RAPID_OCR_WARMED:
            try:
                import offline_forensics

                offline_forensics._get_rapid_ocr()
            except Exception:
                pass
            _RAPID_OCR_WARMED = True
    return _INSPECT_DOCUMENT_FN


def _get_policy_extractors():
    """Thread-safe lazy loader for policy/claim document extraction helpers."""
    global _EXTRACT_EXISTING_POLICY_FN, _EXTRACT_CLAIM_PACKET_FN
    if _EXTRACT_EXISTING_POLICY_FN is not None and _EXTRACT_CLAIM_PACKET_FN is not None:
        return _EXTRACT_EXISTING_POLICY_FN, _EXTRACT_CLAIM_PACKET_FN
    with _DOC_LOAD_LOCK:
        if _EXTRACT_EXISTING_POLICY_FN is None or _EXTRACT_CLAIM_PACKET_FN is None:
            from policy_document_extractor import (
                extract_claim_evidence_packet as _claim_fn,
                extract_existing_policy_document as _policy_fn,
            )

            _EXTRACT_EXISTING_POLICY_FN = _policy_fn
            _EXTRACT_CLAIM_PACKET_FN = _claim_fn
    return _EXTRACT_EXISTING_POLICY_FN, _EXTRACT_CLAIM_PACKET_FN


from ml.inference import predict_cardiac_risk
from ml.registry import get_registry, rollback_model
from orchestrator import WorkflowOrchestrator
from policy_providers import build_versioned_provider_catalog, get_provider_status
from policy_workflow import (
    create_review_application,
    customer_decide_offer,
    get_application,
    insurer_activate_policy,
    insurer_issue_offer,
    insurer_review_application,
    list_applications,
    resolve_appeal,
    submit_appeal,
)
from retrieval import answer, get_kb_meta, refresh_index

SETTINGS = load_settings()
DATABASE = Database(SETTINGS)
ORCHESTRATOR = WorkflowOrchestrator(DATABASE)
AGENT_ENGINE = InsuraLifeAgentEngine(DATABASE, ORCHESTRATOR)
DOC_REPO = SQLiteDocumentRepo(DATABASE)
DOCUMENT_AGENT = DocumentAgent(
    repo=DOC_REPO,
    extractor=OpenWorldMedicalExtractor(DATABASE),
    issuer=ProvenanceIssuerVerifier(),
    risk=GuardedRiskEngine(DATABASE),
)
JOB_QUEUE = BackgroundJobQueue(DATABASE)
STARTUP_JOB_RECOVERY = JOB_QUEUE.recover_orphaned_jobs()

# Keep compatibility aliases for tests or scripts inspecting module globals
ROOT = BACKEND_ROOT
STATE = SETTINGS.state_dir
FILES = SETTINGS.files_dir
DB = SETTINGS.db_path
JWT_SECRET = SETTINGS.jwt_secret
POLICY = DEFAULT_DEMO_POLICY

app = FastAPI(
    title="InsuraLife AI Decision-Support Platform",
    version="2.0.0",
    description="Evidence-grounded longitudinal health insurance decision-support platform (synthetic demo mode by default).",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(SETTINGS.cors_origins),
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
)

# Lightweight in-memory sliding-window rate limiter + security headers middleware
_RATE_BUCKETS: dict[str, deque[float]] = defaultdict(deque)


@app.middleware("http")
async def security_and_rate_limit(request: Request, call_next):
    fwd = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    client_ip = fwd or (request.client.host if request.client else "local")
    path_str = request.url.path
    if client_ip != "testclient" and path_str.startswith("/api/") and path_str != "/api/health":
        now_t = time.monotonic()
        bucket = _RATE_BUCKETS[client_ip]
        while bucket and (now_t - bucket[0]) > 60.0:
            bucket.popleft()
        if len(bucket) >= SETTINGS.rate_limit_per_min:
            return JSONResponse(status_code=429, content={"detail": "Rate limit exceeded; please retry shortly."})
        bucket.append(now_t)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response


security = HTTPBearer()


def now() -> str:
    return now_iso()


def audit(user: dict, action: str, details: dict):
    with DATABASE.connect() as con:
        DATABASE.append_audit(con, user["id"], action, details)


def user_from_token(creds: HTTPAuthorizationCredentials = Depends(security)) -> dict:
    try:
        data = jwt.decode(creds.credentials, SETTINGS.jwt_secret, algorithms=["HS256"])
        with DATABASE.connect() as con:
            row = con.execute("SELECT * FROM users WHERE id=?", (int(data["sub"]),)).fetchone()
        if row and row["role"] == data.get("role"):
            return dict(row)
    except (jwt.PyJWTError, ValueError, KeyError):
        pass
    raise HTTPException(401, "Invalid or expired session")


def customer(user: dict = Depends(user_from_token)) -> dict:
    if user["role"] != "customer":
        raise HTTPException(403, "Customer access required")
    return user


def insurer(user: dict = Depends(user_from_token)) -> dict:
    if user["role"] != "insurer":
        raise HTTPException(403, "Insurer governance access required")
    return user


# -------------------------- Friendly Validation Error Handler --------------------------

@app.exception_handler(RequestValidationError)
async def friendly_validation_exception_handler(request: Request, exc: RequestValidationError):
    """Convert raw Pydantic validation errors into clear, customer-friendly messages."""
    messages: list[str] = []
    for err in exc.errors():
        loc = [str(part) for part in err.get("loc", ()) if part not in {"body", "query", "path"}]
        field = loc[-1] if loc else "input"
        err_type = err.get("type", "")
        raw_msg = str(err.get("msg", "")).strip()
        if raw_msg.startswith("Value error, "):
            raw_msg = raw_msg[len("Value error, "):].strip()

        if field == "username" and err_type == "string_pattern_mismatch":
            msg = "Username can only contain letters, numbers, underscores, dots and hyphens."
        elif field == "username" and err_type in {"string_too_short", "string_too_long"}:
            msg = "Username must be between 3 and 40 characters."
        elif field == "password" and err_type == "string_too_short":
            msg = "Password must be at least 8 characters long."
        elif field == "display_name" and err_type == "string_too_short":
            msg = "Full name must be at least 2 characters long."
        elif field == "age" and err_type in {"greater_than_equal", "less_than_equal", "int_parsing"}:
            msg = "Age must be a number between 18 and 100."
        elif err_type == "string_pattern_mismatch":
            msg = f"Please enter a valid {field.replace('_', ' ')}."
        elif raw_msg:
            msg = raw_msg
        else:
            msg = f"Invalid value for {field.replace('_', ' ')}."

        if msg not in messages:
            messages.append(msg)

    return JSONResponse(
        status_code=422,
        content={"detail": " ".join(messages) if messages else "Please check your input and try again."},
    )


# -------------------------- Pydantic Request Schemas --------------------------

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
EMAIL_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$")


class LoginBody(BaseModel):
    username: str
    password: str

    @field_validator("username", mode="before")
    @classmethod
    def trim_login_username(cls, v):
        return v.strip() if isinstance(v, str) else v


class RegisterBody(BaseModel):
    username: str
    password: str
    display_name: str
    email: str = ""
    age: int = Field(default=30, ge=18, le=100)
    consent_phi: bool = False

    @field_validator("username", mode="before")
    @classmethod
    def validate_username(cls, v):
        if not isinstance(v, str):
            raise ValueError("Please enter a valid username.")
        cleaned = v.strip()
        if len(cleaned) < 3 or len(cleaned) > 40:
            raise ValueError("Username must be between 3 and 40 characters.")
        if not USERNAME_RE.fullmatch(cleaned):
            raise ValueError("Username can only contain letters, numbers, underscores, dots and hyphens.")
        return cleaned

    @field_validator("password", mode="before")
    @classmethod
    def validate_password(cls, v):
        if not isinstance(v, str) or len(v) < 8:
            raise ValueError("Password must be at least 8 characters long.")
        if len(v) > 128:
            raise ValueError("Password must be 128 characters or fewer.")
        return v

    @field_validator("display_name", mode="before")
    @classmethod
    def validate_display_name(cls, v):
        if not isinstance(v, str):
            raise ValueError("Please enter your full name.")
        cleaned = v.strip()
        if len(cleaned) < 2 or len(cleaned) > 80:
            raise ValueError("Full name must be between 2 and 80 characters.")
        return cleaned

    @field_validator("email", mode="before")
    @classmethod
    def validate_email(cls, v):
        if v is None:
            return ""
        if not isinstance(v, str):
            raise ValueError("Please enter a valid email address.")
        cleaned = v.strip()
        if not cleaned:
            return ""
        if len(cleaned) > 120 or not EMAIL_RE.fullmatch(cleaned):
            raise ValueError("Please enter a valid email address (for example, name@example.com).")
        return cleaned


class ConsentBody(BaseModel):
    consent_phi: bool


class PasswordResetReqBody(BaseModel):
    username: str


class ClaimBody(BaseModel):
    evidence_type: str | None = Field(default=None, pattern=r"^(document|claim_packet)$")
    document_id: str | None = None
    claim_packet_id: str | None = None
    amount: int = Field(gt=0, le=100000000)
    prior_utilized_sum_insured: int = Field(default=0, ge=0, le=100000000)


class ChatBody(BaseModel):
    question: str = Field(min_length=1, max_length=1200)
    conversation_id: str | None = None
    confirm_action: dict | None = None
    language: str | None = Field(default=None, pattern=r"^(en|hi|mr)$")


class ProfileUpdateBody(BaseModel):
    dob: str = Field(default="", max_length=20)
    pin_code: str = Field(default="", max_length=12)
    city: str = Field(default="", max_length=60)
    state: str = Field(default="", max_length=60)
    insurance_intent: str = Field(default="NEW_POLICY", pattern=r"^(NEW_POLICY|EXISTING_POLICYHOLDER|RENEWAL_REVIEW)$")
    sex: str = Field(default="", max_length=20)
    dependents_count: int = Field(default=0, ge=0, le=12)
    occupation: str = Field(default="", max_length=80)
    annual_budget: int = Field(default=0, ge=0, le=5000000)
    declared_conditions: list[str] = Field(default_factory=list)
    existing_insurer: str = Field(default="", max_length=100)
    existing_policy_number: str = Field(default="", max_length=80)
    existing_renewal_date: str = Field(default="", max_length=20)
    nominee_name: str = Field(default="", max_length=80)
    onboarding_step: int = Field(default=1, ge=1, le=5)
    onboarding_completed: bool = False
    baseline_categories: list[str] | None = None


class FieldCorrectionBody(BaseModel):
    field_code: str = Field(min_length=1, max_length=60)
    page: int = Field(default=1, ge=1, le=50)
    original_value: str = Field(max_length=120)
    corrected_value: str = Field(min_length=1, max_length=120)
    reason: str = Field(min_length=3, max_length=400)


class CreateConversationBody(BaseModel):
    title: str = Field(default="New InsuraAI Conversation", min_length=1, max_length=120)


class SupportBody(BaseModel):
    phone: str = Field(min_length=7, max_length=20)
    message: str = Field(min_length=4, max_length=500)
    category: str = Field(default="CALLBACK", max_length=40)
    priority: str = Field(default="NORMAL", max_length=20)


class SupportMessageBody(BaseModel):
    message: str = Field(min_length=1, max_length=800)


class SupportUpdateBody(BaseModel):
    status: str = Field(pattern=r"^(REQUESTED|IN_PROGRESS|ESCALATED|RESOLVED|CLOSED)$")
    assigned_to: str = Field(default="", max_length=80)
    note: str = Field(default="", max_length=500)


class AgentApplyBody(BaseModel):
    product_code: str = Field(min_length=2, max_length=60)
    customer_note: str = Field(default="", max_length=600)


class PolicyLinkRequestBody(BaseModel):
    insurer_name: str = Field(min_length=2, max_length=120)
    policy_number: str = Field(min_length=4, max_length=80)
    renewal_date: str = Field(default="", max_length=20)
    declared_sum_insured: int = Field(default=0, ge=0, le=50000000)


class DependentCreateBody(BaseModel):
    full_name: str = Field(min_length=2, max_length=100)
    relationship: str = Field(min_length=2, max_length=40)
    dob: str = Field(default="", max_length=20)
    consent_confirmed: bool = True


class AssignDependentBody(BaseModel):
    dependent_id: str = Field(min_length=4, max_length=80)


class RequestReviewBody(BaseModel):
    requested_product_code: str | None = None
    customer_note: str = Field(default="", max_length=600)


class UnderwritingReviewBody(BaseModel):
    decision: str
    reasons: list[str] = Field(min_length=1)
    notes: str = Field(default="", max_length=800)
    expected_version: int | None = None


class IssueOfferBody(BaseModel):
    product_code: str | None = None
    offered_annual_premium: int | None = Field(default=None, gt=0, le=5000000)
    effective_date: str | None = None
    expires_in_days: int = Field(default=14, ge=1, le=90)
    authorization_note: str = Field(default="", max_length=600)
    expected_version: int | None = None


class OfferDecisionBody(BaseModel):
    choice: str
    reason: str = Field(default="", max_length=600)
    expected_offer_version: int | None = None


class ActivatePolicyBody(BaseModel):
    expected_version: int | None = None


class AppealBody(BaseModel):
    reason: str = Field(min_length=5, max_length=800)
    supporting_document_id: str = Field(default="")


class AppealResolveBody(BaseModel):
    outcome: str
    resolution_note: str = Field(min_length=4, max_length=800)


class EvidenceReviewActionBody(BaseModel):
    action: str = Field(pattern=r"^(REQUEST_MORE_INFO|MARK_VERIFIED_BY_INVESTIGATOR|CONFIRM_INVALID)$")
    note: str = Field(min_length=3, max_length=800)
    evidence_request_text: str = Field(default="", max_length=500)


class MLPredictBody(BaseModel):
    features: dict


class MLRollbackBody(BaseModel):
    target_version: str | None = None


class FinanceSimulateBody(BaseModel):
    title: str = Field(default="Hospital Bill Scenario", max_length=120)
    bill_amount: int = Field(default=500000, ge=1000, le=50000000)
    sum_insured: int = Field(default=1000000, ge=100000, le=50000000)
    deductible: int = Field(default=0, ge=0, le=5000000)
    copay_pct: float = Field(default=0.0, ge=0.0, le=80.0)
    non_payable_items: int = Field(default=0, ge=0, le=5000000)
    room_rent_actual: int = Field(default=0, ge=0, le=200000)
    room_rent_limit: int = Field(default=0, ge=0, le=200000)
    sublimit_cap: int | None = Field(default=None, ge=0, le=50000000)
    remaining_sum_insured: int | None = Field(default=None, ge=0, le=50000000)
    restoration_available: bool = False
    waiting_period_active: bool = False
    policy_category: str = Field(default="INDIVIDUAL", pattern=r"^(INDIVIDUAL|FAMILY_FLOATER|SENIOR_CITIZEN_INDIVIDUAL|GROUP)$")
    as_of_date: str | None = None
    monthly_income: int | None = Field(default=None, ge=0, le=50000000)
    base_annual_premium: int = Field(default=15000, ge=0, le=5000000)
    medical_inflation_pct: float = Field(default=12.0, ge=0.0, le=30.0)
    premium_escalation_pct: float = Field(default=8.0, ge=0.0, le=30.0)
    save_scenario: bool = False


class SavePlanComparisonBody(BaseModel):
    product_id: str = Field(min_length=2, max_length=80)
    insurer: str = Field(min_length=2, max_length=120)
    product_name: str = Field(min_length=2, max_length=120)
    uin: str = Field(default="", max_length=60)
    status: str = Field(default="SAVED", pattern=r"^(SAVED|SHORTLISTED|DISMISSED)$")
    note: str = Field(default="", max_length=400)


class MemoryFactBody(BaseModel):
    fact_key: str = Field(min_length=2, max_length=60)
    fact_value: str = Field(min_length=1, max_length=300)
    consent_retained: bool = True


class VoiceCallSessionBody(BaseModel):
    mode: str = Field(default="IN_APP_VOICE", pattern=r"^(IN_APP_VOICE|DEMO_CALL_SIMULATION)$")
    language: str = Field(default="en", pattern=r"^(en|hi|mr)$")
    utterance: str = Field(min_length=1, max_length=1000)
    consent_recorded: bool = True
    confirm_escalation: bool = False
    phone: str = Field(default="", max_length=20)


# -------------------------- Health & Auth Routes --------------------------

@app.get("/api/health")
@app.head("/api/health", include_in_schema=False)
def health():
    checks: dict[str, str] = {}
    try:
        with DATABASE.connect() as con:
            con.execute("SELECT 1").fetchone()
            con.execute("SELECT COUNT(*) FROM users").fetchone()
        checks["database"] = "ok"
    except Exception as exc:
        checks["database"] = f"error: {type(exc).__name__}"

    probe_file = Path(SETTINGS.state_dir) / f".health_{os.getpid()}_{uuid.uuid4().hex}"
    try:
        if not Path(SETTINGS.state_dir).is_dir():
            Path(SETTINGS.state_dir).mkdir(parents=True, exist_ok=True)
        probe_file.write_bytes(b"1")
        checks["state_dir"] = "ok"
    except Exception as exc:
        checks["state_dir"] = f"error: {type(exc).__name__}"
    finally:
        try:
            probe_file.unlink(missing_ok=True)
        except OSError:
            pass

    checks["frontend_spa"] = "ready" if (FRONTEND_DIST / "index.html").is_file() else "not_built"
    reg = get_registry()
    kb = get_kb_meta(ensure_loaded=False)
    checks["ml_registry"] = "ok" if reg.get("available") else "unavailable"
    checks["knowledge_base"] = "indexed" if kb.get("indexed_at") else "lazy"

    ready = checks["database"] == "ok" and checks["state_dir"] == "ok"
    payload = {
        "ok": ready,
        "ready": ready,
        "system": "InsuraLife decision-support platform",
        "version": "5.0.0",
        "environment": SETTINGS.env,
        "mode": SETTINGS.mode,
        "demo_mode": SETTINGS.demo_mode,
        "sandbox_provider_enabled": SETTINGS.sandbox_provider_enabled,
        "uptime_seconds": round(max(0.0, time.monotonic() - _BOOT_MONO), 2),
        "ml_model_available": reg.get("available", False),
        "ml_active_version": reg.get("active_version"),
        "checks": checks,
        "note": "Synthetic/sandbox mode; not insurer-authorized or clinically approved." if SETTINGS.mode != "PRODUCTION" else "Production mode.",
    }
    if not ready:
        return JSONResponse(status_code=503, content=payload)
    return payload


@app.post("/api/login")
def login(body: LoginBody):
    with DATABASE.connect() as con:
        row = con.execute("SELECT * FROM users WHERE username=?", (body.username,)).fetchone()
    if not row or not check_password(body.password, row["passhash"]):
        raise HTTPException(401, "Wrong credentials")
    if not SETTINGS.demo_mode and row["is_demo"]:
        raise HTTPException(403, "Demo accounts are disabled in production mode")
    exp = datetime.now(timezone.utc) + timedelta(hours=SETTINGS.jwt_exp_hours)
    token = jwt.encode({"sub": str(row["id"]), "role": row["role"], "exp": exp}, SETTINGS.jwt_secret, algorithm="HS256")
    audit(dict(row), "USER_LOGIN", {"username": row["username"], "role": row["role"]})
    return {
        "token": token,
        "user": {
            "id": row["id"],
            "username": row["username"],
            "role": row["role"],
            "name": row["display_name"],
            "patient_id": row["patient_id"],
            "is_demo": bool(row["is_demo"]),
        },
    }


@app.post("/api/auth/register")
def register_customer(body: RegisterBody):
    ts = now()
    with DATABASE.connect() as con:
        existing = con.execute("SELECT 1 FROM users WHERE LOWER(username)=LOWER(?)", (body.username,)).fetchone()
        if existing:
            raise HTTPException(409, "That username is already taken. Please choose another username or sign in.")
        patient_id = "PAT-" + uuid.uuid4().hex[:8].upper()
        cur = con.execute(
            """
            INSERT INTO users(username, passhash, role, display_name, patient_id, email, age, is_demo, consent_phi, consent_updated_at, created_at)
            VALUES (?,?,?,?,?,?,?,0,?,?,?)
            """,
            (
                body.username,
                hash_password(body.password),
                "customer",
                body.display_name.strip(),
                patient_id,
                body.email.strip(),
                body.age,
                1 if body.consent_phi else 0,
                ts,
                ts,
            ),
        )
        uid = cur.lastrowid
        # V3 P2 FIX: NEVER auto-create a synthetic ACTIVE policy for real registered customers!
        # Initialize progressive onboarding profile in NO_POLICY state instead.
        DATABASE.get_or_init_profile(con, uid)
        DATABASE.append_audit(con, uid, "CUSTOMER_REGISTERED", {"username": body.username, "patient_id": patient_id, "initial_policy_status": "NO_POLICY"})
        row = con.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()

    exp = datetime.now(timezone.utc) + timedelta(hours=SETTINGS.jwt_exp_hours)
    token = jwt.encode({"sub": str(row["id"]), "role": row["role"], "exp": exp}, SETTINGS.jwt_secret, algorithm="HS256")
    return {
        "token": token,
        "user": {
            "id": row["id"],
            "username": row["username"],
            "role": row["role"],
            "name": row["display_name"],
            "patient_id": row["patient_id"],
            "is_demo": False,
        },
    }


@app.get("/api/auth/me")
def auth_me(user: dict = Depends(user_from_token)):
    return {
        "id": user["id"],
        "username": user["username"],
        "role": user["role"],
        "name": user["display_name"],
        "patient_id": user["patient_id"],
        "email": user.get("email", ""),
        "age": user.get("age", 24),
        "consent_phi": bool(user.get("consent_phi", 1)),
        "consent_updated_at": user.get("consent_updated_at", ""),
        "is_demo": bool(user.get("is_demo", 0)),
    }


@app.post("/api/auth/consent")
def update_consent(body: ConsentBody, user: dict = Depends(user_from_token)):
    ts = now()
    with DATABASE.connect() as con:
        con.execute("UPDATE users SET consent_phi=?, consent_updated_at=? WHERE id=?", (1 if body.consent_phi else 0, ts, user["id"]))
        DATABASE.append_audit(con, user["id"], "PHI_CONSENT_UPDATED", {"consent_phi": body.consent_phi})
    return {"ok": True, "consent_phi": body.consent_phi, "updated_at": ts}


@app.post("/api/auth/password-reset-request")
def request_password_reset(body: PasswordResetReqBody):
    with DATABASE.connect() as con:
        row = con.execute("SELECT id, username FROM users WHERE username=?", (body.username,)).fetchone()
        if row:
            raw_token = secrets.token_urlsafe(24)
            tok_hash = hashlib.sha256(raw_token.encode()).hexdigest()
            exp = (datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat()
            con.execute(
                "INSERT INTO password_reset_requests(id, user_id, token_hash, expires_at, used_at, created_at) VALUES(?,?,?,?,'',?)",
                (str(uuid.uuid4()), row["id"], tok_hash, exp, now()),
            )
            DATABASE.append_audit(con, row["id"], "PASSWORD_RESET_REQUESTED", {"username": row["username"]})
    return {
        "ok": True,
        "notice": "If the account exists, a password reset request was recorded. Email/SMS delivery requires a configured notification provider.",
    }


@app.get("/api/auth/export")
def export_my_data(user: dict = Depends(user_from_token)):
    """DPDP / privacy-oriented self-service JSON data export strictly scoped to the authenticated user."""
    dash = build_dashboard(user)
    with DATABASE.connect() as con:
        audits = [
            dict(r)
            for r in con.execute(
                "SELECT id, action, details, created_at, entry_hash FROM audit WHERE user_id=? ORDER BY created_at DESC LIMIT 200",
                (user["id"],),
            ).fetchall()
        ]
    audit(user, "USER_DATA_EXPORTED", {"record_counts": {"documents": len(dash["documents"]), "risks": len(dash["risk_history"])}})
    return {"exported_at": now(), "account": dash["patient"], "data": dash, "audit_events": audits}


# -------------------------- Dashboard & Policy Helpers --------------------------

def _resolve_target_uid(user: dict, customer_id: int | None = None) -> int:
    if user["role"] == "insurer":
        if customer_id:
            return customer_id
        with DATABASE.connect() as con:
            first = con.execute("SELECT id FROM users WHERE role='customer' ORDER BY id ASC LIMIT 1").fetchone()
            return int(first["id"]) if first else 1
    return int(user["id"])


def build_dashboard(user: dict, customer_id: int | None = None) -> dict:
    uid = _resolve_target_uid(user, customer_id)
    with DATABASE.connect() as con:
        u_row = con.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        profile = DATABASE.get_or_init_profile(con, uid)
        coverage_context = resolve_customer_coverage(DATABASE, con, uid)
        policy = coverage_context["effective_policy"]
        pol_versions = [
            {**dict(p), "exclusions": json.loads(p["exclusions_json"])}
            for p in con.execute("SELECT * FROM policies WHERE user_id=? ORDER BY version DESC", (uid,)).fetchall()
        ]
        docs = con.execute("SELECT * FROM documents WHERE user_id=? ORDER BY uploaded_at DESC", (uid,)).fetchall()
        corrections = [
            dict(r)
            for r in con.execute(
                "SELECT * FROM extracted_field_corrections WHERE user_id=? ORDER BY created_at DESC", (uid,)
            ).fetchall()
        ]
        risks = con.execute("SELECT * FROM risks WHERE user_id=? ORDER BY created_at ASC", (uid,)).fetchall()
        decisions = con.execute("SELECT * FROM decisions WHERE user_id=? ORDER BY created_at DESC", (uid,)).fetchall()
        claims = con.execute("SELECT * FROM claims WHERE user_id=? ORDER BY created_at DESC", (uid,)).fetchall()
        notifs = con.execute(
            "SELECT * FROM notifications WHERE user_id=? ORDER BY created_at DESC LIMIT 40", (user["id"],)
        ).fetchall()
        tickets = con.execute("SELECT * FROM support WHERE user_id=? ORDER BY created_at DESC", (uid,)).fetchall()
        appeals = con.execute("SELECT * FROM appeals WHERE user_id=? ORDER BY created_at DESC", (uid,)).fetchall()
        link_reqs = [
            dict(r)
            for r in con.execute(
                "SELECT * FROM policy_link_requests WHERE user_id=? ORDER BY created_at DESC", (uid,)
            ).fetchall()
        ]
        extracted_pols = [
            {**dict(r), "extracted": json.loads(r["extracted_json"])}
            for r in con.execute(
                "SELECT id, filename, sha256, extracted_json, verification_status, issuer_verification_note, created_at FROM extracted_policies WHERE user_id=? ORDER BY created_at DESC",
                (uid,),
            ).fetchall()
        ]
        dependents = [
            dict(r)
            for r in con.execute(
                "SELECT * FROM authorized_dependents WHERE user_id=? ORDER BY created_at DESC",
                (uid,),
            ).fetchall()
        ]
        prov_snaps = DATABASE.list_provisional_assessments(con, uid)
        claim_packets = [
            {**dict(r), "packet": json.loads(r["packet_json"])}
            for r in con.execute(
                "SELECT id, filename, sha256, claim_type, packet_status, coverage_status, documented_bill_total, packet_json, created_at FROM claim_packets WHERE user_id=? ORDER BY created_at DESC LIMIT 25",
                (uid,),
            ).fetchall()
        ]
        memory_facts = [
            dict(r)
            for r in con.execute(
                "SELECT id, fact_key, fact_value, source, consent_retained, updated_at FROM user_memory_facts WHERE user_id=? AND consent_retained=1 ORDER BY updated_at DESC",
                (uid,),
            ).fetchall()
        ]
        saved_plans = [
            dict(r)
            for r in con.execute(
                "SELECT id, product_id, insurer, product_name, uin, status, note, created_at FROM saved_plan_comparisons WHERE user_id=? ORDER BY created_at DESC LIMIT 25",
                (uid,),
            ).fetchall()
        ]
        voice_sessions = [
            {**dict(r), "transcript": json.loads(r["transcript_json"]), "actions": json.loads(r["actions_json"])}
            for r in con.execute(
                "SELECT id, mode, language, consent_recorded, transcript_json, summary, actions_json, support_ticket_id, created_at FROM voice_call_sessions WHERE user_id=? ORDER BY created_at DESC LIMIT 15",
                (uid,),
            ).fetchall()
        ]

    corr_by_doc: dict[str, list[dict]] = defaultdict(list)
    for c in corrections:
        corr_by_doc[c["document_id"]].append(c)

    pdocs = [
        {
            "id": d["id"],
            "name": d["filename"],
            "purpose": d["purpose"],
            "uploaded_at": d["uploaded_at"],
            "dependent_id": d["dependent_id"] if "dependent_id" in d.keys() else "",
            "verification": json.loads(d["verification"]),
            "corrections": corr_by_doc.get(d["id"], []),
        }
        for d in docs
    ]
    # Compute Baseline Readiness & Unified Eligibility across customer's reports (single source of truth!)
    READABLE_STATUSES = {"SOURCE_VERIFIED", "SOURCE_UNVERIFIED", "CONTENT_RECOGNIZED_AUTHENTICITY_PENDING"}
    own_docs = [d for d in pdocs if not d.get("dependent_id") and not d["verification"].get("metadata", {}).get("patient_mismatch_detected")]
    rs = []
    for idx, r in enumerate(risks):
        payload = json.loads(r["result"])
        rs.append(
            {
                "id": r["id"],
                "created_at": r["created_at"],
                "document_id": r["document_id"],
                "is_baseline": bool(r["is_baseline"]) or idx == 0,
                "model_version": r["model_version"] or payload.get("model_version", "teaching_rules_v1"),
                **payload,
            }
        )
    dec = [{"id": r["id"], "document_id": r["document_id"], "created_at": r["created_at"], **json.loads(r["decision"])} for r in decisions]
    cls = [
        {"id": r["id"], "amount": r["amount"], "created_at": r["created_at"], "document_id": r["document_id"], **json.loads(r["triage"])}
        for r in claims
    ]
    apps = list_applications(DATABASE, {"id": uid, "role": "customer"}, all_customers=False)
    active_offers = [o for a in apps for o in a.get("offers", []) if o["status"] == "ISSUED"]
    notif_list = [dict(n) for n in notifs]
    reg = get_registry()

    eligibility = evaluate_account_eligibility(
        own_docs=own_docs,
        verified_risks=rs,
        provisional_snapshots=prov_snaps,
        active_policy=policy,
        profile=profile,
    )
    required_cats = profile.get("baseline_categories") or ["HEMATOLOGY", "METABOLIC_GLYCEMIC", "LIPID_PROFILE", "RENAL_URINALYSIS"]
    covered_cats = eligibility["covered_categories"]
    has_verified_baseline = eligibility["issuer_authenticated"]
    has_content_baseline = any(d["verification"].get("status") in READABLE_STATUSES for d in own_docs)
    provisional_unlocked = eligibility["provisional_baseline_unlocked"]

    baseline_readiness = {
        "required_categories": required_cats,
        "covered_categories": covered_cats,
        "missing_categories": eligibility["missing_optional_categories"],
        "missing_optional_categories": eligibility["missing_optional_categories"],
        "categories_satisfied_count": eligibility["categories_satisfied_count"],
        "categories_total": eligibility["categories_total"],
        "content_extracted": has_content_baseline,
        "offline_checks_passed": eligibility["offline_checks_passed"],
        "provisional_baseline_unlocked": provisional_unlocked,
        "provenance_verified": has_verified_baseline,
        "issuer_authenticated": has_verified_baseline,
        "baseline_evidence_level": eligibility["baseline_evidence_level"],
        "headline": eligibility["baseline_status_headline"],
        "access_label": eligibility["baseline_access_label"],
        "status": (
            "VERIFIED_ISSUER_BASELINE"
            if has_verified_baseline
            else "PROVISIONAL_OFFLINE_BASELINE"
            if provisional_unlocked
            else "PRELIMINARY_READY_SOURCE_UNVERIFIED"
            if has_content_baseline
            else "NOT_ASSESSED"
        ),
        "note": eligibility["baseline_status_message"],
    }

    # Provisional baseline & longitudinal follow-up snapshots (persisted separately from authoritative `risks`)
    # Recompute comparison & advisory decision LIVE against the latest resolved policy (including customer-reported policies!)
    provisional_baseline = prov_snaps[0] if prov_snaps else None
    provisional_current = prov_snaps[-1] if prov_snaps else None
    provisional_comparison = None
    provisional_decision = None
    if provisional_baseline and provisional_current:
        if provisional_baseline.get("id") != provisional_current.get("id"):
            provisional_comparison = compare_provisional_snapshots(
                provisional_baseline, provisional_current, active_policy=policy
            )
            provisional_decision = provisional_comparison["provisional_decision"]
        else:
            b_sc = int(provisional_baseline.get("score", 0))
            if policy:
                provisional_decision = initial_recommendation(b_sc, policy)
                provisional_decision["is_provisional"] = True
                provisional_decision["binding_offer"] = False
                provisional_decision["material_change"] = False
                provisional_decision["recommendation_changed"] = False
                provisional_decision["existing_policy_unchanged"] = True
                provisional_decision["coverage_gap_explanation"] = (
                    f"Original provisional baseline established ({b_sc}/100). Your declared {policy.get('product_name')} "
                    f"(₹{int(policy.get('sum_insured', 0)):,}) remains unchanged; upload a follow-up report whenever your health changes to check whether a coverage update is needed."
                )
                provisional_decision["reason"] = provisional_decision["coverage_gap_explanation"]
            else:
                suggested = 2000000 if b_sc >= 60 else 1500000 if b_sc >= 35 else 1000000
                provisional_decision = {
                    **(provisional_current.get("decision") or {}),
                    "status": "PROVISIONAL_BASELINE_READY",
                    "score": b_sc,
                    "current_coverage": 0,
                    "suggested_coverage": suggested,
                    "material_change": False,
                    "recommendation_changed": False,
                    "existing_policy_unchanged": True,
                    "binding_offer": False,
                    "is_provisional": True,
                    "coverage_gap_explanation": (
                        f"Original provisional baseline established ({b_sc}/100). Compare official Indian plans around ₹{suggested:,} cover in Dynamic Decisions or InsuraFinance."
                    ),
                }
                provisional_decision["reason"] = provisional_decision.get("reason") or provisional_decision["coverage_gap_explanation"]
    provisional_risk = None
    if provisional_current:
        obs_cnt = len(provisional_current.get("observations") or [])
        provisional_risk = {
            **(provisional_current.get("result") or {}),
            "score": provisional_current["score"],
            "band": provisional_current["band"],
            "document_id": provisional_current["document_id"],
            "document_name": provisional_current["document_name"],
            "evidence_level": provisional_current["evidence_level"],
            "created_at": provisional_current["created_at"],
            "observations_reviewed": obs_cnt,
            "score_explanation": build_screening_score_explanation(
                int(provisional_current["score"]), str(provisional_current["band"]), obs_cnt
            ),
            "is_provisional": True,
        }
    else:
        latest_unverified_doc = next(
            (
                d for d in own_docs
                if d["verification"].get("status") in {"SOURCE_UNVERIFIED", "CONTENT_RECOGNIZED_AUTHENTICITY_PENDING"}
                and (d["verification"].get("extracted_fields") or [])
                and (d["verification"].get("verification_axes") or {}).get("baseline_eligibility", "PROVISIONAL_ONLY") != "BLOCKED"
            ),
            None,
        )
        if latest_unverified_doc:
            provisional_risk = preliminary_screening_insight(
                latest_unverified_doc["verification"].get("extracted_fields") or [],
                metadata=latest_unverified_doc["verification"].get("metadata") or {},
                age=(u_row["age"] if u_row and u_row["age"] else 30),
            )
            if provisional_risk:
                provisional_risk["document_id"] = latest_unverified_doc["id"]
                provisional_risk["document_name"] = latest_unverified_doc["name"]

    # Honest, accurate account lifecycle stage (never permanently "pending"!)
    cov_status = coverage_context["coverage_status"]
    latest_app_state = apps[0]["state"] if apps else None
    if cov_status == "INSURER_VERIFIED_ACTIVE":
        lifecycle_stage = {"code": "POLICY_ACTIVE", "label": "Policy active"}
    elif cov_status == "CUSTOMER_REPORTED_ACTIVE":
        lifecycle_stage = {
            "code": "CUSTOMER_REPORTED_ACTIVE",
            "label": "Sample test policy active" if coverage_context.get("is_sample_test_document") else "Coverage active (customer reported)",
        }
    elif cov_status == "EXPIRED":
        lifecycle_stage = {"code": "POLICY_EXPIRED", "label": "Policy expired"}
    elif cov_status == "NEEDS_REVIEW":
        lifecycle_stage = {"code": "POLICY_NEEDS_REVIEW", "label": "Imported policy needs review"}
    elif active_offers:
        lifecycle_stage = {"code": "OFFER_READY", "label": "Offer ready"}
    elif latest_app_state == "ACTIVATION_PENDING":
        lifecycle_stage = {"code": "ACTIVATION_PENDING", "label": "Activation pending"}
    elif apps:
        lifecycle_stage = {"code": "APPLICATION_SUBMITTED", "label": "Application submitted"}
    elif has_verified_baseline:
        lifecycle_stage = {"code": "BASELINE_CONFIRMED", "label": "Verified baseline locked"}
    elif provisional_unlocked:
        lifecycle_stage = {"code": "PROVISIONAL_BASELINE_UNLOCKED", "label": "Provisional baseline unlocked"}
    elif has_content_baseline:
        lifecycle_stage = {"code": "PRELIMINARY_READY_SOURCE_UNVERIFIED", "label": "Preliminary screening ready (source unverified)"}
    elif pdocs:
        lifecycle_stage = {"code": "REPORT_ANALYZED", "label": "Report uploaded"}
    elif not profile.get("onboarding_completed"):
        lifecycle_stage = {"code": "PROFILE_INCOMPLETE", "label": "Profile incomplete"}
    else:
        lifecycle_stage = {"code": "READY_FOR_BASELINE", "label": "Ready for baseline upload"}

    # Surface latest blocked/ineligible follow-up event so Dynamic Decisions explains visibly why it did not change score
    latest_ineligible_event = None
    for d in pdocs:
        if d.get("purpose") == "event":
            ev_check = evaluate_document_baseline_eligibility(d.get("verification") or {}, dependent_authorized=bool(d.get("dependent_id")))
            if not ev_check["eligible"]:
                latest_ineligible_event = {
                    "document_id": d["id"],
                    "document_name": d["name"],
                    "uploaded_at": d["uploaded_at"],
                    "blocking_reasons": ev_check["blocking_reasons"],
                    "status": (d.get("verification") or {}).get("status") or "BLOCKED",
                }
            break

    enriched_prov_history = [
        {
            **ps,
            "is_synthetic_demo": bool(ps.get("evidence_level") == "SYNTHETIC_DEMO_EVENT" or (ps.get("result") or {}).get("is_synthetic_demo")),
            "report_date": (ps.get("result") or {}).get("report_date") or str(ps.get("created_at") or "")[:10],
        }
        for ps in prov_snaps
    ]
    if provisional_current:
        provisional_current = enriched_prov_history[-1]
    if provisional_baseline:
        provisional_baseline = enriched_prov_history[0]
    if provisional_risk and provisional_current:
        provisional_risk["is_synthetic_demo"] = bool(provisional_current.get("is_synthetic_demo"))
        provisional_risk["report_date"] = provisional_current.get("report_date") or ""

    return {
        "patient": {
            "id": u_row["patient_id"] if u_row else "DEMO-24",
            "user_id": uid,
            "name": u_row["display_name"] if u_row else "Customer",
            "age": u_row["age"] if u_row and u_row["age"] else 24,
            "email": u_row["email"] if u_row else "",
            "consent_phi": bool(u_row["consent_phi"]) if u_row else True,
            "is_demo": bool(u_row["is_demo"]) if u_row else False,
        },
        "profile": profile,
        "dependents": dependents,
        "eligibility": eligibility,
        "lifecycle_stage": lifecycle_stage,
        "coverage_status": cov_status,
        "coverage_context": coverage_context,
        "policy_status": "ACTIVE" if cov_status == "INSURER_VERIFIED_ACTIVE" else cov_status,
        "policy": policy,
        "policy_versions": pol_versions,
        "policy_link_requests": link_reqs,
        "extracted_policies": extracted_pols,
        "documents": pdocs,
        "baseline_readiness": baseline_readiness,
        "risk_history": rs,
        "original_baseline": rs[0] if rs else None,
        "current_risk": rs[-1] if rs else None,
        "provisional_baseline": provisional_baseline,
        "provisional_current": provisional_current,
        "provisional_history": enriched_prov_history,
        "provisional_comparison": provisional_comparison,
        "provisional_decision": provisional_decision,
        "provisional_risk": provisional_risk,
        "latest_ineligible_event": latest_ineligible_event,
        "risk_assessment_status": (
            "ASSESSED" if rs
            else "PROVISIONAL_UNLOCKED" if provisional_unlocked
            else "PROVISIONAL_ONLY" if provisional_risk
            else "NOT_ASSESSED"
        ),
        "longitudinal_trigger": evaluate_longitudinal_triggers(rs if len(rs) >= 2 else prov_snaps),
        "decisions": dec,
        "latest_decision": dec[0] if dec else None,
        "applications": apps,
        "active_offers": active_offers,
        "appeals": [dict(a) for a in appeals],
        "claims": cls,
        "claim_packets": claim_packets,
        "memory_facts": memory_facts,
        "saved_plans": saved_plans,
        "voice_sessions": voice_sessions,
        "support_tickets": [dict(t) for t in tickets],
        "notifications": notif_list,
        "unread_notifications": sum(1 for n in notif_list if n["delivery_status"] != "READ"),
        "ml_registry_summary": {
            "available": reg.get("available", False),
            "active_version": reg.get("active_version"),
        },
        "system_mode": SETTINGS.mode,
        "sandbox_provider_enabled": SETTINGS.sandbox_provider_enabled,
        "demo_mode": SETTINGS.demo_mode,
        "notice": "Educational simulation only. Lab, hospital, prices and teaching health risk scores are synthetic.",
    }


@app.get("/api/products")
def products(user: dict = Depends(user_from_token)):
    with DATABASE.connect() as con:
        rows = [dict(r) for r in con.execute("SELECT * FROM policy_terms ORDER BY sum_insured ASC").fetchall()]
    for r in rows:
        r["exclusions"] = json.loads(r.pop("exclusions_json", "[]"))
    provider_catalog = build_versioned_provider_catalog(rows, SETTINGS.mode)
    return {
        "products": DEMO_PRODUCTS,
        "versioned_catalog": rows,
        "provider_catalog": provider_catalog,
        "note": provider_catalog["disclosure"],
    }


@app.get("/api/dashboard")
def dashboard(customer_id: int | None = None, user: dict = Depends(user_from_token)):
    if customer_id is not None and user["role"] != "insurer" and customer_id != user["id"]:
        raise HTTPException(403, "Cannot view another customer's dashboard")
    return build_dashboard(user, customer_id=customer_id)


# -------------------------- Policy & Financial Comparison Routes --------------------------

@app.get("/api/policy/current")
def get_current_policy(user: dict = Depends(user_from_token)):
    uid = _resolve_target_uid(user)
    with DATABASE.connect() as con:
        cov = resolve_customer_coverage(DATABASE, con, uid)
    cov_status = cov["coverage_status"]
    return {
        "policy_status": "ACTIVE" if cov_status == "INSURER_VERIFIED_ACTIVE" else cov_status,
        "coverage_status": cov_status,
        "coverage_context": cov,
        "policy": cov["effective_policy"],
        "latest_policy_record": cov["latest_policy_record"],
        "demo_mode": SETTINGS.demo_mode,
    }


class ConfirmImportedPolicyBody(BaseModel):
    extracted_policy_id: str = Field(default="", max_length=80)
    insurer_name: str = Field(default="", max_length=140)
    plan_name: str = Field(default="", max_length=140)
    policy_number: str = Field(default="", max_length=80)
    uin: str = Field(default="", max_length=40)
    policyholder_name: str = Field(default="", max_length=120)
    insured_members: list[dict] = Field(default_factory=list)
    sum_insured: int = Field(default=0, ge=0, le=100000000)
    annual_premium: int = Field(default=0, ge=0, le=50000000)
    payment_frequency: str = Field(default="", max_length=40)
    deductible: int = Field(default=0, ge=0, le=50000000)
    copay_pct: int = Field(default=0, ge=0, le=80)
    starts_on: str = Field(default="", max_length=20)
    ends_on: str = Field(default="", max_length=20)
    waiting_period_months: int | None = Field(default=None, ge=0, le=120)
    waiting_periods: dict = Field(default_factory=dict)
    exclusions: list[str] = Field(default_factory=list)
    nominee_name: str = Field(default="", max_length=120)
    nominee_relationship: str = Field(default="", max_length=80)
    is_sample_test_document: bool = False
    customer_confirmed: bool = False


@app.post("/api/policy/confirm-import")
def confirm_imported_policy(body: ConfirmImportedPolicyBody, user: dict = Depends(customer)):
    """Save customer-reviewed & explicitly confirmed existing policy details and connect them
    to InsuraLife's shared coverage resolver (`CUSTOMER_REPORTED_ACTIVE` / `EXPIRED` / `NEEDS_REVIEW`).

    Preserves independent insurer-authentication status (`issuer_authenticated=False`) and
    visibly preserves `is_sample_test_document` whenever a fictional/sample PDF was uploaded.
    """
    if not body.customer_confirmed:
        raise HTTPException(400, "Please review and explicitly confirm the extracted policy details before connecting coverage.")

    is_sample = bool(body.is_sample_test_document)
    with DATABASE.connect() as con:
        if body.extracted_policy_id.strip():
            ep_row = con.execute(
                "SELECT id, user_id, extracted_json FROM extracted_policies WHERE id=?",
                (body.extracted_policy_id.strip(),),
            ).fetchone()
            if not ep_row:
                raise HTTPException(404, "Extracted policy record not found")
            if int(ep_row["user_id"]) != int(user["id"]):
                raise HTTPException(403, "Cannot confirm another customer's policy document")
            ep_data = json.loads(ep_row["extracted_json"] or "{}")
            is_sample = is_sample or bool(ep_data.get("is_sample_test_document"))

        holder_name = body.policyholder_name.strip()
        match_status, mismatch_detected = check_policyholder_match(holder_name, user.get("display_name") or "")

        cov_status, status_note = evaluate_imported_policy_status(
            insurer_name=body.insurer_name.strip(),
            sum_insured=body.sum_insured,
            starts_on=body.starts_on.strip(),
            ends_on=body.ends_on.strip(),
            policyholder_mismatch=mismatch_detected,
            customer_confirmed=True,
        )
        issuer_ver_status = (
            "TEST_SAMPLE_NOT_ISSUER_AUTHENTICATED"
            if is_sample
            else "UNVERIFIED_CUSTOMER_REPORTED"
        )
        pid = str(uuid.uuid4())
        ts = now()
        con.execute(
            """
            INSERT INTO customer_imported_policies(
                id, user_id, extracted_policy_id, insurer_name, plan_name, policy_number, uin,
                policyholder_name, insured_members_json, sum_insured, annual_premium, payment_frequency,
                deductible, copay_pct, starts_on, ends_on, waiting_period_months, waiting_periods_json,
                exclusions_json, nominee_name, nominee_relationship, coverage_status,
                issuer_verification_status, policyholder_match_status, is_sample_test_document,
                customer_confirmed, confirmed_at, created_at, updated_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                pid,
                user["id"],
                body.extracted_policy_id.strip(),
                body.insurer_name.strip(),
                body.plan_name.strip(),
                body.policy_number.strip(),
                body.uin.strip().upper(),
                holder_name,
                json.dumps(body.insured_members),
                int(body.sum_insured),
                int(body.annual_premium),
                body.payment_frequency.strip(),
                int(body.deductible),
                int(body.copay_pct),
                body.starts_on.strip(),
                body.ends_on.strip(),
                body.waiting_period_months,
                json.dumps(body.waiting_periods),
                json.dumps(body.exclusions[:8]),
                body.nominee_name.strip(),
                body.nominee_relationship.strip(),
                cov_status,
                issuer_ver_status,
                match_status,
                1 if is_sample else 0,
                1,
                ts,
                ts,
                ts,
            ),
        )
        DATABASE.append_audit(
            con,
            user["id"],
            "CUSTOMER_POLICY_IMPORT_CONFIRMED",
            {
                "imported_policy_id": pid,
                "insurer_name": body.insurer_name.strip(),
                "plan_name": body.plan_name.strip(),
                "sum_insured": int(body.sum_insured),
                "coverage_status": cov_status,
                "issuer_verification_status": issuer_ver_status,
                "policyholder_match_status": match_status,
                "is_sample_test_document": is_sample,
            },
        )
        resolved = resolve_customer_coverage(DATABASE, con, user["id"])

    return {
        "ok": True,
        "imported_policy_id": pid,
        "coverage_status": resolved["coverage_status"],
        "policy_status": "ACTIVE" if resolved["coverage_status"] == "INSURER_VERIFIED_ACTIVE" else resolved["coverage_status"],
        "coverage_context": resolved,
        "policy": resolved["effective_policy"],
        "latest_policy_record": resolved["latest_policy_record"],
        "notice": status_note,
    }


@app.post("/api/policy/link-request")
def create_policy_link_request(body: PolicyLinkRequestBody, user: dict = Depends(customer)):
    """Record a customer's existing policy link request in PENDING_PROVIDER_VERIFICATION state.
    NEVER blindly marks an unverified typed policy number as ACTIVE.
    """
    ts = now()
    rid = str(uuid.uuid4())
    note = (
        "Submitted for external insurer verification. Policy remains unverified until an authorized "
        "insurer API or official policy document confirms active status."
    )
    with DATABASE.connect() as con:
        con.execute(
            """
            INSERT INTO policy_link_requests(
                id, user_id, insurer_name, policy_number, renewal_date,
                declared_sum_insured, status, verification_note, created_at, updated_at
            ) VALUES (?,?,?,?,?,?,'PENDING_PROVIDER_VERIFICATION',?,?,?)
            """,
            (
                rid, user["id"], body.insurer_name.strip(), body.policy_number.strip(),
                body.renewal_date.strip(), body.declared_sum_insured, note, ts, ts,
            ),
        )
        DATABASE.append_audit(
            con,
            user["id"],
            "EXISTING_POLICY_LINK_REQUESTED",
            {"request_id": rid, "insurer_name": body.insurer_name.strip(), "status": "PENDING_PROVIDER_VERIFICATION"},
        )
        DATABASE.notify(
            con,
            user["id"],
            "POLICY_LINK_PENDING",
            f"Existing policy link saved ({body.insurer_name.strip()})",
            note,
            related_entity_id=rid,
        )
        row = dict(con.execute("SELECT * FROM policy_link_requests WHERE id=?", (rid,)).fetchone())
    return {
        "link_request": row,
        "active_policy_changed": False,
        "notice": note,
    }


@app.get("/api/policy/link-requests")
def list_policy_link_requests(user: dict = Depends(user_from_token)):
    uid = _resolve_target_uid(user)
    with DATABASE.connect() as con:
        rows = [
            dict(r)
            for r in con.execute(
                "SELECT * FROM policy_link_requests WHERE user_id=? ORDER BY created_at DESC", (uid,)
            ).fetchall()
        ]
    return {"link_requests": rows}


@app.post("/api/policy/extract-document")
async def extract_existing_policy_pdf(file: UploadFile = File(...), user: dict = Depends(customer)):
    """Upload existing health insurance policy PDF/DOCX -> Policy Agent auto-extracts insurer,
    policy number, sum insured, premium, dates, waiting period, deductible, co-pay & exclusions.
    Recorded honestly as DECLARED_POLICY_NOT_PROVIDER_VERIFIED until authorized issuer confirms.
    """
    data = await file.read(SETTINGS.max_upload_bytes + 1)
    if len(data) > SETTINGS.max_upload_bytes:
        raise HTTPException(413, "File exceeds 10MB")
    try:
        extract_existing_policy_document, _ = _get_policy_extractors()
        extracted = await run_in_threadpool(
            extract_existing_policy_document,
            data,
            file.filename or "policy.pdf",
            expected_holder_name=user.get("display_name") or "",
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc

    eid = str(uuid.uuid4())
    safe_ext = Path(file.filename or ".pdf").suffix.lower() or ".pdf"
    fp = SETTINGS.files_dir / f"policy_{eid}{safe_ext}"
    fp.write_bytes(data)
    sha = hashlib.sha256(data).hexdigest()
    ts = now()

    with DATABASE.connect() as con:
        con.execute(
            """
            INSERT INTO extracted_policies(
                id, user_id, filename, filepath, sha256, extracted_json,
                verification_status, issuer_verification_note, created_at, updated_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?)
            """,
            (
                eid, user["id"], Path(file.filename or "policy.pdf").name, str(fp), sha,
                json.dumps(extracted), extracted["verification_status"],
                extracted["issuer_verification_note"], ts, ts,
            ),
        )
        # Also create a CUSTOMER_PROVIDED_UNVERIFIED link request when insurer & policy number extracted (only if holder doesn't mismatch!)
        link_id = None
        if extracted.get("insurer_name") and extracted.get("policy_number"):
            link_id = str(uuid.uuid4())
            link_status = (
                "POLICYHOLDER_MISMATCH_REVIEW"
                if extracted.get("policyholder_mismatch_detected")
                else "CUSTOMER_PROVIDED_UNVERIFIED"
            )
            con.execute(
                """
                INSERT INTO policy_link_requests(
                    id, user_id, insurer_name, policy_number, renewal_date,
                    declared_sum_insured, status, verification_note, created_at, updated_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    link_id, user["id"], extracted["insurer_name"], extracted["policy_number"],
                    extracted.get("renewal_date", ""), int(extracted.get("sum_insured") or 0),
                    link_status, extracted["issuer_verification_note"], ts, ts,
                ),
            )
        DATABASE.append_audit(
            con,
            user["id"],
            "EXISTING_POLICY_PDF_EXTRACTED",
            {
                "extracted_policy_id": eid,
                "insurer_name": extracted.get("insurer_name"),
                "fields_extracted": extracted.get("fields_extracted_count"),
                "verification_status": extracted["verification_status"],
            },
        )
    ORCHESTRATOR.run_pipeline(
        user["id"],
        "EXISTING_POLICY_PDF_EXTRACTION",
        [("policy_agent", lambda: {"extracted_policy_id": eid, "fields": extracted["fields_extracted_count"]}, True)],
    )
    return {
        "extracted_policy_id": eid,
        "link_request_id": link_id,
        "extracted": extracted,
        "active_policy_changed": False,
        "notice": "Policy details extracted. Issuer confirmation is pending (recorded provisionally as DECLARED_POLICY_NOT_PROVIDER_VERIFIED).",
    }


@app.get("/api/profile")
def get_profile(user: dict = Depends(user_from_token)):
    with DATABASE.connect() as con:
        prof = DATABASE.get_or_init_profile(con, user["id"])
    return {"profile": prof}


@app.put("/api/profile")
def update_profile(body: ProfileUpdateBody, user: dict = Depends(user_from_token)):
    ts = now()
    cats = body.baseline_categories or ["HEMATOLOGY", "METABOLIC_GLYCEMIC", "LIPID_PROFILE", "RENAL_URINALYSIS"]
    if not (2 <= len(cats) <= 5):
        raise HTTPException(400, "Baseline diagnostic categories must contain between 2 and 5 categories")
    with DATABASE.connect() as con:
        DATABASE.get_or_init_profile(con, user["id"])
        con.execute(
            """
            UPDATE customer_profiles
            SET dob=?, pin_code=?, city=?, state=?, insurance_intent=?, sex=?, dependents_count=?,
                occupation=?, annual_budget=?, declared_conditions_json=?, existing_insurer=?,
                existing_policy_number=?, existing_renewal_date=?, nominee_name=?,
                onboarding_step=?, onboarding_completed=?, baseline_categories_json=?, updated_at=?
            WHERE user_id=?
            """,
            (
                body.dob.strip(),
                body.pin_code.strip(),
                body.city.strip(),
                body.state.strip(),
                body.insurance_intent,
                body.sex.strip(),
                body.dependents_count,
                body.occupation.strip(),
                body.annual_budget,
                json.dumps(body.declared_conditions),
                body.existing_insurer.strip(),
                body.existing_policy_number.strip(),
                body.existing_renewal_date.strip(),
                body.nominee_name.strip(),
                body.onboarding_step,
                1 if body.onboarding_completed else 0,
                json.dumps(cats),
                ts,
                user["id"],
            ),
        )
        DATABASE.append_audit(
            con,
            user["id"],
            "CUSTOMER_PROFILE_UPDATED",
            {"insurance_intent": body.insurance_intent, "onboarding_step": body.onboarding_step, "completed": body.onboarding_completed},
        )
        prof = DATABASE.get_or_init_profile(con, user["id"])
    return {"profile": prof}


@app.post("/api/reports/{doc_id}/corrections")
def submit_field_correction(doc_id: str, body: FieldCorrectionBody, user: dict = Depends(customer)):
    ts = now()
    cid = str(uuid.uuid4())
    with DATABASE.connect() as con:
        d = con.execute("SELECT id FROM documents WHERE id=? AND user_id=?", (doc_id, user["id"])).fetchone()
        if not d:
            raise HTTPException(404, "Document not found")
        con.execute(
            """
            INSERT INTO extracted_field_corrections(id, document_id, user_id, field_code, page, original_value, corrected_value, reason, created_at)
            VALUES (?,?,?,?,?,?,?,?,?)
            """,
            (cid, doc_id, user["id"], body.field_code.upper(), body.page, body.original_value, body.corrected_value, body.reason, ts),
        )
        DATABASE.append_audit(
            con,
            user["id"],
            "EXTRACTED_FIELD_CORRECTION_SUBMITTED",
            {"correction_id": cid, "document_id": doc_id, "field_code": body.field_code.upper(), "page": body.page},
        )
        row = dict(con.execute("SELECT * FROM extracted_field_corrections WHERE id=?", (cid,)).fetchone())
    return {"correction": row, "note": "Original extracted document record remains immutable; correction appended for audit and review."}


@app.get("/api/finance/critical-event-explainer")
def finance_critical_event(
    current_sum: int = Query(default=100000, ge=50000, le=50000000),
    suggested_sum: int = Query(default=150000, ge=50000, le=50000000),
    user: dict = Depends(user_from_token),
):
    return critical_event_renewal_explainer(current_sum=current_sum, suggested_sum=suggested_sum)


@app.get("/api/ml/doc-eval")
def ml_doc_eval(user: dict = Depends(user_from_token)):
    eval_path = BACKEND_ROOT / "ml" / "artifacts" / "doc_extraction_eval.json"
    if not eval_path.exists():
        return {"available": False, "note": "Run `python ml/eval_doc_extraction.py` to generate benchmark metrics."}
    return {"available": True, **json.loads(eval_path.read_text(encoding="utf8"))}


@app.post("/api/voice/transcribe")
async def voice_transcribe(file: UploadFile = File(...), language: str = Form(default="en-IN"), user: dict = Depends(user_from_token)):
    """Fallback server-side audio transcription endpoint.
    Honestly reports STT_PROVIDER_NOT_CONFIGURED when no local Whisper/hosted STT key is configured.
    """
    data = await file.read(5 * 1024 * 1024 + 1)
    if len(data) > 5 * 1024 * 1024:
        raise HTTPException(413, "Audio clip exceeds 5 MB limit")
    stt_provider = os.environ.get("STT_PROVIDER", "").strip()
    audit(user, "VOICE_TRANSCRIBE_REQUESTED", {"bytes": len(data), "language": language, "provider": stt_provider or "NOT_CONFIGURED"})
    if not stt_provider:
        return {
            "ok": False,
            "status": "STT_PROVIDER_NOT_CONFIGURED",
            "transcript": "",
            "note": "No server-side STT engine configured (set STT_PROVIDER). Use browser Web Speech API in Chrome/Edge or type directly into InsuraBot.",
        }
    return {"ok": False, "status": "UNSUPPORTED_STT_PROVIDER", "transcript": "", "note": f"Configured provider '{stt_provider}' adapter not loaded."}


@app.get("/api/policy/versions")
def get_policy_versions(user: dict = Depends(user_from_token)):
    uid = _resolve_target_uid(user)
    with DATABASE.connect() as con:
        rows = con.execute("SELECT * FROM policies WHERE user_id=? ORDER BY version DESC", (uid,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["exclusions"] = json.loads(d.pop("exclusions_json", "[]"))
        out.append(d)
    return {"versions": out}


@app.get("/api/policy/compare")
def policy_compare(
    monthly_budget: int | None = Query(default=None, ge=0, le=500000),
    bill_low: int = Query(default=200000, ge=10000, le=10000000),
    bill_mid: int = Query(default=500000, ge=10000, le=10000000),
    bill_high: int = Query(default=1200000, ge=10000, le=50000000),
    user: dict = Depends(user_from_token),
):
    uid = _resolve_target_uid(user)
    with DATABASE.connect() as con:
        cov = resolve_customer_coverage(DATABASE, con, uid)
        policy = cov["effective_policy"]
        catalog = [dict(r) for r in con.execute("SELECT * FROM policy_terms ORDER BY sum_insured ASC").fetchall()]
        prov_snaps = DATABASE.list_provisional_assessments(con, uid)
        risk_rows = con.execute("SELECT result FROM risks WHERE user_id=? ORDER BY created_at DESC LIMIT 1", (uid,)).fetchall()
        saved_scenarios = [
            {**dict(r), "inputs": json.loads(r["inputs_json"]), "result": json.loads(r["result_json"])}
            for r in con.execute(
                "SELECT id, title, inputs_json, result_json, created_at FROM finance_scenarios WHERE user_id=? ORDER BY created_at DESC LIMIT 10",
                (uid,),
            ).fetchall()
        ]
    safe_budget = monthly_budget if (monthly_budget and monthly_budget >= 500) else None
    out = compare_policy_options(policy, catalog, monthly_budget=safe_budget, sample_bills=[bill_low, bill_mid, bill_high])
    out["coverage_status"] = cov["coverage_status"]
    out["coverage_context"] = cov
    out["policy_status"] = "ACTIVE" if cov["coverage_status"] == "INSURER_VERIFIED_ACTIVE" else cov["coverage_status"]
    out["saved_scenarios"] = saved_scenarios
    # Sync InsuraFinance with latest verified or provisional current health assessment & coverage gap!
    current_health_score = None
    current_health_band = None
    recommended_si = int(policy["sum_insured"]) if policy else 1000000
    coverage_gap_explanation = ""
    recommendation_changed = False
    if risk_rows:
        r_latest = json.loads(risk_rows[0]["result"])
        current_health_score = r_latest.get("score")
        current_health_band = r_latest.get("band")
    elif prov_snaps:
        cur_p = prov_snaps[-1]
        current_health_score = cur_p.get("score")
        current_health_band = cur_p.get("band")
        if len(prov_snaps) >= 2:
            cmp_live = compare_provisional_snapshots(prov_snaps[0], cur_p, active_policy=policy)
            pdec = cmp_live["provisional_decision"]
            recommended_si = int(pdec.get("suggested_coverage") or recommended_si)
            coverage_gap_explanation = pdec.get("coverage_gap_explanation") or ""
            recommendation_changed = bool(pdec.get("recommendation_changed"))
        elif not policy:
            recommended_si = 2000000 if (current_health_score or 0) >= 60 else 1500000 if (current_health_score or 0) >= 35 else 1000000
    out["current_health_score"] = current_health_score
    out["current_health_band"] = current_health_band
    out["recommended_sum_insured"] = recommended_si
    out["coverage_gap_explanation"] = coverage_gap_explanation
    out["recommendation_changed"] = recommendation_changed
    if monthly_budget is not None and 0 < monthly_budget < 500:
        out["budget_warning"] = "Entered monthly budget is below ₹500/mo; showing all tiers so you can compare baseline terms and deductibles."
    return out


@app.get("/api/india/rules")
def india_rules(
    policy_category: str = Query(default="INDIVIDUAL"),
    as_of: str | None = Query(default=None),
    user: dict = Depends(user_from_token),
):
    return get_india_rules_summary(policy_category=policy_category, as_of=as_of)


@app.get("/api/india/products")
def india_products(
    target_sum_insured: int = Query(default=1000000, ge=300000, le=50000000),
    policy_category: str = Query(default="INDIVIDUAL"),
    user: dict = Depends(user_from_token),
):
    uid = _resolve_target_uid(user)
    with DATABASE.connect() as con:
        prof = DATABASE.get_or_init_profile(con, uid)
        prov = DATABASE.list_provisional_assessments(con, uid)
        risk_row = con.execute("SELECT result FROM risks WHERE user_id=? ORDER BY created_at DESC LIMIT 1", (uid,)).fetchone()
        saved = [
            dict(r)
            for r in con.execute(
                "SELECT product_id, insurer, product_name, uin, status, note, created_at FROM saved_plan_comparisons WHERE user_id=? ORDER BY created_at DESC",
                (uid,),
            ).fetchall()
        ]
    score = None
    eval_doc = ""
    if risk_row:
        score = json.loads(risk_row["result"]).get("score")
        eval_doc = "Verified health assessment"
    elif prov:
        score = prov[-1]["score"]
        eval_doc = prov[-1].get("document_name") or ""
    matched = match_indian_insurer_products(
        target_sum_insured=target_sum_insured,
        declared_conditions=prof.get("declared_conditions") or [],
        provisional_score=score,
        policy_category=policy_category,
    )
    matched["saved_plans"] = saved
    matched["evaluation_context"] = {
        "current_health_score": score,
        "target_sum_insured": target_sum_insured,
        "evaluated_from_document": eval_doc,
        "existing_policy_unchanged": True,
    }
    return matched


@app.post("/api/india/products/save")
def save_india_plan_choice(body: SavePlanComparisonBody, user: dict = Depends(customer)):
    ts = now()
    pid = str(uuid.uuid4())
    with DATABASE.connect() as con:
        con.execute(
            """
            INSERT INTO saved_plan_comparisons(id, user_id, product_id, insurer, product_name, uin, status, note, created_at)
            VALUES (?,?,?,?,?,?,?,?,?)
            ON CONFLICT(user_id, product_id) DO UPDATE SET status=excluded.status, note=excluded.note, created_at=excluded.created_at
            """,
            (pid, user["id"], body.product_id, body.insurer, body.product_name, body.uin, body.status, body.note, ts),
        )
        DATABASE.append_audit(con, user["id"], "INDIA_PLAN_COMPARISON_SAVED", {"product_id": body.product_id, "status": body.status})
        saved = [
            dict(r)
            for r in con.execute(
                "SELECT product_id, insurer, product_name, uin, status, note, created_at FROM saved_plan_comparisons WHERE user_id=? ORDER BY created_at DESC",
                (user["id"],),
            ).fetchall()
        ]
    return {"ok": True, "saved_plans": saved}


class QuoteHandoffBody(BaseModel):
    product_id: str = Field(min_length=2, max_length=80)
    confirmed_leaving_insuralife: bool = True


@app.post("/api/india/products/quote-handoff")
def record_official_quote_handoff(body: QuoteHandoffBody, user: dict = Depends(user_from_token)):
    """Record a transparent external handoff to an allowlisted official Indian insurer quote portal.

    STRICT GOVERNANCE:
    - Validates destination URL against the strict official Indian insurer domain allowlist (blocks arbitrary redirects & PHI in URLs).
    - Records `QUOTE_HANDOFF_STARTED` in the tamper-evident audit log ONLY.
    - NEVER records `APPLICATION_SUBMITTED`, `QUOTE_RECEIVED`, or `POLICY_ACTIVE`.
    """
    prod = get_product_by_id(body.product_id)
    if not prod:
        raise HTTPException(404, f"Unknown Indian insurer product: {body.product_id}")
    url_check = validate_official_insurer_url(prod["official_quote_url"], prod.get("allowed_hosts"))
    if not url_check["valid"]:
        raise HTTPException(400, f"Blocked unsafe quote URL: {url_check['reason']}")

    handoff_id = str(uuid.uuid4())
    ts = now()
    with DATABASE.connect() as con:
        DATABASE.append_audit(
            con,
            user["id"],
            "QUOTE_HANDOFF_STARTED",
            {
                "handoff_id": handoff_id,
                "product_id": prod["product_id"],
                "insurer": prod["insurer"],
                "product_name": prod["product_name"],
                "uin": prod["uin"],
                "wording_version": prod["wording_version"],
                "destination_url": url_check["url"],
                "destination_host": url_check["host"],
                "quote_link_scope": prod["quote_link_scope"],
                "timestamp": ts,
            },
        )
    return {
        "ok": True,
        "handoff_id": handoff_id,
        "event": "QUOTE_HANDOFF_STARTED",
        "product_id": prod["product_id"],
        "insurer": prod["insurer"],
        "product_name": prod["product_name"],
        "uin": prod["uin"],
        "destination_url": url_check["url"],
        "destination_host": url_check["host"],
        "quote_link_scope": prod["quote_link_scope"],
        "disclosure": "You are leaving InsuraLife and applying directly with the insurer.",
        "application_submitted": False,
        "quote_received": False,
        "policy_active": False,
        "next_steps_guide": [
            "Choose covered members and your city/pin code",
            "Complete the insurer's official quote & proposal form",
            "Disclose your medical history accurately",
            "Review the policy wording & Customer Information Sheet (CIS)",
            "Pay the insurer directly only if you accept their official offer",
            "Download your issued policy PDF and upload it back to InsuraLife",
        ],
        "recorded_at": ts,
    }


@app.post("/api/india/products/refresh")
def refresh_india_product_sources(user: dict = Depends(user_from_token)):
    """Controlled source-URL health & allowlist verification without scraping or bypassing WAF/CAPTCHA."""
    res = refresh_insurer_product_sources()
    audit(user, "INDIA_PRODUCT_SOURCES_REFRESHED", {"checked_count": res["checked_count"], "refreshed_at": res["refreshed_at"]})
    return res


@app.post("/api/finance/simulate")
def finance_simulate(body: FinanceSimulateBody, user: dict = Depends(user_from_token)):
    sim = simulate_hospital_bill(
        bill_amount=body.bill_amount,
        sum_insured=body.sum_insured,
        deductible=body.deductible,
        copay_pct=body.copay_pct,
        non_payable_items=body.non_payable_items,
        room_rent_actual=body.room_rent_actual,
        room_rent_limit=body.room_rent_limit,
        sublimit_cap=body.sublimit_cap,
        remaining_sum_insured=body.remaining_sum_insured,
        restoration_available=body.restoration_available,
        waiting_period_active=body.waiting_period_active,
        policy_category=body.policy_category,
        as_of_date=body.as_of_date,
    )
    proj = project_future_health_budget(
        base_annual_premium=body.base_annual_premium,
        monthly_income=body.monthly_income,
        policy_category=body.policy_category,
        as_of_date=body.as_of_date,
        medical_inflation_pct=body.medical_inflation_pct,
        premium_escalation_pct=body.premium_escalation_pct,
        shock_bill_today=body.bill_amount,
    )
    combined = {"simulation": sim, "projections": proj}
    scenario_id = None
    if body.save_scenario:
        scenario_id = str(uuid.uuid4())
        ts = now()
        with DATABASE.connect() as con:
            con.execute(
                "INSERT INTO finance_scenarios(id, user_id, title, inputs_json, result_json, created_at) VALUES (?,?,?,?,?,?)",
                (scenario_id, user["id"], body.title.strip(), body.model_dump_json(), json.dumps(combined), ts),
            )
            DATABASE.append_audit(con, user["id"], "FINANCE_SCENARIO_SAVED", {"scenario_id": scenario_id, "bill": body.bill_amount})
    return {"scenario_id": scenario_id, **combined}


@app.get("/api/finance/scenarios")
def list_finance_scenarios(user: dict = Depends(user_from_token)):
    uid = _resolve_target_uid(user)
    with DATABASE.connect() as con:
        rows = [
            {**dict(r), "inputs": json.loads(r["inputs_json"]), "result": json.loads(r["result_json"])}
            for r in con.execute(
                "SELECT id, title, inputs_json, result_json, created_at FROM finance_scenarios WHERE user_id=? ORDER BY created_at DESC LIMIT 20",
                (uid,),
            ).fetchall()
        ]
    return {"scenarios": rows}


@app.get("/api/memory")
def get_user_memory(user: dict = Depends(user_from_token)):
    with DATABASE.connect() as con:
        rows = [
            dict(r)
            for r in con.execute(
                "SELECT id, fact_key, fact_value, source, consent_retained, updated_at FROM user_memory_facts WHERE user_id=? ORDER BY updated_at DESC",
                (user["id"],),
            ).fetchall()
        ]
    return {"facts": rows}


@app.post("/api/memory")
def upsert_user_memory(body: MemoryFactBody, user: dict = Depends(user_from_token)):
    ts = now()
    fid = str(uuid.uuid4())
    key = re.sub(r"[^a-zA-Z0-9_.-]+", "_", body.fact_key.strip().lower())
    with DATABASE.connect() as con:
        con.execute(
            """
            INSERT INTO user_memory_facts(id, user_id, fact_key, fact_value, source, consent_retained, updated_at)
            VALUES (?,?,?,?,'customer_explicit',?,?)
            ON CONFLICT(user_id, fact_key) DO UPDATE SET fact_value=excluded.fact_value, consent_retained=excluded.consent_retained, updated_at=excluded.updated_at
            """,
            (fid, user["id"], key, body.fact_value.strip(), 1 if body.consent_retained else 0, ts),
        )
        DATABASE.append_audit(con, user["id"], "CUSTOMER_MEMORY_UPDATED", {"fact_key": key})
        rows = [
            dict(r)
            for r in con.execute(
                "SELECT id, fact_key, fact_value, source, consent_retained, updated_at FROM user_memory_facts WHERE user_id=? ORDER BY updated_at DESC",
                (user["id"],),
            ).fetchall()
        ]
    return {"ok": True, "facts": rows}


@app.delete("/api/memory/{fact_key}")
def delete_user_memory(fact_key: str, user: dict = Depends(user_from_token)):
    with DATABASE.connect() as con:
        con.execute("DELETE FROM user_memory_facts WHERE user_id=? AND fact_key=?", (user["id"], fact_key))
        DATABASE.append_audit(con, user["id"], "CUSTOMER_MEMORY_DELETED", {"fact_key": fact_key})
    return {"ok": True, "deleted_key": fact_key}


@app.post("/api/voice/call-session")
def voice_call_session(body: VoiceCallSessionBody, user: dict = Depends(user_from_token)):
    """Execute one authenticated voice/call turn using the real InsuraBot backend & persisted customer records.

    Explicitly separates:
      - IN_APP_VOICE: live browser microphone/speaker session using Web Speech API
      - DEMO_CALL_SIMULATION: clearly labeled 'Demo call simulation — no actual phone connection'
    Never pretends to place an outbound telephone call without a licensed telephony carrier.
    """
    case_ctx = build_dashboard(user)
    with DATABASE.connect() as con:
        mem_rows = [
            dict(r)
            for r in con.execute(
                "SELECT fact_key, fact_value FROM user_memory_facts WHERE user_id=? AND consent_retained=1",
                (user["id"],),
            ).fetchall()
        ]
    case_ctx["memory_facts"] = mem_rows
    bot_res = answer(body.utterance, case_ctx, language=body.language)

    actions_taken: list[dict] = []
    ticket_id = ""
    if body.confirm_escalation:
        ts = now()
        ticket_id = str(uuid.uuid4())
        tel_status = "CONFIGURED" if SETTINGS.telephony_provider else "NOT_CONFIGURED"
        with DATABASE.connect() as con:
            con.execute(
                """
                INSERT INTO support(id, user_id, phone, message, status, created_at, assigned_to, category, priority, telephony_status, updated_at)
                VALUES (?,?,?,?,'REQUESTED',?,'','VOICE_ESCALATION','HIGH',?,?)
                """,
                (ticket_id, user["id"], (body.phone or "+91 0000000000").strip(), f"[{body.mode}] {body.utterance[:300]}", ts, tel_status, ts),
            )
            DATABASE.append_audit(con, user["id"], "VOICE_SUPPORT_ESCALATED", {"ticket_id": ticket_id, "mode": body.mode})
        actions_taken.append({
            "action": "support_ticket_created",
            "ticket_id": ticket_id,
            "status": "REQUESTED",
            "note": "Human support escalation ticket saved in database (no outbound PSTN phone call placed).",
        })

    sid = str(uuid.uuid4())
    mode_banner = (
        "Demo call simulation — no actual phone connection"
        if body.mode == "DEMO_CALL_SIMULATION"
        else "In-app voice support session (browser speech + authenticated InsuraLife records)"
    )
    transcript = [
        {"speaker": "customer", "text": body.utterance},
        {"speaker": "insuralife_ai", "text": bot_res["answer"]},
    ]
    tools_called = bot_res.get("tool_calls") or []
    summary = f"{mode_banner}. Customer asked: '{body.utterance[:100]}'. Tools used: {[t.get('tool') for t in tools_called]}."
    if body.consent_recorded:
        with DATABASE.connect() as con:
            con.execute(
                """
                INSERT INTO voice_call_sessions(id, user_id, mode, language, consent_recorded, transcript_json, summary, actions_json, support_ticket_id, created_at)
                VALUES (?,?,?,?,?,?,?,?,?,?)
                """,
                (sid, user["id"], body.mode, body.language, 1, json.dumps(transcript), summary, json.dumps(actions_taken), ticket_id, now()),
            )
            DATABASE.append_audit(con, user["id"], "VOICE_CALL_SESSION_RECORDED", {"session_id": sid, "mode": body.mode})

    return {
        "session_id": sid,
        "mode": body.mode,
        "mode_disclosure": mode_banner,
        "real_telephony_connected": bool(SETTINGS.telephony_provider),
        "answer": bot_res["answer"],
        "sources": bot_res.get("sources") or [],
        "tools_used": tools_called,
        "transcript": transcript,
        "summary": summary,
        "actions_taken": actions_taken,
        "support_ticket_id": ticket_id or None,
    }


@app.get("/api/voice/call-sessions")
def list_voice_call_sessions(user: dict = Depends(user_from_token)):
    with DATABASE.connect() as con:
        rows = [
            {
                **dict(r),
                "transcript": json.loads(r["transcript_json"]),
                "actions": json.loads(r["actions_json"]),
            }
            for r in con.execute(
                "SELECT id, mode, language, consent_recorded, transcript_json, summary, actions_json, support_ticket_id, created_at FROM voice_call_sessions WHERE user_id=? ORDER BY created_at DESC LIMIT 15",
                (user["id"],),
            ).fetchall()
        ]
    return {"sessions": rows}


# -------------------------- Policy Decision State Machine Routes --------------------------

@app.get("/api/agent/status")
def agent_status(user: dict = Depends(user_from_token)):
    return AGENT_ENGINE.get_agent_status_summary(user)


@app.post("/api/agent/apply")
def agent_apply_plan(
    body: AgentApplyBody,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: dict = Depends(customer),
):
    try:
        return AGENT_ENGINE.automated_plan_application_and_eligibility(
            user,
            product_code=body.product_code,
            customer_note=body.customer_note,
            idempotency_key=idempotency_key,
        )
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.get("/api/applications")
def customer_applications(user: dict = Depends(user_from_token)):
    return {"applications": list_applications(DATABASE, user, all_customers=(user["role"] == "insurer"))}


@app.post("/api/applications/request-review")
def request_policy_review(
    body: RequestReviewBody,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: dict = Depends(customer),
):
    app_data = create_review_application(
        DATABASE,
        user,
        requested_product_code=body.requested_product_code,
        customer_note=body.customer_note,
        idempotency_key=idempotency_key,
    )
    ORCHESTRATOR.run_pipeline(
        user["id"],
        "POLICY_REVIEW_REQUESTED",
        [
            ("record_underwriting_queue", lambda: {"application_id": app_data["id"], "state": app_data["state"]}, True),
        ],
    )
    return {"application": app_data}


@app.get("/api/applications/{app_id}")
def get_application_detail(app_id: str, user: dict = Depends(user_from_token)):
    return {"application": get_application(DATABASE, user, app_id)}


@app.get("/api/offers")
def list_my_offers(user: dict = Depends(user_from_token)):
    with DATABASE.connect() as con:
        if user["role"] == "insurer":
            rows = con.execute("SELECT * FROM offers ORDER BY created_at DESC").fetchall()
        else:
            rows = con.execute("SELECT * FROM offers WHERE user_id=? ORDER BY created_at DESC", (user["id"],)).fetchall()
    out = []
    now_dt = datetime.now(timezone.utc)
    for o in rows:
        d = dict(o)
        d["exclusions"] = json.loads(d.pop("exclusions_json", "[]"))
        try:
            if d["status"] == "ISSUED" and now_dt > datetime.fromisoformat(d["expires_at"]):
                d["status"] = "EXPIRED"
        except ValueError:
            pass
        out.append(d)
    return {"offers": out}


@app.post("/api/offers/{offer_id}/decide")
def decide_offer(
    offer_id: str,
    body: OfferDecisionBody,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: dict = Depends(customer),
):
    return customer_decide_offer(
        DATABASE,
        user,
        offer_id=offer_id,
        choice=body.choice,
        reason=body.reason,
        expected_offer_version=body.expected_offer_version,
        idempotency_key=idempotency_key,
    )


@app.post("/api/applications/{app_id}/appeal")
def create_appeal(app_id: str, body: AppealBody, user: dict = Depends(customer)):
    appeal = submit_appeal(DATABASE, user, app_id=app_id, reason=body.reason, supporting_document_id=body.supporting_document_id)
    return {"appeal": appeal}


@app.get("/api/appeals")
def get_appeals(user: dict = Depends(user_from_token)):
    with DATABASE.connect() as con:
        if user["role"] == "insurer":
            rows = con.execute("SELECT * FROM appeals ORDER BY created_at DESC").fetchall()
        else:
            rows = con.execute("SELECT * FROM appeals WHERE user_id=? ORDER BY created_at DESC", (user["id"],)).fetchall()
    return {"appeals": [dict(r) for r in rows]}


@app.get("/api/insurer/applications")
def insurer_list_applications(user: dict = Depends(insurer)):
    return {"applications": list_applications(DATABASE, user, all_customers=True)}


@app.post("/api/insurer/applications/{app_id}/review")
def insurer_review(app_id: str, body: UnderwritingReviewBody, user: dict = Depends(insurer)):
    app_data = insurer_review_application(
        DATABASE,
        user,
        app_id=app_id,
        decision=body.decision,
        reasons=body.reasons,
        notes=body.notes,
        expected_version=body.expected_version,
    )
    return {"application": app_data}


@app.post("/api/insurer/applications/{app_id}/issue-offer")
def insurer_offer(app_id: str, body: IssueOfferBody, user: dict = Depends(insurer)):
    app_data = insurer_issue_offer(
        DATABASE,
        user,
        app_id=app_id,
        product_code=body.product_code,
        offered_annual_premium=body.offered_annual_premium,
        effective_date=body.effective_date,
        expires_in_days=body.expires_in_days,
        authorization_note=body.authorization_note,
        expected_version=body.expected_version,
    )
    return {"application": app_data}


@app.post("/api/insurer/applications/{app_id}/activate")
def insurer_activate(app_id: str, body: ActivatePolicyBody, user: dict = Depends(insurer)):
    return insurer_activate_policy(DATABASE, user, app_id=app_id, expected_version=body.expected_version)


@app.post("/api/sandbox/applications/{app_id}/confirm-issuance")
def sandbox_confirm_provider_issuance(app_id: str, body: ActivatePolicyBody, user: dict = Depends(customer)):
    """Sandbox-only simulated partner-insurer issuance confirmation for customer-accepted applications.
    Strictly disabled in PRODUCTION mode (returns 403).
    """
    if SETTINGS.mode == "PRODUCTION" or not SETTINGS.sandbox_provider_enabled:
        raise HTTPException(
            403,
            "Sandbox provider issuance confirmation is strictly disabled in PRODUCTION mode. Connect a live insurer partner API.",
        )
    app_data = get_application(DATABASE, user, app_id)
    if app_data["user_id"] != user["id"]:
        raise HTTPException(403, "Cannot confirm another customer's application")
    if app_data["state"] != "ACTIVATION_PENDING":
        raise HTTPException(
            409,
            f"Application must be in ACTIVATION_PENDING (customer accepted offer) before sandbox provider confirmation; current state is {app_data['state']}",
        )
    res = insurer_activate_policy(DATABASE, user, app_id=app_id, expected_version=body.expected_version)
    return {
        **res,
        "provider_mode": "SANDBOX_SIMULATION",
        "notice": "SANDBOX SIMULATION ONLY: Simulated partner confirmation activated a sandbox policy version. Not a legally binding live policy.",
    }


@app.post("/api/insurer/appeals/{appeal_id}/resolve")
def insurer_resolve_appeal(appeal_id: str, body: AppealResolveBody, user: dict = Depends(insurer)):
    appeal = resolve_appeal(DATABASE, user, appeal_id=appeal_id, outcome=body.outcome, resolution_note=body.resolution_note)
    return {"appeal": appeal}


# -------------------------- Document Upload & Evidence Review Queue --------------------------

@app.post("/api/reports/upload")
async def upload_report(purpose: str = Form(...), file: UploadFile = File(...), user: dict = Depends(customer)):
    if not user.get("consent_phi"):
        raise HTTPException(
            403,
            "Explicit user consent is required to process sensitive health information. Please enable health-data consent before uploading medical reports.",
        )
    if purpose not in {"baseline", "event", "claim"}:
        raise HTTPException(400, "Purpose must be baseline, event, or claim")
    data = await file.read(SETTINGS.max_upload_bytes + 1)
    if len(data) > SETTINGS.max_upload_bytes:
        raise HTTPException(413, "File exceeds 10MB")

    if purpose == "event":
        with DATABASE.connect() as con:
            verified_baseline = con.execute(
                "SELECT 1 FROM documents WHERE user_id=? AND purpose='baseline' AND verification LIKE '%SOURCE_VERIFIED%'",
                (user["id"],),
            ).fetchone()
            provisional_baseline_row = con.execute(
                "SELECT 1 FROM provisional_assessments WHERE user_id=? AND is_baseline=1",
                (user["id"],),
            ).fetchone()
        if not verified_baseline and not provisional_baseline_row:
            raise HTTPException(
                409,
                "Upload an eligible baseline laboratory report (offline-verified or issuer-verified) before reassessing risk with a new health event",
            )

    try:
        inspect_document = _get_inspect_document()
        result = await run_in_threadpool(
            inspect_document,
            data,
            file.filename or "unknown",
            expected_patient=user["patient_id"] or "DEMO-24",
            expected_patient_name=user.get("display_name") or "",
        )
    except ValueError as exc:
        # Preserve untouched document-verification rejection! If in demo mode AND explicitly marked synthetic,
        # return a clear structured 400 so the UI can explain the real security block and offer the isolated Synthetic Demo pathway.
        is_syn_pdf, syn_marker = is_explicitly_marked_synthetic_pdf(data) if SETTINGS.demo_mode else (False, "")
        if is_syn_pdf and purpose == "event":
            return JSONResponse(
                status_code=400,
                content={
                    "detail": str(exc),
                    "verification_blocked": True,
                    "synthetic_demo_available": True,
                    "synthetic_marker": syn_marker,
                    "guidance": (
                        "Real medical document verification rejected this file (verification rules were NOT bypassed). "
                        "Because it is explicitly marked as fictional synthetic test data, you may run an isolated "
                        "Synthetic Demo Assessment via POST /api/demo/synthetic-health-event."
                    ),
                },
            )
        raise HTTPException(400, str(exc)) from exc

    if result["status"] == "SOURCE_VERIFIED":
        expected_kind = "BASELINE" if purpose == "baseline" else "EVENT"
        has_synthetic_kind = bool((result.get("fields") or {}).get("REPORT_KIND"))
        if has_synthetic_kind and result["fields"].get("REPORT_KIND") != expected_kind:
            result["status"] = "SUSPICIOUS"
            result["score"] = 30
            result["signals"].append(f"Report type does not match upload purpose ({expected_kind})")
            if "dti" in result:
                result["dti"]["dti_score"] = min(result["dti"]["dti_score"], 30)
                result["dti"]["band"] = "LOW_EVIDENCE_TRUST"
        elif purpose in {"baseline", "event"} and not result.get("metadata", {}).get("patient_mismatch_detected"):
            with DATABASE.connect() as con:
                existing = con.execute(
                    "SELECT verification FROM documents WHERE user_id=? AND purpose=?",
                    (user["id"], purpose),
                ).fetchall()
            cur_rep_id = (result.get("fields") or {}).get("REPORT_ID") or result.get("evidence_ref")
            for row in existing:
                prior = json.loads(row["verification"])
                if prior.get("status") != "SOURCE_VERIFIED":
                    continue
                if purpose == "baseline":
                    raise HTTPException(409, "Baseline already set. Use Reset Demo to start a new scenario")
                prior_rep_id = (prior.get("fields") or {}).get("REPORT_ID") or prior.get("evidence_ref")
                if cur_rep_id and prior_rep_id == cur_rep_id:
                    raise HTTPException(
                        409,
                        "This verified medical event has already been processed; risk cannot increase twice from the same report",
                    )

    doc_id = str(uuid.uuid4())
    safe_ext = Path(file.filename or "").suffix.lower()
    path = SETTINGS.files_dir / (doc_id + safe_ext)
    path.write_bytes(data)

    ts = now()
    risk = None
    dec = None
    ml_assessment = None
    evidence_review_id = None
    prov_snapshot_saved = None
    duplicate_report_detected = False
    doc_elig = evaluate_document_baseline_eligibility(result)

    with DATABASE.connect() as con:
        cov_upload = resolve_customer_coverage(DATABASE, con, user["id"])
        policy = cov_upload["effective_policy"]
        con.execute(
            "INSERT INTO documents(id, user_id, purpose, filename, filepath, verification, uploaded_at, dependent_id) VALUES(?,?,?,?,?,?,?,?)",
            (doc_id, user["id"], purpose, Path(file.filename or "report").name, str(path), json.dumps(result), ts, ""),
        )

        # Hard source-verification & patient-binding gate: ONLY SOURCE_VERIFIED reports update authoritative verified `risks`!
        is_mismatched = bool(result.get("metadata", {}).get("patient_mismatch_detected"))
        if result["status"] == "SOURCE_VERIFIED" and not is_mismatched and purpose in {"baseline", "event"}:
            ml_base_inputs = dict(result.get("fields") or {})
            for code, item in (result.get("normalized_medical") or {}).items():
                if code not in ml_base_inputs and item.get("result_type") == "NUMERIC" and item.get("value") is not None:
                    ml_base_inputs[code] = item["value"]
            ml_features = {**ml_base_inputs, "age": user.get("age") or 24}

    if result["status"] == "SOURCE_VERIFIED" and not bool(result.get("metadata", {}).get("patient_mismatch_detected")) and purpose in {"baseline", "event"}:
        # Run ML inference/registry rebuild in worker thread outside SQLite lock so /api/health stays non-blocking
        ml_assessment = await run_in_threadpool(predict_cardiac_risk, ml_features)

    with DATABASE.connect() as con:
        is_mismatched = bool(result.get("metadata", {}).get("patient_mismatch_detected"))
        if result["status"] == "SOURCE_VERIFIED" and not is_mismatched and purpose in {"baseline", "event"}:
            prior_prov = DATABASE.list_provisional_assessments(con, user["id"])
            if prior_prov and purpose == "baseline":
                DATABASE.append_audit(
                    con,
                    user["id"],
                    "PROVISIONAL_BASELINE_UPGRADED_WITH_VERIFIED_ISSUER",
                    {
                        "verified_document_id": doc_id,
                        "prior_provisional_baseline_id": prior_prov[0]["id"],
                        "prior_provisional_document_id": prior_prov[0]["document_id"],
                    },
                )
            previous_rows = con.execute(
                "SELECT result FROM risks WHERE user_id=? ORDER BY created_at DESC LIMIT 1",
                (user["id"],),
            ).fetchone()
            original_baseline_row = con.execute(
                "SELECT result FROM risks WHERE user_id=? ORDER BY created_at ASC LIMIT 1",
                (user["id"],),
            ).fetchone()
            previous = json.loads(previous_rows["result"]) if previous_rows else None
            original_baseline = json.loads(original_baseline_row["result"]) if original_baseline_row else None

            # Merge synthetic canonical fields with normalized open-world medical biomarkers cleanly
            risk_inputs = dict(result.get("fields") or {})
            for code, item in (result.get("normalized_medical") or {}).items():
                if code not in risk_inputs and item.get("result_type") == "NUMERIC" and item.get("value") is not None:
                    risk_inputs[code] = item["value"]

            risk = risk_from_evidence(risk_inputs, previous if purpose == "event" else None)

            # Supplementary calibrated ML research assessment (honestly labeled, measured inputs only)
            risk["ml_supplementary"] = ml_assessment

            if policy:
                if original_baseline and purpose == "event":
                    dec = coverage_decision(original_baseline["score"], risk["score"], policy)
                    dec["original_baseline_score"] = original_baseline["score"]
                    dec["prior_score"] = previous["score"] if previous else original_baseline["score"]
                else:
                    dec = initial_recommendation(risk["score"], policy)
            else:
                dec = {
                    "status": "BASELINE_ESTABLISHED_NO_POLICY",
                    "score": risk["score"],
                    "current_coverage": 0,
                    "suggested_coverage": 1000000,
                    "reason": "Verified baseline established. No active policy exists yet — compare plans in InsuraFinance to apply.",
                    "binding_offer": False,
                }

            is_baseline_flag = 1 if purpose == "baseline" else 0
            con.execute(
                "INSERT INTO risks(id, user_id, document_id, result, created_at, is_baseline, model_version) VALUES(?,?,?,?,?,?,?)",
                (str(uuid.uuid4()), user["id"], doc_id, json.dumps(risk), ts, is_baseline_flag, risk.get("model_version", "teaching_rules_v1")),
            )
            con.execute(
                "INSERT INTO decisions VALUES(?,?,?,?,?)",
                (str(uuid.uuid4()), user["id"], doc_id, json.dumps(dec), ts),
            )
            DATABASE.notify(
                con,
                user["id"],
                "RISK_ASSESSED",
                "Verified baseline established" if purpose == "baseline" else "Health risk reassessed from verified event",
                f"Document '{Path(file.filename or 'report').name}' verified via {result.get('provenance_adapter')}. Risk index: {risk['score']}/100 ({risk['band']}). {dec['reason']}",
                related_entity_id=doc_id,
            )
        elif result["status"] in {"SOURCE_UNVERIFIED", "CONTENT_RECOGNIZED_AUTHENTICITY_PENDING"}:
            # Open-world readable report: if offline checks PASSED & patient binding is valid,
            # persist a PROVISIONAL_OFFLINE_BASELINE or PROVISIONAL_OFFLINE_EVENT snapshot separately
            # from authoritative `risks` (never overwriting original baseline or any verified baseline!).
            if doc_elig["evidence_level"] == "PROVISIONAL_OFFLINE_BASELINE" and purpose in {"baseline", "event"}:
                existing_prov = DATABASE.list_provisional_assessments(con, user["id"])
                orig_prov_baseline = existing_prov[0] if existing_prov else None
                dup_snap = find_duplicate_provisional_snapshot(
                    existing_prov,
                    sha256=result.get("sha256") or "",
                    extracted_fields=result.get("extracted_fields") or [],
                )
                if dup_snap is not None:
                    duplicate_report_detected = True
                    prov_snapshot_saved = dup_snap
                    DATABASE.append_audit(
                        con,
                        user["id"],
                        "PROVISIONAL_DUPLICATE_REPORT_SKIPPED",
                        {
                            "document_id": doc_id,
                            "matched_snapshot_id": dup_snap["id"],
                            "score": dup_snap["score"],
                        },
                    )
                else:
                    is_first_baseline = (purpose == "baseline" and orig_prov_baseline is None)
                    is_followup_event = (purpose == "event") or (orig_prov_baseline is not None)
                    snap = build_provisional_snapshot(
                        verification=result,
                        document_id=doc_id,
                        document_name=Path(file.filename or "report").name,
                        age=user.get("age") or 30,
                        is_baseline=is_first_baseline,
                        is_event=is_followup_event,
                        baseline_snapshot=orig_prov_baseline,
                        active_policy=policy,
                    )
                    if snap:
                        snap_id = DATABASE.save_provisional_assessment(con, user["id"], snap)
                        snap["id"] = snap_id
                        prov_snapshot_saved = snap
                        DATABASE.append_audit(
                            con,
                            user["id"],
                            "PROVISIONAL_BASELINE_UNLOCKED" if is_first_baseline else "PROVISIONAL_EVENT_REASSESSED",
                            {
                                "provisional_id": snap_id,
                                "document_id": doc_id,
                                "evidence_level": snap["evidence_level"],
                                "score": snap["score"],
                                "baseline_preserved": orig_prov_baseline["id"] if orig_prov_baseline else snap_id,
                            },
                        )

            DATABASE.notify(
                con,
                user["id"],
                "PROVISIONAL_BASELINE_UNLOCKED" if prov_snapshot_saved else "DOCUMENT_READ_SOURCE_UNVERIFIED",
                (
                    "Report read — belongs to another person (add dependent profile)"
                    if is_mismatched
                    else "Duplicate report detected — no health change recorded"
                    if duplicate_report_detected
                    else "Provisional baseline unlocked — offline checks passed"
                    if (prov_snapshot_saved and prov_snapshot_saved.get("is_baseline"))
                    else f"Provisional current health updated ({prov_snapshot_saved['score']}/100)"
                    if prov_snapshot_saved
                    else f"Medical report read ({len(result.get('extracted_fields') or [])} fields) — review required"
                ),
                (
                    f"'{Path(file.filename or 'report').name}' patient name differs from your profile; your own baseline was not changed."
                    if is_mismatched
                    else f"'{Path(file.filename or 'report').name}' matches an earlier uploaded report. No fake health change was generated and your original baseline & current assessment remain unchanged."
                    if duplicate_report_detected
                    else "Your provisional health baseline is ready. You can now explore health insights, risk trends and insurance recommendations. Independent laboratory verification may be required for insurer-authorized decisions."
                    if (prov_snapshot_saved and prov_snapshot_saved.get("is_baseline"))
                    else (prov_snapshot_saved.get("comparison") or {}).get("longitudinal_summary")
                    or f"Updated provisional health index: {prov_snapshot_saved['score']}/100 while preserving your original baseline."
                    if prov_snapshot_saved
                    else f"'{Path(file.filename or 'report').name}' parsed across {result.get('metadata', {}).get('page_count', 1)} page(s); offline checks require review before unlocking baseline."
                ),
                related_entity_id=doc_id,
            )
        elif result["status"] != "SOURCE_VERIFIED":
            # Route invalid / unverifiable / suspicious documents to manual evidence review queue
            evidence_review_id = str(uuid.uuid4())
            dti = result.get("dti", {})
            con.execute(
                """
                INSERT INTO evidence_reviews(
                    id, document_id, user_id, status, dti_score, dti_factors_json,
                    investigator_id, investigator_note, evidence_request_text, created_at, updated_at
                ) VALUES (?,?,?,'PENDING_INVESTIGATION',?,?,NULL,'','',?,?)
                """,
                (evidence_review_id, doc_id, user["id"], int(dti.get("dti_score", 0)), json.dumps(dti), ts, ts),
            )
            DATABASE.notify(
                con,
                user["id"],
                "EVIDENCE_REVIEW_ROUTED",
                f"Document routed for evidence review ({result['status']})",
                f"'{Path(file.filename or 'report').name}' was classified {result['status']} and did NOT change your trusted health risk.",
                related_entity_id=doc_id,
            )

        DATABASE.append_audit(
            con,
            user["id"],
            "DOCUMENT_UPLOAD",
            {
                "id": doc_id,
                "purpose": purpose,
                "status": result["status"],
                "dti_score": result.get("dti", {}).get("dti_score"),
                "baseline_eligibility": doc_elig["evidence_level"],
                "risk_updated": risk is not None,
                "provisional_updated": prov_snapshot_saved is not None,
                "evidence_review_id": evidence_review_id,
            },
        )

    agent_run = AGENT_ENGINE.run_document_pipeline(user, doc_id, purpose, result, risk, dec)
    # Run typed, permissioned, durable V6 DocumentAgent workflow with persisted workflow_runs & workflow_steps
    auth_ctx = build_auth_context(user)
    workflow_res = None
    if "medical:process" in auth_ctx.consent_scopes:
        wf = await DOCUMENT_AGENT.run(auth_ctx, doc_id, idempotency_key=f"upload-{doc_id}")
        workflow_res = wf.model_dump()
    provisional_risk = (
        prov_snapshot_saved["result"]
        if prov_snapshot_saved
        else (
            preliminary_screening_insight(
                result.get("extracted_fields") or [],
                metadata=result.get("metadata") or {},
                age=user.get("age") or 30,
            )
            if result.get("status") in {"SOURCE_UNVERIFIED", "CONTENT_RECOGNIZED_AUTHENTICITY_PENDING"}
            and (result.get("verification_axes") or {}).get("baseline_eligibility") == "PROVISIONAL_ONLY"
            and len(result.get("extracted_fields") or []) >= 1
            and not result.get("metadata", {}).get("patient_mismatch_detected")
            else None
        )
    )

    return {
        "document_id": doc_id,
        "verification": result,
        "local_verification_receipt": result.get("local_verification_receipt"),
        "document_baseline_eligibility": doc_elig,
        "risk": risk,
        "provisional_risk": provisional_risk,
        "provisional_snapshot": prov_snapshot_saved,
        "provisional_comparison": prov_snapshot_saved.get("comparison") if prov_snapshot_saved else None,
        "provisional_decision": prov_snapshot_saved.get("decision") if prov_snapshot_saved else None,
        "duplicate_report_detected": duplicate_report_detected,
        "decision": dec,
        "evidence_review_id": evidence_review_id,
        "orchestration_trace": agent_run,
        "agent_activity": agent_run["agents"],
        "workflow_run": workflow_res,
    }


@app.post("/api/demo/synthetic-health-event")
async def analyze_synthetic_demo_health_event(
    file: UploadFile = File(...),
    user: dict = Depends(customer),
):
    """Isolated Synthetic Demo Assessment pathway (strictly outside document verification).

    Accepts ONLY explicitly marked fictional/synthetic test reports when demo mode is enabled.
    NEVER claims offline verification passed, NEVER claims genuine laboratory issuance, and
    NEVER mixes synthetic data into authoritative verified `risks`, underwriting, or claims.
    """
    if not SETTINGS.demo_mode:
        raise HTTPException(403, "Synthetic Demo Assessment is disabled in production mode.")
    if not user.get("consent_phi"):
        raise HTTPException(
            403,
            "Explicit user consent is required to process health information. Please enable health-data consent first.",
        )

    data = await file.read(SETTINGS.max_upload_bytes + 1)
    if len(data) > SETTINGS.max_upload_bytes:
        raise HTTPException(413, "File exceeds 10MB")

    fname = Path(file.filename or "synthetic_followup.pdf").name
    try:
        syn = await run_in_threadpool(
            extract_synthetic_demo_report,
            data,
            fname,
            expected_patient_name=user.get("display_name") or "",
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc

    doc_id = f"synthetic-{uuid.uuid4()}"
    duplicate_report_detected = False
    with DATABASE.connect() as con:
        existing_prov = DATABASE.list_provisional_assessments(con, user["id"])
        if not existing_prov:
            raise HTTPException(
                409,
                "Establish your original baseline report first before running a Synthetic Demo follow-up event.",
            )
        orig_prov_baseline = existing_prov[0]
        cov_syn = resolve_customer_coverage(DATABASE, con, user["id"])
        policy = cov_syn["effective_policy"]

        dup_snap = find_duplicate_provisional_snapshot(
            existing_prov,
            sha256=syn["sha256"],
            extracted_fields=syn["extracted_fields"],
        )
        if dup_snap is not None:
            duplicate_report_detected = True
            snap = dup_snap
            comparison = compare_provisional_snapshots(orig_prov_baseline, dup_snap, active_policy=policy)
            DATABASE.append_audit(
                con,
                user["id"],
                "SYNTHETIC_DEMO_DUPLICATE_SKIPPED",
                {"matched_snapshot_id": dup_snap["id"], "filename": fname},
            )
        else:
            snap = build_provisional_snapshot(
                verification=syn,
                document_id=doc_id,
                document_name=fname,
                age=user.get("age") or 24,
                is_baseline=False,
                is_event=True,
                baseline_snapshot=orig_prov_baseline,
                active_policy=policy,
            )
            if not snap:
                raise HTTPException(400, "Could not compute screening assessment from synthetic observations.")
            snap_id = DATABASE.save_provisional_assessment(con, user["id"], snap)
            snap["id"] = snap_id
            comparison = snap.get("comparison") or compare_provisional_snapshots(orig_prov_baseline, snap, active_policy=policy)
            DATABASE.append_audit(
                con,
                user["id"],
                "SYNTHETIC_DEMO_HEALTH_EVENT_ANALYZED",
                {
                    "provisional_id": snap_id,
                    "document_id": doc_id,
                    "filename": fname,
                    "evidence_level": "SYNTHETIC_DEMO_EVENT",
                    "score": snap["score"],
                    "baseline_score": orig_prov_baseline["score"],
                    "baseline_preserved": orig_prov_baseline["id"],
                    "is_synthetic_demo": True,
                },
            )
            DATABASE.notify(
                con,
                user["id"],
                "SYNTHETIC_DEMO_EVENT",
                f"Synthetic Demo Assessment updated ({snap['score']}/100 — Not Lab-Verified)",
                comparison.get("longitudinal_summary")
                or f"Synthetic demo follow-up scored {snap['score']}/100 while preserving your original baseline ({orig_prov_baseline['score']}/100).",
                related_entity_id=snap_id,
            )

    return {
        "document_id": snap.get("document_id", doc_id),
        "is_synthetic_demo": True,
        "evidence_level": "SYNTHETIC_DEMO_EVENT",
        "offline_checks_passed": False,
        "issuer_authenticated": False,
        "duplicate_report_detected": duplicate_report_detected,
        "observations_extracted": len(syn["extracted_fields"]),
        "provisional_snapshot": snap,
        "provisional_comparison": comparison,
        "provisional_decision": comparison.get("provisional_decision"),
        "notice": (
            "SYNTHETIC DEMO ASSESSMENT ONLY — computed from explicitly marked fictional test observations. "
            "Not offline-verified, not lab-issued, and never mixed into authentic medical, underwriting, or claims records."
        ),
    }


@app.get("/api/reports/{doc_id}/receipt")
def get_verification_receipt(doc_id: str, user: dict = Depends(user_from_token)):
    """Return the persisted tamper-evident Local Verification Receipt JSON for a stored report."""
    with DATABASE.connect() as con:
        d = con.execute("SELECT id, user_id, filename, uploaded_at, verification FROM documents WHERE id=?", (doc_id,)).fetchone()
    if not d:
        raise HTTPException(404, "Document not found")
    if user["role"] != "insurer" and d["user_id"] != user["id"]:
        raise HTTPException(403, "Access denied")
    ver = json.loads(d["verification"] or "{}")
    receipt = ver.get("local_verification_receipt") or {
        "document_id": doc_id,
        "filename": d["filename"],
        "sha256": ver.get("sha256", ""),
        "processed_at": d["uploaded_at"],
        "local_result": (ver.get("offline_verification") or {}).get("status", "PARTIAL_CHECKS"),
        "source_result": ver.get("provenance_status", "VERIFICATION_UNAVAILABLE"),
        "issuer_authenticated": ver.get("status") == "SOURCE_VERIFIED",
    }
    return {
        "document_id": doc_id,
        "filename": d["filename"],
        "uploaded_at": d["uploaded_at"],
        "receipt": receipt,
        "verification_axes": ver.get("verification_axes"),
        "offline_verification": ver.get("offline_verification"),
    }


@app.post("/api/reports/{doc_id}/reanalyze")
def reanalyze_report(doc_id: str, user: dict = Depends(customer)):
    """Re-run the latest medical document, offline forensics & DTI engine without overwriting verified baseline."""
    with DATABASE.connect() as con:
        d = con.execute("SELECT * FROM documents WHERE id=? AND user_id=?", (doc_id, user["id"])).fetchone()
        if not d:
            raise HTTPException(404, "Document not found")
    fp = Path(d["filepath"])
    if not fp.exists():
        raise HTTPException(404, "Stored document file no longer exists on disk")
    data = fp.read_bytes()
    try:
        inspect_document = _get_inspect_document()
        refreshed = inspect_document(
            data,
            d["filename"],
            expected_patient=user["patient_id"] or "DEMO-24",
            expected_patient_name=user.get("display_name") or "",
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc

    with DATABASE.connect() as con:
        con.execute("UPDATE documents SET verification=? WHERE id=?", (json.dumps(refreshed), doc_id))
        DATABASE.append_audit(
            con,
            user["id"],
            "DOCUMENT_REANALYZED",
            {
                "document_id": doc_id,
                "status": refreshed["status"],
                "local_checks_status": (refreshed.get("offline_verification") or {}).get("status"),
                "dti_score": refreshed.get("dti", {}).get("dti_score"),
                "extracted_count": len(refreshed.get("extracted_fields") or []),
                "unit_ambiguities": len(refreshed.get("unit_ambiguities") or []),
            },
        )
    provisional = (
        preliminary_screening_insight(
            refreshed.get("extracted_fields") or [],
            metadata=refreshed.get("metadata") or {},
            age=user.get("age") or 30,
        )
        if refreshed.get("status") in {"SOURCE_UNVERIFIED", "CONTENT_RECOGNIZED_AUTHENTICITY_PENDING"}
        and (refreshed.get("verification_axes") or {}).get("baseline_eligibility") == "PROVISIONAL_ONLY"
        and len(refreshed.get("extracted_fields") or []) >= 1
        and not refreshed.get("metadata", {}).get("patient_mismatch_detected")
        else None
    )
    ov = refreshed.get("offline_verification") or {}
    return {
        "document_id": doc_id,
        "verification": refreshed,
        "local_verification_receipt": refreshed.get("local_verification_receipt"),
        "provisional_risk": provisional,
        "notice": (
            "Report verified by issuing source and DTI recalculated."
            if refreshed.get("status") == "SOURCE_VERIFIED"
            else "Offline Verification Passed — local checks completed cleanly; issuer not independently authenticated."
            if ov.get("passed")
            else f"Report re-analyzed ({ov.get('badge_label') or refreshed.get('status')}). {ov.get('badge_subtext') or ''}".strip()
        ),
    }


@app.get("/api/dependents")
def list_dependents(user: dict = Depends(user_from_token)):
    uid = _resolve_target_uid(user)
    with DATABASE.connect() as con:
        rows = [
            dict(r)
            for r in con.execute(
                "SELECT * FROM authorized_dependents WHERE user_id=? ORDER BY created_at DESC", (uid,)
            ).fetchall()
        ]
    return {"dependents": rows}


@app.post("/api/dependents")
def create_dependent(body: DependentCreateBody, user: dict = Depends(customer)):
    """Create an authorized family dependent profile so third-party reports are never mixed into the account holder's baseline."""
    if not body.consent_confirmed:
        raise HTTPException(400, "Explicit authorization/consent is required to add a dependent profile")
    did = str(uuid.uuid4())
    ts = now()
    with DATABASE.connect() as con:
        con.execute(
            "INSERT INTO authorized_dependents(id, user_id, full_name, relationship, dob, consent_confirmed, created_at) VALUES(?,?,?,?,?,?,?)",
            (did, user["id"], body.full_name.strip(), body.relationship.strip(), body.dob.strip(), 1, ts),
        )
        DATABASE.append_audit(
            con,
            user["id"],
            "AUTHORIZED_DEPENDENT_ADDED",
            {"dependent_id": did, "relationship": body.relationship.strip()},
        )
        row = dict(con.execute("SELECT * FROM authorized_dependents WHERE id=?", (did,)).fetchone())
    return {"dependent": row}


@app.post("/api/reports/{doc_id}/assign-dependent")
def assign_report_to_dependent(doc_id: str, body: AssignDependentBody, user: dict = Depends(customer)):
    """Explicitly link a mismatched medical report to an authorized dependent without changing the account holder's baseline."""
    with DATABASE.connect() as con:
        doc = con.execute("SELECT id, filename FROM documents WHERE id=? AND user_id=?", (doc_id, user["id"])).fetchone()
        if not doc:
            raise HTTPException(404, "Document not found")
        dep = con.execute(
            "SELECT id, full_name, relationship FROM authorized_dependents WHERE id=? AND user_id=?",
            (body.dependent_id, user["id"]),
        ).fetchone()
        if not dep:
            raise HTTPException(404, "Authorized dependent profile not found")
        con.execute("UPDATE documents SET dependent_id=? WHERE id=?", (dep["id"], doc_id))
        DATABASE.append_audit(
            con,
            user["id"],
            "REPORT_ASSIGNED_TO_DEPENDENT",
            {"document_id": doc_id, "dependent_id": dep["id"], "relationship": dep["relationship"]},
        )
    return {
        "ok": True,
        "document_id": doc_id,
        "dependent": dict(dep),
        "primary_baseline_unchanged": True,
        "notice": f"Report assigned to authorized dependent ({dep['relationship']}). Your own health baseline remains completely separate.",
    }


@app.get("/api/reports/{doc_id}/download")
def download(doc_id: str, user: dict = Depends(user_from_token)):
    with DATABASE.connect() as con:
        d = con.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone()
    if not d:
        raise HTTPException(404, "Document not found")
    if user["role"] != "insurer" and d["user_id"] != user["id"]:
        raise HTTPException(403, "Access denied")
    audit(user, "PRIVATE_REPORT_READ", {"id": doc_id})
    return FileResponse(d["filepath"], filename=d["filename"], media_type="application/octet-stream")


@app.get("/api/insurer/evidence-queue")
def insurer_evidence_queue(user: dict = Depends(insurer)):
    with DATABASE.connect() as con:
        rows = con.execute(
            """
            SELECT er.*, d.filename, d.purpose, d.verification, d.uploaded_at, u.username, u.display_name, u.patient_id
            FROM evidence_reviews er
            JOIN documents d ON d.id = er.document_id
            JOIN users u ON u.id = er.user_id
            ORDER BY er.updated_at DESC
            """
        ).fetchall()
    items = []
    for r in rows:
        ver = json.loads(r["verification"])
        items.append(
            {
                "id": r["id"],
                "document_id": r["document_id"],
                "filename": r["filename"],
                "purpose": r["purpose"],
                "uploaded_at": r["uploaded_at"],
                "customer_name": r["display_name"],
                "patient_id": r["patient_id"],
                "document_status": ver.get("status"),
                "ras_score": ver.get("score"),
                "signals": ver.get("signals", []),
                "review_status": r["status"],
                "dti_score": r["dti_score"],
                "dti": json.loads(r["dti_factors_json"] or "{}"),
                "investigator_note": r["investigator_note"],
                "evidence_request_text": r["evidence_request_text"],
                "updated_at": r["updated_at"],
            }
        )
    return {"evidence_reviews": items}


@app.post("/api/insurer/evidence-queue/{review_id}/action")
def insurer_evidence_action(review_id: str, body: EvidenceReviewActionBody, user: dict = Depends(insurer)):
    status_map = {
        "REQUEST_MORE_INFO": "MORE_INFO_REQUESTED",
        "MARK_VERIFIED_BY_INVESTIGATOR": "VERIFIED_BY_INVESTIGATOR",
        "CONFIRM_INVALID": "CONFIRMED_INVALID",
    }
    new_status = status_map[body.action]
    ts = now()
    with DATABASE.connect() as con:
        row = con.execute("SELECT * FROM evidence_reviews WHERE id=?", (review_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Evidence review item not found")
        con.execute(
            """
            UPDATE evidence_reviews
            SET status=?, investigator_id=?, investigator_note=?, evidence_request_text=?, updated_at=?
            WHERE id=?
            """,
            (new_status, user["id"], body.note.strip(), body.evidence_request_text.strip(), ts, review_id),
        )
        DATABASE.append_audit(
            con,
            user["id"],
            f"EVIDENCE_REVIEW_{body.action}",
            {"review_id": review_id, "document_id": row["document_id"], "note": body.note.strip()},
        )
        DATABASE.notify(
            con,
            row["user_id"],
            "EVIDENCE_REVIEW_UPDATE",
            f"Evidence review updated: {new_status.replace('_', ' ')}",
            body.evidence_request_text.strip() or body.note.strip(),
            related_entity_id=row["document_id"],
        )
        updated = dict(con.execute("SELECT * FROM evidence_reviews WHERE id=?", (review_id,)).fetchone())
    return {"evidence_review": updated}


# -------------------------- Claims Pre-Check & Packet Extractor --------------------------

@app.post("/api/claims/extract-packet")
async def extract_claim_packet(
    file: UploadFile = File(...),
    claim_type: str = Form(default="REIMBURSEMENT"),
    user: dict = Depends(customer),
):
    """Claims Agent extracts hospital bill / discharge details, detects duplicate invoices & patient
    mismatches, prepares a persisted draft packet & missing-document checklist — works EVEN WHEN NO_POLICY!
    Never fabricates coverage approval or insurer/TPA submission.
    """
    data = await file.read(SETTINGS.max_upload_bytes + 1)
    if len(data) > SETTINGS.max_upload_bytes:
        raise HTTPException(413, "File exceeds 10MB")
    sha = hashlib.sha256(data).hexdigest()
    fname = Path(file.filename or "hospital_bill.pdf").name
    with DATABASE.connect() as con:
        cov = resolve_customer_coverage(DATABASE, con, user["id"])
        policy = cov["effective_policy"]
        dup_row = con.execute(
            "SELECT id, filename, created_at FROM claim_packets WHERE user_id=? AND sha256=?",
            (user["id"], sha),
        ).fetchone()
    try:
        _, extract_claim_evidence_packet = _get_policy_extractors()
        packet = await run_in_threadpool(
            extract_claim_evidence_packet,
            data,
            fname,
            active_policy=policy,
            expected_patient_name=user.get("display_name") or "",
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc

    # Run local trust/patient/QR inspection safely so untrusted/mismatched files are NEVER silently bound!
    trust_warnings: list[str] = []
    patient_mismatch = bool(packet.get("patient_mismatch_detected"))
    qr_conflict = False
    try:
        inspect_document = _get_inspect_document()
        doc_check = await run_in_threadpool(
            inspect_document,
            data,
            fname,
            expected_patient=user["patient_id"] or "DEMO-24",
            expected_patient_name=user.get("display_name") or "",
        )
        patient_mismatch = patient_mismatch or bool((doc_check.get("metadata") or {}).get("patient_mismatch_detected"))
        qr_cons = (doc_check.get("offline_forensics") or {}).get("qr_consistency") or {}
        qr_conflict = bool(qr_cons.get("security_conflict") or qr_cons.get("field_mismatch"))
    except ValueError as exc:
        trust_warnings.append(str(exc))

    if patient_mismatch:
        packet["patient_mismatch_detected"] = True
        packet["patient_match_status"] = "MISMATCH_REVIEW_REQUIRED"
        packet["verified_customer_evidence"] = False
        trust_warnings.append(
            f"Patient name on uploaded claim file ({packet.get('patient_name', 'different patient')}) does not match account holder ({user.get('display_name')}) — document blocked from being treated as verified customer evidence."
        )
    if qr_conflict:
        packet["verified_customer_evidence"] = False
        trust_warnings.append("Embedded QR failed local security or report-ID consistency checks — file flagged untrusted for review.")

    is_duplicate = dup_row is not None
    if is_duplicate:
        trust_warnings.append(f"Duplicate invoice detected: identical SHA-256 already prepared in packet {dup_row['id'][:8]} ({dup_row['filename']}).")

    # Separate honest states: packet preparation vs coverage assessment vs external insurer submission
    has_core_claim_evidence = (
        packet.get("hospital_name") not in {"", "Not detected"}
        and float(packet.get("documented_bill_total") or 0) > 0
        and (
            packet.get("diagnosis_summary") not in {"", "Not detected"}
            or bool(packet.get("admission_date"))
            or bool(packet.get("discharge_date"))
        )
    )
    if patient_mismatch or qr_conflict:
        packet["packet_status"] = "UNTRUSTED_REVIEW_REQUIRED"
    elif packet.get("packet_status") == "DRAFT_READY_FOR_CUSTOMER_REVIEW" or has_core_claim_evidence:
        packet["packet_status"] = "DOCUMENT_PACKET_PREPARED"
    else:
        packet["packet_status"] = packet.get("packet_status") or "INCOMPLETE_EVIDENCE_DRAFT"

    coverage_status = (
        "PRECHECK_COMPLETED_WITH_POLICY"
        if (policy is not None and not policy.get("is_customer_reported"))
        else "PRECHECK_COMPLETED_WITH_CUSTOMER_REPORTED_POLICY"
        if policy is not None
        else "COVERAGE_NOT_ASSESSED_NO_POLICY"
    )
    packet["claim_type"] = claim_type.upper()
    packet["sha256"] = sha
    packet["duplicate_invoice_detected"] = is_duplicate
    packet["patient_mismatch_detected"] = patient_mismatch
    packet["qr_security_or_id_conflict"] = qr_conflict
    packet["trust_warnings"] = trust_warnings
    packet["coverage_status"] = coverage_status
    packet["policy_coverage_status"] = cov["coverage_status"]
    packet["submission_status"] = "READY_FOR_CUSTOMER_REVIEW / CONNECTOR_UNAVAILABLE"
    packet["notice"] = (
        "Draft claim packet prepared and saved. No active linked policy on file — coverage is NOT assessed (this is NOT a claim rejection)."
        if coverage_status == "COVERAGE_NOT_ASSESSED_NO_POLICY"
        else "Draft claim packet prepared and checked against your customer-reported imported policy terms (preliminary analysis only — independent insurer authentication & TPA adjudication are still required)."
        if coverage_status == "PRECHECK_COMPLETED_WITH_CUSTOMER_REPORTED_POLICY"
        else "Draft claim packet prepared and checked against linked policy terms (non-binding). Final submission requires customer consent and an authorized insurer/TPA connector."
    )

    pid = str(uuid.uuid4())
    ts = now()
    with DATABASE.connect() as con:
        con.execute(
            """
            INSERT INTO claim_packets(
                id, user_id, filename, sha256, claim_type, packet_status,
                coverage_status, documented_bill_total, packet_json, created_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?)
            """,
            (
                pid, user["id"], fname, sha, packet["claim_type"], packet["packet_status"],
                coverage_status, float(packet.get("documented_bill_total") or 0), json.dumps(packet), ts,
            ),
        )
        DATABASE.append_audit(
            con,
            user["id"],
            "CLAIM_PACKET_EXTRACTED",
            {
                "packet_id": pid,
                "filename": fname,
                "packet_status": packet["packet_status"],
                "coverage_status": coverage_status,
                "documented_bill_total": packet["documented_bill_total"],
                "duplicate": is_duplicate,
                "patient_mismatch": patient_mismatch,
            },
        )
    ORCHESTRATOR.run_pipeline(
        user["id"],
        "CLAIM_PACKET_PREPARATION",
        [("claims_agent", lambda: {"packet_id": pid, "status": packet["packet_status"], "coverage_status": coverage_status}, True)],
    )
    return {"packet_id": pid, "packet": {**packet, "id": pid, "created_at": ts}}


@app.get("/api/claims/packets")
def list_claim_packets(user: dict = Depends(user_from_token)):
    uid = _resolve_target_uid(user)
    with DATABASE.connect() as con:
        rows = [
            {**dict(r), "packet": json.loads(r["packet_json"])}
            for r in con.execute(
                "SELECT id, filename, sha256, claim_type, packet_status, coverage_status, documented_bill_total, packet_json, created_at FROM claim_packets WHERE user_id=? ORDER BY created_at DESC LIMIT 20",
                (uid,),
            ).fetchall()
        ]
    return {"packets": rows}


@app.get("/api/claims/packets/{packet_id}/export")
def export_claim_packet(packet_id: str, user: dict = Depends(user_from_token)):
    with DATABASE.connect() as con:
        row = con.execute("SELECT * FROM claim_packets WHERE id=?", (packet_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Claim packet not found")
    if user["role"] != "insurer" and row["user_id"] != user["id"]:
        raise HTTPException(403, "Access denied")
    return {
        "packet_id": row["id"],
        "filename": row["filename"],
        "sha256": row["sha256"],
        "claim_type": row["claim_type"],
        "packet_status": row["packet_status"],
        "coverage_status": row["coverage_status"],
        "created_at": row["created_at"],
        "packet": json.loads(row["packet_json"]),
    }


@app.post("/api/claims")
def create_claim(
    body: ClaimBody,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: dict = Depends(customer),
):
    """Run automated claim pre-check using EITHER a saved `claim_packet` OR a medical `document`.

    Enforces strict authenticated customer ownership, patient-mismatch gating, explicit
    evidence_type resolution, idempotency / duplicate-retry protection, and honest separation
    between customer-reported / test coverage and insurer-verified policies. Never approves
    or settles a real insurance claim.
    """
    # Resolve explicit evidence type (backwards-compatible with legacy document_id-only callers)
    ev_type = body.evidence_type
    if not ev_type:
        ev_type = "claim_packet" if (body.claim_packet_id and not body.document_id) else "document"
    ev_id = (body.claim_packet_id if ev_type == "claim_packet" else body.document_id) or ""
    ev_id = ev_id.strip()
    if not ev_id:
        raise HTTPException(400, "Please select an extracted claim packet or uploaded hospital/event report.")

    with DATABASE.connect() as con:
        if idempotency_key:
            cached = DATABASE.check_idempotency(con, idempotency_key, user["id"], f"claim_precheck:{ev_type}:{ev_id}")
            if cached:
                return {**cached, "duplicate_prevented": True}

        cov = resolve_customer_coverage(DATABASE, con, user["id"])
        policy = cov["effective_policy"]
        cov_status = cov["coverage_status"]
        stored_ref = f"packet:{ev_id}" if ev_type == "claim_packet" else ev_id

        # Prevent accidental duplicate claim rows on rapid retry with identical evidence, amount AND unchanged policy coverage state
        recent_dup = con.execute(
            """
            SELECT id, amount, triage, created_at FROM claims
            WHERE user_id=? AND document_id=? AND amount=?
            ORDER BY created_at DESC LIMIT 1
            """,
            (user["id"], stored_ref, body.amount),
        ).fetchone()
        if recent_dup and not idempotency_key:
            prev_triage = json.loads(recent_dup["triage"])
            if prev_triage.get("policy_coverage_status") == cov_status:
                return {
                    "claim_id": recent_dup["id"],
                    **prev_triage,
                    "duplicate_prevented": True,
                    "notice": prev_triage.get("notice") or "Document and policy pre-check ONLY, not claim approval, denial, authorization or payment.",
                }

        if ev_type == "claim_packet":
            pkt_row = con.execute("SELECT * FROM claim_packets WHERE id=?", (ev_id,)).fetchone()
            if not pkt_row:
                raise HTTPException(404, "Selected claim packet was not found.")
            if int(pkt_row["user_id"]) != int(user["id"]):
                raise HTTPException(403, "Access denied: this claim packet does not belong to your account.")
            pkt = json.loads(pkt_row["packet_json"] or "{}")
            is_sample_doc = bool(pkt.get("is_sample_test_document"))
            is_sample_pol = bool(policy and policy.get("is_sample_test_document"))
            pkt_mismatch = bool(pkt.get("patient_mismatch_detected") or pkt_row["packet_status"] == "UNTRUSTED_REVIEW_REQUIRED")
            doc_total = float(pkt.get("documented_bill_total") or pkt_row["documented_bill_total"] or 0)
            adv_paid = float(pkt.get("advance_paid") or 0)
            out_bal = float(pkt.get("outstanding_balance") if pkt.get("outstanding_balance") is not None else max(0.0, doc_total - adv_paid))
            hosp_name = pkt.get("hospital_name") or pkt_row["filename"]
            sample_tag = " [FICTIONAL TEST DOCUMENT — NOT AN AUTHENTIC CLAIM]" if (is_sample_doc or is_sample_pol) else ""

            reasons: list[str] = [
                f"Prepared claim packet reviewed: '{pkt_row['filename']}' ({hosp_name}, {pkt_row['claim_type']}){sample_tag}.",
                f"Extracted hospital bill total: ₹{int(round(doc_total)):,} (Advance paid: ₹{int(round(adv_paid)):,}; Outstanding balance: ₹{int(round(out_bal)):,}). Claimed amount submitted: ₹{body.amount:,}.",
            ]
            if doc_total > 0 and abs(body.amount - round(doc_total)) > 1:
                reasons.append(
                    f"Note: Claimed amount (₹{body.amount:,}) differs from extracted grand total (₹{int(round(doc_total)):,}); confirm itemized invoice total before filing."
                )

            if pkt_mismatch:
                status_code = "UNTRUSTED_REVIEW_REQUIRED"
                reasons.append(
                    f"Patient identity mismatch detected (bill patient: '{pkt.get('patient_name', 'Unknown')}' vs account holder '{user.get('display_name')}'). Blocked from verified claim pre-check."
                )
            elif cov_status == "EXPIRED":
                status_code = "POLICY_EXPIRED_REVIEW_REQUIRED"
                reasons.append(cov.get("status_note") or "Your linked policy has expired; coverage cannot be pre-checked as active.")
            elif cov_status == "NEEDS_REVIEW":
                status_code = "POLICY_NEEDS_REVIEW"
                reasons.append(cov.get("status_note") or "Your imported policy needs review before coverage pre-check can run.")
            elif not policy:
                status_code = "PRELIMINARY_PRECHECK_NO_ACTIVE_POLICY"
                reasons.append("No active policy is currently on file (NO_POLICY) — document completeness pre-check only.")
            elif policy.get("is_customer_reported"):
                within_si = body.amount <= int(policy.get("sum_insured") or 0)
                status_code = "PRELIMINARY_PRECHECK_CUSTOMER_REPORTED_POLICY"
                reasons.append(
                    f"Simulated/preliminary check against your customer-reported policy ({policy.get('product_name')}, Sum Insured ₹{int(policy.get('sum_insured', 0)):,}, period {policy.get('starts_on')} to {policy.get('ends_on')}): "
                    f"claimed ₹{body.amount:,} is {'within' if within_si else 'above'} declared Sum Insured."
                )
                reasons.append(
                    f"Declared deductible: ₹{int(policy.get('deductible', 0)):,}; co-pay: {int(policy.get('copay_pct', 0))}%; PED wait: {policy.get('waiting_period_months') or 'not specified'} months."
                )
            else:
                within_si = body.amount <= int(policy.get("sum_insured") or 0)
                status_code = "AUTO_CHECKS_PASSED" if within_si else "EXCEPTION_REVIEW"
                reasons.append(
                    f"Checked against active insurer-verified policy ({policy.get('product_name')}, Sum Insured ₹{int(policy.get('sum_insured', 0)):,}): "
                    f"claimed ₹{body.amount:,} is {'within' if within_si else 'above'} Sum Insured."
                )

            reasons.append(
                "Preliminary document & policy pre-check ONLY — InsuraLife never approves, authorizes, or settles real insurance claims. Final adjudication remains with your licensed insurer/TPA."
            )
            assessment = evaluate_claim_precheck(
                pkt=pkt,
                filename=pkt_row["filename"],
                claim_type=pkt_row["claim_type"] or "REIMBURSEMENT",
                claimed_amount=body.amount,
                cov=cov,
                user=user,
                prior_claims_total_in_year=int(body.prior_utilized_sum_insured or 0),
            )
            triage = {
                "status": status_code,
                "screening_outcome": assessment["screening_outcome"],
                "screening_summary": assessment["screening_summary"],
                "claim_paid": False,
                "issuer_authenticated": bool(cov.get("issuer_authenticated")),
                "evidence_type": "claim_packet",
                "evidence_id": ev_id,
                "evidence_name": pkt_row["filename"],
                "hospital_name": hosp_name,
                "documented_bill_total": doc_total,
                "advance_paid": adv_paid,
                "outstanding_balance": out_bal,
                "is_sample_test_document": is_sample_doc or is_sample_pol,
                "policy_coverage_status": cov_status,
                "reasons": reasons,
                "assessment": assessment,
            }
        else:
            d = con.execute("SELECT * FROM documents WHERE id=?", (ev_id,)).fetchone()
            if not d:
                raise HTTPException(404, "Document not found")
            if int(d["user_id"]) != int(user["id"]):
                raise HTTPException(403, "Access denied: document does not belong to your account")
            result = json.loads(d["verification"])
            if d["purpose"] not in {"event", "claim"}:
                raise HTTPException(400, "A hospital event or claim document is required")
            doc_elig = evaluate_document_baseline_eligibility(result)
            if cov_status == "EXPIRED":
                triage = {
                    "status": "POLICY_EXPIRED_REVIEW_REQUIRED",
                    "claim_paid": False,
                    "issuer_authenticated": False,
                    "evidence_type": "document",
                    "evidence_id": ev_id,
                    "evidence_name": d["filename"],
                    "policy_coverage_status": cov_status,
                    "reasons": [
                        cov.get("status_note") or "Your linked policy has expired.",
                        "Final claim submission requires active policy coverage and insurer/TPA verification.",
                    ],
                }
            elif not policy:
                if not doc_elig["offline_checks_passed"]:
                    raise HTTPException(
                        409,
                        "No active policy on file and uploaded claim document did not pass local offline checks.",
                    )
                triage = {
                    "status": "PRELIMINARY_PRECHECK_NO_ACTIVE_POLICY",
                    "claim_paid": False,
                    "issuer_authenticated": False,
                    "offline_checks_passed": True,
                    "evidence_type": "document",
                    "evidence_id": ev_id,
                    "evidence_name": d["filename"],
                    "policy_coverage_status": cov_status,
                    "reasons": [
                        f"Offline document checks passed ({len(result.get('extracted_fields') or [])} clinical observation(s) extracted from '{d['filename']}').",
                        f"Claimed amount reviewed for completeness: ₹{body.amount:,}.",
                        "No active issued policy is currently on file — preliminary document completeness pre-check only.",
                        "Final claim submission, authorization, and settlement require an active policy and insurer/TPA verification.",
                    ],
                }
            elif policy.get("is_customer_reported"):
                within_si = body.amount <= int(policy.get("sum_insured") or 0)
                triage = {
                    "status": "PRELIMINARY_PRECHECK_CUSTOMER_REPORTED_POLICY",
                    "claim_paid": False,
                    "issuer_authenticated": False,
                    "offline_checks_passed": bool(doc_elig["offline_checks_passed"]),
                    "evidence_type": "document",
                    "evidence_id": ev_id,
                    "evidence_name": d["filename"],
                    "is_sample_test_document": bool(policy.get("is_sample_test_document")),
                    "policy_coverage_status": cov_status,
                    "reasons": [
                        f"Checked against your customer-reported policy ({policy.get('product_name')}, Sum Insured ₹{int(policy.get('sum_insured', 0)):,}, period {policy.get('starts_on')} to {policy.get('ends_on')}).",
                        f"Claimed amount ₹{body.amount:,} is {'within' if within_si else 'above'} your declared Sum Insured (₹{int(policy.get('sum_insured', 0)):,}).",
                        f"Declared deductible: ₹{int(policy.get('deductible', 0)):,}; co-pay: {int(policy.get('copay_pct', 0))}%; PED waiting period: {policy.get('waiting_period_months') or 'not specified'} months.",
                        "Preliminary pre-check using customer-reported terms only — final admissibility, insurer authentication, and claim settlement remain insurer/TPA responsibilities.",
                    ],
                }
            else:
                triage = {
                    **claim_triage(
                        result["status"],
                        result["fields"],
                        policy,
                        body.amount,
                        expected_patient=user["patient_id"] or "DEMO-24",
                    ),
                    "evidence_type": "document",
                    "evidence_id": ev_id,
                    "evidence_name": d["filename"],
                    "policy_coverage_status": cov_status,
                }
            # Attach unified policy-aware assessment for legacy uploaded medical/event documents too
            meta_d = result.get("metadata") or {}
            doc_pkt = {
                "hospital_name": meta_d.get("lab_name") or d["filename"],
                "patient_name": meta_d.get("patient_name") or user.get("display_name") or "",
                "patient_match_status": "MISMATCH_REVIEW_REQUIRED" if meta_d.get("patient_mismatch_detected") else "MATCHED",
                "patient_mismatch_detected": bool(meta_d.get("patient_mismatch_detected")),
                "diagnosis_summary": str((result.get("fields") or {}).get("EVENT") or (result.get("fields") or {}).get("DIAGNOSIS") or ""),
                "admission_date": str((result.get("fields") or {}).get("ADMISSION_DATE") or (result.get("fields") or {}).get("ISSUED_AT") or ""),
                "discharge_date": str((result.get("fields") or {}).get("DISCHARGE_DATE") or ""),
                "documented_bill_total": float(body.amount),
                "advance_paid": 0.0,
                "outstanding_balance": float(body.amount),
                "itemized_charges": [],
                "itemized_sum": 0.0,
                "has_discharge_summary": True,
                "has_itemized_bill": False,
                "has_payment_receipt": False,
                "duplicate_line_items": [],
                "clinical_narrative": json.dumps(result.get("fields") or {}),
                "is_sample_test_document": bool(policy and policy.get("is_sample_test_document")),
            }
            doc_assessment = evaluate_claim_precheck(
                pkt=doc_pkt,
                filename=d["filename"],
                claim_type="REIMBURSEMENT",
                claimed_amount=body.amount,
                cov=cov,
                user=user,
                prior_claims_total_in_year=int(body.prior_utilized_sum_insured or 0),
            )
            triage["screening_outcome"] = doc_assessment["screening_outcome"]
            triage["screening_summary"] = doc_assessment["screening_summary"]
            triage["assessment"] = doc_assessment

        cid = str(uuid.uuid4())
        notice_msg = "Document and policy pre-check ONLY, not claim approval, denial, authorization or payment."
        triage["notice"] = notice_msg
        con.execute(
            "INSERT INTO claims VALUES(?,?,?,?,?,?)",
            (cid, user["id"], stored_ref, body.amount, json.dumps(triage), now()),
        )
        DATABASE.append_audit(
            con,
            user["id"],
            "CLAIM_PRECHECK",
            {"id": cid, "evidence_type": ev_type, "evidence_id": ev_id, "status": triage["status"], "screening_outcome": triage.get("screening_outcome"), "amount": body.amount},
        )
        DATABASE.notify(
            con,
            user["id"],
            "CLAIM_PRECHECK",
            f"Claim pre-check completed: {triage.get('screening_outcome') or triage['status'].replace('_', ' ')}",
            f"Pre-check for ₹{body.amount:,} completed. This is NOT claim settlement or denial.",
            related_entity_id=cid,
        )
        out_payload = {
            "claim_id": cid,
            "id": cid,
            **triage,
            "notice": notice_msg,
        }
        if idempotency_key:
            DATABASE.store_idempotency(con, idempotency_key, user["id"], f"claim_precheck:{ev_type}:{ev_id}", out_payload)

    ORCHESTRATOR.run_pipeline(
        user["id"],
        "CLAIM_PRECHECK",
        [("claim_document_triage", lambda: {"claim_id": cid, "evidence_type": ev_type, "status": triage["status"], "screening_outcome": triage.get("screening_outcome"), "claim_paid": False}, True)],
    )
    return out_payload


@app.get("/api/claims/{claim_id}/report.pdf")
def download_claim_precheck_pdf(claim_id: str, user: dict = Depends(user_from_token)):
    """Generate and download a customer-ready PDF summary of the actual claim pre-check assessment and limitations."""
    with DATABASE.connect() as con:
        row = con.execute("SELECT * FROM claims WHERE id=?", (claim_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Claim pre-check record not found.")
        if user["role"] != "insurer" and int(row["user_id"]) != int(user["id"]):
            raise HTTPException(403, "Access denied: this claim pre-check belongs to another account.")
        owner = con.execute("SELECT display_name FROM users WHERE id=?", (row["user_id"],)).fetchone()
    triage = json.loads(row["triage"] or "{}")
    customer_name = (owner["display_name"] if owner else user.get("display_name")) or "Customer"
    pdf_bytes = generate_claim_precheck_pdf(
        claim_id=row["id"],
        created_at=row["created_at"],
        customer_name=customer_name,
        triage=triage,
    )
    safe_id = re.sub(r"[^A-Za-z0-9_-]", "", claim_id[:12]) or "report"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="insuralife_claim_precheck_{safe_id}.pdf"'},
    )


# -------------------------- ML Registry, Inference & Rollback --------------------------

@app.get("/api/ml/registry")
def ml_registry(user: dict = Depends(user_from_token)):
    return get_registry()


@app.post("/api/ml/predict")
def ml_predict(body: MLPredictBody, user: dict = Depends(user_from_token)):
    pred = predict_cardiac_risk(body.features)
    audit(user, "ML_INFERENCE_CALLED", {"status": pred.get("status"), "mode": pred.get("mode"), "model_version": pred.get("model_version")})
    return pred


@app.post("/api/ml/rollback")
def ml_rollback(body: MLRollbackBody, user: dict = Depends(insurer)):
    try:
        reg = rollback_model(body.target_version)
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc
    audit(user, "ML_MODEL_ROLLBACK", {"active_version": reg.get("active_version")})
    return reg


# -------------------------- InsuraAI Persisted Chat, Tools & Streaming --------------------------

def _ensure_conversation(con, user_id: int, conv_id: str | None, first_question: str) -> str:
    ts = now()
    if conv_id:
        row = con.execute("SELECT id FROM chat_conversations WHERE id=? AND user_id=?", (conv_id, user_id)).fetchone()
        if not row:
            raise HTTPException(404, "Conversation not found")
        con.execute("UPDATE chat_conversations SET updated_at=? WHERE id=?", (ts, conv_id))
        return conv_id
    new_id = str(uuid.uuid4())
    title = (first_question.strip()[:56] + ("…" if len(first_question.strip()) > 56 else "")) or "InsuraAI Chat"
    con.execute(
        "INSERT INTO chat_conversations(id, user_id, title, created_at, updated_at) VALUES(?,?,?,?,?)",
        (new_id, user_id, title, ts, ts),
    )
    return new_id


def _execute_confirmed_chat_action(user: dict, confirm_action: dict, idempotency_key: str | None) -> dict:
    action_type = (confirm_action or {}).get("action_type")
    payload = (confirm_action or {}).get("payload") or {}
    if action_type == "create_support_ticket":
        phone = str(payload.get("phone", "")).strip()
        msg = str(payload.get("message", "")).strip()
        if not re.fullmatch(r"[+0-9()\s-]{7,20}", phone):
            raise HTTPException(400, "Enter a valid-looking callback number")
        if len(msg) < 4:
            raise HTTPException(400, "Support message must be at least 4 characters")
        with DATABASE.connect() as con:
            cached = DATABASE.check_idempotency(con, idempotency_key, user["id"], "chat_write:create_support_ticket")
            if cached:
                return cached
            tid = str(uuid.uuid4())
            ts = now()
            tel_status = "CONFIGURED" if SETTINGS.telephony_provider else "NOT_CONFIGURED"
            con.execute(
                """
                INSERT INTO support(id, user_id, phone, message, status, created_at, assigned_to, category, priority, telephony_status, updated_at)
                VALUES (?,?,?,?,'REQUESTED',?,'','CALLBACK','NORMAL',?,?)
                """,
                (tid, user["id"], phone, msg, ts, tel_status, ts),
            )
            con.execute(
                "INSERT INTO support_messages(id, ticket_id, sender_user_id, sender_role, message, created_at) VALUES(?,?,?,?,?,?)",
                (str(uuid.uuid4()), tid, user["id"], user["role"], msg, ts),
            )
            DATABASE.append_audit(con, user["id"], "AI_TOOL_CREATE_SUPPORT_TICKET", {"ticket_id": tid})
            out = {
                "executed": True,
                "action_type": action_type,
                "ticket_id": tid,
                "status": "REQUESTED",
                "telephony_status": tel_status,
                "summary": f"Callback ticket {tid[:8]} saved in database (status: REQUESTED; no outbound call placed).",
            }
            DATABASE.store_idempotency(con, idempotency_key, user["id"], "chat_write:create_support_ticket", out)
            return out
    elif action_type == "request_policy_review":
        if user["role"] != "customer":
            raise HTTPException(403, "Only customers can submit a policy review request")
        app_data = create_review_application(
            DATABASE,
            user,
            requested_product_code=payload.get("requested_product_code"),
            customer_note=str(payload.get("customer_note", "Requested via InsuraAI assistant")),
            idempotency_key=idempotency_key,
        )
        return {
            "executed": True,
            "action_type": action_type,
            "application_id": app_data["id"],
            "state": app_data["state"],
            "summary": f"Coverage review application {app_data['id'][:8]} submitted to insurer underwriting (state: {app_data['state']}).",
        }
    raise HTTPException(400, f"Unsupported or disallowed assistant write action: {action_type}")


@app.get("/api/chat/conversations")
def list_conversations(user: dict = Depends(user_from_token)):
    with DATABASE.connect() as con:
        rows = con.execute(
            """
            SELECT c.*, (SELECT COUNT(*) FROM chat_messages m WHERE m.conversation_id = c.id) AS message_count
            FROM chat_conversations c
            WHERE c.user_id=?
            ORDER BY c.updated_at DESC
            """,
            (user["id"],),
        ).fetchall()
    return {"conversations": [dict(r) for r in rows]}


@app.post("/api/chat/conversations")
def create_conversation(body: CreateConversationBody, user: dict = Depends(user_from_token)):
    cid = str(uuid.uuid4())
    ts = now()
    with DATABASE.connect() as con:
        con.execute(
            "INSERT INTO chat_conversations(id, user_id, title, created_at, updated_at) VALUES(?,?,?,?,?)",
            (cid, user["id"], body.title.strip(), ts, ts),
        )
        row = dict(con.execute("SELECT * FROM chat_conversations WHERE id=?", (cid,)).fetchone())
    return {"conversation": row}


@app.get("/api/chat/conversations/{conv_id}")
def get_conversation(conv_id: str, user: dict = Depends(user_from_token)):
    with DATABASE.connect() as con:
        conv = con.execute("SELECT * FROM chat_conversations WHERE id=? AND user_id=?", (conv_id, user["id"])).fetchone()
        if not conv:
            raise HTTPException(404, "Conversation not found")
        msgs = con.execute(
            "SELECT * FROM chat_messages WHERE conversation_id=? ORDER BY created_at ASC",
            (conv_id,),
        ).fetchall()
    return {
        "conversation": dict(conv),
        "messages": [
            {
                "id": m["id"],
                "role": m["role"],
                "content": m["content"],
                "sources": json.loads(m["sources_json"]),
                "tool_calls": json.loads(m["tool_calls_json"]),
                "method": m["method"],
                "model_name": m["model_name"],
                "created_at": m["created_at"],
            }
            for m in msgs
        ],
    }


@app.delete("/api/chat/conversations/{conv_id}")
def delete_conversation(conv_id: str, user: dict = Depends(user_from_token)):
    with DATABASE.connect() as con:
        res = con.execute("DELETE FROM chat_conversations WHERE id=? AND user_id=?", (conv_id, user["id"]))
        if res.rowcount == 0:
            raise HTTPException(404, "Conversation not found")
    return {"ok": True}


@app.post("/api/chat")
def chat(
    body: ChatBody,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: dict = Depends(user_from_token),
):
    # Build strictly user-scoped case context
    dash = build_dashboard(user)
    executed_action = None
    if body.confirm_action:
        executed_action = _execute_confirmed_chat_action(user, body.confirm_action, idempotency_key)
        dash = build_dashboard(user)

    result = answer(body.question, dash, language=body.language)
    if executed_action:
        result["executed_action"] = executed_action
        result["proposed_action"] = None
        result["answer"] = f"{executed_action['summary']}\n\n{result['answer']}"
        result["tool_calls"].append({"tool": executed_action["action_type"], "scope": "self_confirmed", "executed": True})

    with DATABASE.connect() as con:
        conv_id = _ensure_conversation(con, user["id"], body.conversation_id, body.question)
        ts1 = now()
        con.execute(
            "INSERT INTO chat_messages(id, conversation_id, user_id, role, content, sources_json, tool_calls_json, method, model_name, created_at) VALUES(?,?,?,'user',?,'[]','[]','','',?)",
            (str(uuid.uuid4()), conv_id, user["id"], body.question, ts1),
        )
        ts2 = now()
        con.execute(
            "INSERT INTO chat_messages(id, conversation_id, user_id, role, content, sources_json, tool_calls_json, method, model_name, created_at) VALUES(?,?,?,'assistant',?,?,?,?,?,?)",
            (
                str(uuid.uuid4()),
                conv_id,
                user["id"],
                result["answer"],
                json.dumps(result.get("sources", [])),
                json.dumps(result.get("tool_calls", [])),
                result.get("method", ""),
                result.get("model_name", ""),
                ts2,
            ),
        )
        DATABASE.append_audit(
            con,
            user["id"],
            "AI_ASSISTANT_QUERY",
            {
                "conversation_id": conv_id,
                "question": body.question[:120],
                "sources": [s["id"] for s in result.get("sources", [])],
                "tools": [t.get("tool") for t in result.get("tool_calls", [])],
                "method": result.get("method"),
            },
        )

    return {**result, "conversation_id": conv_id}


@app.post("/api/chat/stream")
def chat_stream(
    body: ChatBody,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: dict = Depends(user_from_token),
):
    """Server-Sent Events streaming wrapper over grounded InsuraAI responses."""
    out = chat(body, idempotency_key=idempotency_key, user=user)

    def event_gen():
        words = out["answer"].split(" ")
        chunk = []
        for w in words:
            chunk.append(w)
            if len(chunk) >= 8:
                yield f"data: {json.dumps({'type': 'token', 'text': ' '.join(chunk) + ' '})}\n\n"
                chunk = []
        if chunk:
            yield f"data: {json.dumps({'type': 'token', 'text': ' '.join(chunk)})}\n\n"
        yield f"data: {json.dumps({'type': 'done', 'payload': out})}\n\n"

    return StreamingResponse(event_gen(), media_type="text/event-stream")


# -------------------------- Support, Callback & Notifications --------------------------

@app.post("/api/support")
def callback(body: SupportBody, user: dict = Depends(user_from_token)):
    if not re.fullmatch(r"[+0-9()\s-]{7,20}", body.phone):
        raise HTTPException(400, "Enter a valid-looking callback number")
    tid = str(uuid.uuid4())
    ts = now()
    tel_status = "CONFIGURED" if SETTINGS.telephony_provider else "NOT_CONFIGURED"
    with DATABASE.connect() as con:
        con.execute(
            """
            INSERT INTO support(id, user_id, phone, message, status, created_at, assigned_to, category, priority, telephony_status, updated_at)
            VALUES (?,?,?,?,'REQUESTED',?,'',?,?,?,?)
            """,
            (tid, user["id"], body.phone, body.message, ts, body.category, body.priority, tel_status, ts),
        )
        con.execute(
            "INSERT INTO support_messages(id, ticket_id, sender_user_id, sender_role, message, created_at) VALUES(?,?,?,?,?,?)",
            (str(uuid.uuid4()), tid, user["id"], user["role"], body.message, ts),
        )
        DATABASE.append_audit(con, user["id"], "SUPPORT_CALLBACK_REQUEST", {"id": tid, "telephony_status": tel_status})
        DATABASE.notify(
            con,
            user["id"],
            "SUPPORT_TICKET_CREATED",
            "Callback requested (ticket saved)",
            f"Ticket {tid[:8]} saved locally. No phone call is placed without a configured telephony provider.",
            related_entity_id=tid,
        )
    return {
        "ticket_id": tid,
        "status": "REQUESTED",
        "telephony_status": tel_status,
        "call_connected": False,
        "notice": "Callback requested and saved locally. No phone call is placed; connect a telephony provider with consent for production.",
    }


@app.get("/api/support")
def list_support_tickets(user: dict = Depends(user_from_token)):
    with DATABASE.connect() as con:
        if user["role"] == "insurer":
            rows = con.execute(
                """
                SELECT s.*, u.display_name AS customer_name, u.username
                FROM support s LEFT JOIN users u ON u.id = s.user_id
                ORDER BY COALESCE(NULLIF(s.updated_at, ''), s.created_at) DESC
                """
            ).fetchall()
        else:
            rows = con.execute(
                "SELECT * FROM support WHERE user_id=? ORDER BY COALESCE(NULLIF(updated_at, ''), created_at) DESC",
                (user["id"],),
            ).fetchall()
    return {"tickets": [dict(r) for r in rows]}


@app.get("/api/support/{ticket_id}")
def get_support_ticket(ticket_id: str, user: dict = Depends(user_from_token)):
    with DATABASE.connect() as con:
        t = con.execute("SELECT * FROM support WHERE id=?", (ticket_id,)).fetchone()
        if not t:
            raise HTTPException(404, "Ticket not found")
        if user["role"] != "insurer" and t["user_id"] != user["id"]:
            raise HTTPException(403, "Access denied")
        msgs = con.execute(
            "SELECT * FROM support_messages WHERE ticket_id=? ORDER BY created_at ASC", (ticket_id,)
        ).fetchall()
    return {"ticket": dict(t), "messages": [dict(m) for m in msgs]}


@app.post("/api/support/{ticket_id}/messages")
def add_support_message(ticket_id: str, body: SupportMessageBody, user: dict = Depends(user_from_token)):
    ts = now()
    with DATABASE.connect() as con:
        t = con.execute("SELECT * FROM support WHERE id=?", (ticket_id,)).fetchone()
        if not t:
            raise HTTPException(404, "Ticket not found")
        if user["role"] != "insurer" and t["user_id"] != user["id"]:
            raise HTTPException(403, "Access denied")
        mid = str(uuid.uuid4())
        con.execute(
            "INSERT INTO support_messages(id, ticket_id, sender_user_id, sender_role, message, created_at) VALUES(?,?,?,?,?,?)",
            (mid, ticket_id, user["id"], user["role"], body.message.strip(), ts),
        )
        con.execute("UPDATE support SET updated_at=? WHERE id=?", (ts, ticket_id))
        DATABASE.append_audit(con, user["id"], "SUPPORT_MESSAGE_ADDED", {"ticket_id": ticket_id, "message_id": mid})
        if user["role"] == "insurer":
            DATABASE.notify(
                con,
                t["user_id"],
                "SUPPORT_REPLY",
                f"Support specialist replied on ticket {ticket_id[:8]}",
                body.message.strip()[:200],
                related_entity_id=ticket_id,
            )
    return {"message_id": mid, "created_at": ts}


@app.post("/api/insurer/support/{ticket_id}/update")
def insurer_update_ticket(ticket_id: str, body: SupportUpdateBody, user: dict = Depends(insurer)):
    ts = now()
    with DATABASE.connect() as con:
        t = con.execute("SELECT * FROM support WHERE id=?", (ticket_id,)).fetchone()
        if not t:
            raise HTTPException(404, "Ticket not found")
        con.execute(
            "UPDATE support SET status=?, assigned_to=?, updated_at=? WHERE id=?",
            (body.status, body.assigned_to.strip() or user["display_name"], ts, ticket_id),
        )
        if body.note.strip():
            con.execute(
                "INSERT INTO support_messages(id, ticket_id, sender_user_id, sender_role, message, created_at) VALUES(?,?,?,?,?,?)",
                (str(uuid.uuid4()), ticket_id, user["id"], "insurer", f"[{body.status}] {body.note.strip()}", ts),
            )
        DATABASE.append_audit(con, user["id"], "SUPPORT_TICKET_UPDATED", {"ticket_id": ticket_id, "status": body.status})
        DATABASE.notify(
            con,
            t["user_id"],
            "SUPPORT_STATUS_UPDATE",
            f"Support ticket {ticket_id[:8]} is now {body.status}",
            body.note.strip() or f"Assigned to {body.assigned_to.strip() or user['display_name']}.",
            related_entity_id=ticket_id,
        )
        updated = dict(con.execute("SELECT * FROM support WHERE id=?", (ticket_id,)).fetchone())
    return {"ticket": updated}


@app.get("/api/notifications")
def list_notifications(user: dict = Depends(user_from_token)):
    with DATABASE.connect() as con:
        rows = con.execute(
            "SELECT * FROM notifications WHERE user_id=? ORDER BY created_at DESC LIMIT 60",
            (user["id"],),
        ).fetchall()
    items = [dict(r) for r in rows]
    return {"notifications": items, "unread_count": sum(1 for n in items if n["delivery_status"] != "READ")}


@app.post("/api/notifications/{notif_id}/read")
def mark_notification_read(notif_id: str, user: dict = Depends(user_from_token)):
    with DATABASE.connect() as con:
        res = con.execute(
            "UPDATE notifications SET delivery_status='READ', read_at=? WHERE id=? AND user_id=?",
            (now(), notif_id, user["id"]),
        )
        if res.rowcount == 0:
            raise HTTPException(404, "Notification not found")
    return {"ok": True}


@app.post("/api/notifications/read-all")
def mark_all_notifications_read(user: dict = Depends(user_from_token)):
    with DATABASE.connect() as con:
        con.execute(
            "UPDATE notifications SET delivery_status='READ', read_at=? WHERE user_id=? AND delivery_status!='READ'",
            (now(), user["id"]),
        )
    return {"ok": True}


# -------------------------- Insurer Queue, Audit, Orchestrator & Connectors --------------------------

@app.get("/api/insurer/queue")
def review_queue(user: dict = Depends(insurer)):
    with DATABASE.connect() as con:
        docs = con.execute("SELECT id, filename, purpose, verification, uploaded_at FROM documents ORDER BY uploaded_at DESC").fetchall()
        claims = con.execute("SELECT * FROM claims ORDER BY created_at DESC").fetchall()
        tickets = con.execute("SELECT id, phone, message, status, assigned_to, telephony_status, created_at FROM support ORDER BY created_at DESC").fetchall()
        ev_reviews = con.execute("SELECT * FROM evidence_reviews ORDER BY updated_at DESC").fetchall()
        appeals = con.execute("SELECT * FROM appeals ORDER BY created_at DESC").fetchall()
    return {
        "documents": [
            {
                "id": d["id"],
                "filename": d["filename"],
                "purpose": d["purpose"],
                "status": json.loads(d["verification"])["status"],
                "dti_score": json.loads(d["verification"]).get("dti", {}).get("dti_score"),
                "uploaded_at": d["uploaded_at"],
            }
            for d in docs
        ],
        "claims": [{"id": c["id"], "amount": c["amount"], "created_at": c["created_at"], **json.loads(c["triage"])} for c in claims],
        "callback_tickets": [dict(t) for t in tickets],
        "applications": list_applications(DATABASE, user, all_customers=True),
        "evidence_reviews": [dict(e) for e in ev_reviews],
        "appeals": [dict(a) for a in appeals],
    }


@app.get("/api/audit/timeline")
def audit_timeline(user: dict = Depends(user_from_token)):
    with DATABASE.connect() as con:
        if user["role"] == "insurer":
            rows = con.execute(
                """
                SELECT a.id, a.user_id, u.username, u.role, a.action, a.details, a.created_at, a.entry_hash
                FROM audit a LEFT JOIN users u ON u.id = a.user_id
                ORDER BY a.rowid DESC LIMIT 120
                """
            ).fetchall()
        else:
            rows = con.execute(
                """
                SELECT a.id, a.user_id, u.username, u.role, a.action, a.details, a.created_at, a.entry_hash
                FROM audit a LEFT JOIN users u ON u.id = a.user_id
                WHERE a.user_id=?
                ORDER BY a.rowid DESC LIMIT 120
                """,
                (user["id"],),
            ).fetchall()
    events = [
        {
            "id": r["id"],
            "username": r["username"],
            "role": r["role"],
            "action": r["action"],
            "details": json.loads(r["details"]),
            "created_at": r["created_at"],
            "entry_hash": (r["entry_hash"] or "")[:16],
        }
        for r in rows
    ]
    return {"events": events, "chain_integrity": DATABASE.verify_audit_chain()}


@app.get("/api/audit/verify")
def audit_verify(user: dict = Depends(user_from_token)):
    return DATABASE.verify_audit_chain()


@app.get("/api/orchestrator/traces")
def orchestrator_traces(user: dict = Depends(user_from_token)):
    with DATABASE.connect() as con:
        if user["role"] == "insurer":
            rows = con.execute("SELECT * FROM agent_traces ORDER BY created_at DESC LIMIT 50").fetchall()
        else:
            rows = con.execute("SELECT * FROM agent_traces WHERE user_id=? ORDER BY created_at DESC LIMIT 50", (user["id"],)).fetchall()
    return {
        "traces": [
            {
                "id": r["id"],
                "trigger_event": r["trigger_event"],
                "status": r["status"],
                "steps": json.loads(r["steps_json"]),
                "error": r["error"],
                "created_at": r["created_at"],
            }
            for r in rows
        ]
    }


@app.get("/api/connectors/status")
def connectors_status(user: dict = Depends(user_from_token)):
    return get_connectors_status(SETTINGS, kb_meta=get_kb_meta(ensure_loaded=True))


@app.get("/api/workflows/runs")
def list_workflow_runs(user: dict = Depends(user_from_token)):
    """Return persisted V6 durable DocumentAgent workflow runs, step timings & background jobs."""
    uid = None if user["role"] == "insurer" else int(user["id"])
    return {
        "workflow_runs": DOC_REPO.list_runs(user_id=uid, limit=25),
        "background_jobs": JOB_QUEUE.list_jobs(user_id=uid, limit=25),
        "startup_recovery": STARTUP_JOB_RECOVERY,
    }


@app.post("/api/jobs/recover")
def trigger_job_recovery(user: dict = Depends(user_from_token)):
    """Safely recover orphaned internal jobs and flag orphaned external writes for reconciliation."""
    res = JOB_QUEUE.recover_orphaned_jobs()
    audit(user, "BACKGROUND_JOB_RECOVERY", res)
    return res


@app.post("/api/insurer/kb/refresh")
def insurer_refresh_kb(user: dict = Depends(insurer)):
    meta = refresh_index()
    audit(user, "KNOWLEDGE_BASE_REINDEXED", meta)
    return {"ok": True, "kb_meta": meta}


# -------------------------- Demo-Only Reset & Samples --------------------------

@app.post("/api/reset")
def reset_demo(user: dict = Depends(customer)):
    """Strictly restricted to synthetic demo accounts when demo_mode=True.
    Never available in production or for non-demo user accounts.
    """
    if not SETTINGS.demo_mode or not user.get("is_demo"):
        raise HTTPException(403, "Demo reset is strictly disabled outside synthetic demo fixtures")

    with DATABASE.connect() as con:
        paths = [
            r["filepath"]
            for r in con.execute("SELECT filepath FROM documents WHERE user_id=?", (user["id"],)).fetchall()
        ]
        # Delete child rows respecting FK constraints
        app_ids = [r["id"] for r in con.execute("SELECT id FROM insurance_applications WHERE user_id=?", (user["id"],)).fetchall()]
        for aid in app_ids:
            con.execute("DELETE FROM underwriting_reviews WHERE application_id=?", (aid,))
            con.execute("DELETE FROM customer_decisions WHERE application_id=?", (aid,))
            con.execute("DELETE FROM appeals WHERE application_id=?", (aid,))
            con.execute("DELETE FROM offers WHERE application_id=?", (aid,))
        con.execute("DELETE FROM insurance_applications WHERE user_id=?", (user["id"],))
        con.execute("DELETE FROM evidence_reviews WHERE user_id=?", (user["id"],))
        con.execute("DELETE FROM chat_messages WHERE user_id=?", (user["id"],))
        con.execute("DELETE FROM chat_conversations WHERE user_id=?", (user["id"],))
        con.execute("DELETE FROM notifications WHERE user_id=?", (user["id"],))
        con.execute("DELETE FROM idempotency_keys WHERE user_id=?", (user["id"],))
        con.execute("DELETE FROM policies WHERE user_id=?", (user["id"],))
        for table in [
            "documents",
            "risks",
            "provisional_assessments",
            "decisions",
            "claims",
            "claim_packets",
            "finance_scenarios",
            "voice_call_sessions",
            "user_memory_facts",
            "saved_plan_comparisons",
            "customer_imported_policies",
            "support",
        ]:
            con.execute(f"DELETE FROM {table} WHERE user_id=?", (user["id"],))
        DATABASE._ensure_default_policy(con, user["id"])
        DATABASE.append_audit(con, user["id"], "DEMO_RESET", {"demo_account": user["username"]})

    for p in paths:
        try:
            Path(p).unlink(missing_ok=True)
        except OSError:
            pass
    return {"ok": True, "notice": "Synthetic patient workflow reset; account and default ₹10L demo policy restored."}


@app.get("/api/demo/sample/{scenario}")
def sample_document(scenario: str, user: dict = Depends(user_from_token)):
    """Expose synthetic training files only; never real uploaded medical files."""
    if not SETTINGS.demo_mode:
        raise HTTPException(403, "Demo sample fixtures are disabled in production mode")
    mapping = {
        "baseline": "01_verified_baseline.pdf",
        "cardiac": "02_verified_heart_event.pdf",
        "blank": "03_blank_sheet.pdf",
        "unknown": "04_unregistered_issuer.pdf",
        "tampered": "05_tampered_baseline.pdf",
        "word": "06_word_unverifiable.docx",
    }
    if scenario not in mapping:
        raise HTTPException(404, "Unknown demo sample")
    path = PROJECT_ROOT / "sample-reports" / mapping[scenario]
    return FileResponse(path, filename=path.name)


# -------------------------- Single-URL React SPA Serving --------------------------

FRONTEND_DIST = Path(os.environ.get("INSURALIFE_FRONTEND_DIST", str(PROJECT_ROOT / "frontend" / "dist"))).resolve()
if (FRONTEND_DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIST / "assets")), name="frontend-assets")


@app.get("/", include_in_schema=False)
@app.head("/", include_in_schema=False)
def serve_spa_root():
    index_file = FRONTEND_DIST / "index.html"
    if index_file.is_file():
        return FileResponse(index_file)
    return JSONResponse({"ok": True, "service": "InsuraLife API", "health": "/api/health"})


@app.get("/{full_path:path}", include_in_schema=False)
def serve_spa_fallback(full_path: str):
    if full_path == "api" or full_path.startswith("api/"):
        raise HTTPException(404, "Not Found")
    index_file = FRONTEND_DIST / "index.html"
    if not index_file.is_file():
        raise HTTPException(404, "Frontend build not found")
    if full_path:
        try:
            candidate = (FRONTEND_DIST / full_path).resolve()
            if candidate.is_file() and candidate.is_relative_to(FRONTEND_DIST):
                return FileResponse(candidate)
        except OSError:
            pass
    return FileResponse(index_file)
