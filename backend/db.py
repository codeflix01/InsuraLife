"""SQLite database management, safe forward migrations, and tamper-evident audit logging."""
from __future__ import annotations
import hashlib
import hmac
import json
import secrets
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from config import Settings

SYNTHETIC_POLICY_TERMS = [
    {
        "product_code": "CARE_BASIC_V1",
        "version": 1,
        "name": "Care Basic",
        "sum_insured": 500000,
        "annual_premium": 8700,
        "deductible": 15000,
        "copay_pct": 10,
        "waiting_period_months": 36,
        "exclusions": [
            "Pre-existing diseases subject to up to 36-month waiting period per policy wording",
            "Cosmetic or experimental treatments unless medically necessary",
            "Prior diagnosed conditions are not covered retrospectively by newly added sum insured",
        ],
        "sublimits": "Room rent capped at 1% of sum insured per day (synthetic fixture).",
        "effective_from": "2025-04-01",
        "source_type": "SYNTHETIC_FIXTURE",
    },
    {
        "product_code": "CARE_PLUS_V1",
        "version": 1,
        "name": "Care Plus",
        "sum_insured": 1000000,
        "annual_premium": 14300,
        "deductible": 10000,
        "copay_pct": 0,
        "waiting_period_months": 36,
        "exclusions": [
            "Pre-existing diseases subject to up to 36-month waiting period per policy wording",
            "Specific illness waiting period (24 months) per synthetic wording",
            "Enhancement requests permitted at policy renewal only",
        ],
        "sublimits": "Single private AC room; ICU at actuals up to sum insured (synthetic fixture).",
        "effective_from": "2025-04-01",
        "source_type": "SYNTHETIC_FIXTURE",
    },
    {
        "product_code": "CARE_ADVANCE_V1",
        "version": 1,
        "name": "Care Advance",
        "sum_insured": 1500000,
        "annual_premium": 20700,
        "deductible": 5000,
        "copay_pct": 0,
        "waiting_period_months": 24,
        "exclusions": [
            "Waiting periods apply strictly to the enhanced portion of sum insured",
            "Past or in-progress claims are never retrospectively enhanced",
            "Underwriting approval required for increased sum insured",
        ],
        "sublimits": "No room rent sublimit; cardiac rehabilitation advisory included (synthetic fixture).",
        "effective_from": "2025-04-01",
        "source_type": "SYNTHETIC_FIXTURE",
    },
    {
        "product_code": "CARE_SECURE_V1",
        "version": 1,
        "name": "Care Secure",
        "sum_insured": 2000000,
        "annual_premium": 26900,
        "deductible": 0,
        "copay_pct": 0,
        "waiting_period_months": 24,
        "exclusions": [
            "Waiting periods apply strictly to the enhanced portion of sum insured",
            "Past or in-progress claims are never retrospectively enhanced",
            "Subject to insurer-authorized medical underwriting",
        ],
        "sublimits": "No room rent or ICU sublimits; restoration benefit once per policy year (synthetic fixture).",
        "effective_from": "2025-04-01",
        "source_type": "SYNTHETIC_FIXTURE",
    },
    {
        "product_code": "CARE_MAX_V1",
        "version": 1,
        "name": "Care Max",
        "sum_insured": 3000000,
        "annual_premium": 38900,
        "deductible": 0,
        "copay_pct": 0,
        "waiting_period_months": 24,
        "exclusions": [
            "Waiting periods apply strictly to the enhanced portion of sum insured",
            "Past or in-progress claims are never retrospectively enhanced",
            "Subject to insurer-authorized underwriting and policy terms",
        ],
        "sublimits": "Zero deductible, zero co-pay, global emergency advisory (synthetic fixture).",
        "effective_from": "2025-04-01",
        "source_type": "SYNTHETIC_FIXTURE",
    },
]

DEFAULT_DEMO_POLICY = {
    "policy_number": "INS-DEMO-2025-0024",
    "product_code": "CARE_PLUS_V1",
    "product_name": "Care Plus (synthetic)",
    "sum_insured": 1000000,
    "starts_on": "2025-11-12",
    "ends_on": "2027-11-12",
    "term_years": 2,
    "annual_premium": 14300,
    "deductible": 10000,
    "copay_pct": 0,
    "waiting_period_months": 36,
    "product_rule": "Enhancement requests considered at policy renewal (synthetic product rule).",
    "waiting_period_note": "Waiting periods and claim eligibility depend on issued wording; no automatic denial.",
    "exclusions": [
        "Pre-existing diseases subject to up to 36-month waiting period per policy wording",
        "No retroactive cover increase for prior or ongoing medical events",
    ],
}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def hash_password(pw: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    return salt + "$" + hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 260000).hex()


def check_password(pw: str, dbval: str) -> bool:
    try:
        salt, v = dbval.split("$", 1)
        return hmac.compare_digest(hash_password(pw, salt).split("$", 1)[1], v)
    except ValueError:
        return False


