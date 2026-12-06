"""Durable SQLite background job queue with restart crash recovery.

Safely handles orphaned RUNNING jobs after a server restart:
- Idempotent internal jobs (e.g., report analysis) are reset to RECOVERED_PENDING for safe replay.
- Non-idempotent external write jobs (e.g., provider submission) are NEVER blindly duplicated;
  they transition to NEEDS_RECONCILIATION so status is polled rather than submitted twice!
"""
from __future__ import annotations
import json
import sqlite3
import uuid
from db import Database, now_iso


class BackgroundJobQueue:
    def __init__(self, database: Database):
        self.db = database

    def enqueue(
        self,
        user_id: int,
        job_type: str,
        payload: dict,
        idempotency_key: str,
        is_external_write: bool = False,
        max_attempts: int = 3,
    ) -> dict:
        ts = now_iso()
        jid = str(uuid.uuid4())
        with self.db.connect() as con:
            existing = con.execute(
                "SELECT * FROM background_jobs WHERE user_id=? AND job_type=? AND idempotency_key=?",
                (user_id, job_type, idempotency_key),
            ).fetchone()
            if existing:
                d = dict(existing)
                d["payload"] = json.loads(d.pop("payload_json", "{}"))
                d["deduplicated"] = True
                return d
            con.execute(
                """
                INSERT INTO background_jobs(
                    id, user_id, job_type, payload_json, status, attempts, max_attempts,
                    idempotency_key, is_external_write, last_error, created_at, updated_at
                ) VALUES (?,?,?,?,'PENDING',0,?,?,?,?,?,?)
                """,
                (
                    jid, user_id, job_type, json.dumps(payload, default=str),
                    max_attempts, idempotency_key, 1 if is_external_write else 0, "", ts, ts,
                ),
            )
            row = con.execute("SELECT * FROM background_jobs WHERE id=?", (jid,)).fetchone()
        d = dict(row)
        d["payload"] = json.loads(d.pop("payload_json", "{}"))
        d["deduplicated"] = False
        return d

    def mark_running(self, job_id: str):
        with self.db.connect() as con:
            con.execute(
                "UPDATE background_jobs SET status='RUNNING', attempts=attempts+1, updated_at=? WHERE id=?",
                (now_iso(), job_id),
            )

    def mark_completed(self, job_id: str):
        with self.db.connect() as con:
            con.execute(
                "UPDATE background_jobs SET status='COMPLETED', updated_at=? WHERE id=?",
                (now_iso(), job_id),
            )

    def mark_failed(self, job_id: str, error: str):
        with self.db.connect() as con:
            con.execute(
                "UPDATE background_jobs SET status='FAILED', last_error=?, updated_at=? WHERE id=?",
                (error[:300], now_iso(), job_id),
            )

    def recover_orphaned_jobs(self) -> dict:
        """Called on server startup (and testable directly) to safely recover unfinished jobs."""
        ts = now_iso()
        requeued_internal = []
        reconcile_external = []
        with self.db.connect() as con:
            orphans = con.execute(
                "SELECT * FROM background_jobs WHERE status IN ('RUNNING', 'PENDING') ORDER BY created_at ASC"
            ).fetchall()
            for row in orphans:
                if row["is_external_write"] and row["status"] == "RUNNING":
                    # NEVER blindly re-submit an in-flight external provider write!
                    con.execute(
                        "UPDATE background_jobs SET status='NEEDS_RECONCILIATION', last_error=?, updated_at=? WHERE id=?",
                        ("Orphaned external write detected on restart — poll provider status instead of duplicate submit.", ts, row["id"]),
                    )
                    reconcile_external.append(row["id"])
                elif row["status"] == "RUNNING":
                    next_st = "RECOVERED_PENDING" if row["attempts"] < row["max_attempts"] else "DEAD_LETTER"
                    con.execute(
                        "UPDATE background_jobs SET status=?, last_error=?, updated_at=? WHERE id=?",
                        (next_st, "Recovered safely after server restart.", ts, row["id"]),
                    )
                    requeued_internal.append(row["id"])
        return {
            "checked_at": ts,
            "recovered_internal_jobs": requeued_internal,
            "external_jobs_marked_for_reconciliation": reconcile_external,
        }

    def list_jobs(self, user_id: int | None = None, limit: int = 30) -> list[dict]:
        with self.db.connect() as con:
            if user_id is not None:
                rows = con.execute(
                    "SELECT * FROM background_jobs WHERE user_id=? ORDER BY updated_at DESC LIMIT ?",
                    (user_id, limit),
                ).fetchall()
            else:
                rows = con.execute(
                    "SELECT * FROM background_jobs ORDER BY updated_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["payload"] = json.loads(d.pop("payload_json", "{}"))
            d["is_external_write"] = bool(d.get("is_external_write"))
            out.append(d)
        return out
