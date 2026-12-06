"""Open-World Medical Document Verification, Provenance & Three-Pillar Summary Pipeline (V4).

Separates three distinct concepts clearly for everyday customers AND advanced reviewers:
  A. report_readability    — Was the medical information extracted accurately?
  B. document_authenticity — Has issuance been independently verified?
  C. baseline_readiness    — Is sufficient trusted information available to proceed?

Preserves 100% compatibility with all 6 legacy synthetic fixtures and all automated tests.
Never artificially inflates DTI to 70+ when provenance is unresolved; never calls an
unverified real report invalid or fake; never penalizes abnormal medical values as fraud.
"""
from __future__ import annotations
from pathlib import Path
import hashlib
import hmac
import io
import json
import os
import re
import subprocess
import tempfile
import zipfile

from document_engine import analyze_open_world_document
from issuer_verification import decode_qr_and_barcodes, inspect_pdf_digital_signature, resolve_claimed_issuer_from_qr, run_issuer_verification_pipeline
from offline_forensics import (
    derive_verification_axes,
    evaluate_qr_consistency,
    run_structural_forensics,
)

ISSUERS = {
    "DEMO-LAB-01": {
        "name": "Asterwell Diagnostics (Synthetic Demo)",
        "type": "medical_lab",
        "active": True,
        "scope": ["BASELINE"],
    },
    "DEMO-HOSP-01": {
        "name": "Harbor Heart Hospital (Synthetic Demo)",
        "type": "hospital",
        "active": True,
        "scope": ["EVENT"],
    },
}
DEMO_KEY = b"INSURALIFE-TEST-ISSUER-KEY-NEVER-USE-IN-PRODUCTION"
LABELS = [
    "ISSUER_ID", "ISSUER_NAME", "REPORT_ID", "PATIENT_ID", "REPORT_KIND",
    "ISSUED_AT", "EVENT", "HB", "HBA1C", "LDL", "SBP", "SIGNATURE",
]
MATERIAL_FIELDS = [
    "ISSUER_ID", "ISSUER_NAME", "REPORT_ID", "PATIENT_ID", "REPORT_KIND",
    "ISSUED_AT", "EVENT", "HB", "HBA1C", "LDL", "SBP",
]
LEDGER_PATH = Path(__file__).resolve().parent / "issuer_ledger.json"
PDF_ACTIVE_MARKERS = (b"/JavaScript", b"/JS ", b"/Launch", b"/OpenAction", b"/AA ", b"/EmbeddedFile")


def canonical(fields: dict) -> str:
    return "\n".join(f"{k}={str(fields.get(k, '')).strip()}" for k in MATERIAL_FIELDS)


def signature(fields: dict) -> str:
    return hmac.new(DEMO_KEY, canonical(fields).encode(), hashlib.sha256).hexdigest()


def parse_fields(text: str) -> dict:
    fields: dict[str, str] = {}
    for ln in text.splitlines():
        m = re.match(r"^\s*([A-Z][A-Z0-9_]{1,32})\s*:\s*(.*?)\s*$", ln.strip(), flags=re.I)
        if m and m.group(1).upper() in LABELS:
            fields[m.group(1).upper()] = m.group(2).strip()
    return fields


def detect_real_type(data: bytes) -> str | None:
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data[:4] == b"PK\x03\x04":
        return "docx"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if data.startswith((b"II*\x00", b"MM\x00*")):
        return "tiff"
    if data.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return "ole_legacy"
    return None


def scan_file_hygiene(data: bytes, kind: str) -> dict:
    warnings: list[str] = []
    blocked = False
    malformed = False
    if kind == "pdf":
        for marker in PDF_ACTIVE_MARKERS:
            if marker in data:
                warnings.append(f"PDF contains active/embedded marker ({marker.decode('ascii', errors='ignore').strip()})")
                blocked = True
    elif kind == "docx":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                total_uncompressed = 0
                for info in zf.infolist():
                    total_uncompressed += info.file_size
                    lower = info.filename.lower()
                    if "vbaproject.bin" in lower or lower.endswith((".exe", ".dll", ".bat", ".ps1", ".js")):
                        warnings.append(f"DOCX contains disallowed macro/executable member ({info.filename})")
                        blocked = True
                if total_uncompressed > 50 * 1024 * 1024 or (len(data) > 0 and (total_uncompressed / len(data)) > 120.0):
                    warnings.append("DOCX uncompressed archive exceeds safety threshold (zip-bomb guard)")
                    blocked = True
        except zipfile.BadZipFile:
            malformed = True
            warnings.append("Malformed DOCX archive (corrupted ZIP container)")

    scanner_cmd = os.environ.get("MALWARE_SCAN_CMD", "").strip()
    malware_scan = {"status": "NOT_CONFIGURED", "detail": "No external malware scanner configured."}
    if scanner_cmd:
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix="." + kind) as tf:
                tf.write(data)
                tmp_path = tf.name
            proc = subprocess.run(scanner_cmd.split() + [tmp_path], capture_output=True, text=True, timeout=20, check=False)
            if proc.returncode == 0:
                malware_scan = {"status": "CLEAN", "detail": "Configured scanner reported clean."}
            else:
                malware_scan = {"status": "FLAGGED", "detail": (proc.stdout or proc.stderr or "Non-zero exit")[:200]}
                warnings.append("External malware scanner flagged uploaded file")
                blocked = True
        except Exception as exc:
            malware_scan = {"status": "SCAN_ERROR", "detail": str(exc)[:180]}
            warnings.append("External malware scanner unavailable")
        finally:
            if tmp_path:
                try:
                    Path(tmp_path).unlink(missing_ok=True)
                except OSError:
                    pass
    return {"clean": not blocked and not warnings and not malformed, "blocked": blocked, "malformed": malformed, "warnings": warnings, "malware_scan": malware_scan}


