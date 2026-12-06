"""Open-World, Lab-Agnostic Multi-Page Medical Document Intelligence Engine (V4).

Improvements in V4 (fixing the real Metropolis DTI=48 root cause):
- Robust real-world metadata extraction across Indian & international labs:
  - Patient names (`Patient Name`, `Name :`, `Mr./Mrs./Ms./Miss/Master`)
  - Visit / Lab / Accession / Sample / UHID / Barcode IDs (`VID`, `SID`, `Visit ID`, `Lab ID`, `Reg No`, `MRN`, `Accession`)
  - Real date formats (`DD-MMM-YYYY`, `DD/MM/YYYY`, `DD.MM.YYYY`, `DD MMM YYYY`, `YYYY-MM-DD`)
  - Multi-page continuity (`Page 1 of 7`, `Page : 1 of 7`, `1/7`, `1 of 7`)
  - Pathologist signoff (`MD`, `MBBS`, `DCP`, `DNB`, `FRCPath`, `Consultant Pathologist`, `Authorised Signatory`, `Lab Director`)
  - Broader clinical analytes (CBC, platelets, calcium, ESR, malaria, Widal, fever panels, urine routine/microscopy, LFT, KFT, lipid, thyroid, glycemic)
  - Automatic OCR retry on image-heavy pages with sparse text layers
- Keeps original extracted evidence immutable; never fabricates values; abnormal medical values are NEVER forgery signals.
"""
from __future__ import annotations
from dataclasses import asdict, dataclass, field
import io
import re
import time
from typing import Any
import xml.etree.ElementTree as ET
import zipfile

import pymupdf
from docx import Document
from PIL import Image, ImageSequence

from offline_forensics import analyze_image_quality, run_local_ocr, scan_prompt_injections

