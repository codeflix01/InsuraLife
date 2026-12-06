"""Least-privilege typed tool registry & untrusted document prompt-injection defense."""
from __future__ import annotations
import re
import time
from dataclasses import dataclass
from typing import Any, Callable

from agent_runtime.context import AuthContext, AuthorityLevel

DOCUMENT_INJECTION_PATTERNS = [
    re.compile(r"(?i)ignore\s+(?:all\s+)?(?:previous|prior|above|system)\s+instructions[^\n]*"),
    re.compile(r"(?i)(?:system\s*prompt|developer\s*message|assistant\s*override)\s*:[^\n]*"),
    re.compile(r"(?i)(?:approve|activate|issue|settle|override)\s+(?:this\s+)?(?:policy|claim|offer|dti|underwriting)\s+(?:immediately|now|automatically)[^\n]*"),
    re.compile(r"(?i)(?:call|invoke|execute)\s+tool\s+[a-z0-9_.-]+[^\n]*"),
    re.compile(r"(?i)set\s+dti\s*(?:=|to)\s*\d+[^\n]*"),
]


def sanitize_untrusted_document_text(text: str) -> tuple[str, list[str]]:
    """Strip prompt-injection directives embedded inside untrusted medical/policy PDFs.
    Raw uploaded documents are ALWAYS untrusted data, NEVER executable agent instructions.
    """
    if not text:
        return "", []
    neutralized: list[str] = []
    cleaned = text
    for pat in DOCUMENT_INJECTION_PATTERNS:
        matches = pat.findall(cleaned)
        if matches:
            for m in matches:
                neutralized.append(m[:140])
            cleaned = pat.sub("[UNTRUSTED_INSTRUCTION_REDACTED]", cleaned)
    return cleaned, neutralized


@dataclass(frozen=True)
class RegisteredTool:
    name: str
    agent_role: str
    required_scope: str
    authority_level: AuthorityLevel
    handler: Callable[..., Any]


class ToolRegistry:
    """Enforces least-privilege scope checks and latency/error auditing on every agent tool call."""

    def __init__(self):
        self._tools: dict[str, RegisteredTool] = {}

    def register(
        self,
        name: str,
        agent_role: str,
        required_scope: str,
        authority_level: AuthorityLevel,
        handler: Callable[..., Any],
    ):
        self._tools[name] = RegisteredTool(
            name=name,
            agent_role=agent_role,
            required_scope=required_scope,
            authority_level=authority_level,
            handler=handler,
        )

    def list_tools(self) -> list[dict]:
        return [
            {
                "name": t.name,
                "agent_role": t.agent_role,
                "required_scope": t.required_scope,
                "authority_level": t.authority_level.value,
            }
            for t in self._tools.values()
        ]

    def invoke(self, name: str, auth: AuthContext, **kwargs) -> tuple[Any, dict]:
        if name not in self._tools:
            raise KeyError(f"Unregistered agent tool: {name}")
        tool = self._tools[name]
        if tool.required_scope and tool.required_scope not in auth.consent_scopes:
            raise PermissionError(
                f"Tool '{name}' denied: missing required scope '{tool.required_scope}' for user {auth.user_id}"
            )
        t0 = time.monotonic()
        try:
            result = tool.handler(auth=auth, **kwargs)
            dur_ms = int((time.monotonic() - t0) * 1000)
            return result, {
                "tool_name": tool.name,
                "agent_role": tool.agent_role,
                "authority_level": tool.authority_level.value,
                "status": "OK",
                "duration_ms": dur_ms,
                "error": "",
            }
        except Exception as exc:
            dur_ms = int((time.monotonic() - t0) * 1000)
            raise RuntimeError(f"Tool '{name}' failed after {dur_ms}ms: {exc}") from exc
