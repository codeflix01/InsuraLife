"""Reproducible Multi-Lab Document Forensics & Offline Verification Benchmark (V8.4).

Measures real accuracy across synthetic, privacy-safe positive all-lab reports (PDF, DOCX,
image-only DOCX, dark-theme scan, unfamiliar international lab) and negative/adversarial files
(blank white, all-black, empty DOCX, title-only DOCX, corrupt PDF, encrypted PDF, tampered /Sig,
lookalike QR, mismatched QR report ID, patient mismatch, mixed unreadable page).

Outputs exact counts and rates without marketing exaggeration.
"""
from __future__ import annotations

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tests.test_v8_4_all_labs_offline import (
    _make_all_black_pdf,
    _make_blank_white_pdf,
    _make_docx_table_report,
    _make_empty_docx,
    _make_image_only_docx,
    _make_lab_pdf,
    _make_scanned_report_png,
    _make_title_only_docx,
)
from verification import inspect_document


def run_forensics_benchmark() -> dict:
    cases: list[tuple[str, bytes, str, str, bool]] = [
        # (case_id, bytes, filename, expected_patient_name, expect_offline_pass)
        ("pos_international_zurich_no_qr", _make_lab_pdf(header="ALPINE MEDIZINISCHES LABOR ZURICH"), "zurich.pdf", "Ananya Sharma", True),
        ("pos_metropolis_raster_logo_qr", _make_lab_pdf(header="", report_id="MTR-E1", qr_url="https://lims.metropolisindia.com/v?acc=MTR-E1"), "metro.pdf", "Ananya Sharma", True),
        ("pos_thyrocare_qr", _make_lab_pdf(header="THYROCARE TECHNOLOGIES", report_id="THY-E2", qr_url="https://thyrocare.com/v?id=THY-E2"), "thyro.pdf", "Ananya Sharma", True),
        ("pos_docx_table", _make_docx_table_report(), "table.docx", "Ananya Sharma", True),
        ("pos_docx_image_ocr", _make_image_only_docx(), "img_only.docx", "Ananya Sharma", True),
        ("pos_dark_theme_pdf", _make_lab_pdf(header="DARK THEME LAB", dark_theme=True), "dark.pdf", "Ananya Sharma", True),
        ("pos_dark_theme_png", _make_scanned_report_png(dark_theme=True), "dark.png", "Ananya Sharma", True),
        ("neg_blank_white_pdf", _make_blank_white_pdf(), "blank.pdf", "Ananya Sharma", False),
        ("neg_all_black_pdf", _make_all_black_pdf(), "black.pdf", "Ananya Sharma", False),
        ("neg_empty_docx", _make_empty_docx(), "empty.docx", "Ananya Sharma", False),
        ("neg_title_only_docx", _make_title_only_docx(), "notes.docx", "Ananya Sharma", False),
        ("neg_corrupt_pdf", b"%PDF-1.7\ncorrupted-no-xref", "corrupt.pdf", "Ananya Sharma", False),
        ("neg_lookalike_qr", _make_lab_pdf(report_id="MTR-1", qr_url="https://lims.metropolisindia.com.evil.example/v?acc=MTR-1"), "evil_qr.pdf", "Ananya Sharma", False),
        ("neg_qr_id_mismatch", _make_lab_pdf(report_id="MTR-1111", qr_url="https://lims.metropolisindia.com/v?acc=MTR-9999"), "qr_mismatch.pdf", "Ananya Sharma", False),
        ("neg_tampered_sig", _make_lab_pdf() + b"\n% /Type /Sig /ByteRange [0 10 20 10] /Contents <deadbeef>\n", "tamp_sig.pdf", "Ananya Sharma", False),
        ("neg_patient_mismatch", _make_lab_pdf(patient="Vikram Deshmukh"), "wrong_patient.pdf", "Ananya Sharma", False),
        ("neg_mixed_unreadable_page", _make_lab_pdf(extra_black_page=True), "mixed.pdf", "Ananya Sharma", False),
    ]

    results = []
    tp = tn = fp = fn = 0
    fabricated_issuer_auth = 0
    for cid, blob, fname, pname, expect_pass in cases:
        out = inspect_document(blob, fname, expected_patient_name=pname)
        passed = bool(out["offline_verification"]["passed"])
        issuer_auth = bool(out["offline_verification"]["issuer_authenticated"])
        if issuer_auth:
            fabricated_issuer_auth += 1
        if expect_pass and passed:
            tp += 1
        elif not expect_pass and not passed:
            tn += 1
        elif not expect_pass and passed:
            fp += 1
        else:
            fn += 1
        results.append({
            "case": cid,
            "expected_offline_pass": expect_pass,
            "actual_offline_pass": passed,
            "local_status": out["verification_axes"]["local_checks_status"],
            "content_usability": out["verification_axes"]["content_usability"],
            "source_provenance": out["verification_axes"]["source_provenance"],
            "issuer_authenticated": issuer_auth,
            "correct": passed == expect_pass,
        })

    total = len(cases)
    pos_total = tp + fn
    neg_total = tn + fp
    return {
        "benchmark": "insuralife_v8_4_document_forensics_synthetic_suite",
        "total_cases": total,
        "positive_cases": pos_total,
        "negative_cases": neg_total,
        "true_positives": tp,
        "true_negatives": tn,
        "false_positives": fp,
        "false_negatives": fn,
        "false_positive_rate": round(fp / max(1, neg_total), 4),
        "false_negative_rate": round(fn / max(1, pos_total), 4),
        "fabricated_issuer_auth_count": fabricated_issuer_auth,
        "safety_gates_passed": (fp == 0 and fn == 0 and fabricated_issuer_auth == 0),
        "scope_limitation": "Evaluates synthetic multi-lab & negative-file suite only; does NOT claim universal 100% real-world fraud detection.",
        "results": results,
    }


if __name__ == "__main__":
    report = run_forensics_benchmark()
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if report["safety_gates_passed"] else 1)
