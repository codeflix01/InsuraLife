"""Lawful external integration connector registry and live health/freshness status.
Never fabricates live connections: unconfigured external systems honestly report NOT_CONFIGURED.
"""
from __future__ import annotations
import json
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from config import Settings, PROJECT_ROOT
from integrations import (
    ABDMHIUAdapter,
    ClaimsTPAAdapter,
    DigiLockerAdapter,
    InsurerProviderAdapter,
    NABLDirectoryAdapter,
)
from policy_providers import get_provider_status


def _probe_ollama(settings: Settings) -> dict:
    if not settings.ollama_model:
        return {
            "id": "ollama_llm",
            "name": "Local Ollama LLM Provider",
            "status": "NOT_CONFIGURED",
            "source_version": "none",
            "freshness": "N/A",
            "last_success": None,
            "error": "Set OLLAMA_MODEL in backend/.env to enable local generative phrasing.",
            "note": "Deterministic grounded retrieval fallback is active.",
        }
    try:
        req = urllib.request.Request(f"{settings.ollama_url}/api/tags")
        with urllib.request.urlopen(req, timeout=2) as resp:
            data = json.load(resp)
        models = [m.get("name", "") for m in data.get("models", [])]
        matched = any(settings.ollama_model in m for m in models)
        return {
            "id": "ollama_llm",
            "name": "Local Ollama LLM Provider",
            "status": "CONFIGURED_READY" if matched else "MODEL_NOT_PULLED",
            "source_version": settings.ollama_model,
            "freshness": "LIVE_LOCAL_PROBE",
            "last_success": datetime.now(timezone.utc).isoformat(),
            "error": None if matched else f"Ollama reachable, but model '{settings.ollama_model}' not found in local tags.",
            "note": f"Endpoint: {settings.ollama_url}",
        }
    except Exception as exc:
        return {
            "id": "ollama_llm",
            "name": "Local Ollama LLM Provider",
            "status": "UNREACHABLE_FALLBACK_ACTIVE",
            "source_version": settings.ollama_model,
            "freshness": "STALE",
            "last_success": None,
            "error": str(exc)[:140],
            "note": "Falling back cleanly to deterministic grounded retrieval.",
        }


