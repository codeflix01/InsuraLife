"""Regression tests for real-world lab identity inference and unit ambiguity.
No real patient documents, PHI, or issuer verification credentials are used.
"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import verification
from document_engine import _compute_abnormal_flag


def test_absolute_basophil_low_false_positive_becomes_unit_ambiguous():
    flag, val, unit, warnings = _compute_abnormal_flag(
        "NUMERIC", "0.03", 0.03, 20.0, 100.0, "20-100", "cells/cu.mm", "ABS_BASOPHILS"
    )
    assert flag == "UNIT_AMBIGUOUS"
    assert val is None and unit is None
    assert any("x1000" in w for w in warnings)


def test_qr_issuer_brand_is_detected_without_fabricated_source_verification(monkeypatch):
    # Use a fully synthetic redacted project fixture; simulate the common real-PDF
    # issue where branding appears as artwork and not in the selectable text.
    data = (Path(__file__).parent / "fixtures" / "generated" / "metropolis_7page_redacted.pdf").read_bytes()
    original_analyzer = verification.analyze_open_world_document

    def art_only_issuer(*args, **kwargs):
        parsed = original_analyzer(*args, **kwargs)
        parsed["metadata"]["detected_issuer_name"] = None
        return parsed

    monkeypatch.setattr(verification, "analyze_open_world_document", art_only_issuer)

    def no_verification(**kwargs):
        return {
            "status": "SOURCE_UNVERIFIED",
            "provenance_status": "VERIFICATION_UNAVAILABLE",
            "checked_at": "2026-12-03T00:00:00+00:00",
            "adapter_used": "none",
            "evidence_ref": None,
            "verification_attempts": [],
            "qr_decoded": {"codes": [{"host": "lims.metropolisindia.com"}], "extracted_ids": ["TEST000123"]},
            "pdf_signature": {"status": "NO_CRYPTOGRAPHIC_SIGNATURE"},
        }

    monkeypatch.setattr(verification, "run_issuer_verification_pipeline", no_verification)
    out = verification.inspect_document(data, "report.pdf", expected_patient_name="Ananya Sharma")
    assert out["issuer"]["name"] == "Metropolis Healthcare"
    assert out["metadata"]["issuer_identity_basis"] == "QR_DOMAIN_CLAIM_ONLY_UNVERIFIED"
    assert out["issuer"]["independently_verified"] is False
    assert out["provenance_status"] == "VERIFICATION_UNAVAILABLE"
    assert out["dti"]["factors"]["issuer_provenance"]["score"] == 0
