"""Auditable, deterministic workflow orchestrator with least-privilege steps,
retry/circuit-breaker protection, trace persistence, and explicit human gates.

The orchestrator NEVER performs uncontrolled autonomous underwriting approval,
offer issuance, claim settlement, or fraud confirmation.
"""
from __future__ import annotations
import json
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable

from db import Database, now_iso


@dataclass
class CircuitBreaker:
    failure_threshold: int = 3
    reset_seconds: float = 30.0
    failures: int = 0
    opened_at: float | None = None

    def allow(self) -> bool:
        if self.opened_at is None:
            return True
        if (time.monotonic() - self.opened_at) >= self.reset_seconds:
            self.failures = 0
            self.opened_at = None
            return True
        return False

    def record_success(self):
        self.failures = 0
        self.opened_at = None

    def record_failure(self):
        self.failures += 1
        if self.failures >= self.failure_threshold:
            self.opened_at = time.monotonic()


@dataclass
class StepRecord:
    name: str
    status: str
    attempts: int
    duration_ms: int
    human_gate_required: bool = False
    summary: dict = field(default_factory=dict)
    error: str = ""


class WorkflowOrchestrator:
    """Deterministic, auditable coordinator for document, risk, claim, and support events."""

    def __init__(self, database: Database):
        self.db = database
        self._breakers: dict[str, CircuitBreaker] = {}

    def _breaker(self, name: str) -> CircuitBreaker:
        if name not in self._breakers:
            self._breakers[name] = CircuitBreaker()
        return self._breakers[name]

    def run_pipeline(
        self,
        user_id: int | None,
        trigger_event: str,
        steps: list[tuple[str, Callable[[], dict], bool]],
        max_retries: int = 1,
    ) -> dict:
        trace_id = str(uuid.uuid4())
        records: list[dict] = []
        overall_status = "COMPLETED"
        overall_error = ""

        for step_name, fn, human_gate in steps:
            breaker = self._breaker(step_name)
            if not breaker.allow():
                rec = StepRecord(
                    name=step_name,
                    status="CIRCUIT_OPEN",
                    attempts=0,
                    duration_ms=0,
                    human_gate_required=human_gate,
                    error="Circuit breaker temporarily open after repeated failures",
                )
                records.append(rec.__dict__)
                overall_status = "DEGRADED"
                continue

            start = time.monotonic()
            attempts = 0
            last_err = ""
            out: dict[str, Any] = {}
            succeeded = False

            while attempts <= max_retries:
                attempts += 1
                try:
                    out = fn() or {}
                    breaker.record_success()
                    succeeded = True
                    break
                except Exception as exc:
                    last_err = str(exc)[:240]
                    breaker.record_failure()

            dur_ms = int((time.monotonic() - start) * 1000)
            if succeeded:
                status = "AWAITING_HUMAN_GATE" if human_gate else "OK"
                records.append(
                    StepRecord(
                        name=step_name,
                        status=status,
                        attempts=attempts,
                        duration_ms=dur_ms,
                        human_gate_required=human_gate,
                        summary=out,
                    ).__dict__
                )
            else:
                overall_status = "PARTIAL_FAILURE"
                overall_error = f"{step_name}: {last_err}"
                records.append(
                    StepRecord(
                        name=step_name,
                        status="FAILED",
                        attempts=attempts,
                        duration_ms=dur_ms,
                        human_gate_required=human_gate,
                        error=last_err,
                    ).__dict__
                )

        ts = now_iso()
        with self.db.connect() as con:
            con.execute(
                "INSERT INTO agent_traces(id, user_id, trigger_event, status, steps_json, error, created_at) VALUES(?,?,?,?,?,?,?)",
                (trace_id, user_id, trigger_event, overall_status, json.dumps(records, default=str), overall_error, ts),
            )
        return {
            "trace_id": trace_id,
            "trigger_event": trigger_event,
            "status": overall_status,
            "steps": records,
            "created_at": ts,
        }