def query_issuer_provenance(issuer_id: str, report_id: str) -> dict:
    external_url = os.environ.get("EXTERNAL_ISSUER_API_URL", "").strip()
    try:
        ledger = json.loads(LEDGER_PATH.read_text(encoding="utf8"))
    except FileNotFoundError:
        ledger = {}
    record = ledger.get(report_id) if report_id else None
    return {
        "adapter": "synthetic_local_ledger" if record else "none_verified",
        "external_issuer_api": "CONFIGURED_NOT_ATTESTED" if external_url else "NOT_CONFIGURED",
        "record": record,
        "synthetic_disclaimer": "Synthetic issuer ledger & fixture HMAC only; NOT a live NABL or external lab API verification.",
    }


def _normalized_medical_dict(extracted_fields: list[dict], synthetic_fields: dict) -> dict:
    norm: dict[str, dict] = {}
    for ef in extracted_fields:
        code = ef["canonical_code"]
        if code not in norm:
            norm[code] = {
                "name": ef["canonical_name"],
                "value": ef["normalized_value"] if ef["result_type"] == "NUMERIC" else ef["value"],
                "raw_value": ef["value"],
                "result_type": ef["result_type"],
                "unit": ef["normalized_unit"] or ef["source_unit"],
                "reference_interval": ef["reference_interval"],
                "abnormal_flag": ef["abnormal_flag"],
                "page": ef["page"],
            }
    for k, unit, ref in [("HB", "g/dL", "12.0-17.5"), ("HBA1C", "%", "4.0-5.6"), ("LDL", "mg/dL", "<100"), ("SBP", "mmHg", "90-120")]:
        if k in synthetic_fields and k not in norm:
            try:
                norm[k] = {
                    "name": k, "value": float(synthetic_fields[k]), "raw_value": synthetic_fields[k],
                    "result_type": "NUMERIC", "unit": unit, "reference_interval": ref, "abnormal_flag": "UNKNOWN", "page": 1,
                }
            except (ValueError, TypeError):
                pass
    return norm


def compute_dti_v3(
    status: str,
    provenance_status: str,
    extraction_confidence: float,
    extracted_count: int,
    metadata: dict,
    hygiene: dict,
    patient_matched: bool,
    is_synthetic_fixture: bool,
) -> dict:
    """Honest DTI decomposition (0-100) keeping provenance strictly separate from readability.
    - Max readability + metadata + integrity score without external provenance = 68/100 (never falsely >= 70).
    - External/cryptographic provenance adds the remaining 32 points only when genuinely verified.
    - Medical abnormalities NEVER reduce DTI.
    """
    # 1. Extraction completeness (0-28)
    if is_synthetic_fixture and status != "INVALID_DOCUMENT":
        ext_pts = 26
    elif extracted_count >= 10:
        ext_pts = 28
    elif extracted_count >= 4:
        ext_pts = 24
    elif extracted_count >= 1:
        ext_pts = 16
    else:
        ext_pts = 0

    # 2. Identity & report metadata alignment (0-20)
    patient_mismatch = bool(metadata.get("patient_mismatch_detected"))
    id_pts = 0
    if patient_mismatch:
        id_pts = 0
    elif patient_matched or metadata.get("patient_name_matched"):
        id_pts += 10
    elif metadata.get("patient_binding_detected"):
        id_pts += 7
    if metadata.get("report_identifiers") or metadata.get("barcodes_detected"):
        id_pts += 5
    if metadata.get("detected_issuer_name"):
        id_pts += 5
    id_pts = min(20, id_pts)

    # 3. Temporal & multi-page structural continuity (0-10)
    cont_pts = 0
    if metadata.get("dates_detected"):
        cont_pts += 4
    if metadata.get("multipage_continuity_verified") or metadata.get("page_count", 1) == 1:
        cont_pts += 3
    if metadata.get("pathologist_signoff_detected"):
        cont_pts += 3
    cont_pts = min(10, cont_pts)

    # 4. File integrity & hygiene (0-10)
    hyg_pts = 10 if hygiene["clean"] else 0

    # 5. Independent issuer provenance (0-32) — ONLY awarded when actually verified!
    prov_pts = 32 if provenance_status == "SOURCE_VERIFIED" else 0

    total = ext_pts + id_pts + cont_pts + hyg_pts + prov_pts
    if status == "INVALID_DOCUMENT":
        total = min(total, 15)
    elif status == "SUSPICIOUS":
        total = min(total, 30)
    elif patient_mismatch:
        total = min(total, 48)

    readability_score = round(((ext_pts + id_pts + cont_pts + hyg_pts) / 68.0) * 100) if status != "INVALID_DOCUMENT" else 0
    issuer_identity_conf = (
        95 if provenance_status == "SOURCE_VERIFIED"
        else 82 if (metadata.get("detected_issuer_name") and (metadata.get("report_identifiers") or metadata.get("pathologist_signoff_detected")))
        else 70 if (metadata.get("detected_issuer_name") and metadata.get("issuer_identity_basis") == "QR_DOMAIN_CLAIM_ONLY_UNVERIFIED")
        else 55 if metadata.get("detected_issuer_name")
        else 15
    )

    return {
        "dti_score": total,
        "readability_score": readability_score,
        "band": (
            "VERIFIED_HIGH_TRUST"
            if provenance_status == "SOURCE_VERIFIED" and total >= 80
            else "PATIENT_MISMATCH_REVIEW"
            if patient_mismatch
            else "READ_CLEANLY_SOURCE_UNAVAILABLE"
            if provenance_status in {"VERIFICATION_UNAVAILABLE", "AUTHENTICITY_PENDING"} and readability_score >= 60
            else "NEEDS_MORE_INFORMATION"
            if total >= 35
            else "LOW_EVIDENCE_TRUST"
        ),
        "extraction_confidence": extraction_confidence,
        "provenance_status": provenance_status,
        "baseline_readiness_threshold": 70,
        "meets_extraction_readiness": readability_score >= 60 and extracted_count >= 1 and not patient_mismatch,
        "meets_verified_binding_gate": provenance_status == "SOURCE_VERIFIED" and not patient_mismatch,
        "dimensions": {
            "readability": {"score": readability_score, "max": 100, "label": "High" if readability_score >= 70 else "Partial" if readability_score >= 40 else "Low"},
            "issuer_identity_confidence": {"score": issuer_identity_conf, "max": 100, "issuer": metadata.get("detected_issuer_name") or "Unidentified"},
            "authenticity_provenance": {"score": prov_pts, "max": 32, "status": provenance_status},
            "patient_matching": {
                "status": "MISMATCH" if patient_mismatch else ("MATCHED" if (patient_matched or metadata.get("patient_name_matched")) else ("DETECTED_UNMATCHED" if metadata.get("patient_binding_detected") else "NOT_FOUND")),
                "matched": bool(patient_matched or metadata.get("patient_name_matched")),
                "mismatch_detected": patient_mismatch,
            },
            "consistency_tamper": {"score": hyg_pts + cont_pts, "max": 20, "clean": bool(hygiene["clean"])},
            "baseline_readiness": {
                "score": total,
                "threshold": 70,
                "ready_for_verified_baseline": provenance_status == "SOURCE_VERIFIED" and total >= 70 and not patient_mismatch,
                "ready_for_preliminary_screening": readability_score >= 60 and extracted_count >= 1 and not patient_mismatch,
            },
        },
        "factors": {
            "extraction_completeness": {"score": ext_pts, "max": 28},
            "identity_alignment": {"score": id_pts, "max": 20},
            "temporal_continuity": {"score": cont_pts, "max": 10},
            "document_integrity": {"score": hyg_pts, "max": 10},
            "issuer_provenance": {"score": prov_pts, "max": 32},
        },
        "disclaimer": (
            "DTI separates Report Readability, Issuer Identity Confidence, and Independent Document Authenticity. "
            "Extraction quality alone never proves source authenticity, and abnormal clinical values never indicate forgery."
        ),
    }