class Database:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.path: Path = settings.db_path
        self.init_and_migrate()

    @contextmanager
    def connect(self):
        con = sqlite3.connect(self.path, timeout=15)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys=ON")
        con.execute("PRAGMA journal_mode=WAL")
        try:
            yield con
            con.commit()
        except Exception:
            con.rollback()
            raise
        finally:
            con.close()

    def _column_names(self, con: sqlite3.Connection, table: str) -> set[str]:
        rows = con.execute(f"PRAGMA table_info({table})").fetchall()
        return {r["name"] for r in rows}

    def _add_column_if_missing(self, con: sqlite3.Connection, table: str, col: str, coldef: str):
        if col not in self._column_names(con, table):
            con.execute(f"ALTER TABLE {table} ADD COLUMN {col} {coldef}")

    def init_and_migrate(self):
        with self.connect() as con:
            # 1. Baseline original tables (kept strictly compatible with original schema)
            con.executescript(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version INTEGER PRIMARY KEY,
                    name TEXT NOT NULL,
                    applied_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY,
                    username TEXT UNIQUE,
                    passhash TEXT,
                    role TEXT,
                    display_name TEXT,
                    patient_id TEXT
                );
                CREATE TABLE IF NOT EXISTS documents (
                    id TEXT PRIMARY KEY,
                    user_id INTEGER,
                    purpose TEXT,
                    filename TEXT,
                    filepath TEXT,
                    verification TEXT,
                    uploaded_at TEXT,
                    FOREIGN KEY(user_id) REFERENCES users(id)
                );
                CREATE TABLE IF NOT EXISTS risks (
                    id TEXT PRIMARY KEY,
                    user_id INTEGER,
                    document_id TEXT,
                    result TEXT,
                    created_at TEXT
                );
                CREATE TABLE IF NOT EXISTS decisions (
                    id TEXT PRIMARY KEY,
                    user_id INTEGER,
                    document_id TEXT,
                    decision TEXT,
                    created_at TEXT
                );
                CREATE TABLE IF NOT EXISTS claims (
                    id TEXT PRIMARY KEY,
                    user_id INTEGER,
                    document_id TEXT,
                    amount INTEGER,
                    triage TEXT,
                    created_at TEXT
                );
                CREATE TABLE IF NOT EXISTS support (
                    id TEXT PRIMARY KEY,
                    user_id INTEGER,
                    phone TEXT,
                    message TEXT,
                    status TEXT,
                    created_at TEXT
                );
                CREATE TABLE IF NOT EXISTS audit (
                    id TEXT PRIMARY KEY,
                    user_id INTEGER,
                    action TEXT,
                    details TEXT,
                    created_at TEXT
                );
                """
            )

            applied = {
                r["version"] for r in con.execute("SELECT version FROM schema_migrations").fetchall()
            }

            if 1 not in applied:
                # Safe column extensions on existing tables
                self._add_column_if_missing(con, "users", "email", "TEXT DEFAULT ''")
                self._add_column_if_missing(con, "users", "age", "INTEGER DEFAULT 24")
                self._add_column_if_missing(con, "users", "is_demo", "INTEGER DEFAULT 1")
                self._add_column_if_missing(con, "users", "consent_phi", "INTEGER DEFAULT 1")
                self._add_column_if_missing(con, "users", "consent_updated_at", "TEXT DEFAULT ''")
                self._add_column_if_missing(con, "users", "created_at", "TEXT DEFAULT ''")

                self._add_column_if_missing(con, "risks", "is_baseline", "INTEGER DEFAULT 0")
                self._add_column_if_missing(con, "risks", "model_version", "TEXT DEFAULT 'teaching_rules_v1'")

                self._add_column_if_missing(con, "support", "assigned_to", "TEXT DEFAULT ''")
                self._add_column_if_missing(con, "support", "category", "TEXT DEFAULT 'CALLBACK'")
                self._add_column_if_missing(con, "support", "priority", "TEXT DEFAULT 'NORMAL'")
                self._add_column_if_missing(con, "support", "telephony_status", "TEXT DEFAULT 'NOT_CONFIGURED'")
                self._add_column_if_missing(con, "support", "updated_at", "TEXT DEFAULT ''")

                self._add_column_if_missing(con, "audit", "prev_hash", "TEXT DEFAULT ''")
                self._add_column_if_missing(con, "audit", "entry_hash", "TEXT DEFAULT ''")

                con.execute(
                    "INSERT INTO schema_migrations(version, name, applied_at) VALUES(?,?,?)",
                    (1, "extend_baseline_tables_for_governance_and_audit_chain", now_iso()),
                )

            if 2 not in applied:
                con.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS policy_terms (
                        product_code TEXT PRIMARY KEY,
                        version INTEGER NOT NULL DEFAULT 1,
                        name TEXT NOT NULL,
                        sum_insured INTEGER NOT NULL,
                        annual_premium INTEGER NOT NULL,
                        deductible INTEGER NOT NULL DEFAULT 0,
                        copay_pct INTEGER NOT NULL DEFAULT 0,
                        waiting_period_months INTEGER NOT NULL DEFAULT 36,
                        exclusions_json TEXT NOT NULL,
                        sublimits TEXT NOT NULL,
                        effective_from TEXT NOT NULL,
                        source_type TEXT NOT NULL DEFAULT 'SYNTHETIC_FIXTURE',
                        updated_at TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS policies (
                        id TEXT PRIMARY KEY,
                        user_id INTEGER NOT NULL,
                        policy_number TEXT NOT NULL,
                        version INTEGER NOT NULL DEFAULT 1,
                        product_code TEXT NOT NULL,
                        product_name TEXT NOT NULL,
                        sum_insured INTEGER NOT NULL,
                        annual_premium INTEGER NOT NULL,
                        deductible INTEGER NOT NULL DEFAULT 10000,
                        copay_pct INTEGER NOT NULL DEFAULT 0,
                        starts_on TEXT NOT NULL,
                        ends_on TEXT NOT NULL,
                        term_years INTEGER NOT NULL DEFAULT 2,
                        status TEXT NOT NULL DEFAULT 'ACTIVE',
                        effective_from TEXT NOT NULL,
                        waiting_period_months INTEGER NOT NULL DEFAULT 36,
                        product_rule TEXT NOT NULL,
                        waiting_period_note TEXT NOT NULL,
                        exclusions_json TEXT NOT NULL,
                        source_offer_id TEXT DEFAULT '',
                        is_synthetic INTEGER NOT NULL DEFAULT 1,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        FOREIGN KEY(user_id) REFERENCES users(id)
                    );

                    CREATE TABLE IF NOT EXISTS insurance_applications (
                        id TEXT PRIMARY KEY,
                        user_id INTEGER NOT NULL,
                        policy_id TEXT NOT NULL,
                        source_decision_id TEXT DEFAULT '',
                        source_document_id TEXT DEFAULT '',
                        state TEXT NOT NULL,
                        version INTEGER NOT NULL DEFAULT 1,
                        requested_product_code TEXT NOT NULL,
                        requested_product_name TEXT NOT NULL,
                        requested_sum_insured INTEGER NOT NULL,
                        current_sum_insured INTEGER NOT NULL,
                        eligible_date TEXT DEFAULT '',
                        renewal_only_blocked INTEGER NOT NULL DEFAULT 0,
                        recommendation_summary TEXT NOT NULL,
                        explanation_json TEXT NOT NULL,
                        customer_note TEXT DEFAULT '',
                        idempotency_key TEXT DEFAULT '',
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        FOREIGN KEY(user_id) REFERENCES users(id),
                        FOREIGN KEY(policy_id) REFERENCES policies(id)
                    );

                    CREATE TABLE IF NOT EXISTS underwriting_reviews (
                        id TEXT PRIMARY KEY,
                        application_id TEXT NOT NULL,
                        reviewer_user_id INTEGER NOT NULL,
                        decision TEXT NOT NULL,
                        reasons_json TEXT NOT NULL,
                        model_signals_json TEXT NOT NULL,
                        document_signals_json TEXT NOT NULL,
                        notes TEXT DEFAULT '',
                        created_at TEXT NOT NULL,
                        FOREIGN KEY(application_id) REFERENCES insurance_applications(id),
                        FOREIGN KEY(reviewer_user_id) REFERENCES users(id)
                    );

                    CREATE TABLE IF NOT EXISTS offers (
                        id TEXT PRIMARY KEY,
                        application_id TEXT NOT NULL,
                        user_id INTEGER NOT NULL,
                        offer_version INTEGER NOT NULL DEFAULT 1,
                        product_code TEXT NOT NULL,
                        product_name TEXT NOT NULL,
                        current_sum_insured INTEGER NOT NULL,
                        offered_sum_insured INTEGER NOT NULL,
                        offered_annual_premium INTEGER NOT NULL,
                        deductible INTEGER NOT NULL DEFAULT 0,
                        copay_pct INTEGER NOT NULL DEFAULT 0,
                        waiting_period_note TEXT NOT NULL,
                        exclusions_json TEXT NOT NULL,
                        effective_date TEXT NOT NULL,
                        expires_at TEXT NOT NULL,
                        status TEXT NOT NULL DEFAULT 'ISSUED',
                        authorized_by INTEGER NOT NULL,
                        authorization_note TEXT DEFAULT '',
                        is_synthetic INTEGER NOT NULL DEFAULT 1,
                        created_at TEXT NOT NULL,
                        FOREIGN KEY(application_id) REFERENCES insurance_applications(id),
                        FOREIGN KEY(user_id) REFERENCES users(id)
                    );

                    CREATE TABLE IF NOT EXISTS customer_decisions (
                        id TEXT PRIMARY KEY,
                        application_id TEXT NOT NULL,
                        offer_id TEXT NOT NULL,
                        user_id INTEGER NOT NULL,
                        choice TEXT NOT NULL,
                        reason TEXT DEFAULT '',
                        idempotency_key TEXT DEFAULT '',
                        created_at TEXT NOT NULL,
                        FOREIGN KEY(application_id) REFERENCES insurance_applications(id),
                        FOREIGN KEY(offer_id) REFERENCES offers(id),
                        FOREIGN KEY(user_id) REFERENCES users(id)
                    );

                    CREATE TABLE IF NOT EXISTS appeals (
                        id TEXT PRIMARY KEY,
                        application_id TEXT NOT NULL,
                        user_id INTEGER NOT NULL,
                        reason TEXT NOT NULL,
                        supporting_document_id TEXT DEFAULT '',
                        status TEXT NOT NULL DEFAULT 'SUBMITTED',
                        resolution_note TEXT DEFAULT '',
                        resolved_by INTEGER,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        FOREIGN KEY(application_id) REFERENCES insurance_applications(id),
                        FOREIGN KEY(user_id) REFERENCES users(id)
                    );

                    CREATE TABLE IF NOT EXISTS evidence_reviews (
                        id TEXT PRIMARY KEY,
                        document_id TEXT NOT NULL,
                        user_id INTEGER NOT NULL,
                        status TEXT NOT NULL DEFAULT 'PENDING_INVESTIGATION',
                        dti_score INTEGER NOT NULL DEFAULT 0,
                        dti_factors_json TEXT NOT NULL DEFAULT '{}',
                        investigator_id INTEGER,
                        investigator_note TEXT DEFAULT '',
                        evidence_request_text TEXT DEFAULT '',
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        FOREIGN KEY(document_id) REFERENCES documents(id),
                        FOREIGN KEY(user_id) REFERENCES users(id)
                    );

                    CREATE TABLE IF NOT EXISTS notifications (
                        id TEXT PRIMARY KEY,
                        user_id INTEGER NOT NULL,
                        kind TEXT NOT NULL,
                        title TEXT NOT NULL,
                        body TEXT NOT NULL,
                        related_entity_id TEXT DEFAULT '',
                        channel TEXT NOT NULL DEFAULT 'IN_APP',
                        delivery_status TEXT NOT NULL DEFAULT 'DELIVERED',
                        read_at TEXT DEFAULT '',
                        created_at TEXT NOT NULL,
                        FOREIGN KEY(user_id) REFERENCES users(id)
                    );

                    CREATE TABLE IF NOT EXISTS chat_conversations (
                        id TEXT PRIMARY KEY,
                        user_id INTEGER NOT NULL,
                        title TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        FOREIGN KEY(user_id) REFERENCES users(id)
                    );

                    CREATE TABLE IF NOT EXISTS chat_messages (
                        id TEXT PRIMARY KEY,
                        conversation_id TEXT NOT NULL,
                        user_id INTEGER NOT NULL,
                        role TEXT NOT NULL,
                        content TEXT NOT NULL,
                        sources_json TEXT NOT NULL DEFAULT '[]',
                        tool_calls_json TEXT NOT NULL DEFAULT '[]',
                        method TEXT DEFAULT '',
                        model_name TEXT DEFAULT '',
                        created_at TEXT NOT NULL,
                        FOREIGN KEY(conversation_id) REFERENCES chat_conversations(id) ON DELETE CASCADE,
                        FOREIGN KEY(user_id) REFERENCES users(id)
                    );

                    CREATE TABLE IF NOT EXISTS support_messages (
                        id TEXT PRIMARY KEY,
                        ticket_id TEXT NOT NULL,
                        sender_user_id INTEGER NOT NULL,
                        sender_role TEXT NOT NULL,
                        message TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        FOREIGN KEY(ticket_id) REFERENCES support(id) ON DELETE CASCADE
                    );

                    CREATE TABLE IF NOT EXISTS agent_traces (
                        id TEXT PRIMARY KEY,
                        user_id INTEGER,
                        trigger_event TEXT NOT NULL,
                        status TEXT NOT NULL,
                        steps_json TEXT NOT NULL,
                        error TEXT DEFAULT '',
                        created_at TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS idempotency_keys (
                        idem_key TEXT NOT NULL,
                        user_id INTEGER NOT NULL,
                        endpoint TEXT NOT NULL,
                        response_json TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        PRIMARY KEY (idem_key, user_id, endpoint)
                    );

                    CREATE TABLE IF NOT EXISTS password_reset_requests (
                        id TEXT PRIMARY KEY,
                        user_id INTEGER NOT NULL,
                        token_hash TEXT NOT NULL,
                        expires_at TEXT NOT NULL,
                        used_at TEXT DEFAULT '',
                        created_at TEXT NOT NULL,
                        FOREIGN KEY(user_id) REFERENCES users(id)
                    );
                    """
                )
                con.execute(
                    "INSERT INTO schema_migrations(version, name, applied_at) VALUES(?,?,?)",
                    (2, "policy_state_machine_offers_appeals_chat_evidence_traces", now_iso()),
                )

            if 3 not in applied:
                con.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS customer_profiles (
                        user_id INTEGER PRIMARY KEY,
                        dob TEXT DEFAULT '',
                        pin_code TEXT DEFAULT '',
                        city TEXT DEFAULT '',
                        state TEXT DEFAULT '',
                        insurance_intent TEXT DEFAULT 'NEW_POLICY',
                        sex TEXT DEFAULT '',
                        dependents_count INTEGER DEFAULT 0,
                        occupation TEXT DEFAULT '',
                        annual_budget INTEGER DEFAULT 0,
                        declared_conditions_json TEXT DEFAULT '[]',
                        existing_insurer TEXT DEFAULT '',
                        existing_policy_number TEXT DEFAULT '',
                        existing_renewal_date TEXT DEFAULT '',
                        nominee_name TEXT DEFAULT '',
                        onboarding_step INTEGER DEFAULT 1,
                        onboarding_completed INTEGER DEFAULT 0,
                        email_verified INTEGER DEFAULT 0,
                        phone_verified INTEGER DEFAULT 0,
                        baseline_categories_json TEXT DEFAULT '["HEMATOLOGY","METABOLIC_GLYCEMIC","LIPID_PROFILE","RENAL_URINALYSIS"]',
                        updated_at TEXT NOT NULL,
                        FOREIGN KEY(user_id) REFERENCES users(id)
                    );

                    CREATE TABLE IF NOT EXISTS extracted_field_corrections (
                        id TEXT PRIMARY KEY,
                        document_id TEXT NOT NULL,
                        user_id INTEGER NOT NULL,
                        field_code TEXT NOT NULL,
                        page INTEGER NOT NULL DEFAULT 1,
                        original_value TEXT NOT NULL,
                        corrected_value TEXT NOT NULL,
                        reason TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        FOREIGN KEY(document_id) REFERENCES documents(id),
                        FOREIGN KEY(user_id) REFERENCES users(id)
                    );
                    """
                )
                con.execute(
                    "INSERT INTO schema_migrations(version, name, applied_at) VALUES(?,?,?)",
                    (3, "customer_profiles_onboarding_and_field_corrections", now_iso()),
                )

            if 4 not in applied:
                con.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS policy_link_requests (
                        id TEXT PRIMARY KEY,
                        user_id INTEGER NOT NULL,
                        insurer_name TEXT NOT NULL,
                        policy_number TEXT NOT NULL,
                        renewal_date TEXT DEFAULT '',
                        declared_sum_insured INTEGER DEFAULT 0,
                        status TEXT NOT NULL DEFAULT 'PENDING_PROVIDER_VERIFICATION',
                        verification_note TEXT DEFAULT '',
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        FOREIGN KEY(user_id) REFERENCES users(id)
                    );
                    """
                )
                con.execute(
                    "INSERT INTO schema_migrations(version, name, applied_at) VALUES(?,?,?)",
                    (4, "existing_policy_link_requests_pending_provider_verification", now_iso()),
                )

            if 5 not in applied:
                con.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS workflow_runs (
                        id TEXT PRIMARY KEY,
                        user_id INTEGER NOT NULL,
                        tenant_id TEXT NOT NULL DEFAULT 'default',
                        workflow_type TEXT NOT NULL,
                        entity_id TEXT NOT NULL,
                        idempotency_key TEXT NOT NULL,
                        state TEXT NOT NULL,
                        authority_level TEXT NOT NULL DEFAULT 'AUTO_INTERNAL',
                        extraction_status TEXT DEFAULT '',
                        authenticity_status TEXT DEFAULT '',
                        assessment_scope TEXT DEFAULT '',
                        risk_assessment_id TEXT DEFAULT '',
                        next_action TEXT DEFAULT '',
                        payload_json TEXT NOT NULL DEFAULT '{}',
                        error_code TEXT DEFAULT '',
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        UNIQUE(user_id, workflow_type, idempotency_key),
                        FOREIGN KEY(user_id) REFERENCES users(id)
                    );

                    CREATE TABLE IF NOT EXISTS workflow_steps (
                        id TEXT PRIMARY KEY,
                        run_id TEXT NOT NULL,
                        step_order INTEGER NOT NULL,
                        agent_role TEXT NOT NULL,
                        tool_name TEXT NOT NULL,
                        authority_level TEXT NOT NULL DEFAULT 'AUTO_INTERNAL',
                        status TEXT NOT NULL,
                        attempts INTEGER NOT NULL DEFAULT 1,
                        duration_ms INTEGER NOT NULL DEFAULT 0,
                        model_version TEXT DEFAULT '',
                        output_json TEXT NOT NULL DEFAULT '{}',
                        error TEXT DEFAULT '',
                        created_at TEXT NOT NULL,
                        FOREIGN KEY(run_id) REFERENCES workflow_runs(id) ON DELETE CASCADE
                    );

                    CREATE TABLE IF NOT EXISTS background_jobs (
                        id TEXT PRIMARY KEY,
                        user_id INTEGER NOT NULL,
                        job_type TEXT NOT NULL,
                        payload_json TEXT NOT NULL DEFAULT '{}',
                        status TEXT NOT NULL DEFAULT 'PENDING',
                        attempts INTEGER NOT NULL DEFAULT 0,
                        max_attempts INTEGER NOT NULL DEFAULT 3,
                        idempotency_key TEXT NOT NULL,
                        is_external_write INTEGER NOT NULL DEFAULT 0,
                        last_error TEXT DEFAULT '',
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        UNIQUE(user_id, job_type, idempotency_key),
                        FOREIGN KEY(user_id) REFERENCES users(id)
                    );

                    CREATE TABLE IF NOT EXISTS extracted_policies (
                        id TEXT PRIMARY KEY,
                        user_id INTEGER NOT NULL,
                        filename TEXT NOT NULL,
                        filepath TEXT NOT NULL,
                        sha256 TEXT NOT NULL,
                        extracted_json TEXT NOT NULL,
                        verification_status TEXT NOT NULL DEFAULT 'DECLARED_POLICY_NOT_PROVIDER_VERIFIED',
                        issuer_verification_note TEXT DEFAULT '',
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        FOREIGN KEY(user_id) REFERENCES users(id)
                    );
                    """
                )
                con.execute(
                    "INSERT INTO schema_migrations(version, name, applied_at) VALUES(?,?,?)",
                    (5, "v6_durable_workflow_runs_steps_jobs_and_extracted_policies", now_iso()),
                )

            if 6 not in applied:
                con.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS authorized_dependents (
                        id TEXT PRIMARY KEY,
                        user_id INTEGER NOT NULL,
                        full_name TEXT NOT NULL,
                        relationship TEXT NOT NULL,
                        dob TEXT DEFAULT '',
                        consent_confirmed INTEGER NOT NULL DEFAULT 1,
                        created_at TEXT NOT NULL,
                        FOREIGN KEY(user_id) REFERENCES users(id)
                    );
                    """
                )
                self._add_column_if_missing(con, "documents", "dependent_id", "TEXT DEFAULT ''")
                con.execute(
                    "INSERT INTO schema_migrations(version, name, applied_at) VALUES(?,?,?)",
                    (6, "authorized_dependents_and_document_dependent_assignment", now_iso()),
                )

            if 7 not in applied:
                con.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS provisional_assessments (
                        id TEXT PRIMARY KEY,
                        user_id INTEGER NOT NULL,
                        document_id TEXT NOT NULL,
                        document_name TEXT NOT NULL,
                        sha256 TEXT NOT NULL,
                        evidence_level TEXT NOT NULL,
                        is_baseline INTEGER NOT NULL DEFAULT 0,
                        score INTEGER NOT NULL,
                        band TEXT NOT NULL,
                        observations_json TEXT NOT NULL DEFAULT '[]',
                        result_json TEXT NOT NULL DEFAULT '{}',
                        comparison_json TEXT NOT NULL DEFAULT '{}',
                        decision_json TEXT NOT NULL DEFAULT '{}',
                        created_at TEXT NOT NULL,
                        FOREIGN KEY(user_id) REFERENCES users(id)
                    );
                    """
                )
                con.execute(
                    "INSERT INTO schema_migrations(version, name, applied_at) VALUES(?,?,?)",
                    (7, "v8_provisional_offline_baseline_and_event_assessments", now_iso()),
                )

            if 8 not in applied:
                con.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS finance_scenarios (
                        id TEXT PRIMARY KEY,
                        user_id INTEGER NOT NULL,
                        title TEXT NOT NULL,
                        inputs_json TEXT NOT NULL,
                        result_json TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        FOREIGN KEY(user_id) REFERENCES users(id)
                    );

                    CREATE TABLE IF NOT EXISTS claim_packets (
                        id TEXT PRIMARY KEY,
                        user_id INTEGER NOT NULL,
                        filename TEXT NOT NULL,
                        sha256 TEXT NOT NULL,
                        claim_type TEXT NOT NULL DEFAULT 'REIMBURSEMENT',
                        packet_status TEXT NOT NULL,
                        coverage_status TEXT NOT NULL,
                        documented_bill_total REAL NOT NULL DEFAULT 0,
                        packet_json TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        FOREIGN KEY(user_id) REFERENCES users(id)
                    );

                    CREATE TABLE IF NOT EXISTS voice_call_sessions (
                        id TEXT PRIMARY KEY,
                        user_id INTEGER NOT NULL,
                        mode TEXT NOT NULL,
                        language TEXT NOT NULL DEFAULT 'en',
                        consent_recorded INTEGER NOT NULL DEFAULT 1,
                        transcript_json TEXT NOT NULL DEFAULT '[]',
                        summary TEXT NOT NULL DEFAULT '',
                        actions_json TEXT NOT NULL DEFAULT '[]',
                        support_ticket_id TEXT DEFAULT '',
                        created_at TEXT NOT NULL,
                        FOREIGN KEY(user_id) REFERENCES users(id)
                    );

                    CREATE TABLE IF NOT EXISTS user_memory_facts (
                        id TEXT PRIMARY KEY,
                        user_id INTEGER NOT NULL,
                        fact_key TEXT NOT NULL,
                        fact_value TEXT NOT NULL,
                        source TEXT NOT NULL DEFAULT 'user_chat',
                        consent_retained INTEGER NOT NULL DEFAULT 1,
                        updated_at TEXT NOT NULL,
                        UNIQUE(user_id, fact_key),
                        FOREIGN KEY(user_id) REFERENCES users(id)
                    );

                    CREATE TABLE IF NOT EXISTS saved_plan_comparisons (
                        id TEXT PRIMARY KEY,
                        user_id INTEGER NOT NULL,
                        product_id TEXT NOT NULL,
                        insurer TEXT NOT NULL,
                        product_name TEXT NOT NULL,
                        uin TEXT NOT NULL,
                        status TEXT NOT NULL DEFAULT 'SAVED',
                        note TEXT DEFAULT '',
                        created_at TEXT NOT NULL,
                        UNIQUE(user_id, product_id),
                        FOREIGN KEY(user_id) REFERENCES users(id)
                    );
                    """
                )
                con.execute(
                    "INSERT INTO schema_migrations(version, name, applied_at) VALUES(?,?,?)",
                    (8, "v8_india_finance_scenarios_claim_packets_voice_memory_plans", now_iso()),
                )

            if 9 not in applied:
                con.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS customer_imported_policies (
                        id TEXT PRIMARY KEY,
                        user_id INTEGER NOT NULL,
                        extracted_policy_id TEXT DEFAULT '',
                        insurer_name TEXT NOT NULL,
                        plan_name TEXT NOT NULL DEFAULT '',
                        policy_number TEXT NOT NULL DEFAULT '',
                        uin TEXT DEFAULT '',
                        policyholder_name TEXT DEFAULT '',
                        insured_members_json TEXT NOT NULL DEFAULT '[]',
                        sum_insured INTEGER NOT NULL DEFAULT 0,
                        annual_premium INTEGER NOT NULL DEFAULT 0,
                        payment_frequency TEXT DEFAULT '',
                        deductible INTEGER NOT NULL DEFAULT 0,
                        copay_pct INTEGER NOT NULL DEFAULT 0,
                        starts_on TEXT NOT NULL DEFAULT '',
                        ends_on TEXT NOT NULL DEFAULT '',
                        waiting_period_months INTEGER DEFAULT NULL,
                        waiting_periods_json TEXT NOT NULL DEFAULT '{}',
                        exclusions_json TEXT NOT NULL DEFAULT '[]',
                        nominee_name TEXT DEFAULT '',
                        nominee_relationship TEXT DEFAULT '',
                        coverage_status TEXT NOT NULL DEFAULT 'NEEDS_REVIEW',
                        issuer_verification_status TEXT NOT NULL DEFAULT 'UNVERIFIED_CUSTOMER_REPORTED',
                        policyholder_match_status TEXT NOT NULL DEFAULT 'UNRESOLVED',
                        is_sample_test_document INTEGER NOT NULL DEFAULT 0,
                        customer_confirmed INTEGER NOT NULL DEFAULT 0,
                        confirmed_at TEXT DEFAULT '',
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        FOREIGN KEY(user_id) REFERENCES users(id)
                    );
                    """
                )
                con.execute(
                    "INSERT INTO schema_migrations(version, name, applied_at) VALUES(?,?,?)",
                    (9, "customer_imported_policies_and_coverage_activation", now_iso()),
                )

            # Seed versioned synthetic product catalogue if empty
            ts = now_iso()
            for p in SYNTHETIC_POLICY_TERMS:
                con.execute(
                    """
                    INSERT OR IGNORE INTO policy_terms(
                        product_code, version, name, sum_insured, annual_premium,
                        deductible, copay_pct, waiting_period_months, exclusions_json,
                        sublimits, effective_from, source_type, updated_at
                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        p["product_code"],
                        p["version"],
                        p["name"],
                        p["sum_insured"],
                        p["annual_premium"],
                        p["deductible"],
                        p["copay_pct"],
                        p["waiting_period_months"],
                        json.dumps(p["exclusions"]),
                        p["sublimits"],
                        p["effective_from"],
                        p["source_type"],
                        ts,
                    ),
                )

            # Seed demo users ONLY when demo_mode is enabled
            if self.settings.demo_mode:
                demo_users = [
                    ("customer", "Demo@123", "customer", "Aarav Shah (Synthetic)", "DEMO-24", "aarav.demo@insuralife.local", 24),
                    ("insurer", "Demo@123", "insurer", "InsuraLife Claims Review", "", "underwriter.demo@insuralife.local", 0),
                ]
                for username, password, role, name, patient, email, age in demo_users:
                    existing = con.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()
                    if not existing:
                        con.execute(
                            """
                            INSERT INTO users(username, passhash, role, display_name, patient_id, email, age, is_demo, consent_phi, consent_updated_at, created_at)
                            VALUES (?,?,?,?,?,?,?,1,1,?,?)
                            """,
                            (username, hash_password(password), role, name, patient, email, age, ts, ts),
                        )

                # Ensure default active policy exists for demo customer
                cust = con.execute("SELECT id FROM users WHERE username='customer'").fetchone()
                if cust:
                    self._ensure_default_policy(con, cust["id"])

    def _ensure_default_policy(self, con: sqlite3.Connection, user_id: int, policy_number: str | None = None):
        existing = con.execute(
            "SELECT id FROM policies WHERE user_id=? AND status='ACTIVE' ORDER BY version DESC LIMIT 1",
            (user_id,),
        ).fetchone()
        if existing:
            return existing["id"]
        pid = str(uuid.uuid4())
        ts = now_iso()
        p = DEFAULT_DEMO_POLICY
        pnum = policy_number or (p["policy_number"] if user_id == 1 else f"INS-CUST-{user_id:04d}")
        con.execute(
            """
            INSERT INTO policies(
                id, user_id, policy_number, version, product_code, product_name,
                sum_insured, annual_premium, deductible, copay_pct, starts_on, ends_on,
                term_years, status, effective_from, waiting_period_months, product_rule,
                waiting_period_note, exclusions_json, source_offer_id, is_synthetic, created_at, updated_at
            ) VALUES (?,?,?,1,?,?,?,?,?,?,?,?,?,'ACTIVE',?,?,?,?,?,'',1,?,?)
            """,
            (
                pid,
                user_id,
                pnum,
                p["product_code"],
                p["product_name"],
                p["sum_insured"],
                p["annual_premium"],
                p["deductible"],
                p["copay_pct"],
                p["starts_on"],
                p["ends_on"],
                p["term_years"],
                p["starts_on"],
                p["waiting_period_months"],
                p["product_rule"],
                p["waiting_period_note"],
                json.dumps(p["exclusions"]),
                ts,
                ts,
            ),
        )
        return pid

    def get_active_policy(self, con: sqlite3.Connection, user_id: int) -> dict | None:
        """Return active policy ONLY if one genuinely exists in DB.
        NEVER auto-creates a synthetic ACTIVE policy for real registered customers!
        Only the legacy synthetic demo customer ('customer', is_demo=1) receives
        the synthetic demo policy when demo_mode=True.
        """
        row = con.execute(
            "SELECT * FROM policies WHERE user_id=? AND status='ACTIVE' ORDER BY version DESC LIMIT 1",
            (user_id,),
        ).fetchone()
        if not row:
            u = con.execute("SELECT username, is_demo FROM users WHERE id=?", (user_id,)).fetchone()
            if self.settings.demo_mode and u and u["is_demo"] == 1 and u["username"] == "customer":
                self._ensure_default_policy(con, user_id)
                row = con.execute(
                    "SELECT * FROM policies WHERE user_id=? AND status='ACTIVE' ORDER BY version DESC LIMIT 1",
                    (user_id,),
                ).fetchone()
            else:
                return None
        d = dict(row)
        d["exclusions"] = json.loads(d.pop("exclusions_json", "[]"))
        return d

    def get_or_init_profile(self, con: sqlite3.Connection, user_id: int) -> dict:
        row = con.execute("SELECT * FROM customer_profiles WHERE user_id=?", (user_id,)).fetchone()
        if not row:
            ts = now_iso()
            u = con.execute("SELECT is_demo FROM users WHERE id=?", (user_id,)).fetchone()
            is_demo = bool(u and u["is_demo"] == 1)
            con.execute(
                """
                INSERT INTO customer_profiles(
                    user_id, insurance_intent, onboarding_step, onboarding_completed, updated_at
                ) VALUES (?,?,?,?,?)
                """,
                (user_id, "EXISTING_POLICYHOLDER" if is_demo else "NEW_POLICY", 3 if is_demo else 1, 1 if is_demo else 0, ts),
            )
            row = con.execute("SELECT * FROM customer_profiles WHERE user_id=?", (user_id,)).fetchone()
        d = dict(row)
        d["declared_conditions"] = json.loads(d.pop("declared_conditions_json", "[]"))
        d["baseline_categories"] = json.loads(
            d.pop("baseline_categories_json", '["HEMATOLOGY","METABOLIC_GLYCEMIC","LIPID_PROFILE","RENAL_URINALYSIS"]')
        )
        d["onboarding_completed"] = bool(d.get("onboarding_completed"))
        d["email_verified"] = bool(d.get("email_verified"))
        d["phone_verified"] = bool(d.get("phone_verified"))
        return d

    def append_audit(self, con: sqlite3.Connection, user_id: int, action: str, details: dict) -> str:
        ts = now_iso()
        eid = str(uuid.uuid4())
        details_str = json.dumps(details, sort_keys=True, default=str)
        last = con.execute(
            "SELECT entry_hash FROM audit ORDER BY rowid DESC LIMIT 1"
        ).fetchone()
        prev_hash = (last["entry_hash"] if last and last["entry_hash"] else "GENESIS")
        payload = f"{prev_hash}|{eid}|{user_id}|{action}|{details_str}|{ts}"
        entry_hash = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        con.execute(
            "INSERT INTO audit(id, user_id, action, details, created_at, prev_hash, entry_hash) VALUES(?,?,?,?,?,?,?)",
            (eid, user_id, action, details_str, ts, prev_hash, entry_hash),
        )
        return eid

    def verify_audit_chain(self) -> dict:
        with self.connect() as con:
            rows = con.execute(
                "SELECT rowid, id, user_id, action, details, created_at, prev_hash, entry_hash FROM audit ORDER BY rowid ASC"
            ).fetchall()
        expected_prev = "GENESIS"
        checked = 0
        legacy_unhashed = 0
        for r in rows:
            if not r["entry_hash"]:
                legacy_unhashed += 1
                continue
            checked += 1
            if r["prev_hash"] != expected_prev:
                return {"valid": False, "checked": checked, "broken_at_id": r["id"], "reason": "Previous hash link mismatch"}
            payload = f"{r['prev_hash']}|{r['id']}|{r['user_id']}|{r['action']}|{r['details']}|{r['created_at']}"
            computed = hashlib.sha256(payload.encode("utf-8")).hexdigest()
            if not hmac.compare_digest(computed, r["entry_hash"]):
                return {"valid": False, "checked": checked, "broken_at_id": r["id"], "reason": "Entry hash tampered"}
            expected_prev = r["entry_hash"]
        return {"valid": True, "checked": checked, "legacy_unhashed": legacy_unhashed, "head_hash": expected_prev}

    def notify(self, con: sqlite3.Connection, user_id: int, kind: str, title: str, body: str, related_entity_id: str = "") -> str:
        nid = str(uuid.uuid4())
        con.execute(
            """
            INSERT INTO notifications(id, user_id, kind, title, body, related_entity_id, channel, delivery_status, read_at, created_at)
            VALUES (?,?,?,?,?,?,'IN_APP','DELIVERED','',?)
            """,
            (nid, user_id, kind, title, body, related_entity_id, now_iso()),
        )
        return nid

    def check_idempotency(self, con: sqlite3.Connection, idem_key: str | None, user_id: int, endpoint: str) -> dict | None:
        if not idem_key:
            return None
        row = con.execute(
            "SELECT response_json FROM idempotency_keys WHERE idem_key=? AND user_id=? AND endpoint=?",
            (idem_key, user_id, endpoint),
        ).fetchone()
        if row:
            return json.loads(row["response_json"])
        return None

    def store_idempotency(self, con: sqlite3.Connection, idem_key: str | None, user_id: int, endpoint: str, response: dict):
        if not idem_key:
            return
        con.execute(
            """
            INSERT OR IGNORE INTO idempotency_keys(idem_key, user_id, endpoint, response_json, created_at)
            VALUES (?,?,?,?,?)
            """,
            (idem_key, user_id, endpoint, json.dumps(response, default=str), now_iso()),
        )

    def list_provisional_assessments(self, con: sqlite3.Connection, user_id: int) -> list[dict]:
        rows = con.execute(
            "SELECT * FROM provisional_assessments WHERE user_id=? ORDER BY created_at ASC",
            (user_id,),
        ).fetchall()
        out = []
        for idx, r in enumerate(rows):
            res = json.loads(r["result_json"] or "{}")
            out.append({
                "id": r["id"],
                "user_id": r["user_id"],
                "document_id": r["document_id"],
                "document_name": r["document_name"],
                "sha256": r["sha256"],
                "evidence_level": r["evidence_level"],
                "is_baseline": bool(r["is_baseline"]) or idx == 0,
                "is_provisional": True,
                "score": int(r["score"]),
                "band": r["band"],
                "observations": json.loads(r["observations_json"] or "[]"),
                "result": res,
                "factors": res.get("factors") or [],
                "ml_supplementary": res.get("ml_supplementary"),
                "comparison": json.loads(r["comparison_json"] or "{}"),
                "decision": json.loads(r["decision_json"] or "{}"),
                "created_at": r["created_at"],
            })
        return out

    def save_provisional_assessment(self, con: sqlite3.Connection, user_id: int, snapshot: dict) -> str:
        pid = str(uuid.uuid4())
        con.execute(
            """
            INSERT INTO provisional_assessments(
                id, user_id, document_id, document_name, sha256, evidence_level,
                is_baseline, score, band, observations_json, result_json,
                comparison_json, decision_json, created_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                pid,
                user_id,
                snapshot["document_id"],
                snapshot["document_name"],
                snapshot.get("sha256", ""),
                snapshot["evidence_level"],
                1 if snapshot.get("is_baseline") else 0,
                int(snapshot["score"]),
                snapshot["band"],
                json.dumps(snapshot.get("observations") or [], default=str),
                json.dumps(snapshot.get("result") or {}, default=str),
                json.dumps(snapshot.get("comparison") or {}, default=str),
                json.dumps(snapshot.get("decision") or {}, default=str),
                snapshot.get("created_at") or now_iso(),
            ),
        )
        return pid