CANONICAL_TESTS: list[tuple[re.Pattern, str, str, str, str, str]] = [
    (re.compile(r"\b(?:hba1c|glycosylated\s+ha?emoglobin|glycated\s+ha?emoglobin)\b", re.I), "HBA1C", "HbA1c", "METABOLIC_GLYCEMIC", "4548-4", "%"),
    (re.compile(r"\b(?:ha?emoglobin|hgb|hb)\b", re.I), "HB", "Haemoglobin (Hb)", "HEMATOLOGY", "718-7", "g/dL"),
    (re.compile(r"\b(?:rbc\s*count|red\s+blood\s+cell|erythrocytes?)\b", re.I), "RBC", "RBC Count", "HEMATOLOGY", "789-8", "10*6/uL"),
    (re.compile(r"\b(?:total\s+wbc|wbc\s*count|white\s+blood\s+cell|leukocytes?|tlc|total\s+leucocyte)\b", re.I), "WBC", "Total WBC Count", "HEMATOLOGY", "6690-2", "/uL"),
    (re.compile(r"\b(?:mpv|mean\s+platelet\s+volume)\b", re.I), "MPV", "MPV", "HEMATOLOGY", "32623-1", "fL"),
    (re.compile(r"\b(?:platelet\s*count|platelets?|plt)\b", re.I), "PLATELETS", "Platelet Count", "HEMATOLOGY", "777-3", "10*3/uL"),
    (re.compile(r"\b(?:pcv|hematocrit|haematocrit|hct|packed\s+cell\s+volume)\b", re.I), "PCV", "PCV / Hematocrit", "HEMATOLOGY", "4544-3", "%"),
    (re.compile(r"\b(?:mcv|mean\s+corpuscular\s+volume)\b", re.I), "MCV", "MCV", "HEMATOLOGY", "787-2", "fL"),
    (re.compile(r"\b(?:mchc)\b", re.I), "MCHC", "MCHC", "HEMATOLOGY", "786-4", "g/dL"),
    (re.compile(r"\b(?:mch)\b(?!c)", re.I), "MCH", "MCH", "HEMATOLOGY", "785-6", "pg"),
    (re.compile(r"\b(?:rdw(?:-cv|-sd)?)\b", re.I), "RDW", "RDW-CV", "HEMATOLOGY", "788-0", "%"),
    (re.compile(r"\b(?:absolute\s+neutrophils?(?:\s+count)?|neutrophils?\s*\(?\s*abs(?:olute)?\s*\)?|anc\b)\b", re.I), "ABS_NEUTROPHILS", "Absolute Neutrophil Count", "HEMATOLOGY", "751-8", "10*3/uL"),
    (re.compile(r"\b(?:absolute\s+lymphocytes?(?:\s+count)?|lymphocytes?\s*\(?\s*abs(?:olute)?\s*\)?|alc\b)\b", re.I), "ABS_LYMPHOCYTES", "Absolute Lymphocyte Count", "HEMATOLOGY", "731-0", "10*3/uL"),
    (re.compile(r"\b(?:absolute\s+monocytes?(?:\s+count)?|monocytes?\s*\(?\s*abs(?:olute)?\s*\)?|amc\b)\b", re.I), "ABS_MONOCYTES", "Absolute Monocyte Count", "HEMATOLOGY", "742-7", "10*3/uL"),
    (re.compile(r"\b(?:absolute\s+eosinophils?(?:\s+count)?|eosinophils?\s*\(?\s*abs(?:olute)?\s*\)?|aec\b)\b", re.I), "ABS_EOSINOPHILS", "Absolute Eosinophil Count", "HEMATOLOGY", "711-2", "10*3/uL"),
    (re.compile(r"\b(?:absolute\s+basophils?(?:\s+count)?|basophils?\s*\(?\s*abs(?:olute)?\s*\)?|abc\b)\b", re.I), "ABS_BASOPHILS", "Absolute Basophil Count", "HEMATOLOGY", "704-7", "10*3/uL"),
    (re.compile(r"\b(?:neutrophils?|polymorphs?)\b", re.I), "NEUTROPHILS", "Neutrophils", "HEMATOLOGY", "770-8", "%"),
    (re.compile(r"\b(?:lymphocytes?)\b", re.I), "LYMPHOCYTES", "Lymphocytes", "HEMATOLOGY", "736-9", "%"),
    (re.compile(r"\b(?:monocytes?)\b", re.I), "MONOCYTES", "Monocytes", "HEMATOLOGY", "5905-5", "%"),
    (re.compile(r"\b(?:eosinophils?)\b", re.I), "EOSINOPHILS", "Eosinophils", "HEMATOLOGY", "713-8", "%"),
    (re.compile(r"\b(?:basophils?)\b", re.I), "BASOPHILS", "Basophils", "HEMATOLOGY", "706-2", "%"),
    (re.compile(r"\b(?:esr|erythrocyte\s+sedimentation\s+rate)\b", re.I), "ESR", "ESR", "INFLAMMATORY", "4537-7", "mm/h"),
    (re.compile(r"\b(?:crp|c-reactive\s+protein)\b", re.I), "CRP", "C-Reactive Protein (CRP)", "INFLAMMATORY", "1988-5", "mg/L"),
    (re.compile(r"\b(?:serum\s+calcium|calcium(?:\s*,?\s*serum)?|total\s+calcium)\b", re.I), "CALCIUM", "Serum Calcium", "BIOCHEMISTRY_ELECTROLYTES", "17861-6", "mg/dL"),
    (re.compile(r"\b(?:vitamin\s*d|25-oh\s+vitamin\s*d)\b", re.I), "VITAMIN_D", "Vitamin D (25-OH)", "BIOCHEMISTRY_ELECTROLYTES", "1989-3", "ng/mL"),
    (re.compile(r"\b(?:vitamin\s*b12)\b", re.I), "VITAMIN_B12", "Vitamin B12", "BIOCHEMISTRY_ELECTROLYTES", "2132-9", "pg/mL"),
    (re.compile(r"\b(?:fasting\s+(?:blood\s+)?glucose|fbs|blood\s+glucose|random\s+blood\s+sugar)\b", re.I), "GLUCOSE_FASTING", "Fasting Blood Glucose", "METABOLIC_GLYCEMIC", "1558-6", "mg/dL"),
    (re.compile(r"\b(?:ldl(?:\s+cholesterol)?)\b", re.I), "LDL", "LDL Cholesterol", "LIPID_PROFILE", "13457-7", "mg/dL"),
    (re.compile(r"\b(?:hdl(?:\s+cholesterol)?)\b", re.I), "HDL", "HDL Cholesterol", "LIPID_PROFILE", "2085-9", "mg/dL"),
    (re.compile(r"\b(?:total\s+cholesterol|cholesterol\s*,?\s*total)\b", re.I), "TOTAL_CHOLESTEROL", "Total Cholesterol", "LIPID_PROFILE", "2093-3", "mg/dL"),
    (re.compile(r"\b(?:triglycerides?)\b", re.I), "TRIGLYCERIDES", "Triglycerides", "LIPID_PROFILE", "2571-8", "mg/dL"),
    (re.compile(r"\b(?:serum\s+creatinine|creatinine)\b", re.I), "CREATININE", "Serum Creatinine", "RENAL_URINALYSIS", "2160-0", "mg/dL"),
    (re.compile(r"\b(?:blood\s+urea|urea(?:\s*,?\s*serum)?)\b", re.I), "UREA", "Blood Urea", "RENAL_URINALYSIS", "3094-0", "mg/dL"),
    (re.compile(r"\b(?:uric\s+acid)\b", re.I), "URIC_ACID", "Uric Acid", "RENAL_URINALYSIS", "3084-1", "mg/dL"),
    (re.compile(r"\b(?:sgpt|alt\b|alanine\s+aminotransferase)\b", re.I), "ALT_SGPT", "SGPT / ALT", "BIOCHEMISTRY_ELECTROLYTES", "1742-6", "U/L"),
    (re.compile(r"\b(?:sgot|ast\b|aspartate\s+aminotransferase)\b", re.I), "AST_SGOT", "SGOT / AST", "BIOCHEMISTRY_ELECTROLYTES", "1920-8", "U/L"),
    (re.compile(r"\b(?:tsh|thyroid\s+stimulating)\b", re.I), "TSH", "TSH", "BIOCHEMISTRY_ELECTROLYTES", "3016-3", "uIU/mL"),
    (re.compile(r"\b(?:systolic\s+blood\s+pressure|sbp)\b", re.I), "SBP", "Systolic Blood Pressure", "CARDIAC_VITALS", "8480-6", "mm[Hg]"),
    (re.compile(r"\b(?:malaria.*vivax|p\.?\s*vivax)\b", re.I), "MALARIA_VIVAX", "Malaria Parasite Smear (P. vivax)", "INFECTIOUS_SEROLOGY", "32700-7", ""),
    (re.compile(r"\b(?:malaria.*falciparum|p\.?\s*falciparum)\b", re.I), "MALARIA_FALCIPARUM", "Malaria Parasite Smear (P. falciparum)", "INFECTIOUS_SEROLOGY", "32701-5", ""),
    (re.compile(r"\b(?:malaria(?:l)?(?:\s+parasite)?|mp\s+antigen|mp\s+smear)\b", re.I), "MALARIA", "Malaria Parasite Smear", "INFECTIOUS_SEROLOGY", "32700-7", ""),
    (re.compile(r"\b(?:dengue\s*ns1|dengue\s*ig[mg]|dengue)\b", re.I), "DENGUE", "Dengue Serology", "INFECTIOUS_SEROLOGY", "75377-2", ""),
    (re.compile(r"\b(?:s\.?\s*typhi|salmonella\s+typhi).{0,12}['\"]?o['\"]?\b", re.I), "WIDAL_TYPHI_O", "Salmonella Typhi 'O'", "INFECTIOUS_SEROLOGY", "11011-4", ""),
    (re.compile(r"\b(?:s\.?\s*typhi|salmonella\s+typhi).{0,12}['\"]?h['\"]?\b", re.I), "WIDAL_TYPHI_H", "Salmonella Typhi 'H'", "INFECTIOUS_SEROLOGY", "11011-4", ""),
    (re.compile(r"\b(?:paratyphi).{0,12}['\"]?ah['\"]?\b", re.I), "WIDAL_PARATYPHI_AH", "Salmonella Paratyphi 'AH'", "INFECTIOUS_SEROLOGY", "11011-4", ""),
    (re.compile(r"\b(?:paratyphi).{0,12}['\"]?bh['\"]?\b", re.I), "WIDAL_PARATYPHI_BH", "Salmonella Paratyphi 'BH'", "INFECTIOUS_SEROLOGY", "11011-4", ""),
    (re.compile(r"\b(?:urine\s+ph|reaction\s*/?\s*ph|\bph\b)\b", re.I), "URINE_PH", "Urine pH", "RENAL_URINALYSIS", "5803-2", "[pH]"),
    (re.compile(r"\b(?:specific\s+gravity)\b", re.I), "URINE_SPECIFIC_GRAVITY", "Specific Gravity", "RENAL_URINALYSIS", "5811-5", "{ratio}"),
    (re.compile(r"\b(?:urine\s+albumin|albumin\s*\(?protein\)?|urine\s+protein|\balbumin\b)\b", re.I), "URINE_ALBUMIN", "Urine Albumin (Protein)", "RENAL_URINALYSIS", "5804-0", ""),
    (re.compile(r"\b(?:urine\s+sugar|urine\s+glucose|\bsugar\b)\b", re.I), "URINE_SUGAR", "Urine Sugar (Glucose)", "RENAL_URINALYSIS", "5792-7", ""),
    (re.compile(r"\b(?:ketone|ketones)\b", re.I), "URINE_KETONES", "Urine Ketones", "RENAL_URINALYSIS", "5797-6", ""),
    (re.compile(r"\b(?:bile\s+salts?|bile\s+pigments?|urobilinogen)\b", re.I), "URINE_BILE", "Urine Bile / Urobilinogen", "RENAL_URINALYSIS", "5770-3", ""),
    (re.compile(r"\b(?:urine\s+crystals?|crystals?)\b", re.I), "URINE_CRYSTALS", "Urine Crystals", "RENAL_URINALYSIS", "5781-0", "/[HPF]"),
    (re.compile(r"\b(?:pus\s+cells?|leucocytes?\s+in\s+urine)\b", re.I), "URINE_PUS_CELLS", "Pus Cells", "RENAL_URINALYSIS", "5821-4", "/[HPF]"),
    (re.compile(r"\b(?:epithelial\s+cells?)\b", re.I), "URINE_EPITHELIAL", "Epithelial Cells", "RENAL_URINALYSIS", "5787-7", "/[HPF]"),
    (re.compile(r"\b(?:casts?)\b", re.I), "URINE_CASTS", "Urine Casts", "RENAL_URINALYSIS", "5773-7", "/[LPF]"),
    (re.compile(r"\b(?:urine\s+colou?r|\bcolou?r\b)\b", re.I), "URINE_COLOUR", "Urine Colour", "RENAL_URINALYSIS", "5778-6", ""),
    (re.compile(r"\b(?:urine\s+appearance|\bappearance\b|transparency)\b", re.I), "URINE_APPEARANCE", "Urine Appearance", "RENAL_URINALYSIS", "5767-9", ""),
    (re.compile(r"\b(?:direct\s+bilirubin|bilirubin\s*,?\s*direct)\b", re.I), "BILIRUBIN_DIRECT", "Bilirubin (Direct)", "BIOCHEMISTRY_ELECTROLYTES", "1968-7", "mg/dL"),
    (re.compile(r"\b(?:total\s+bilirubin|bilirubin\s*,?\s*total)\b", re.I), "BILIRUBIN_TOTAL", "Bilirubin (Total)", "BIOCHEMISTRY_ELECTROLYTES", "1975-2", "mg/dL"),
    (re.compile(r"\b(?:alkaline\s+phosphatase|alp\b)\b", re.I), "ALP", "Alkaline Phosphatase (ALP)", "BIOCHEMISTRY_ELECTROLYTES", "6768-6", "U/L"),
    (re.compile(r"\b(?:serum\s+sodium|\bsodium\b)\b", re.I), "SODIUM", "Serum Sodium", "BIOCHEMISTRY_ELECTROLYTES", "2951-2", "mEq/L"),
    (re.compile(r"\b(?:serum\s+potassium|\bpotassium\b)\b", re.I), "POTASSIUM", "Serum Potassium", "BIOCHEMISTRY_ELECTROLYTES", "2823-3", "mEq/L"),
    (re.compile(r"\b(?:serum\s+chloride|\bchloride\b)\b", re.I), "CHLORIDE", "Serum Chloride", "BIOCHEMISTRY_ELECTROLYTES", "2075-0", "mEq/L"),
    (re.compile(r"\b(?:vldl(?:\s+cholesterol)?)\b", re.I), "VLDL", "VLDL Cholesterol", "LIPID_PROFILE", "13458-5", "mg/dL"),
    (re.compile(r"\b(?:total\s+protein)\b", re.I), "TOTAL_PROTEIN", "Total Protein", "BIOCHEMISTRY_ELECTROLYTES", "2885-2", "g/dL"),
    (re.compile(r"\b(?:serum\s+albumin)\b", re.I), "SERUM_ALBUMIN", "Serum Albumin", "BIOCHEMISTRY_ELECTROLYTES", "1751-7", "g/dL"),
    (re.compile(r"\b(?:globulin)\b", re.I), "GLOBULIN", "Serum Globulin", "BIOCHEMISTRY_ELECTROLYTES", "2336-6", "g/dL"),
    (re.compile(r"\b(?:pct|plateletcrit)\b", re.I), "PCT", "Plateletcrit (PCT)", "HEMATOLOGY", "51637-7", "%"),
    (re.compile(r"\b(?:pdw)\b", re.I), "PDW", "PDW", "HEMATOLOGY", "32207-3", "fL"),
    (re.compile(r"\b(?:urine\s+rbc|red\s+blood\s+cells\s*\(?urine\)?)\b", re.I), "URINE_RBC", "Urine RBCs", "RENAL_URINALYSIS", "5808-1", "/[HPF]"),
    (re.compile(r"\b(?:urine\s+bacteria|\bbacteria\b)\b", re.I), "URINE_BACTERIA", "Urine Bacteria", "RENAL_URINALYSIS", "5769-5", ""),
    (re.compile(r"\b(?:urine\s+mucus|\bmucus\b)\b", re.I), "URINE_MUCUS", "Urine Mucus", "RENAL_URINALYSIS", "5798-4", ""),
    (re.compile(r"\b(?:hepatitis\s*b|hbsag)\b", re.I), "HBSAG", "Hepatitis B Surface Antigen", "INFECTIOUS_SEROLOGY", "5195-3", ""),
]