def _build_three_pillars_and_summary(
    status: str,
    provenance_status: str,
    dti: dict,
    extracted_fields: list[dict],
    metadata: dict,
    clinical_abnormalities: list[dict],
    categories_covered: list[str],
    issuer_label: str | None,
) -> dict:
    """Build clean, everyday customer-friendly 3-pillar summary (V4 Sections 3 & 4)."""
    n_fields = len(extracted_fields)
    report_date = metadata.get("primary_report_date") or (metadata.get("dates_detected") or [None])[0]

    # Pillar A: Report Readability
    if status == "INVALID_DOCUMENT":
        readability = {
            "status": "UNREADABLE",
            "label": "Could not read medical results",
            "score": 0,
            "summary": "This file appears blank or does not contain recognizable medical test results. Please upload a clear lab PDF or photo.",
        }
    elif n_fields > 0 or status == "SOURCE_VERIFIED":
        readability = {
            "status": "READ",
            "label": "Report read cleanly",
            "score": dti["readability_score"],
            "summary": f"We extracted {n_fields or 'your'} health test results across {metadata.get('page_count', 1)} page(s).",
        }
    else:
        readability = {
            "status": "PARTIAL",
            "label": "Partially read",
            "score": dti["readability_score"],
            "summary": "We recognized this as a medical document, though few structured numeric rows could be read automatically.",
        }

    # Pillar B: Document Authenticity (never stuck in permanent "Pending"!)
    if provenance_status == "SOURCE_VERIFIED":
        authenticity = {
            "status": "VERIFIED",
            "label": "Source verified",
            "summary": "Issuing source confirmed via cryptographic signature or authorized issuer verification.",
        }
    elif provenance_status == "SUSPICIOUS":
        authenticity = {
            "status": "NEEDS_REVIEW",
            "label": "Needs manual check",
            "summary": "Document integrity or issuing record check flagged a contradiction. Do not use for baseline until resolved.",
        }
    elif provenance_status == "INVALID":
        authenticity = {
            "status": "UNREADABLE",
            "label": "Not a valid report",
            "summary": "No recognizable medical report content was found to check.",
        }
    else:
        authenticity = {
            "status": "VERIFICATION_UNAVAILABLE",
            "label": "Source unverified (unavailable)",
            "summary": "Checked PDF cryptographic signature, QR code, and configured lab APIs. No live verification channel is available for this laboratory — this does NOT mean your report is invalid.",
        }

    # Pillar C: Baseline Readiness
    patient_mismatch = bool(metadata.get("patient_mismatch_detected"))
    if patient_mismatch:
        readiness = {
            "status": "DEPENDENT_PROFILE_REQUIRED",
            "label": "Belongs to another person",
            "summary": "Patient name on this report differs from your account. Create an authorized dependent profile before linking — your own health baseline was not changed.",
        }
    elif provenance_status == "SOURCE_VERIFIED":
        readiness = {
            "status": "VERIFIED_READY",
            "label": "Verified baseline ready",
            "summary": "Verified medical information is recorded in your immutable health baseline.",
        }
    elif status in {"SOURCE_UNVERIFIED", "CONTENT_RECOGNIZED_AUTHENTICITY_PENDING"}:
        readiness = {
            "status": "PRELIMINARY_READY",
            "label": f"{len(categories_covered)} health area(s) ready for preliminary insight",
            "summary": "Preliminary health-risk screening is ready from your extracted results. Verified baseline lock remains separate until an authoritative source confirms issuance.",
        }
    else:
        readiness = {
            "status": "NEEDS_MORE_INFO",
            "label": "Additional report needed",
            "summary": "Upload a clear laboratory report to build your health baseline.",
        }

    # Friendly headline & summary sentence (terminated cleanly — never "pending forever")
    if status == "SOURCE_VERIFIED":
        headline = "Report verified by issuing source"
        friendly_message = "We read your medical report, confirmed issuer provenance, and updated your verified health baseline."
        next_step = "View your updated health baseline or explore coverage options in Dynamic decisions."
    elif patient_mismatch:
        headline = "Report read — belongs to another person (dependent profile needed)"
        friendly_message = (
            "We extracted your report cleanly, but the patient name does not match your account profile. "
            "Your own baseline was NOT modified. Add an authorized family dependent profile to keep records separated."
        )
        next_step = "Add an authorized dependent profile on Personal Details or Document verification."
    elif status in {"SOURCE_UNVERIFIED", "CONTENT_RECOGNIZED_AUTHENTICITY_PENDING"}:
        headline = "Report read — source verification unavailable"
        friendly_message = (
            "We extracted your medical results cleanly and prepared a preliminary health-risk insight. "
            "Independent issuer verification completed with status VERIFICATION_UNAVAILABLE because no trusted PDF cryptographic signature "
            "or authorized lab verification API is configured for this laboratory. This does NOT mean anything is wrong with your report."
        )
        next_step = "Review your extracted observations and preliminary screening insight now, or inspect the verification execution log below."
    elif status == "UNVERIFIABLE":
        headline = "Report read — source verification unavailable"
        friendly_message = (
            "We received your report, but no authorized verification source confirmed the issuing laboratory. "
            "This does not mean anything is wrong with your report."
        )
        next_step = "If your lab provides a digitally signed (PKI) PDF or authorized portal verification, upload that file."
    elif status == "SUSPICIOUS":
        headline = "Report flagged for integrity review"
        friendly_message = "Cryptographic or issuer-ledger checks found a contradiction, so this file did NOT change your health profile."
        next_step = "Upload the original unmodified PDF from your laboratory or contact InsuraBot Support."
    else:
        headline = "We couldn't read this file"
        friendly_message = "This file looks blank or doesn't contain readable lab results."
        next_step = "Please upload a clear PDF or high-resolution photo of your medical report."

    highlights = [
        f"{ab['canonical_name']}: {ab['value']} {ab['unit']} ({ab['abnormal_flag'].lower()} vs reference {ab['reference_interval']})"
        for ab in clinical_abnormalities[:5]
    ]

    return {
        "report_readability": readability,
        "structured_extraction_accuracy": {
            "score": dti.get("extraction_confidence", 0),
            "extracted_count": n_fields,
            "label": "High structured extraction" if (dti.get("extraction_confidence", 0) >= 80 and n_fields > 0) else "Partial extraction" if n_fields > 0 else "No structured rows",
        },
        "issuer_authenticity": authenticity,
        "document_authenticity": authenticity,
        "baseline_readiness_pillar": readiness,
        "customer_summary": {
            "headline": headline,
            "friendly_message": friendly_message,
            "lab_name": issuer_label or "Laboratory not identified",
            "report_date": report_date or "Date not found",
            "results_extracted_count": n_fields,
            "important_findings": highlights,
            "authenticity_pending": provenance_status in {"AUTHENTICITY_PENDING", "UNVERIFIABLE"},
            "what_happens_next": next_step,
        },
    }