def get_connectors_status(settings: Settings, kb_meta: dict | None = None) -> dict:
    kb_dir = PROJECT_ROOT / "knowledge-base"
    kb_files = sorted(kb_dir.glob("*.md"))
    kb_mtime = (
        datetime.fromtimestamp(max(f.stat().st_mtime for f in kb_files), tz=timezone.utc).isoformat()
        if kb_files
        else None
    )
    ledger_path = PROJECT_ROOT / "backend" / "issuer_ledger.json"
    ledger_mtime = (
        datetime.fromtimestamp(ledger_path.stat().st_mtime, tz=timezone.utc).isoformat()
        if ledger_path.exists()
        else None
    )

    provider_info = get_provider_status(settings.mode)
    connectors = [
        {
            "id": "issuer_verification_api",
            "name": "Hospital / NABL Lab Verification API",
            "status": "CONFIGURED" if settings.external_issuer_api_url else "NOT_CONFIGURED",
            "diagnostic_status": "LIVE" if settings.external_issuer_api_url else ("UNCONFIGURED" if settings.mode == "PRODUCTION" else "SANDBOX"),
            "source_version": "synthetic-ledger-v1" if not settings.external_issuer_api_url else settings.external_issuer_api_url,
            "freshness": "SYNTHETIC_FIXTURE_ONLY" if not settings.external_issuer_api_url else "EXTERNAL",
            "last_success": ledger_mtime,
            "error": None if settings.external_issuer_api_url else "No external lab/NABL credentials configured; synthetic local issuer ledger active for demo fixtures only.",
            "note": "Real deployments require authenticated issuer verification endpoints or issuer-controlled PKI certificates.",
        },
        {
            "id": "insurer_product_feed",
            "name": "Insurer-Owned Product & Tariff Feed",
            "status": "CONFIGURED" if provider_info["mode"] == "LIVE" and provider_info["configured"] else ("NOT_CONFIGURED" if settings.mode == "PRODUCTION" else "LOCAL_SYNTHETIC"),
            "diagnostic_status": provider_info["diagnostic_status"],
            "source_version": provider_info["adapter"],
            "freshness": "LIVE_PARTNER" if provider_info["mode"] == "LIVE" and provider_info["configured"] else "SANDBOX_CATALOGUE",
            "last_success": kb_mtime,
            "error": None if (provider_info["mode"] == "LIVE" and provider_info["configured"]) else provider_info["note"],
            "note": "Not licensed insurer quotes or IRDAI-filed premiums unless LIVE partner credentials are configured.",
        },
        {
            "id": "policy_wording_kb",
            "name": "Approved Policy Wording Knowledge Base",
            "status": "ACTIVE_LOCAL_INDEX",
            "diagnostic_status": "LIVE",
            "source_version": (kb_meta or {}).get("version", "kb-v1"),
            "freshness": "LOCAL_MARKDOWN",
            "last_success": (kb_meta or {}).get("indexed_at") or kb_mtime,
            "error": None,
            "note": f"{len(kb_files)} approved Markdown policy documents indexed for hybrid RAG.",
        },
        {
            "id": "irdai_regulatory_feed",
            "name": "IRDAI Official Regulatory Updates",
            "status": "NOT_CONFIGURED",
            "diagnostic_status": "UNCONFIGURED",
            "source_version": "manual-2024-reference",
            "freshness": "MANUAL_REVIEW_REQUIRED",
            "last_success": None,
            "error": "No automated regulatory scraper enabled. Regulatory updates require authorized legal/compliance review before changing rules.",
            "note": "Static 2024 IRDAI reference excerpts only.",
        },
        {
            "id": "consented_wearables",
            "name": "Consented Wearable / HealthKit / ABHA Feed",
            "status": "NOT_CONFIGURED",
            "diagnostic_status": "UNCONFIGURED",
            "source_version": "none",
            "freshness": "N/A",
            "last_success": None,
            "error": "No wearable OAuth / ABHA consent gateway configured.",
            "note": "Requires explicit patient consent and clinical validation before influencing assessments.",
        },
        {
            "id": "telephony_callback",
            "name": "Telephony / Automated Callback Provider",
            "status": "CONFIGURED" if settings.telephony_provider else "NOT_CONFIGURED",
            "diagnostic_status": "LIVE" if settings.telephony_provider else "UNCONFIGURED",
            "source_version": settings.telephony_provider or "none",
            "freshness": "N/A",
            "last_success": None,
            "error": None if settings.telephony_provider else "No telephony provider configured; callback requests persist locally as 'Callback requested' tickets only.",
            "note": "Never claims 'Call connected' without an active configured telephony provider.",
        },
        {
            "id": "malware_scanner",
            "name": "Upload Malware Scanner",
            "status": "CONFIGURED" if settings.malware_scan_cmd else "NOT_CONFIGURED",
            "diagnostic_status": "LIVE" if settings.malware_scan_cmd else "UNCONFIGURED",
            "source_version": "external-cli" if settings.malware_scan_cmd else "static-hygiene-only",
            "freshness": "ON_UPLOAD",
            "last_success": None,
            "error": None if settings.malware_scan_cmd else "External AV scanner not configured; built-in magic-byte, macro, and PDF active-content checks are active.",
            "note": "Connect ClamAV or equivalent scanner via MALWARE_SCAN_CMD for production.",
        },
        {
            **_probe_ollama(settings),
            "diagnostic_status": (
                "LIVE" if _probe_ollama(settings)["status"] == "CONFIGURED_READY"
                else "UNCONFIGURED" if _probe_ollama(settings)["status"] == "NOT_CONFIGURED"
                else "ERROR"
            ),
        },
    ]

    # Include modular V6 public-DPI & partner integration adapters with honest LIVE/SANDBOX/UNAVAILABLE states
    v6_adapters = [
        DigiLockerAdapter().health(),
        ABDMHIUAdapter().health(),
        NABLDirectoryAdapter().health(),
        InsurerProviderAdapter(system_mode=settings.mode).health(),
        ClaimsTPAAdapter().health(),
    ]
    for h in v6_adapters:
        connectors.append(
            {
                "id": h.id,
                "name": h.name,
                "status": "CONFIGURED" if h.configured else "NOT_CONFIGURED",
                "diagnostic_status": "UNCONFIGURED" if h.state.value == "UNAVAILABLE" else h.state.value,
                "adapter_state": h.state.value,
                "source_version": h.official_docs or "adapter-v6",
                "freshness": "ADAPTER_HEALTH_CHECK",
                "last_success": h.checked_at if h.configured else None,
                "required_env_vars": h.required_env_vars,
                "error": None if h.configured else h.note,
                "note": h.note,
            }
        )

    return {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "environment": settings.env,
        "mode": settings.mode,
        "demo_mode": settings.demo_mode,
        "connectors": connectors,
        "notice": "Connectors without live credentials explicitly show UNCONFIGURED/NOT_CONFIGURED. No external live feeds are fabricated.",
    }