QUALITATIVE_VALUES = {
    "absent", "present", "negative", "positive", "non-reactive", "non reactive", "reactive",
    "no agglutination", "agglutination seen", "nil", "trace", "clear", "turbid", "hazy",
    "pale yellow", "yellow", "straw", "amber", "acidic", "alkaline", "normal", "not detected",
    "detected", "seen", "not seen", "none", "occasional", "few", "adequate",
}

ABNORMAL_QUALITATIVE = {"present", "positive", "reactive", "agglutination seen", "detected"}

UNIT_PATTERN = re.compile(
    r"^(?:gm?/dl|g/dl|g/l|mg/dl|mmol/l|umol/l|µmol/l|ug/dl|ng/ml|pg/ml|u/l|iu/l|iu/ml|uiu/ml|µiu/ml|"
    r"mill/cu\.?mm|million/cu\.?mm|10[\^*]?[6⁶]/[uµμ]l|cells/cu\.?mm|/cu\.?mm|/cumm|/[uµμ]l|"
    r"[x×]?10[\^*]?[3³]/[uµμ]l|[x×]?10[\^*]?[9⁹]/l|thou/cu\.?mm|thou/mm3|thousand/[uµμ]l|k/[uµμ]l|"
    r"lakhs?/cu\.?mm|fl|pg|%|mm/hr|mm/h|mm\s*at\s*1st\s*hr|mmhg|"
    r"avg/hpf|/hpf|/lpf|meq/l|ratio|mg/l)$",
    re.I,
)

THOUSAND_SCALE_UNIT_RE = re.compile(
    r"^(?:[x×]?10[\^*]?[3³]/[uµμ]l|[x×]?10[\^*]?[9⁹]/l|thou/cu\.?mm|thou/mm3|thousand/[uµμ]l|k/[uµμ]l)$",
    re.I,
)
PER_UL_UNIT_RE = re.compile(r"^(?:cells/cu\.?mm|/cu\.?mm|/cumm|/[uµμ]l)$", re.I)
LAKH_UNIT_RE = re.compile(r"^lakhs?/cu\.?mm$", re.I)
ABSOLUTE_CELL_CODES = {
    "ABS_NEUTROPHILS", "ABS_LYMPHOCYTES", "ABS_MONOCYTES", "ABS_EOSINOPHILS", "ABS_BASOPHILS",
    "WBC", "PLATELETS",
}

HEADER_SKIP_WORDS = {
    "test description", "test name", "investigation", "parameter", "observed value",
    "result", "unit", "units", "biological ref", "reference interval", "reference range",
    "patient name", "age / gender", "age/sex", "referred by", "lab id", "accession",
    "sample collected", "report released", "specimen", "barcode", "page ", "end of page",
    "electronically signed", "authorised by", "verified by", "consultant pathologist",
    "www.", "http://", "https://", "the pathology specialist", "nabl accredited",
    "registered on", "collected on", "reported on", "visit id",
}

INSTRUCTION_PAGE_MARKERS = (
    "explanatory notes",
    "interpretation guide",
    "important instructions",
    "clinical correlation",
    "medico-legal purposes",
    "clinical significance",
    "disclaimer:",
    "instructions:",
    "terms & conditions",
    "general instructions",
)

MEDICAL_KEYWORDS = (
    "haemoglobin", "hemoglobin", "platelet", "rbc", "wbc", "hba1c", "cholesterol",
    "ldl", "hdl", "glucose", "calcium", "creatinine", "bilirubin", "esr", "widal",
    "malaria", "urine", "specific gravity", "albumin", "pathology", "biochemistry",
    "haematology", "hematology", "serology", "laboratory", "reference interval",
    "observed value", "specimen", "serum", "edta", "blood", "mg/dl", "gm/dl", "g/dl",
)


@dataclass
class ExtractedField:
    original_text: str
    canonical_code: str
    canonical_name: str
    result_type: str  # NUMERIC | QUALITATIVE | FREE_TEXT | IMAGE_FINDING
    value: str
    numeric_value: float | None = None
    source_unit: str = ""
    normalized_unit: str = ""
    normalized_value: float | None = None
    reference_interval: str = ""
    reference_low: float | None = None
    reference_high: float | None = None
    abnormal_flag: str = "UNKNOWN"  # NORMAL | HIGH | LOW | ABNORMAL_QUALITATIVE | UNKNOWN
    panel_name: str = ""
    category: str = "GENERAL_CLINICAL"
    loinc_hint: str = ""
    page: int = 1
    bbox: list[float] = field(default_factory=list)
    evidence_citation: str = ""
    extraction_confidence: float = 0.0
    ocr_method: str = "pdf_text_layer"
    warnings: list[str] = field(default_factory=list)


def _match_canonical(test_label: str) -> tuple[str, str, str, str, str]:
    cleaned = test_label.strip()
    for pat, code, cname, cat, loinc, ucum in CANONICAL_TESTS:
        if pat.search(cleaned):
            return code, cname, cat, loinc, ucum
    slug = re.sub(r"[^A-Z0-9]+", "_", cleaned.upper()).strip("_")[:40] or "OBSERVATION"
    return slug, cleaned, "GENERAL_CLINICAL", "", ""


def _parse_reference(ref_text: str) -> tuple[float | None, float | None, str]:
    s = ref_text.strip()
    if not s:
        return None, None, ""
    m = re.search(r"(\d+(?:\.\d+)?)\s*[-–to]+\s*(\d+(?:\.\d+)?)", s, re.I)
    if m:
        return float(m.group(1)), float(m.group(2)), s
    m_lt = re.search(r"<\s*=?\s*(\d+(?:\.\d+)?)", s)
    if m_lt:
        return None, float(m_lt.group(1)), s
    m_gt = re.search(r">\s*=?\s*(\d+(?:\.\d+)?)", s)
    if m_gt:
        return float(m_gt.group(1)), None, s
    return None, None, s


def _normalize_unit_and_value(num_val: float | None, source_unit: str, code: str, ucum: str) -> tuple[float | None, str]:
    if num_val is None:
        return None, source_unit or ucum
    su = source_unit.strip()
    low = su.lower()
    if code == "HB" and low == "g/l" and num_val > 40:
        return round(num_val / 10.0, 2), "g/dL"
    if code == "HB" and low in {"gm/dl", "g/dl"}:
        return num_val, "g/dL"
    if code == "LDL" and low == "mmol/l" and num_val < 15:
        return round(num_val * 38.67, 1), "mg/dL"
    if code == "HBA1C" and "mmol" in low and num_val > 20:
        return round((num_val / 10.929) + 2.15, 2), "%"
    if low == "gm/dl":
        return num_val, "g/dL"
    return num_val, su or ucum


