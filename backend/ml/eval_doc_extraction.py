"""Multi-Lab Open-World Document Extraction Evaluation Benchmark (P3 Quality Gate).

Measures exact extraction accuracy, false-invalid rate, false-fraud rate, unknown-lab
generalization, page citation coverage, and latency across diverse document formats.
"""
from __future__ import annotations
import json
import sys
import time
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from tests.fixtures.make_redacted_fixtures import make_all
from verification import inspect_document

METROPOLIS_GROUND_TRUTH = [
    (1, "HB", "15.2"),
    (1, "RBC", "4.77"),
    (1, "WBC", "6970"),
    (2, "PLATELETS", "319"),
    (2, "MPV", "9.6"),
    (3, "CALCIUM", "9.20"),
    (3, "HBA1C", "5.5"),
    (3, "LDL", "112"),
    (4, "ESR", "3"),
    (4, "MALARIA_VIVAX", "Absent"),
    (4, "MALARIA_FALCIPARUM", "Absent"),
    (5, "WIDAL_TYPHI_O", "No Agglutination"),
    (5, "WIDAL_TYPHI_H", "No Agglutination"),
    (5, "WIDAL_PARATYPHI_AH", "No Agglutination"),
    (5, "WIDAL_PARATYPHI_BH", "No Agglutination"),
    (6, "URINE_PH", "5.5"),
    (6, "URINE_SPECIFIC_GRAVITY", "1.030"),
    (6, "URINE_ALBUMIN", "Absent"),
    (6, "URINE_CRYSTALS", "4"),
]

UK_NHS_GROUND_TRUTH = [
    (1, "HB", "14.1"),
    (1, "HBA1C", "6.2"),
    (1, "LDL", "158"),
    (1, "TOTAL_CHOLESTEROL", "232"),
    (1, "CREATININE", "0.95"),
    (1, "SBP", "138"),
    (1, "HBSAG", "Negative"),
]

DOCX_GROUND_TRUTH = [
    (1, "HB", "12.8"),
    (1, "HBA1C", "5.9"),
    (1, "CALCIUM", "9.1"),
    (1, "ESR", "12"),
]


def _score_fixture(res: dict, ground_truth: list[tuple[int, str, str]]) -> dict:
    extracted = {(f["page"], f["canonical_code"], str(f["value"]).strip().lower()) for f in res["extracted_fields"]}
    hits = 0
    misses = []
    for p, code, val in ground_truth:
        if (p, code, val.lower()) in extracted:
            hits += 1
        else:
            misses.append({"page": p, "code": code, "expected": val})
    citations_ok = sum(1 for f in res["extracted_fields"] if f.get("evidence_citation") and f.get("page"))
    cit_cov = round(citations_ok / max(1, len(res["extracted_fields"])), 4)
    return {
        "matched": hits,
        "total_expected": len(ground_truth),
        "exact_match_rate": round(hits / len(ground_truth), 4),
        "page_citation_coverage": cit_cov,
        "misses": misses,
    }


def run_benchmark() -> dict:
    fixtures = make_all()
    samples_dir = BACKEND_ROOT.parent / "sample-reports"
    results = {}

    cases = [
        ("metropolis_7page_redacted", fixtures["metropolis_7page"], METROPOLIS_GROUND_TRUTH, "SOURCE_UNVERIFIED"),
        ("unknown_international_uk_nhs", fixtures["uk_unknown_lab"], UK_NHS_GROUND_TRUTH, "SOURCE_UNVERIFIED"),
        ("clinical_docx_unverified", fixtures["clinical_docx"], DOCX_GROUND_TRUTH, "SOURCE_UNVERIFIED"),
        ("blank_pdf", samples_dir / "03_blank_sheet.pdf", None, "INVALID_DOCUMENT"),
        ("tampered_synthetic", samples_dir / "05_tampered_baseline.pdf", None, "SUSPICIOUS"),
        ("verified_synthetic_baseline", samples_dir / "01_verified_baseline.pdf", None, "SOURCE_VERIFIED"),
    ]

    false_invalid = 0
    false_fraud = 0
    total_real_docs = 0
    total_gt_hits = 0
    total_gt = 0
    latencies = []

    for name, path, gt, expected_status in cases:
        t0 = time.perf_counter()
        res = inspect_document(path.read_bytes(), path.name)
        ms = round((time.perf_counter() - t0) * 1000.0, 2)
        latencies.append(ms)
        entry = {
            "expected_status": expected_status,
            "actual_status": res["status"],
            "status_correct": res["status"] == expected_status,
            "provenance_status": res["provenance_status"],
            "dti_score": res["dti"]["dti_score"],
            "latency_ms": ms,
        }
        if gt is not None:
            total_real_docs += 1
            if res["status"] == "INVALID_DOCUMENT":
                false_invalid += 1
            if res["status"] == "SUSPICIOUS":
                false_fraud += 1
            sc = _score_fixture(res, gt)
            entry.update(sc)
            total_gt_hits += sc["matched"]
            total_gt += sc["total_expected"]
        results[name] = entry

    summary = {
        "benchmark_version": "open_world_doc_eval_v1",
        "overall_field_exact_match": round(total_gt_hits / max(1, total_gt), 4),
        "total_fields_matched": total_gt_hits,
        "total_fields_expected": total_gt,
        "false_invalid_rate_on_real_docs": round(false_invalid / max(1, total_real_docs), 4),
        "false_fraud_rate_on_real_docs": round(false_fraud / max(1, total_real_docs), 4),
        "unknown_lab_generalization_passed": results["unknown_international_uk_nhs"]["status_correct"]
        and results["unknown_international_uk_nhs"]["exact_match_rate"] == 1.0,
        "mean_latency_ms": round(sum(latencies) / max(1, len(latencies)), 2),
        "cases": results,
    }
    out_path = BACKEND_ROOT / "ml" / "artifacts" / "doc_extraction_eval.json"
    out_path.write_text(json.dumps(summary, indent=2), encoding="utf8")
    return summary


if __name__ == "__main__":
    print(json.dumps(run_benchmark(), indent=2))
