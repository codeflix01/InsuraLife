"""InsuraLife Multimodal Document Forensics Package (V8.4).

Re-exports deterministic structural forensics, image quality analysis, QR security &
cross-field consistency, untrusted prompt-injection sanitization, and multi-axis
evidence fusion from `offline_forensics.py` and `issuer_verification.py`.

IMPORTANT: No unvalidated AI-authorship or generative-text classifier is allowed to
accuse a genuine medical report of fraud or grant `SOURCE_VERIFIED`.
"""
from offline_forensics import (
    DETECTOR_VERSIONS,
    PARSER_VERSION,
    analyze_image_quality,
    classify_qr_url_security,
    derive_verification_axes,
    evaluate_qr_consistency,
    run_local_ocr,
    run_structural_forensics,
    scan_prompt_injections,
)

__all__ = [
    "DETECTOR_VERSIONS",
    "PARSER_VERSION",
    "analyze_image_quality",
    "classify_qr_url_security",
    "derive_verification_axes",
    "evaluate_qr_consistency",
    "run_local_ocr",
    "run_structural_forensics",
    "scan_prompt_injections",
]