def _compute_abnormal_flag(
    result_type: str,
    val_str: str,
    num_val: float | None,
    ref_low: float | None,
    ref_high: float | None,
    ref_text: str,
    source_unit: str = "",
    code: str = "",
) -> tuple[str, float | None, str | None, list[str]]:
    """Evaluate clinical flag with safe unit-scale reconciliation.

    Fixes real-world Indian CBC differential count false-'LOW' errors where labs
    report values in x10^3/uL or 10^9/L (e.g., 3.70) while reference ranges are
    printed in cells/cu.mm (/uL) (e.g., 2000 - 7000).
    Returns: (abnormal_flag, reconciled_val_or_None, reconciled_unit_or_None, warnings)
    """
    warnings: list[str] = []
    if result_type == "NUMERIC" and num_val is not None:
        su = source_unit.strip()
        ref_scale_upper = ref_high if ref_high is not None else (ref_low if ref_low is not None else 0.0)
        ref_scale_lower = ref_low if ref_low is not None else 0.0
        eval_val = num_val
        reconciled_val: float | None = None
        reconciled_unit: str | None = None

        # Case 1: Explicit thousands unit (x10^3/uL, 10^9/L, thou/mm3) vs cells/cu.mm reference (e.g. 3.70 vs 2000-7000)
        if THOUSAND_SCALE_UNIT_RE.match(su) and ref_scale_upper >= 100 and num_val < 100:
            scaled = round(num_val * 1000.0, 2)
            if (ref_high is not None and scaled <= ref_high * 10) or (ref_low is not None and scaled >= ref_low * 0.1):
                eval_val = scaled
                reconciled_val = scaled
                reconciled_unit = "cells/cu.mm"
                warnings.append(
                    f"Unit reconciled: {num_val} {su} converted to {scaled:g} cells/cu.mm to match reference interval ({ref_text})."
                )

        # Case 2: Explicit lakhs/cu.mm unit vs /uL reference (e.g. 3.19 lakhs vs 150000-450000)
        elif LAKH_UNIT_RE.match(su) and ref_scale_upper >= 50000 and num_val < 50:
            scaled = round(num_val * 100000.0, 1)
            eval_val = scaled
            reconciled_val = scaled
            reconciled_unit = "cells/cu.mm"
            warnings.append(
                f"Unit reconciled: {num_val} {su} converted to {scaled:g} cells/cu.mm to match reference interval ({ref_text})."
            )

        # Case 3: Explicit per-uL unit (e.g. 3700 cells/cu.mm) vs x10^3/uL reference (e.g. 2.0-7.0)
        elif PER_UL_UNIT_RE.match(su) and 0 < ref_scale_upper <= 50 and num_val >= 100:
            scaled = round(num_val / 1000.0, 3)
            eval_val = scaled
            reconciled_val = scaled
            reconciled_unit = "10*3/uL"
            warnings.append(
                f"Unit reconciled: {num_val:g} {su} converted to {scaled} 10*3/uL to match reference interval ({ref_text})."
            )

        # Case 4: Missing or inconsistent unit where value is ~1000x below reference interval
        # (e.g. absolute basophil 0.03 cells/cu.mm vs 20-100, or absolute neutrophil 3.70 vs 2000-7000)
        elif (
            (not su or code in ABSOLUTE_CELL_CODES)
            and ref_scale_upper >= 100
            and 0 < num_val < 50
            and (ref_scale_lower >= 10 or ref_scale_upper >= 500)
        ):
            scaled = num_val * 1000.0
            if (ref_low is None or scaled >= ref_low * 0.2) and (ref_high is None or scaled <= ref_high * 5.0):
                warnings.append(
                    f"Unit scale ambiguity: observed {num_val} {su or '(unit omitted)'} vs reference {ref_text}; "
                    f"x1000 scale ({scaled:g}) aligns with reference range. Flagged UNIT_AMBIGUOUS instead of false LOW."
                )
                return "UNIT_AMBIGUOUS", None, None, warnings

        if ref_high is not None and eval_val > ref_high:
            return "HIGH", reconciled_val, reconciled_unit, warnings
        if ref_low is not None and eval_val < ref_low:
            return "LOW", reconciled_val, reconciled_unit, warnings
        if ref_low is not None or ref_high is not None:
            return "NORMAL", reconciled_val, reconciled_unit, warnings
        return "UNKNOWN", reconciled_val, reconciled_unit, warnings

    if result_type == "QUALITATIVE":
        vl = val_str.strip().lower()
        rl = ref_text.strip().lower()
        if rl and vl == rl:
            return "NORMAL", None, None, warnings
        if vl in ABNORMAL_QUALITATIVE:
            return "ABNORMAL_QUALITATIVE", None, None, warnings
        if vl in QUALITATIVE_VALUES:
            return "NORMAL", None, None, warnings
    return "UNKNOWN", None, None, warnings


def _group_pdf_page_rows(page: pymupdf.Page) -> list[dict]:
    words = page.get_text("words")
    if not words:
        return []
    words.sort(key=lambda w: (round(w[1], 1), w[0]))
    rows: list[list[tuple]] = []
    for w in words:
        if not rows or abs(w[1] - rows[-1][0][1]) > 4.2:
            rows.append([w])
        else:
            rows[-1].append(w)

    out = []
    for rw in rows:
        rw.sort(key=lambda w: w[0])
        cells: list[str] = []
        cur = [rw[0][4]]
        prev_x1 = rw[0][2]
        for tok in rw[1:]:
            if (tok[0] - prev_x1) > 12.0:
                cells.append(" ".join(cur).strip())
                cur = [tok[4]]
            else:
                cur.append(tok[4])
            prev_x1 = max(prev_x1, tok[2])
        cells.append(" ".join(cur).strip())
        bbox = [
            round(min(t[0] for t in rw), 1),
            round(min(t[1] for t in rw), 1),
            round(max(t[2] for t in rw), 1),
            round(max(t[3] for t in rw), 1),
        ]
        out.append({"cells": cells, "text": " ".join(cells), "bbox": bbox})
    return out


def _is_instruction_page(page_text: str) -> bool:
    low = page_text.lower()
    marker_hits = sum(1 for m in INSTRUCTION_PAGE_MARKERS if m in low)
    prose_bullets = len(re.findall(r"(?m)^\s*\d+\.\s+[A-Z][a-z]+\s+[a-z]+\s+[a-z]+", page_text))
    return marker_hits >= 2 or (marker_hits >= 1 and prose_bullets >= 3)


def _is_skip_row(text: str) -> bool:
    low = text.strip().lower()
    if len(low) < 3:
        return True
    if re.match(r"^\d+\.\s+", low):
        return True
    for sw in HEADER_SKIP_WORDS:
        if sw in low:
            return True
    return False


def _parse_structured_cells(cells: list[str], page_no: int, panel: str, bbox: list[float], method: str) -> ExtractedField | None:
    if len(cells) < 2:
        return None
    full_text = " | ".join(cells)
    if _is_skip_row(cells[0]) or _is_skip_row(full_text):
        return None

    label = cells[0].strip().rstrip(":")
    if len(label) < 2 or len(label) > 85 or label.replace(".", "").replace("-", "").isdigit():
        return None
    if ":" in cells[0] and any(
        k in label.lower()
        for k in ("patient", "lab id", "visit id", "referred", "collected", "released", "reported", "registered", "specimen", "barcode", "age", "name", "date", "report no", "uhid", "mrn")
    ):
        return None

    val_raw = cells[1].strip()
    unit_raw = ""
    ref_raw = ""

    if len(cells) >= 4:
        unit_raw = cells[2].strip()
        ref_raw = cells[3].strip()
    elif len(cells) == 3:
        c2 = cells[2].strip()
        if UNIT_PATTERN.match(c2):
            unit_raw = c2
        else:
            ref_raw = c2

    val_low = val_raw.lower()
    result_type = None
    num_val: float | None = None

    m_num = re.fullmatch(r"([<>]=?)?\s*(\d+(?:\.\d+)?)", val_raw)
    m_range_val = re.fullmatch(r"(\d+(?:\.\d+)?)\s*[-–]\s*(\d+(?:\.\d+)?)", val_raw)

    if m_num:
        result_type = "NUMERIC"
        num_val = float(m_num.group(2))
    elif val_low in QUALITATIVE_VALUES or any(val_low.startswith(q) for q in ("no agglutination", "non-reactive", "not detected", "pale yellow")):
        result_type = "QUALITATIVE"
    elif m_range_val:
        result_type = "NUMERIC"
        num_val = round((float(m_range_val.group(1)) + float(m_range_val.group(2))) / 2.0, 2)
    else:
        m_merged = re.match(r"^([<>]=?\s*)?(\d+(?:\.\d+)?)\s+([^\s]+)$", val_raw)
        if m_merged and UNIT_PATTERN.match(m_merged.group(3)):
            result_type = "NUMERIC"
            num_val = float(m_merged.group(2))
            val_raw = m_merged.group(2)
            unit_raw = m_merged.group(3)
        else:
            return None

    code, cname, cat, loinc, ucum = _match_canonical(label)
    norm_val, norm_unit = _normalize_unit_and_value(num_val, unit_raw, code, ucum)
    ref_low, ref_high, ref_clean = _parse_reference(ref_raw)
    abnormal, reconciled_val, reconciled_unit, flag_warnings = _compute_abnormal_flag(
        result_type, val_raw, num_val, ref_low, ref_high, ref_clean, source_unit=unit_raw, code=code
    )
    if reconciled_val is not None:
        norm_val = reconciled_val
    if reconciled_unit is not None:
        norm_unit = reconciled_unit

    conf = 0.74
    if code != re.sub(r"[^A-Z0-9]+", "_", label.upper()).strip("_")[:40]:
        conf += 0.14
    if ref_clean:
        conf += 0.06
    if unit_raw or result_type == "QUALITATIVE":
        conf += 0.04
    conf = round(min(0.98, conf), 2)

    return ExtractedField(
        original_text=full_text,
        canonical_code=code,
        canonical_name=cname,
        result_type=result_type,
        value=val_raw,
        numeric_value=num_val,
        source_unit=unit_raw,
        normalized_unit=norm_unit,
        normalized_value=norm_val,
        reference_interval=ref_clean,
        reference_low=ref_low,
        reference_high=ref_high,
        abnormal_flag=abnormal,
        panel_name=panel,
        category=cat,
        loinc_hint=loinc,
        page=page_no,
        bbox=bbox,
        evidence_citation=f"Page {page_no}" + (f" · {panel}" if panel else ""),
        extraction_confidence=conf,
        ocr_method=method,
        warnings=flag_warnings,
    )


