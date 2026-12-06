"""Insurer Product-Provider Abstraction Layer (V5).

Cleanly separates:
- LIVE          : Requires licensed insurer / aggregator API credentials (honestly reports UNCONFIGURED until connected).
- SANDBOX       : Versioned sandbox product catalogue & simulated issuance webhook for testing/demos (strictly disabled in PRODUCTION).
- INFORMATIONAL : Transparent educational plan terms without claiming live tariff binding.
"""
from __future__ import annotations
from datetime import datetime, timezone
import os
from typing import Any


def get_provider_status(system_mode: str) -> dict[str, Any]:
    live_url = os.environ.get("INSURER_PROVIDER_API_URL", "").strip()
    live_key = os.environ.get("INSURER_PROVIDER_API_KEY", "").strip()
    if live_url and live_key:
        return {
            "adapter": "partner_rest_adapter",
            "mode": "LIVE",
            "diagnostic_status": "LIVE",
            "configured": True,
            "endpoint": live_url,
            "note": "Configured partner insurer API endpoint.",
        }
    if system_mode == "PRODUCTION":
        return {
            "adapter": "partner_rest_adapter",
            "mode": "LIVE",
            "diagnostic_status": "UNCONFIGURED",
            "configured": False,
            "endpoint": None,
            "note": "No live insurer/aggregator partner API configured. Live quotes and binding issuance are disabled in PRODUCTION mode.",
        }
    return {
        "adapter": "sandbox_product_provider_v5",
        "mode": "SANDBOX",
        "diagnostic_status": "SANDBOX",
        "configured": True,
        "endpoint": "local://sandbox-provider",
        "note": "Sandbox simulation catalogue active for end-to-end testing. Not licensed insurer quotes or IRDAI-filed tariffs.",
    }


def build_versioned_provider_catalog(catalog_rows: list[dict], system_mode: str) -> dict[str, Any]:
    status = get_provider_status(system_mode)
    now_ts = datetime.now(timezone.utc).isoformat()
    if system_mode == "PRODUCTION" and not status["configured"]:
        return {
            "provider_mode": "LIVE",
            "provider_status": "UNCONFIGURED",
            "live_quotes_available": False,
            "products": [],
            "source_timestamp": now_ts,
            "disclosure": (
                "No verified live insurer quote available. Connect an authorized insurer or licensed insurance "
                "aggregator API via INSURER_PROVIDER_API_URL before presenting live quotes in production."
            ),
        }

    items = []
    for row in catalog_rows:
        exclusions = row.get("exclusions") if isinstance(row.get("exclusions"), list) else []
        items.append(
            {
                "product_code": row["product_code"],
                "schema_version": f"v{row.get('version', 1)}",
                "provider_mode": status["mode"],
                "insurer_identity": "InsuraLife Sandbox Partner Insurer (Simulated)" if status["mode"] == "SANDBOX" else "Configured Partner Insurer",
                "uin": f"SANDBOX-UIN-{row['product_code']}-V{row.get('version', 1)}" if status["mode"] == "SANDBOX" else "PARTNER_UIN_FROM_FEED",
                "name": row["name"],
                "sum_insured": int(row["sum_insured"]),
                "annual_premium": int(row["annual_premium"]),
                "deductible": int(row.get("deductible", 0)),
                "copay_pct": int(row.get("copay_pct", 0)),
                "waiting_period_months": int(row.get("waiting_period_months", 36)),
                "sublimits": row.get("sublimits", "Standard room-rent & ICU sublimits per wording"),
                "exclusions": exclusions,
                "network_summary": "Illustrative cashless hospital network (verify live network with insurer before purchase)",
                "validity_days": 14,
                "effective_from": row.get("effective_from", ""),
                "source_timestamp": row.get("updated_at") or now_ts,
                "is_sandbox_simulation": status["mode"] == "SANDBOX",
            }
        )

    return {
        "provider_mode": status["mode"],
        "provider_status": status["diagnostic_status"],
        "live_quotes_available": status["mode"] == "LIVE",
        "products": items,
        "source_timestamp": now_ts,
        "disclosure": (
            "SANDBOX SIMULATION CATALOGUE — Illustrative versioned product schema for evaluation only. "
            "No live insurer binding quote or IRDAI-filed tariff is claimed."
            if status["mode"] == "SANDBOX"
            else "Live partner product feed."
        ),
    }