def inspect_document(
    data: bytes,
    filename: str,
    expected_patient: str = "DEMO-24",
    expected_patient_name: str = "",
    http_transport=None,
) -> dict:
    if len(data) > 10 * 1024 * 1024:
        raise ValueError("10 MB upload limit exceeded")
    if not data:
        raise ValueError("Empty upload")
    kind = detect_real_type(data)
    ext = Path(filename).suffix.lower()
    if ext == ".doc" or kind == "ole_legacy":
        raise ValueError(
            "UNSUPPORTED_FORMAT: Legacy .doc binary Word files are not supported directly. "
            "Export your report as PDF or .docx (or convert via LibreOffice) and upload again."
        )
    allowed = {
        ".pdf": "pdf",
        ".docx": "docx",
        ".png": "png",
        ".jpg": "jpeg",
        ".jpeg": "jpeg",
        ".tif": "tiff",
        ".tiff": "tiff",
    }
    if allowed.get(ext) != kind:
        raise ValueError("File extension does not match actual file format (or unsupported type)")

    hygiene = scan_file_hygiene(data, kind)
    if hygiene["blocked"]:
        raise ValueError("Uploaded file blocked by security hygiene checks: " + "; ".join(hygiene["warnings"]))

    structural_forensics = run_structural_forensics(data, kind)
    if structural_forensics.get("status") == "SECURITY_BLOCKED":
        raise ValueError("Uploaded file blocked by security hygiene checks: " + structural_forensics.get("detail", "unsafe document structure"))

    ow = analyze_open_world_document(data, kind, expected_patient_name=expected_patient_name)
    text = ow["full_text"]
    chars = ow["extracted_characters"]
    syn_fields = parse_fields(text)
    extracted_fields = ow["extracted_fields"]
    norm_med = _normalized_medical_dict(extracted_fields, syn_fields)
    metadata = ow["metadata"]
    content_quality = ow.get("content_quality") or {
        "quality_status": "READABLE",
        "reason": "Checked",
        "pages_total": metadata.get("page_count", 1),
        "pages_readable": metadata.get("page_count", 1),
        "pages_unreadable": 0,
        "unreadable_page_numbers": [],
    }
    prompt_injections = ow.get("prompt_injections_detected") or []

    is_synthetic_format = ("ISSUER_ID" in syn_fields and "REPORT_KIND" in syn_fields)
    sha256_hex = hashlib.sha256(data).hexdigest()

    base = {
        "file_type": kind,
        "extraction_method": ow["extraction_method"],
        "fields": syn_fields,
        "extracted_fields": extracted_fields,
        "normalized_medical": norm_med,
        "clinical_abnormalities": ow["clinical_abnormalities"],
        "unit_ambiguities": ow.get("unit_ambiguities", []),
        "categories_covered": ow["categories_covered"],
        "metadata": metadata,
        "instruction_pages_filtered": ow["instruction_pages_filtered"],
        "fhir_projection": ow["fhir_projection"],
        "file_hygiene": hygiene,
        "content_quality": content_quality,
        "offline_forensics": {
            "structural": structural_forensics,
            "qr_consistency": {"status": "NOT_PRESENT", "has_qr": False, "security_conflict": False, "field_mismatch": False, "consistent": True},
            "prompt_injections_neutralized": len(prompt_injections),
            "ai_forgery_model_status": "MODEL_NOT_VALIDATED",
        },
        "extracted_characters": chars,
        "extraction_confidence": ow["extraction_confidence"],
        "sha256": sha256_hex,
        "issuer": None,
        "signals": [],
        "score": 0,
        "status": "UNVERIFIABLE",
        "provenance_status": "UNVERIFIABLE",
        "evidence_strength": "NONE",
        "provenance_adapter": "none_verified",
        "external_issuer_api_status": "CONFIGURED_NOT_ATTESTED" if os.environ.get("EXTERNAL_ISSUER_API_URL", "").strip() else "NOT_CONFIGURED",
        "cv_forgery_model": "MODEL_NOT_VALIDATED",
    }

    def finalize(
        status_val: str,
        prov_val: str,
        dti_obj: dict,
        issuer_lbl: str | None,
        *,
        ingestion_status: str = "ACCEPTED",
        qr_consistency: dict | None = None,
        pdf_sig: dict | None = None,
        is_syn: bool = False,
    ):
        qr_cons = qr_consistency or base["offline_forensics"]["qr_consistency"]
        base["offline_forensics"]["qr_consistency"] = qr_cons
        sig_obj = pdf_sig or base.get("pdf_signature") or {"status": "NOT_APPLICABLE", "has_cryptographic_signature": False, "duration_ms": 0}
        derived = derive_verification_axes(
            kind=kind,
            sha256=sha256_hex,
            ingestion_status=ingestion_status,
            content_quality=content_quality,
            structural_forensics=structural_forensics,
            qr_consistency=qr_cons,
            pdf_signature=sig_obj,
            extracted_count=len(extracted_fields),
            is_recognizable_medical=bool(ow["is_recognizable_medical"]),
            metadata=metadata,
            source_status_legacy=status_val,
            provenance_status_legacy=prov_val,
            hygiene=hygiene,
            prompt_injections_count=len(prompt_injections),
            is_synthetic_fixture=is_syn,
        )
        base["dti"] = dti_obj
        base["verification_axes"] = derived["verification_axes"]
        base["offline_verification"] = derived["offline_verification"]
        base["local_verification_receipt"] = derived["local_verification_receipt"]
        base.update(
            _build_three_pillars_and_summary(
                status_val,
                prov_val,
                dti_obj,
                extracted_fields,
                metadata,
                ow["clinical_abnormalities"],
                ow["categories_covered"],
                issuer_lbl,
            )
        )
        # Keep customer_summary enriched with explicit non-deceptive offline badge fields
        ov = derived["offline_verification"]
        base["customer_summary"]["offline_badge_label"] = ov["badge_label"]
        base["customer_summary"]["offline_badge_subtext"] = ov["badge_subtext"]
        base["customer_summary"]["source_badge_label"] = ov["source_badge_label"]
        base["customer_summary"]["offline_passed"] = ov["passed"]
        base["customer_summary"]["issuer_authenticated"] = ov["issuer_authenticated"]
        if status_val == "INVALID_DOCUMENT":
            base["customer_summary"]["headline"] = ov["badge_label"]
            base["customer_summary"]["friendly_message"] = ov["user_safe_summary"]
            base["customer_summary"]["what_happens_next"] = ov["next_step"]
            base["report_readability"]["summary"] = ov["user_safe_summary"]
        return base

    # Branch 0: Encrypted or corrupted/malformed file (NO 500 error, NO green badge, NO phantom baseline!)
    ing_err = ow.get("ingestion_error") or (
        "ENCRYPTED_NEEDS_PASSWORD" if structural_forensics.get("status") == "ENCRYPTED_NEEDS_PASSWORD"
        else "MALFORMED_FILE" if (structural_forensics.get("malformed") or hygiene.get("malformed"))
        else None
    )
    if ing_err in {"ENCRYPTED_NEEDS_PASSWORD", "MALFORMED_FILE"}:
        err_msg = ow.get("ingestion_error_detail") or structural_forensics.get("detail") or f"File failed ingestion ({ing_err})."
        base.update(
            status="INVALID_DOCUMENT",
            provenance_status="INVALID",
            verification_terminal=True,
            signals=[err_msg],
        )
        dti = compute_dti_v3("INVALID_DOCUMENT", "INVALID", 0.0, 0, metadata, hygiene, False, False)
        return finalize("INVALID_DOCUMENT", "INVALID", dti, None, ingestion_status=ing_err)

    # Branch A: Blank, black/occluded, empty DOCX, or non-medical file (NO green badge, NO risk score!)
    if chars < 28 or (not is_synthetic_format and not ow["is_recognizable_medical"]):
        cq_reason = content_quality.get("reason") or "Blank, unreadable, or lacks recognizable clinical/laboratory content"
        base.update(
            status="INVALID_DOCUMENT",
            provenance_status="INVALID",
            verification_terminal=True,
            signals=[cq_reason],
        )
        dti = compute_dti_v3("INVALID_DOCUMENT", "INVALID", 0.0, 0, metadata, hygiene, False, False)
        return finalize("INVALID_DOCUMENT", "INVALID", dti, None, ingestion_status="ACCEPTED")

    # Branch B: Synthetic canonical fixtures (preserves all 6 legacy tests 100%)
    if is_synthetic_format:
        issuer_id = syn_fields.get("ISSUER_ID", "")
        issuer = ISSUERS.get(issuer_id)
        patient_matched = syn_fields.get("PATIENT_ID") == expected_patient
        if patient_matched:
            metadata["patient_name_matched"] = True
        else:
            metadata["patient_mismatch_detected"] = True
        sig_syn = inspect_pdf_digital_signature(data, kind)
        qr_syn = decode_qr_and_barcodes(data, kind)
        qr_cons_syn = evaluate_qr_consistency(qr_syn, [syn_fields.get("REPORT_ID", "")], metadata.get("dates_detected") or [])
        base["pdf_signature"] = sig_syn
        base["qr_decoded"] = qr_syn
        if not issuer:
            base.update(
                status="UNVERIFIABLE",
                provenance_status="UNVERIFIABLE",
                verification_terminal=True,
                score=10,
                signals=["Issuer absent from the configured trusted-issuer registry; this does not prove fabrication"],
            )
            dti = compute_dti_v3("UNVERIFIABLE", "UNVERIFIABLE", ow["extraction_confidence"], len(extracted_fields), metadata, hygiene, patient_matched, True)
            return finalize("UNVERIFIABLE", "UNVERIFIABLE", dti, syn_fields.get("ISSUER_NAME"), qr_consistency=qr_cons_syn, pdf_sig=sig_syn, is_syn=True)

        base["issuer"] = {k: v for k, v in issuer.items() if k != "secret"}
        base["score"] = 30
        if not issuer["active"] or syn_fields.get("REPORT_KIND") not in issuer["scope"]:
            base.update(status="SUSPICIOUS", provenance_status="SUSPICIOUS", verification_terminal=True, signals=["Issuer is inactive or report type contradicts the configured issuer scope"])
            dti = compute_dti_v3("SUSPICIOUS", "SUSPICIOUS", ow["extraction_confidence"], len(extracted_fields), metadata, hygiene, patient_matched, True)
            return finalize("SUSPICIOUS", "SUSPICIOUS", dti, issuer["name"], qr_consistency=qr_cons_syn, pdf_sig=sig_syn, is_syn=True)

        if syn_fields.get("ISSUER_NAME") != issuer["name"]:
            base.update(status="SUSPICIOUS", provenance_status="SUSPICIOUS", verification_terminal=True, signals=["Issuer ID/name mismatch in trusted registry"])
            dti = compute_dti_v3("SUSPICIOUS", "SUSPICIOUS", ow["extraction_confidence"], len(extracted_fields), metadata, hygiene, patient_matched, True)
            return finalize("SUSPICIOUS", "SUSPICIOUS", dti, issuer["name"], qr_consistency=qr_cons_syn, pdf_sig=sig_syn, is_syn=True)

        if not patient_matched:
            base.update(status="SUSPICIOUS", provenance_status="SUSPICIOUS", verification_terminal=True, signals=["Patient identifier does not match the policyholder"])
            dti = compute_dti_v3("SUSPICIOUS", "SUSPICIOUS", ow["extraction_confidence"], len(extracted_fields), metadata, hygiene, False, True)
            return finalize("SUSPICIOUS", "SUSPICIOUS", dti, issuer["name"], qr_consistency=qr_cons_syn, pdf_sig=sig_syn, is_syn=True)

        prov = query_issuer_provenance(issuer_id, syn_fields.get("REPORT_ID", ""))
        record = prov["record"]
        if not record:
            base.update(status="UNVERIFIABLE", provenance_status="UNVERIFIABLE", verification_terminal=True, score=30, signals=["Known demo issuer, but report ID is not present in source issuance ledger"])
            dti = compute_dti_v3("UNVERIFIABLE", "UNVERIFIABLE", ow["extraction_confidence"], len(extracted_fields), metadata, hygiene, True, True)
            return finalize("UNVERIFIABLE", "UNVERIFIABLE", dti, issuer["name"], qr_consistency=qr_cons_syn, pdf_sig=sig_syn, is_syn=True)

        if record["issuer_id"] != issuer_id:
            base.update(status="SUSPICIOUS", provenance_status="SUSPICIOUS", verification_terminal=True, signals=["Issuer/report ID contradiction with source ledger"])
            dti = compute_dti_v3("SUSPICIOUS", "SUSPICIOUS", ow["extraction_confidence"], len(extracted_fields), metadata, hygiene, True, True)
            return finalize("SUSPICIOUS", "SUSPICIOUS", dti, issuer["name"], qr_consistency=qr_cons_syn, pdf_sig=sig_syn, is_syn=True)

        valid_token = hmac.compare_digest(signature(syn_fields), syn_fields.get("SIGNATURE", ""))
        valid_record = hmac.compare_digest(hashlib.sha256(canonical(syn_fields).encode()).hexdigest(), record["hash"])
        if not valid_token or not valid_record:
            base.update(status="SUSPICIOUS", provenance_status="SUSPICIOUS", verification_terminal=True, signals=["Cryptographic source-token or canonical issued-record mismatch; possible tampering"])
            dti = compute_dti_v3("SUSPICIOUS", "SUSPICIOUS", ow["extraction_confidence"], len(extracted_fields), metadata, hygiene, True, True)
            return finalize("SUSPICIOUS", "SUSPICIOUS", dti, issuer["name"], qr_consistency=qr_cons_syn, pdf_sig=sig_syn, is_syn=True)

        base.update(
            status="SOURCE_VERIFIED",
            provenance_status="SOURCE_VERIFIED",
            verification_terminal=True,
            score=95,
            evidence_strength="SOURCE_LEDGER_AND_HMAC",
            provenance_adapter="synthetic_local_ledger",
            signals=[
                "Issuer identity matches synthetic registry",
                "Exact report fields match source issuance ledger",
                "HMAC source proof matches extracted fields (synthetic fixture — not live external lab PKI)",
                "Patient ID matches policyholder",
            ],
        )
        dti = compute_dti_v3("SOURCE_VERIFIED", "SOURCE_VERIFIED", 96.0, max(len(extracted_fields), 4), metadata, hygiene, True, True)
        return finalize("SOURCE_VERIFIED", "SOURCE_VERIFIED", dti, issuer["name"], qr_consistency=qr_cons_syn, pdf_sig=sig_syn, is_syn=True)

    # Branch C: Open-world real medical document (ANY laboratory worldwide: PDF, DOCX, PNG, JPEG, TIFF)
    # Capture document-only report IDs BEFORE merging QR IDs so QR-vs-document mismatches are caught!
    doc_only_report_ids = list(metadata.get("report_identifiers") or [])

    pipeline = run_issuer_verification_pipeline(
        data=data,
        kind=kind,
        metadata=metadata,
        doc_sha256=sha256_hex,
        http_transport=http_transport,
    )
    qr_decoded = pipeline.get("qr_decoded") or {}
    qr_codes = qr_decoded.get("codes") or []
    qr_consistency = evaluate_qr_consistency(qr_decoded, doc_only_report_ids, metadata.get("dates_detected") or [])
    qr_consistency["duration_ms"] = int(qr_decoded.get("duration_ms", 0))

    # Detect a *claimed* issuer from an allowlisted QR domain when a PDF's visible branding is
    # rasterized artwork missing from its selectable text layer (works for Metropolis & all allowlisted labs).
    # NEVER grants SOURCE_VERIFIED or provenance score.
    qr_claim = resolve_claimed_issuer_from_qr(qr_codes)
    if not metadata.get("detected_issuer_name") and qr_claim:
        metadata["detected_issuer_name"] = qr_claim["claimed_name"]
        metadata["issuer_identity_basis"] = qr_claim["evidence_kind"]
        metadata["issuer_claimed_domain"] = qr_claim["domain"]
    elif metadata.get("detected_issuer_name") and not metadata.get("issuer_identity_basis"):
        metadata["issuer_identity_basis"] = "TEXT_HEADER_CLAIM_ONLY_UNVERIFIED"
        if qr_claim:
            metadata["issuer_claimed_domain"] = qr_claim["domain"]

    # Merge any QR-decoded report IDs into metadata cleanly (only when consistent, so mismatched IDs don't pollute)
    qr_ids = qr_decoded.get("extracted_ids") or []
    if qr_ids and not qr_consistency.get("field_mismatch"):
        metadata["report_identifiers"] = sorted(set((metadata.get("report_identifiers") or []) + qr_ids))
    metadata["qr_decoded_count"] = len(qr_codes)
    metadata["pdf_cryptographic_signature_status"] = (pipeline.get("pdf_signature") or {}).get("status", "NO_CRYPTOGRAPHIC_SIGNATURE")

    issuer_label = metadata.get("detected_issuer_name") or "Laboratory not identified"
    final_status = pipeline["status"]  # SOURCE_VERIFIED | SUSPICIOUS | SOURCE_UNVERIFIED
    final_prov = pipeline["provenance_status"]  # SOURCE_VERIFIED | SUSPICIOUS | VERIFICATION_UNAVAILABLE
    issuer_basis = metadata.get("issuer_identity_basis") or "UNIDENTIFIED"
    issuer_proof_level = (
        "AUTHENTICATED_ISSUER" if final_status == "SOURCE_VERIFIED"
        else "CLAIMED_ISSUER" if metadata.get("detected_issuer_name")
        else "EXTRACTED"
    )
    issuer_identity_evidence = {
        "claimed_name": metadata.get("detected_issuer_name"),
        "domain": metadata.get("issuer_claimed_domain"),
        "evidence_kind": issuer_basis,
        "proof_level": issuer_proof_level,
        "authenticated_identity": final_status == "SOURCE_VERIFIED",
        "display_label": (
            f"{issuer_label} (authenticated)"
            if final_status == "SOURCE_VERIFIED"
            else f"{issuer_label} (displayed on document — not independently authenticated)"
            if metadata.get("detected_issuer_name")
            else "Laboratory not identified"
        ),
    }

    signals = [
        f"Open-world medical document recognized ({metadata.get('report_type', 'MEDICAL_REPORT')}, {metadata.get('page_count', 1)} page(s))",
        f"Extracted {len(extracted_fields)} structured clinical observations across {len(ow['categories_covered'])} diagnostic areas",
        f"Detected issuer header: {issuer_label}",
        structural_forensics.get("detail", "Local structural check executed"),
    ]
    if final_status == "SOURCE_VERIFIED":
        signals.append(f"Authoritative source provenance VERIFIED via {pipeline['adapter_used']} (ref: {pipeline.get('evidence_ref') or 'confirmed'})")
    elif final_status == "SUSPICIOUS":
        signals.append(f"Source verification flagged integrity contradiction via {pipeline['adapter_used']}")
    else:
        signals.append(
            f"Verification pipeline completed ({len(pipeline['verification_attempts'])} check(s) executed) — terminated as SOURCE_UNVERIFIED / VERIFICATION_UNAVAILABLE (no live lab API or trusted cryptographic PDF signature)"
        )
    if qr_codes:
        signals.append(f"Decoded {len(qr_codes)} embedded QR/barcode(s) locally (zero untrusted outbound fetches)")
    if qr_consistency.get("security_conflict") or qr_consistency.get("field_mismatch"):
        for r in qr_consistency.get("reasons") or []:
            signals.append(f"QR consistency alert: {r}")
    if content_quality.get("quality_status") == "PARTIAL_EXTRACTION":
        signals.append(f"Partial extraction warning: {content_quality.get('reason')}")
    if prompt_injections:
        signals.append(f"Neutralized {len(prompt_injections)} embedded prompt-injection instruction pattern(s) as untrusted text")
    if ow["instruction_pages_filtered"]:
        signals.append(f"Filtered {len(ow['instruction_pages_filtered'])} explanatory/instruction page(s) ({ow['instruction_pages_filtered']}) from observed results")
    if ow["clinical_abnormalities"]:
        signals.append(f"Detected {len(ow['clinical_abnormalities'])} clinical value(s) outside reference interval (medical observation ONLY — never treated as forgery)")
    if ow.get("unit_ambiguities"):
        signals.append(f"Flagged {len(ow['unit_ambiguities'])} value(s) as UNIT_AMBIGUOUS due to unit/reference scale difference (NOT flagged abnormal or forged)")
    if metadata.get("patient_mismatch_detected"):
        signals.append("Patient name on report does not match account profile — add an authorized dependent profile before linking (primary baseline untouched)")

    dti = compute_dti_v3(
        final_status,
        final_prov,
        ow["extraction_confidence"],
        len(extracted_fields),
        metadata,
        hygiene,
        patient_matched=bool(metadata.get("patient_name_matched")),
        is_synthetic_fixture=False,
    )
    base.update(
        status=final_status,
        provenance_status=final_prov,
        content_recognized=True,
        verification_terminal=True,
        checked_at=pipeline["checked_at"],
        provenance_adapter=pipeline["adapter_used"],
        evidence_ref=pipeline.get("evidence_ref"),
        verification_attempts=pipeline["verification_attempts"],
        qr_decoded=qr_decoded,
        pdf_signature=pipeline["pdf_signature"],
        baseline_owner_action="DEPENDENT_PROFILE_REQUIRED" if metadata.get("patient_mismatch_detected") else "ACCOUNT_HOLDER",
        score=dti["dti_score"],
        evidence_strength=(
            "AUTHORITATIVE_ISSUER_VERIFIED" if final_status == "SOURCE_VERIFIED"
            else "INTEGRITY_CONTRADICTION" if final_status == "SUSPICIOUS"
            else "CONTENT_EXTRACTED_VERIFICATION_UNAVAILABLE"
        ),
        issuer={
            "name": issuer_label,
            "display_label": issuer_identity_evidence["display_label"],
            "type": "open_world_verified_issuer" if final_status == "SOURCE_VERIFIED" else "open_world_claimed_issuer",
            "identity_basis": issuer_basis,
            "proof_level": issuer_proof_level,
            "claimed_domain": metadata.get("issuer_claimed_domain"),
            "accreditations_mentioned": metadata.get("accreditations_mentioned", []),
            "independently_verified": final_status == "SOURCE_VERIFIED",
        },
        issuer_identity_evidence=issuer_identity_evidence,
        signals=signals,
    )
    return finalize(
        final_status,
        final_prov,
        dti,
        issuer_label,
        ingestion_status="ACCEPTED",
        qr_consistency=qr_consistency,
        pdf_sig=pipeline["pdf_signature"],
        is_syn=False,
    )