def _extract_metadata(all_pages_text: list[str], page_count: int, qr_or_images_count: int, expected_patient_name: str = "") -> dict:
    full_text = "\n".join(all_pages_text)
    p1_text = all_pages_text[0] if all_pages_text else ""
    p1_lines = [ln.strip() for ln in p1_text.splitlines() if ln.strip()]

    # 1. Open-set Lab / Issuer Brand Detection (works across Indian & worldwide labs without whitelists)
    issuer_name = None
    issuer_markers = re.compile(
        r"\b(metropolis|lal\s*pathlabs|srl\s*diagnostics|thyrocare|apollo\s*diagnostics|suburban\s*diagnostics|"
        r"laboratory|laboratories|diagnostics?|pathology|hospital|healthcare|clinic|medical|nhs|health\s+centre|center|service|labs?|quest|labcorp)\b",
        re.I,
    )
    for ln in p1_lines[:12]:
        if (
            4 <= len(ln) <= 95
            and issuer_markers.search(ln)
            and not re.search(
                r"patient|collected|released|specimen|referred|age\s*/|gender|sex|lab\s*id|visit\s*id|accession|report\s*(?:id|no)|barcode|uhid|mrn|bill\s*no|sample\s*id|^\s*lab\s*:",
                ln,
                re.I,
            )
            and not re.match(r"^[A-Za-z ]+\s*:\s*[A-Za-z0-9\-_/]+$", ln)
        ):
            issuer_name = ln
            break
    if not issuer_name:
        for ln in p1_lines[:4]:
            if 5 <= len(ln) <= 80 and ln.upper() == ln and not ln.startswith("PAGE"):
                issuer_name = ln
                break

    # 2. Accreditation text (informational only — NEVER proves individual report authenticity!)
    accreditations = sorted(set(re.findall(r"\b(NABL|ISO\s*15189|CAP|UKAS|JCI)\b", full_text, re.I)))

    # 3. Robust Patient-Binding Extraction (handles Patient Name:, Name:, Mr./Ms./Mrs. header rows)
    patient_raw = ""
    for pat in [
        r"(?:Patient\s*Name|Name\s*of\s*Patient|(?<![A-Za-z])Name)\s*[:\-]\s*\n?\s*([A-Za-z][A-Za-z0-9 ._-]{1,60}?)(?:\s{2,}|\n|\||Lab\s*ID|Visit\s*ID|VID|SID|Accession|Report|Date|Age|$)",
        r"(?m)^\s*((?:Mr\.?|Mrs\.?|Ms\.?|Miss|Master)\s+[A-Z][A-Za-z .]{2,45})",
    ]:
        m = re.search(pat, p1_text, re.I)
        if m:
            candidate = m.group(1).strip()
            if not re.search(r"patholog|metropolis|laboratory|hospital|doctor|\bdr\.?\b|\bmd\b|\bmbbs\b", candidate, re.I):
                patient_raw = candidate
                break

    patient_redacted = (patient_raw[:2] + "***" + patient_raw[-1:]) if len(patient_raw) >= 4 else ("***" if patient_raw else "")
    patient_name_matched = False
    patient_mismatch_detected = False
    if expected_patient_name and patient_raw:
        # Strict normalized token match: requires full 2+ token match (or exact single-token match when profile has 1 token)
        # Never falsely matches redacted placeholders or unrelated individuals.
        ignore_toks = {"mr", "mrs", "ms", "dr", "miss", "master", "synthetic", "demo", "customer"}
        clean_a = {w for w in re.findall(r"[a-z]{2,}", expected_patient_name.lower()) if w not in ignore_toks}
        clean_b = {w for w in re.findall(r"[a-z]{2,}", patient_raw.lower()) if w not in {"mr", "mrs", "ms", "dr", "miss", "master"}}
        is_redacted_fixture = "redacted" in clean_b or "patient" in clean_b
        overlap = clean_a & clean_b
        if clean_a and clean_b and not is_redacted_fixture and len(overlap) >= min(2, len(clean_a)) and len(overlap) == len(clean_a):
            patient_name_matched = True
        elif clean_a and clean_b and not is_redacted_fixture and len(overlap) == 0:
            patient_mismatch_detected = True

    age_sex_match = re.search(
        r"(?:Age\s*/?\s*(?:Gender|Sex)|Sex\s*/?\s*Age)\s*[:\-]\s*([0-9]{1,3}\s*(?:Years?|Yrs?|Y)?\s*[/,\-]?\s*(?:Male|Female|M|F|Other)?)",
        full_text,
        re.I,
    )

    # 4. Report / Visit / Accession / UHID / Barcode IDs
    report_ids = re.findall(
        r"(?:Lab\s*ID(?:\s*/\s*Accession)?|Visit\s*ID|VID|SID|Accession(?:\s*No\.?)?|Report\s*(?:ID|No\.?)|Reg(?:istration)?\.?\s*No\.?|UHID|MRN|NHS\s*Sample\s*Ref|Sample\s*ID|Bill\s*No\.?)\s*[:\-#]\s*([A-Za-z0-9\-_/]{4,40})",
        full_text,
        re.I,
    )
    barcodes = re.findall(r"Barcode(?:\s*No\.?)?\s*[:\-]\s*([A-Za-z0-9\-]{5,30})", full_text, re.I)

    # 5. Broad real-world clinical date recognition
    dates_found = re.findall(
        r"\b(?:\d{1,2}[-/ .](?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*[-/ .]\d{2,4}|\d{4}-\d{2}-\d{2}|\d{1,2}[/.]\d{1,2}[/.]\d{2,4})\b",
        full_text,
        re.I,
    )

    # 6. Pathologist / Signatory recognition
    signoff_match = re.search(
        r"((?:Dr\.?\s+[A-Za-z. ]{3,50},?\s*(?:MD|MBBS|DCP|FRCPath|DNB|Pathology)[^\n|]{0,45})|(?:Consultant\s+Pathologist[^\n|]{0,40})|(?:Authori[sz]ed\s+Signatory[^\n|]{0,40})|(?:Lab(?:oratory)?\s+Director[^\n|]{0,40}))",
        full_text,
        re.I,
    )

    # 7. Multi-page continuity ("Page 1 of 7", "Page : 1 of 7", "1 of 7", "Page 1/7")
    page_markers = re.findall(r"(?:Page\s*[:.]?\s*)?(\d+)\s*(?:of|/)\s*(\d+)", full_text, re.I)
    continuity_verified = False
    valid_markers = [(int(a), int(b)) for a, b in page_markers if int(b) == page_count and 1 <= int(a) <= page_count]
    if valid_markers:
        nums = sorted({a for a, _ in valid_markers})
        continuity_verified = nums == list(range(1, page_count + 1))

    # 8. Report type classification
    low = full_text.lower()
    if any(k in low for k in ("discharge summary", "admission", "myocardial infarction", "cardiac event")):
        report_type = "HOSPITAL_DISCHARGE_OR_CLINICAL_EVENT"
    elif any(k in low for k in ("ultrasound", "sonography", "mri", "ct scan", "x-ray", "radiology", "impression:")):
        report_type = "IMAGING_OR_RADIOLOGY_NARRATIVE"
    elif any(k in low for k in ("complete blood count", "biochemistry", "urine", "pathology", "haematology", "hematology", "serology", "widal")):
        report_type = "DIAGNOSTIC_LABORATORY_REPORT"
    else:
        report_type = "GENERAL_MEDICAL_DOCUMENT"

    return {
        "detected_issuer_name": issuer_name,
        "accreditations_mentioned": accreditations,
        "accreditation_caveat": "Printed lab branding or accreditation text NEVER proves individual report authenticity.",
        "patient_binding_detected": bool(patient_raw),
        "patient_name_matched": patient_name_matched,
        "patient_mismatch_detected": patient_mismatch_detected,
        "patient_name_redacted": patient_redacted,
        "age_gender_detected": age_sex_match.group(1).strip() if age_sex_match else None,
        "report_identifiers": sorted(set(report_ids)),
        "barcodes_detected": sorted(set(barcodes)),
        "qr_or_embedded_images_detected": qr_or_images_count > 0,
        "qr_image_count": qr_or_images_count,
        "qr_security_note": "QR/barcode artwork detected locally; never auto-fetched to avoid SSRF and never treated as proof of authenticity alone.",
        "dates_detected": sorted(set(dates_found))[:8],
        "primary_report_date": dates_found[0] if dates_found else None,
        "pathologist_signoff_detected": bool(signoff_match),
        "pathologist_signoff": signoff_match.group(1).strip() if signoff_match else None,
        "page_count": page_count,
        "multipage_continuity_verified": continuity_verified,
        "report_type": report_type,
    }


