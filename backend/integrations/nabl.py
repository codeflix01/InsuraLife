"""NABL Accreditation Directory Discovery Adapter (V6).

STRICT BOUNDARY:
NABL accreditation lookup ONLY checks whether a laboratory entity holds an active
ISO 15189 accreditation scope in a synchronized official directory snapshot.
It NEVER proves that an individual uploaded PDF report is authentic or unmodified!
"""
from __future__ import annotations
import os
from integrations.base import ConnectorState, IntegrationHealth, utc_now


class NABLDirectoryAdapter:
    OFFICIAL_DOCS = "https://nabl-india.org/"

    def __init__(self):
        self.snapshot_path = os.environ.get("NABL_DIRECTORY_SNAPSHOT_PATH", "").strip()

    @property
    def is_configured(self) -> bool:
        return bool(self.snapshot_path)

    def health(self) -> IntegrationHealth:
        return IntegrationHealth(
            id="nabl_accreditation_directory",
            name="NABL Lab Accreditation Directory (Discovery Only)",
            state=ConnectorState.LIVE if self.is_configured else ConnectorState.UNAVAILABLE,
            configured=self.is_configured,
            endpoint=self.snapshot_path or None,
            official_docs=self.OFFICIAL_DOCS,
            checked_at=utc_now(),
            required_env_vars=["NABL_DIRECTORY_SNAPSHOT_PATH"],
            note=(
                "Official NABL directory snapshot configured for entity scope discovery only (never proves report authenticity)."
                if self.is_configured
                else "NABL does not expose a public individual-report verification API; directory snapshot path not configured."
            ),
        )
