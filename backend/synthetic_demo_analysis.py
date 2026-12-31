"""Isolated Synthetic Demo Health-Event Analyzer (Strictly Outside Document Verification).

CRITICAL SAFETY & HONESTY BOUNDARIES:
  1. Never modifies, weakens, or bypasses `verification.py`, `document_engine.py`,
     `offline_forensics.py`, or `issuer_verification.py`.
  2. Accepts ONLY explicitly marked fictional/synthetic test PDFs (e.g. 'SYNTHETIC TEST DATA',
     'SYNTHETIC • NOT LAB-ISSUED', 'FICTIONAL FOLLOW-UP LAB REPORT', 'SAMPLE / TEST ONLY').
  3. NEVER claims offline verification passed (`offline_checks_passed=False`), NEVER claims
     genuine laboratory issuance (`issuer_authenticated=False`), and NEVER writes into
     authoritative verified `risks` or binding underwriting/claims evidence.
  4. Still enforces customer patient-name binding (rejects mismatched patient reports).
  5. Feeds extracted observations into the exact same `preliminary_screening_insight()` and
     `compare_provisional_snapshots()` rule engine — ZERO hardcoded scores!
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import re
from typing import Any

_SYNTHETIC_MARKER_RE = re.compile(
    r"\b("
    r"synthetic\s+test\s+data|"
    r"synthetic\s*[•\-–—|]\s*not\s+lab[\s-]*issued|"
    r"fictional\s+follow[\s-]*up\s+lab\s+report|"
    r"fictional\s+educational\s+report|"
    r"sample\s*/\s*test\s+only|"
    r"not\s+a\s+real\s+laboratory\s+report|"
    r"computer[\s-]*generated\s+training\s+data|"
    r"deliberately\s+fictional|"
    r"synthetic\s+new\s+health\s+event"
    r")\b",
    re.I,
)

# Canonical observation definitions aligned 1:1 with InsuraLife UCUM codes & units:
_TEST_DEFS: list[tuple[re.Pattern[str], str, str, str, str]] = [
    (re.compile(r"^(?:haemoglobin|hemoglobin)\s*(?:\(hb\))?$", re.I), "HB", "Haemoglobin (Hb)", "HEMATOLOGY", "g/dL"),
    (re.compile(r"^(?:erythrocyte\s*\(rbc\)\s*count|rbc\s*count|total\s*rbc)$", re.I), "RBC", "RBC Count", "HEMATOLOGY", "10*6/uL"),
    (re.compile(r"^(?:pcv\s*\(packed\s*cell\s*volume\)|packed\s*cell\s*volume|pcv|hematocrit)$", re.I), "PCV", "PCV / Hematocrit", "HEMATOLOGY", "%"),
    (re.compile(r"^(?:mcv\s*\(mean\s*corpuscular\s*volume\)|mcv)$", re.I), "MCV", "MCV", "HEMATOLOGY", "fL"),
    (re.compile(r"^(?:total\s*leucocytes\s*\(wbc\)\s*count|total\s*wbc\s*count|wbc\s*count|total\s*leucocyte\s*count)$", re.I), "WBC", "Total WBC Count", "HEMATOLOGY", "/uL"),
    (re.compile(r"^neutrophils?$", re.I), "NEUTROPHILS", "Neutrophils", "HEMATOLOGY", "%"),
    (re.compile(r"^(?:platelet\s*count|platelets)$", re.I), "PLATELETS", "Platelet Count", "HEMATOLOGY", "10*3/uL"),
    (re.compile(r"^(?:fasting\s*blood\s*glucose|fasting\s*glucose|blood\s*glucose\s*fasting|fbs)$", re.I), "GLUCOSE_FASTING", "Fasting Blood Glucose", "METABOLIC_GLYCEMIC", "mg/dL"),
    (re.compile(r"^(?:hba1c(?:\s*\(glycated\s*ha?emoglobin\))?|glycated\s*ha?emoglobin)$", re.I), "HBA1C", "HbA1c", "METABOLIC_GLYCEMIC", "%"),
    (re.compile(r"^(?:creatinine,?\s*serum|serum\s*creatinine|creatinine)$", re.I), "CREATININE", "Serum Creatinine", "RENAL_URINALYSIS", "mg/dL"),
    (re.compile(r"^(?:calcium,?\s*serum|serum\s*calcium|calcium)$", re.I), "CALCIUM", "Serum Calcium", "BIOCHEMISTRY_ELECTROLYTES", "mg/dL"),
    (re.compile(r"^(?:esr(?:\s*\(erythrocyte\s*sedimentation\s*rate\))?)$", re.I), "ESR", "ESR", "INFLAMMATORY", "mm/h"),
    (re.compile(r"^(?:total\s*cholesterol|cholesterol,?\s*total)$", re.I), "TOTAL_CHOLESTEROL", "Total Cholesterol", "LIPID_PROFILE", "mg/dL"),
    (re.compile(r"^(?:ldl\s*cholesterol|cholesterol\s*ldl|ldl)$", re.I), "LDL", "LDL Cholesterol", "LIPID_PROFILE", "mg/dL"),
    (re.compile(r"^(?:hdl\s*cholesterol|cholesterol\s*hdl|hdl)$", re.I), "HDL", "HDL Cholesterol", "LIPID_PROFILE", "mg/dL"),
    (re.compile(r"^(?:triglycerides?|serum\s*triglycerides?)$", re.I), "TRIGLYCERIDES", "Triglycerides", "LIPID_PROFILE", "mg/dL"),
    (re.compile(r"^(?:specific\s*gravity|urine\s*specific\s*gravity)$", re.I), "URINE_SPECIFIC_GRAVITY", "Specific Gravity", "RENAL_URINALYSIS", "{ratio}"),
    (re.compile(r"^(?:reaction\s*\(ph\)|urine\s*ph)$", re.I), "URINE_PH", "Urine pH", "RENAL_URINALYSIS", "[pH]"),
    (re.compile(r"^(?:urine\s*protein(?:\s*\(albumin\))?|urine\s*albumin)$", re.I), "URINE_ALBUMIN", "Urine Albumin (Protein)", "RENAL_URINALYSIS", ""),
    (re.compile(r"^(?:urine\s*glucose(?:\s*\(sugar\))?|urine\s*sugar)$", re.I), "URINE_SUGAR", "Urine Sugar (Glucose)", "RENAL_URINALYSIS", ""),
    (re.compile(r"^(?:pus\s*cells(?:\s*\(wbcs\))?|urine\s*pus\s*cells)$", re.I), "URINE_PUS_CELLS", "Pus Cells", "RENAL_URINALYSIS", "/[HPF]"),
    (re.compile(r"^(?:red\s*blood\s*cells|urine\s*rbc)$", re.I), "URINE_RBC", "Urine RBCs", "RENAL_URINALYSIS", "/[HPF]"),
    (re.compile(r"^(?:crystals|urine\s*crystals)$", re.I), "URINE_CRYSTALS", "Urine Crystals", "RENAL_URINALYSIS", "/[HPF]"),
    (re.compile(r"^(?:systolic\s*(?:bp|blood\s*pressure)|sbp)$", re.I), "SBP", "Systolic Blood Pressure", "CARDIAC_VITALS", "mm[Hg]"),
]

_FLAG_RE = re.compile(r"^(NORMAL|HIGH|LOW|BORDERLINE|CRITICAL|ABNORMAL)$", re.I)
_NUM_RE = re.compile(r"^[<>]?\s*(\d{1,3}(?:,\d{3})*(?:\.\d+)?|\d+(?:\.\d+)?)$")


def is_explicitly_marked_synthetic_pdf(data: bytes) -> tuple[bool, str]:
    """Read-only text scan (via PyMuPDF) checking whether a PDF is explicitly labeled as synthetic test data."""
    if not data or not data.startswith(b"%PDF"):
        return False, ""
    try:
        import pymupdf
        doc = pymupdf.open(stream=data, filetype="pdf")
        full = "\n".join(page.get_text("text") for page in doc)
        doc.close()
    except Exception:
        return False, ""
    m = _SYNTHETIC_MARKER_RE.search(full)
    return (bool(m), m.group(0) if m else "")


def _parse_date_dmy(raw: str) -> str:
    s = (raw or "").strip()
    m_iso = re.search(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m_iso:
        return f"{m_iso.group(1)}-{m_iso.group(2)}-{m_iso.group(3)}"
    m_dmy = re.search(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", s)
    if m_dmy:
        d, m, y = int(m_dmy.group(1)), int(m_dmy.group(2)), int(m_dmy.group(3))
        if 1 <= m <= 12 and 1 <= d <= 31:
            return f"{y:04d}-{m:02d}-{d:02d}"
    return ""


def _match_patient(doc_name: str, expected_name: str) -> tuple[bool, bool]:
    """Returns (matched, mismatch_detected)."""
    if not doc_name or not expected_name.strip():
        return False, False
    honorifics = {"mr", "mrs", "ms", "miss", "dr", "shri", "smt", "master"}
    exp_t = {t for t in re.findall(r"[a-z]{2,}", expected_name.lower()) if t not in honorifics}
    doc_t = {t for t in re.findall(r"[a-z]{2,}", doc_name.lower()) if t not in honorifics}
    if not exp_t or not doc_t:
        return False, False
    ov = exp_t & doc_t
    if len(ov) >= min(2, len(exp_t)) or ov == exp_t:
        return True, False
    return False, True


def _infer_flag(code: str, val: float | None, raw_flag: str, ref_str: str) -> str:
    if raw_flag:
        rf = raw_flag.strip().upper()
        if rf in {"HIGH", "LOW", "NORMAL", "CRITICAL"}:
            return rf
        if rf in {"BORDERLINE", "ABNORMAL"}:
            return "HIGH"
    if val is None:
        return "NORMAL"
    # Parse numeric range "low - high" or "Below X"
    m_rng = re.search(r"(\d+(?:\.\d+)?)\s*[-–]\s*(\d+(?:\.\d+)?)", ref_str or "")
    if m_rng:
        lo, hi = float(m_rng.group(1)), float(m_rng.group(2))
        if val < lo:
            return "LOW"
        if val > hi:
            return "HIGH"
        return "NORMAL"
    m_below = re.search(r"(?:below|<)\s*(\d+(?:\.\d+)?)", ref_str or "", re.I)
    if m_below:
        return "HIGH" if val >= float(m_below.group(1)) else "NORMAL"
    return "NORMAL"


def extract_synthetic_demo_report(
    data: bytes,
    filename: str,
    *,
    expected_patient_name: str = "",
) -> dict[str, Any]:
    """Safely extract structured observations from an explicitly-marked fictional/synthetic test PDF.

    Raises ValueError if the file is NOT explicitly labeled synthetic/fictional, is unreadable,
    contains no usable observations, or belongs to a different patient.
    """
    if not data or not data.startswith(b"%PDF"):
        raise ValueError("Synthetic Demo Analysis only supports readable PDF test reports.")

    try:
        import pymupdf
        doc = pymupdf.open(stream=data, filetype="pdf")
        pages_text = [pg.get_text("text") for pg in doc]
        doc.close()
    except Exception as exc:
        raise ValueError(f"Could not read PDF text: {exc}") from exc

    full_text = "\n".join(pages_text)
    m_syn = _SYNTHETIC_MARKER_RE.search(full_text)
    if not m_syn:
        raise ValueError(
            "This file is NOT explicitly marked as a fictional/synthetic test document. "
            "Real medical reports must go through standard document verification — never the Synthetic Demo pathway."
        )

    sha256 = hashlib.sha256(data).hexdigest()

    # Patient name & binding check
    m_pat = re.search(r"Patient\s*Name\s*:\s*([A-Za-z][A-Za-z .'-]{2,65})", full_text, re.I)
    patient_name = ""
    if m_pat:
        patient_name = re.split(r"\s{2,}|\b(?:Collected|Age|Gender|Sex|Patient\s*Ref|Report)\b", m_pat.group(1), maxsplit=1)[0].strip(" :|-")

    pat_matched, pat_mismatch = _match_patient(patient_name, expected_patient_name)
    if pat_mismatch:
        raise ValueError(
            f"Patient name on synthetic report ('{patient_name}') does not match your account profile ('{expected_patient_name}')."
        )

    # Report date extraction
    m_date = re.search(r"(?:Collected\s*On|Reported\s*On|Report\s*Date|Collected)\s*:\s*([^\n]{6,30})", full_text, re.I)
    report_date = _parse_date_dmy(m_date.group(1)) if m_date else datetime.now(timezone.utc).date().isoformat()
    if not report_date:
        report_date = datetime.now(timezone.utc).date().isoformat()

    m_rid = re.search(r"Report\s*ID\s*:\s*([A-Z0-9/_-]{4,40})", full_text, re.I)
    report_id = m_rid.group(1).strip() if m_rid else ""

    # Parse observations across pages (supports BOTH multi-line 5-column ReportLab tables AND single-line rows!)
    extracted_fields: list[dict[str, Any]] = []
    normalized_medical: dict[str, dict[str, Any]] = {}
    seen_codes: set[str] = set()

    for page_num, ptxt in enumerate(pages_text, start=1):
        lines = [ln.strip() for ln in ptxt.splitlines() if ln.strip()]
        idx = 0
        while idx < len(lines):
            ln = lines[idx]
            matched_def = None
            for pat, code, cname, cat, def_unit in _TEST_DEFS:
                if pat.fullmatch(ln):
                    matched_def = (code, cname, cat, def_unit)
                    break

            if matched_def:
                code, cname, cat, def_unit = matched_def
                # Multi-line table layout: line+1 = value, line+2 = unit, line+3 = ref, line+4 = flag
                val_raw = lines[idx + 1] if idx + 1 < len(lines) else ""
                unit_raw = lines[idx + 2] if idx + 2 < len(lines) else ""
                ref_raw = lines[idx + 3] if idx + 3 < len(lines) else ""
                flag_raw = lines[idx + 4] if idx + 4 < len(lines) else ""

                # Check if flag appeared earlier (when unit/ref omitted)
                if _FLAG_RE.fullmatch(unit_raw):
                    flag_raw, unit_raw, ref_raw = unit_raw, def_unit, ""
                    step = 3
                elif _FLAG_RE.fullmatch(ref_raw):
                    flag_raw, ref_raw = ref_raw, ""
                    step = 4
                elif _FLAG_RE.fullmatch(flag_raw):
                    step = 5
                else:
                    flag_raw = ""
                    step = 2

                unit_clean = "" if unit_raw in {"-", "—", ""} else unit_raw
                if not unit_clean:
                    unit_clean = def_unit

                m_num = _NUM_RE.fullmatch(val_raw.replace(",", ""))
                num_val: float | None = float(m_num.group(1)) if m_num else None
                flag = _infer_flag(code, num_val, flag_raw, ref_raw)

                if code not in seen_codes and (num_val is not None or val_raw.lower() in {"absent", "present", "clear", "pale yellow", "negative", "positive", "trace"}):
                    seen_codes.add(code)
                    ef = {
                        "canonical_code": code,
                        "canonical_name": cname,
                        "value": num_val if num_val is not None else val_raw,
                        "numeric_value": num_val,
                        "normalized_value": num_val,
                        "source_unit": unit_clean,
                        "normalized_unit": unit_clean,
                        "reference_interval": ref_raw,
                        "abnormal_flag": flag,
                        "category": cat,
                        "page": page_num,
                    }
                    extracted_fields.append(ef)
                    if num_val is not None:
                        normalized_medical[code] = {
                            "value": num_val,
                            "unit": unit_clean,
                            "result_type": "NUMERIC",
                        }
                idx += step
                continue

            # Also support single-line format: "HbA1c  6.8 %  (Ref: ...) HIGH"
            for pat, code, cname, cat, def_unit in _TEST_DEFS:
                if code in seen_codes:
                    continue
                # Try prefix match on line
                prefix_re = re.compile(r"^(?:" + pat.pattern.lstrip("^").rstrip("$") + r")\s*[:\-]?\s+(.+)$", re.I)
                ms = prefix_re.match(ln)
                if ms:
                    tail = ms.group(1)
                    mn = re.search(r"(\d{1,3}(?:,\d{3})*(?:\.\d+)?|\d+(?:\.\d+)?)", tail)
                    if mn:
                        num_val = float(mn.group(1).replace(",", ""))
                        mf = re.search(r"\b(HIGH|LOW|NORMAL|CRITICAL|BORDERLINE|ABNORMAL)\b", tail, re.I)
                        flag = _infer_flag(code, num_val, mf.group(1) if mf else "", tail)
                        seen_codes.add(code)
                        extracted_fields.append({
                            "canonical_code": code,
                            "canonical_name": cname,
                            "value": num_val,
                            "numeric_value": num_val,
                            "normalized_value": num_val,
                            "source_unit": def_unit,
                            "normalized_unit": def_unit,
                            "reference_interval": "",
                            "abnormal_flag": flag,
                            "category": cat,
                            "page": page_num,
                        })
                        normalized_medical[code] = {"value": num_val, "unit": def_unit, "result_type": "NUMERIC"}
                    break
            idx += 1

    if not extracted_fields:
        raise ValueError("No usable medical observations could be parsed from the synthetic test PDF.")

    categories = sorted({ef["category"] for ef in extracted_fields})
    return {
        "status": "SYNTHETIC_DEMO_ONLY",
        "is_synthetic_demo": True,
        "synthetic_marker_matched": m_syn.group(0),
        "sha256": sha256,
        "filename": filename,
        "extracted_fields": extracted_fields,
        "normalized_medical": normalized_medical,
        "categories_covered": categories,
        "metadata": {
            "patient_name": patient_name,
            "patient_name_matched": pat_matched,
            "patient_mismatch_detected": False,
            "report_date": report_date,
            "report_id": report_id,
            "page_count": len(pages_text),
            "detected_issuer_name": "Synthetic Demo Test Data (NOT Lab-Issued)",
            "report_type": "SYNTHETIC_DEMO_FOLLOWUP",
        },
        "offline_verification": {
            "passed": False,
            "status": "SYNTHETIC_DEMO_UNVERIFIED",
            "issuer_authenticated": False,
            "badge_label": "Synthetic Demo Assessment (Not Lab-Verified)",
            "badge_subtext": (
                "Analyzed through the isolated Synthetic Demo pathway using explicitly marked fictional test data. "
                "NOT a genuine laboratory report and NOT verified for real underwriting or claims."
            ),
        },
    }