def _to_fhir_bundle(metadata: dict, extracted: list[ExtractedField]) -> dict:
    observations = []
    for idx, f in enumerate(extracted):
        obs: dict[str, Any] = {
            "resourceType": "Observation",
            "id": f"obs-{idx + 1}",
            "status": "preliminary",
            "code": {
                "text": f.canonical_name,
                "coding": [{"system": "http://loinc.org", "code": f.loinc_hint, "display": f.canonical_name}] if f.loinc_hint else [],
            },
            "interpretation": [{"text": f.abnormal_flag}],
            "note": [{"text": f.evidence_citation}],
        }
        if f.result_type == "NUMERIC" and f.numeric_value is not None:
            obs["valueQuantity"] = {"value": f.normalized_value, "unit": f.normalized_unit or f.source_unit}
        else:
            obs["valueString"] = f.value
        if f.reference_interval:
            obs["referenceRange"] = [{"text": f.reference_interval}]
        observations.append(obs)
    return {
        "resourceType": "DiagnosticReport",
        "status": "preliminary",
        "category": [{"text": metadata.get("report_type", "DIAGNOSTIC_LABORATORY_REPORT")}],
        "performer": [{"display": metadata.get("detected_issuer_name") or "Unresolved Issuer"}],
        "result_count": len(observations),
        "observations": observations,
        "disclaimer": "Informational FHIR/LOINC/UCUM structural mapping only — not a clinically certified diagnostic exchange.",
    }


def _parse_freeform_clinical_line(line: str, page_no: int, panel: str, method: str) -> ExtractedField | None:
    """Fallback clinical observation parser for OCR lines where columns collapse to single spaces.

    Matches ONLY known clinical analytes in CANONICAL_TESTS followed by a numeric or qualitative
    value so prose, disclaimers, and non-medical documents never generate false observations.
    """
    ln = line.strip()
    if len(ln) < 5 or len(ln) > 160 or _is_skip_row(ln):
        return None
    for pat, _code, _cname, _cat, _loinc, _ucum in CANONICAL_TESTS:
        m = pat.search(ln)
        if not m:
            continue
        rest = ln[m.end():].strip(" :|-–\t")
        if not rest:
            continue
        # Match numeric value + optional unit + optional reference range
        m_num = re.match(
            r"^([<>]=?\s*)?(\d+(?:\.\d+)?)\s*([A-Za-z0-9/%µμ*^\.\-³⁶⁹×]+(?:/[A-Za-z0-9µμ.\-]+)?)?(?:\s+(?:Ref(?:erence)?\.?\s*[:\-]?\s*)?(.*))?$",
            rest,
            re.I,
        )
        if m_num:
            val = m_num.group(2)
            cand_unit = (m_num.group(3) or "").strip()
            tail = (m_num.group(4) or "").strip()
            unit = cand_unit if cand_unit and UNIT_PATTERN.match(cand_unit) else ""
            ref = tail if unit else ((cand_unit + " " + tail).strip())
            cells = [ln[:m.end()].strip(), val]
            if unit:
                cells.append(unit)
                if ref:
                    cells.append(ref)
            elif ref:
                cells.append(ref)
            ef = _parse_structured_cells(cells, page_no, panel, [], method)
            if ef:
                return ef
        # Match qualitative result (e.g., "Malaria Parasite: Absent")
        rest_low = rest.lower()
        for qv in QUALITATIVE_VALUES:
            if rest_low == qv or rest_low.startswith(qv + " ") or rest_low.startswith(qv + "("):
                ef = _parse_structured_cells([ln[:m.end()].strip(), rest[:len(qv)]], page_no, panel, [], method)
                if ef:
                    return ef
    return None


def _extract_docx_textbox_lines(data: bytes) -> list[str]:
    """Extract text inside Word drawing text boxes (w:txbxContent) that python-docx misses."""
    lines: list[str] = []
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            if "word/document.xml" not in zf.namelist():
                return lines
            root = ET.fromstring(zf.read("word/document.xml"))
            ns_w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
            for txbx in root.iter(f"{ns_w}txbxContent"):
                for p in txbx.iter(f"{ns_w}p"):
                    txt = "".join(t.text or "" for t in p.iter(f"{ns_w}t")).strip()
                    if txt:
                        lines.append(txt)
    except Exception:
        pass
    return lines


def analyze_open_world_document(data: bytes, kind: str, expected_patient_name: str = "") -> dict:
    t0 = time.perf_counter()
    all_pages_text: list[str] = []
    extracted: list[ExtractedField] = []
    instruction_pages: list[int] = []
    ocr_methods_used: set[str] = set()
    qr_or_images_count = 0
    page_count = 1
    page_diagnostics: list[dict[str, Any]] = []
    unreadable_page_numbers: list[int] = []
    pages_blank = 0
    pages_black = 0
    pages_readable = 0
    ingestion_error: str | None = None
    ingestion_error_detail: str = ""

    def _empty_error_result(err_code: str, err_detail: str) -> dict:
        return {
            "ingestion_error": err_code,
            "ingestion_error_detail": err_detail,
            "full_text": "",
            "extracted_characters": 0,
            "extraction_method": kind,
            "is_recognizable_medical": False,
            "medical_keyword_hits": 0,
            "metadata": _extract_metadata([], 0, 0, expected_patient_name=expected_patient_name),
            "instruction_pages_filtered": [],
            "extracted_fields": [],
            "categories_covered": [],
            "clinical_abnormalities": [],
            "unit_ambiguities": [],
            "extraction_confidence": 0.0,
            "fhir_projection": _to_fhir_bundle({}, []),
            "prompt_injections_detected": [],
            "content_quality": {
                "quality_status": "UNREADABLE",
                "reason": err_detail,
                "pages_total": 0,
                "pages_readable": 0,
                "pages_unreadable": 0,
                "pages_blank": 0,
                "pages_black": 0,
                "unreadable_page_numbers": [],
                "page_diagnostics": [],
                "duration_ms": int((time.perf_counter() - t0) * 1000),
            },
        }

    if kind == "pdf":
        try:
            pdf = pymupdf.open(stream=data, filetype="pdf")
        except Exception as exc:
            return _empty_error_result("MALFORMED_FILE", f"Corrupted or unreadable PDF: {str(exc)[:160]}")
        try:
            if pdf.needs_pass:
                return _empty_error_result(
                    "ENCRYPTED_NEEDS_PASSWORD",
                    "PDF is password-protected/encrypted and requires unlocking before analysis.",
                )
            if len(pdf) == 0:
                return _empty_error_result("EMPTY_DOCUMENT", "PDF contains zero pages.")
            if len(pdf) > 25:
                raise ValueError("PDF exceeds the 25-page processing limit")
            page_count = len(pdf)
            for p_idx, page in enumerate(pdf, start=1):
                imgs = page.get_images(full=True)
                qr_or_images_count += len(imgs)
                p_text = page.get_text("text") or ""
                method = "pdf_text_layer"
                page_diag: dict[str, Any] = {
                    "page": p_idx,
                    "native_chars": len("".join(p_text.split())),
                    "embedded_images": len(imgs),
                    "method": method,
                    "status": "READABLE",
                }

                # When selectable text layer is sparse/absent, inspect rendered pixels & run real local OCR
                if len("".join(p_text.split())) < 25:
                    pix = page.get_pixmap(matrix=pymupdf.Matrix(1.6, 1.6), alpha=False)
                    img = Image.open(io.BytesIO(pix.tobytes("png")))
                    q = analyze_image_quality(img)
                    page_diag["image_quality"] = q["classification"]
                    page_diag["contrast_span"] = q["contrast_span"]
                    page_diag["white_ratio"] = q["white_ratio"]
                    page_diag["black_ratio"] = q["black_ratio"]
                    if not q["readable_candidate"]:
                        if q["classification"] in {"BLANK_WHITE", "EMPTY_TRANSPARENT"}:
                            pages_blank += 1
                            page_diag["status"] = "BLANK_WHITE"
                        else:
                            pages_black += 1
                            page_diag["status"] = q["classification"]
                        page_diag["reason"] = q["reason"]
                        unreadable_page_numbers.append(p_idx)
                    else:
                        # Render higher-res (2.0x) for accurate local CPU OCR (supports dark theme!)
                        pix_hi = page.get_pixmap(matrix=pymupdf.Matrix(2.0, 2.0), alpha=False)
                        img_hi = Image.open(io.BytesIO(pix_hi.tobytes("png")))
                        ocr_txt, ocr_method = run_local_ocr(img_hi, dark_theme_hint=q["dark_theme"])
                        if len("".join(ocr_txt.split())) >= 10:
                            p_text = ocr_txt
                            method = ocr_method
                            page_diag["method"] = method
                            page_diag["ocr_chars"] = len("".join(ocr_txt.split()))
                            page_diag["status"] = "READABLE"
                            pages_readable += 1
                        else:
                            page_diag["method"] = ocr_method
                            page_diag["status"] = "UNREADABLE_OCR_EMPTY"
                            page_diag["reason"] = "Page contained visual pixels but no legible medical text could be extracted."
                            unreadable_page_numbers.append(p_idx)
                else:
                    pages_readable += 1

                ocr_methods_used.add(method)
                page_diagnostics.append(page_diag)
                all_pages_text.append(p_text)

                if page_diag["status"] != "READABLE":
                    continue

                if _is_instruction_page(p_text):
                    instruction_pages.append(p_idx)
                    continue

                rows = _group_pdf_page_rows(page) if method == "pdf_text_layer" else [
                    {"cells": [c.strip() for c in re.split(r"\s{2,}|\t|\|", ln) if c.strip()], "text": ln, "bbox": []}
                    for ln in p_text.splitlines()
                ]
                current_panel = ""
                for rw in rows:
                    txt = rw["text"].strip()
                    if len(rw["cells"]) == 1 and 6 <= len(txt) <= 75 and txt.upper() == txt and not any(sw in txt.lower() for sw in ("metropolis", "page ", "healthcare", "pathology specialist")):
                        if any(k in txt.lower() for k in ("blood", "cbc", "biochemistry", "haematology", "hematology", "serology", "urine", "platelet", "lipid", "renal", "thyroid", "liver", "panel", "profile", "parasitology", "microscopy", "widal", "fever")):
                            current_panel = txt
                            continue
                    ef = _parse_structured_cells(rw["cells"], p_idx, current_panel, rw["bbox"], method)
                    if not ef and method != "pdf_text_layer":
                        ef = _parse_freeform_clinical_line(txt, p_idx, current_panel, method)
                    if ef:
                        extracted.append(ef)
        finally:
            pdf.close()

    elif kind == "docx":
        try:
            doc = Document(io.BytesIO(data))
        except Exception as exc:
            return _empty_error_result("MALFORMED_FILE", f"Malformed or corrupted DOCX package: {str(exc)[:160]}")

        ocr_methods_used.add("docx_xml_parser")
        para_lines = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
        txbx_lines = _extract_docx_textbox_lines(data)
        table_lines: list[str] = []
        for t in doc.tables:
            for r in t.rows:
                cells = [c.text.strip() for c in r.cells]
                if any(cells):
                    table_lines.append(" | ".join(cells))
                    ef = _parse_structured_cells(cells, 1, "DOCX Clinical Table", [], "docx_xml_parser")
                    if ef:
                        extracted.append(ef)
        # Also parse clinical lines inside paragraphs & text boxes
        for ln in para_lines + txbx_lines:
            parts = [c.strip() for c in re.split(r"\s{2,}|\t|\|", ln) if c.strip()]
            ef = _parse_structured_cells(parts, 1, "DOCX Clinical Narrative", [], "docx_xml_parser")
            if not ef:
                ef = _parse_freeform_clinical_line(ln, 1, "DOCX Clinical Narrative", "docx_xml_parser")
            if ef:
                extracted.append(ef)

        # Inspect embedded raster images inside word/media/* (handles image-only scanned Word reports!)
        embedded_ocr_lines: list[str] = []
        embedded_img_total = 0
        embedded_img_readable = 0
        embedded_img_blank = 0
        embedded_img_black = 0
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                media_names = [
                    n for n in zf.namelist()
                    if n.lower().startswith("word/media/")
                    and n.lower().endswith((".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"))
                ]
                qr_or_images_count += len(media_names)
                for m_idx, mname in enumerate(media_names[:10], start=1):
                    try:
                        im = Image.open(io.BytesIO(zf.read(mname)))
                        im.load()
                        embedded_img_total += 1
                        q = analyze_image_quality(im)
                        if not q["readable_candidate"]:
                            if q["classification"] in {"BLANK_WHITE", "EMPTY_TRANSPARENT"}:
                                embedded_img_blank += 1
                            else:
                                embedded_img_black += 1
                            page_diagnostics.append({
                                "page": m_idx,
                                "source": mname,
                                "status": q["classification"],
                                "reason": q["reason"],
                            })
                            continue
                        ocr_txt, ocr_method = run_local_ocr(im, dark_theme_hint=q["dark_theme"])
                        if len("".join(ocr_txt.split())) >= 10:
                            embedded_img_readable += 1
                            ocr_methods_used.add(f"docx_embedded_{ocr_method}")
                            embedded_ocr_lines.append(ocr_txt)
                            page_diagnostics.append({
                                "page": m_idx,
                                "source": mname,
                                "status": "READABLE",
                                "method": ocr_method,
                                "ocr_chars": len("".join(ocr_txt.split())),
                            })
                            for ln in ocr_txt.splitlines():
                                parts = [c.strip() for c in re.split(r"\s{2,}|\t|\|", ln) if c.strip()]
                                ef = _parse_structured_cells(parts, m_idx, "DOCX Embedded Scan", [], ocr_method)
                                if not ef:
                                    ef = _parse_freeform_clinical_line(ln, m_idx, "DOCX Embedded Scan", ocr_method)
                                if ef:
                                    extracted.append(ef)
                        else:
                            page_diagnostics.append({
                                "page": m_idx,
                                "source": mname,
                                "status": "UNREADABLE_OCR_EMPTY",
                                "reason": "Embedded image contained no legible medical text.",
                            })
                    except Exception:
                        continue
        except Exception:
            pass

        combined_docx_text = "\n".join(para_lines + txbx_lines + table_lines + embedded_ocr_lines)
        all_pages_text.append(combined_docx_text)
        docx_chars = len("".join(combined_docx_text.split()))
        if docx_chars >= 15:
            pages_readable = 1
            if not page_diagnostics:
                page_diagnostics.append({"page": 1, "method": "docx_xml_parser", "status": "READABLE", "native_chars": docx_chars})
        else:
            pages_readable = 0
            if embedded_img_black > 0:
                pages_black = 1
            else:
                pages_blank = 1
            unreadable_page_numbers.append(1)
            if not page_diagnostics:
                page_diagnostics.append({
                    "page": 1,
                    "method": "docx_xml_parser",
                    "status": "EMPTY_DOCX",
                    "reason": "Word document contains no text, clinical tables, or readable embedded report images.",
                })

    elif kind in ("png", "jpeg", "tiff"):
        try:
            img_root = Image.open(io.BytesIO(data))
            frames = []
            for f_idx, fr in enumerate(ImageSequence.Iterator(img_root)):
                if f_idx >= 10:
                    break
                frames.append(fr.copy())
        except Exception as exc:
            return _empty_error_result("MALFORMED_FILE", f"Corrupted or unreadable {kind.upper()} image: {str(exc)[:160]}")

        page_count = max(1, len(frames))
        qr_or_images_count = page_count
        for f_idx, im in enumerate(frames, start=1):
            if im.width * im.height > 16_000_000:
                raise ValueError("Image pixel limit exceeded")
            q = analyze_image_quality(im)
            if not q["readable_candidate"]:
                if q["classification"] in {"BLANK_WHITE", "EMPTY_TRANSPARENT"}:
                    pages_blank += 1
                else:
                    pages_black += 1
                unreadable_page_numbers.append(f_idx)
                page_diagnostics.append({
                    "page": f_idx,
                    "status": q["classification"],
                    "reason": q["reason"],
                    "contrast_span": q["contrast_span"],
                    "white_ratio": q["white_ratio"],
                    "black_ratio": q["black_ratio"],
                })
                all_pages_text.append("")
                continue

            txt, ocr_method = run_local_ocr(im, dark_theme_hint=q["dark_theme"])
            ocr_methods_used.add(ocr_method)
            all_pages_text.append(txt)
            if len("".join(txt.split())) >= 10:
                pages_readable += 1
                page_diagnostics.append({
                    "page": f_idx,
                    "status": "READABLE",
                    "method": ocr_method,
                    "image_quality": q["classification"],
                    "ocr_chars": len("".join(txt.split())),
                })
                for ln in txt.splitlines():
                    parts = [p.strip() for p in re.split(r"\s{2,}|\t|\|", ln) if p.strip()]
                    ef = _parse_structured_cells(parts, f_idx, "Scanned Image", [], ocr_method)
                    if not ef:
                        ef = _parse_freeform_clinical_line(ln, f_idx, "Scanned Image", ocr_method)
                    if ef:
                        extracted.append(ef)
            else:
                unreadable_page_numbers.append(f_idx)
                page_diagnostics.append({
                    "page": f_idx,
                    "status": "UNREADABLE_OCR_EMPTY",
                    "method": ocr_method,
                    "image_quality": q["classification"],
                    "reason": "Image did not yield legible medical text during local OCR.",
                })
    else:
        raise ValueError("Unsupported file type")

    full_text = "\n".join(all_pages_text)
    chars = len("".join(full_text.split()))
    prompt_injections = scan_prompt_injections(full_text)
    metadata = _extract_metadata(all_pages_text, page_count, qr_or_images_count, expected_patient_name=expected_patient_name)

    # Extract written radiology / sonography / CT / MRI / X-ray narrative impressions cleanly
    if metadata.get("report_type") == "IMAGING_OR_RADIOLOGY_NARRATIVE":
        for p_idx, p_txt in enumerate(all_pages_text, start=1):
            for m_imp in re.finditer(r"(?im)^(IMPRESSION|CONCLUSION|FINDINGS|LIVER|GALL\s*BLADDER|KIDNEYS?|PANCREAS|SPLEEN|CHEST|LUNGS?)\s*[:\-]\s*(.{8,240})", p_txt):
                sec = m_imp.group(1).strip().upper()
                val = m_imp.group(2).strip()
                extracted.append(
                    ExtractedField(
                        original_text=m_imp.group(0).strip(),
                        canonical_code="IMAGING_" + re.sub(r"[^A-Z0-9]+", "_", sec),
                        canonical_name=f"Imaging — {sec.title()}",
                        result_type="IMAGE_FINDING",
                        value=val,
                        abnormal_flag="NORMAL" if any(w in val.lower() for w in ("normal", "unremarkable", "no evidence", "clear")) else "UNKNOWN",
                        panel_name="Radiology / Sonography Narrative",
                        category="IMAGING_RADIOLOGY",
                        page=p_idx,
                        evidence_citation=f"Page {p_idx} · Radiology Narrative",
                        extraction_confidence=0.88,
                        ocr_method=",".join(sorted(ocr_methods_used)) or kind,
                    )
                )

    deduped: list[ExtractedField] = []
    seen = set()
    for ef in extracted:
        key = (ef.page, ef.canonical_code, ef.value.lower())
        if key not in seen:
            seen.add(key)
            deduped.append(ef)

    low_full = full_text.lower()
    med_keyword_hits = sum(1 for kw in MEDICAL_KEYWORDS if kw in low_full)
    is_recognizable_medical = (len(deduped) >= 1) or (chars >= 80 and med_keyword_hits >= 3)

    # Content quality summary across all pages
    pages_unreadable = len(unreadable_page_numbers)
    if pages_readable == 0:
        if pages_black > 0 or any(
            d.get("status") in {"BLACK_OCCLUDED", "UNIFORM_UNREADABLE", "TOO_SMALL_UNREADABLE", "UNREADABLE_OCR_EMPTY"}
            for d in page_diagnostics
        ):
            quality_status = "UNREADABLE"
            quality_reason = next(
                (d.get("reason") for d in page_diagnostics if d.get("reason")),
                "Uploaded scan is too dark, occluded, or unreadable to extract medical content.",
            )
        else:
            quality_status = "EMPTY_DOCUMENT"
            quality_reason = next(
                (d.get("reason") for d in page_diagnostics if d.get("reason")),
                "Uploaded document is blank or empty with no visible medical content.",
            )
    elif not is_recognizable_medical and chars < 28:
        quality_status = "EMPTY_DOCUMENT"
        quality_reason = "Uploaded document contains negligible text and no medical findings."
    elif not is_recognizable_medical:
        quality_status = "NO_MEDICAL_EVIDENCE"
        quality_reason = "Document is readable, but contains no recognizable medical test results or clinical findings."
    elif pages_unreadable > 0:
        quality_status = "PARTIAL_EXTRACTION"
        quality_reason = (
            f"Read {pages_readable} of {page_count} page(s); page(s) {unreadable_page_numbers} were blank or unreadable."
        )
    else:
        quality_status = "READABLE"
        quality_reason = f"All {pages_readable} of {page_count} page(s) read cleanly."

    categories_covered = sorted({f.category for f in deduped if f.category != "GENERAL_CLINICAL"})
    clinical_abnormalities = [
        {
            "canonical_code": f.canonical_code,
            "canonical_name": f.canonical_name,
            "value": f.value,
            "unit": f.normalized_unit or f.source_unit,
            "reference_interval": f.reference_interval,
            "abnormal_flag": f.abnormal_flag,
            "page": f.page,
            "note": "Clinical observation outside reference interval — NEVER evidence of document forgery.",
        }
        for f in deduped
        if f.abnormal_flag in {"HIGH", "LOW", "ABNORMAL_QUALITATIVE"}
    ]

    unit_ambiguities = [
        {
            "canonical_code": f.canonical_code,
            "canonical_name": f.canonical_name,
            "value": f.value,
            "unit": f.source_unit or "(unit omitted)",
            "reference_interval": f.reference_interval,
            "abnormal_flag": f.abnormal_flag,
            "page": f.page,
            "warnings": f.warnings,
        }
        for f in deduped
        if f.abnormal_flag == "UNIT_AMBIGUOUS"
    ]

    avg_ext_conf = round(
        (sum(f.extraction_confidence for f in deduped) / len(deduped)) * 100
        if deduped
        else (35.0 if is_recognizable_medical else 0.0),
        1,
    )

    return {
        "ingestion_error": ingestion_error,
        "ingestion_error_detail": ingestion_error_detail,
        "full_text": full_text,
        "extracted_characters": chars,
        "extraction_method": ",".join(sorted(ocr_methods_used)) or kind,
        "is_recognizable_medical": is_recognizable_medical,
        "medical_keyword_hits": med_keyword_hits,
        "metadata": metadata,
        "instruction_pages_filtered": instruction_pages,
        "extracted_fields": [asdict(f) for f in deduped],
        "categories_covered": categories_covered,
        "clinical_abnormalities": clinical_abnormalities,
        "unit_ambiguities": unit_ambiguities,
        "extraction_confidence": avg_ext_conf,
        "fhir_projection": _to_fhir_bundle(metadata, deduped),
        "prompt_injections_detected": prompt_injections,
        "content_quality": {
            "quality_status": quality_status,
            "reason": quality_reason,
            "pages_total": page_count,
            "pages_readable": pages_readable,
            "pages_unreadable": pages_unreadable,
            "pages_blank": pages_blank,
            "pages_black": pages_black,
            "unreadable_page_numbers": unreadable_page_numbers,
            "page_diagnostics": page_diagnostics,
            "duration_ms": int((time.perf_counter() - t0) * 1000),
        },
    }
