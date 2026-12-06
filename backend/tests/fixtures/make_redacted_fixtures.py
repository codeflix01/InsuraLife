"""Generate de-identified real-world-structure regression PDFs & DOCX fixtures.
Zero real patient PHI — strictly synthetic redacted identities modeled on:
- 7-page Metropolis Healthcare multi-panel laboratory report (42 structured observations + Page 7 notes)
- Unknown international UK NHS laboratory report
- Sonography / Ultrasound written findings narrative report
- Clinical DOCX report
"""
from __future__ import annotations
from pathlib import Path
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas
from docx import Document
import qrcode

OUT_DIR = Path(__file__).resolve().parent / "generated"
OUT_DIR.mkdir(parents=True, exist_ok=True)


def _draw_metropolis_header(c: canvas.Canvas, page_no: int, total_pages: int = 7):
    w, h = A4
    c.setFillColor(HexColor("#0B5D4C"))
    c.rect(36, h - 78, w - 72, 42, fill=1, stroke=0)
    c.setFillColorRGB(1, 1, 1)
    c.setFont("Helvetica-Bold", 14)
    c.drawString(48, h - 55, "METROPOLIS HEALTHCARE LTD")
    c.setFont("Helvetica", 8.5)
    c.drawString(48, h - 68, "The Pathology Specialist | NABL Accredited Reference Laboratory | www.metropolisindia.com")

    c.setFillColor(HexColor("#111827"))
    c.setFont("Helvetica-Bold", 9)
    c.drawString(40, h - 98, "Patient Name : REDACTED PATIENT A")
    c.drawString(310, h - 98, "Lab ID / Accession : MTR-2026-0098412")
    c.setFont("Helvetica", 8.5)
    c.drawString(40, h - 112, "Age / Gender : 28 Years / Male")
    c.drawString(310, h - 112, "Sample Collected : 14-Nov-2026 08:15")
    c.drawString(40, h - 125, "Referred By : Dr. R. Kulkarni (MD)")
    c.drawString(310, h - 125, "Report Released  : 14-Nov-2026 16:40")
    c.drawString(40, h - 138, "Specimen : EDTA Whole Blood / Serum / Urine")
    c.drawString(310, h - 138, "Barcode : 8901234567890")

    qr = qrcode.make("https://reports.metropolisindia.example/verify?acc=MTR-2026-0098412")
    c.drawImage(ImageReader(qr.convert("RGB")), w - 92, h - 142, 48, 48)
    c.setStrokeColor(HexColor("#CBD5E1"))
    c.line(36, h - 148, w - 36, h - 148)

    c.line(36, 62, w - 36, 62)
    c.setFont("Helvetica-Bold", 8)
    c.drawString(40, 48, "Dr. Meera Deshmukh, MD (Pathology)  |  Consultant Pathologist (Reg. No. MMC-44821)")
    c.setFont("Helvetica", 8)
    c.drawString(40, 34, "End of Page — Electronically signed visual footer (requires independent issuer verification)")
    c.drawRightString(w - 40, 34, f"Page {page_no} of {total_pages}")


def _draw_table(c: canvas.Canvas, y_start: float, panel_title: str, rows: list[tuple[str, str, str, str]]):
    w, _ = A4
    y = y_start
    c.setFillColor(HexColor("#0F766E"))
    c.setFont("Helvetica-Bold", 11)
    c.drawString(40, y, panel_title)
    y -= 18
    c.setFillColor(HexColor("#E2E8F0"))
    c.rect(36, y - 4, w - 72, 16, fill=1, stroke=0)
    c.setFillColor(HexColor("#0F172A"))
    c.setFont("Helvetica-Bold", 8.5)
    c.drawString(42, y, "Test Description")
    c.drawString(260, y, "Observed Value")
    c.drawString(355, y, "Unit")
    c.drawString(445, y, "Biological Ref. Interval")
    y -= 18
    c.setFont("Helvetica", 8.5)
    for test, val, unit, ref in rows:
        c.drawString(42, y, test)
        c.drawString(260, y, val)
        c.drawString(355, y, unit)
        c.drawString(445, y, ref)
        y -= 15.5
    return y


def make_metropolis_7page_redacted() -> Path:
    """42 structured clinical observations across Pages 1-6 + Page 7 explanatory instructions."""
    path = OUT_DIR / "metropolis_7page_redacted.pdf"
    c = canvas.Canvas(str(path), pagesize=A4)
    _, h = A4

    # Page 1: CBC & Differential (12 observations)
    _draw_metropolis_header(c, 1, 7)
    _draw_table(
        c,
        h - 170,
        "COMPLETE BLOOD COUNT (CBC) - HAEMATOLOGY",
        [
            ("Haemoglobin (Hb)", "15.2", "gm/dL", "14.0 - 18.0"),
            ("RBC Count", "4.77", "mill/cu.mm", "4.4 - 6.0"),
            ("PCV / Hematocrit", "44.8", "%", "40.0 - 50.0"),
            ("MCV", "93.9", "fL", "83.0 - 101.0"),
            ("MCH", "31.9", "pg", "27.0 - 32.0"),
            ("MCHC", "33.9", "gm/dL", "31.5 - 34.5"),
            ("Total WBC Count", "6970", "cells/cu.mm", "4300 - 10300"),
            ("Neutrophils", "61", "%", "40 - 80"),
            ("Lymphocytes", "31", "%", "20 - 40"),
            ("Monocytes", "5", "%", "2 - 10"),
            ("Eosinophils", "2", "%", "1 - 6"),
            ("Basophils", "1", "%", "0 - 2"),
            ("Absolute Neutrophil Count", "3.70", "x10^3/uL", "2000 - 7000"),
            ("Absolute Lymphocyte Count", "2.15", "x10^3/uL", "1000 - 3000"),
            ("Absolute Monocyte Count", "0.42", "x10^3/uL", "200 - 1000"),
            ("Absolute Eosinophil Count", "0.14", "x10^3/uL", "40 - 440"),
            ("Absolute Basophil Count", "0.05", "x10^3/uL", "0 - 100"),
        ],
    )
    c.showPage()

    # Page 2: Platelet Profile (5 observations)
    _draw_metropolis_header(c, 2, 7)
    _draw_table(
        c,
        h - 170,
        "COMPLETE BLOOD COUNT (CBC) - PLATELET PROFILE",
        [
            ("Platelet Count", "319", "x10^3/uL", "140 - 440"),
            ("MPV (Mean Platelet Volume)", "9.6", "fL", "7.4 - 10.4"),
            ("RDW-CV", "12.8", "%", "11.6 - 14.0"),
            ("Plateletcrit (PCT)", "0.28", "%", "0.17 - 0.35"),
            ("PDW", "12.4", "fL", "9.6 - 15.2"),
        ],
    )
    c.showPage()

    # Page 3: Clinical Biochemistry & Lipid/Metabolic (9 observations)
    _draw_metropolis_header(c, 3, 7)
    _draw_table(
        c,
        h - 170,
        "CLINICAL BIOCHEMISTRY - SERUM",
        [
            ("Serum Calcium", "9.20", "mg/dL", "8.4 - 10.2"),
            ("Fasting Blood Glucose", "94", "mg/dL", "70 - 100"),
            ("HbA1c (Glycosylated Haemoglobin)", "5.5", "%", "4.0 - 5.6"),
            ("Total Cholesterol", "184", "mg/dL", "< 200"),
            ("LDL Cholesterol", "112", "mg/dL", "< 100"),
            ("HDL Cholesterol", "48", "mg/dL", "40 - 60"),
            ("Triglycerides", "120", "mg/dL", "< 150"),
            ("Serum Creatinine", "0.92", "mg/dL", "0.7 - 1.3"),
            ("Blood Urea", "24", "mg/dL", "15 - 40"),
        ],
    )
    c.showPage()

    # Page 4: ESR, CRP & Fever/Malaria Panel (4 observations)
    _draw_metropolis_header(c, 4, 7)
    _draw_table(
        c,
        h - 170,
        "HAEMATOLOGY & FEVER PANEL",
        [
            ("ESR (Westergren Method)", "3", "mm/hr", "0 - 15"),
            ("C-Reactive Protein (CRP)", "1.8", "mg/L", "< 5.0"),
            ("Malaria Parasite Smear (P. vivax)", "Absent", "", "Absent"),
            ("Malaria Parasite Smear (P. falciparum)", "Absent", "", "Absent"),
        ],
    )
    c.showPage()

    # Page 5: Widal Serology (4 observations)
    _draw_metropolis_header(c, 5, 7)
    _draw_table(
        c,
        h - 170,
        "SEROLOGY - WIDAL TEST (SLIDE AGGLUTINATION)",
        [
            ("Salmonella Typhi 'O'", "No Agglutination", "", "No Agglutination"),
            ("Salmonella Typhi 'H'", "No Agglutination", "", "No Agglutination"),
            ("Salmonella Paratyphi 'AH'", "No Agglutination", "", "No Agglutination"),
            ("Salmonella Paratyphi 'BH'", "No Agglutination", "", "No Agglutination"),
        ],
    )
    c.showPage()

    # Page 6: Complete Urine Examination (8 observations -> Total = 12+5+9+4+4+8 = 42!)
    _draw_metropolis_header(c, 6, 7)
    _draw_table(
        c,
        h - 170,
        "URINE ROUTINE & MICROSCOPY",
        [
            ("Urine Colour", "Pale Yellow", "", "Pale Yellow"),
            ("Urine Appearance", "Clear", "", "Clear"),
            ("Urine pH", "5.5", "", "4.5 - 8.0"),
            ("Specific Gravity", "1.030", "", "1.005 - 1.025"),
            ("Urine Albumin (Protein)", "Absent", "", "Absent"),
            ("Urine Sugar (Glucose)", "Absent", "", "Absent"),
            ("Urine Crystals", "4", "Avg/hpf", "0 - 1.36"),
            ("Pus Cells", "1 - 2", "/hpf", "0 - 5"),
        ],
    )
    c.showPage()

    # Page 7: Lab Explanatory Notes & Instructions (MUST be filtered cleanly!)
    _draw_metropolis_header(c, 7, 7)
    y = h - 175
    c.setFillColor(HexColor("#0F172A"))
    c.setFont("Helvetica-Bold", 11)
    c.drawString(40, y, "LABORATORY EXPLANATORY NOTES & INTERPRETATION GUIDE")
    y -= 22
    c.setFont("Helvetica", 9)
    notes = [
        "Important Instructions for Clinical Correlation:",
        "1. Test results are not valid for medico-legal purposes without primary laboratory attestation.",
        "2. Example reference interpretation: HbA1c above 6.5% may indicate diabetes mellitus; 5.7% to 6.4% pre-diabetes.",
        "3. Widal titres of 1:160 or higher may be seen in endemic areas; correlate clinically.",
        "4. Repeat urine microscopy after hydration is advised if specific gravity exceeds 1.025 or crystals exceed 1.36 Avg/hpf.",
        "5. Sample preservation and transport comply with NABL ISO 15189 quality protocols.",
        "6. Contact customer support for report re-verification using the accession ID printed on Page 1.",
    ]
    for ln in notes:
        c.drawString(42, y, ln)
        y -= 18
    c.showPage()
    c.save()
    return path


def make_international_unknown_lab_pdf() -> Path:
    path = OUT_DIR / "unknown_international_nhs_lab.pdf"
    c = canvas.Canvas(str(path), pagesize=A4)
    _, h = A4
    c.setFont("Helvetica-Bold", 14)
    c.drawString(42, h - 55, "THAMES VALLEY CLINICAL PATHOLOGY SERVICE (LONDON, UK)")
    c.setFont("Helvetica", 9)
    c.drawString(42, h - 75, "Patient Name: REDACTED PATIENT B   |   NHS Sample Ref: TVCP-UK-884120")
    c.drawString(42, h - 90, "Collected: 2026-10-18   |   Reported: 2026-10-19   |   ISO 15189 Accredited")
    _draw_table(
        c,
        h - 130,
        "BIOCHEMISTRY & HAEMATOLOGY PANEL",
        [
            ("Hemoglobin", "14.1", "g/dL", "13.0 - 17.0"),
            ("HbA1c", "6.2", "%", "4.0 - 5.6"),
            ("LDL Cholesterol", "158", "mg/dL", "< 100"),
            ("Total Cholesterol", "232", "mg/dL", "< 200"),
            ("Serum Creatinine", "0.95", "mg/dL", "0.7 - 1.3"),
            ("Systolic Blood Pressure", "138", "mmHg", "90 - 120"),
            ("Hepatitis B Surface Antigen", "Negative", "", "Negative"),
        ],
    )
    c.setFont("Helvetica", 8)
    c.drawString(42, 48, "Authorised by: Dr. A. Whitmore, FRCPath  |  Page 1 of 1")
    c.showPage()
    c.save()
    return path


def make_sonography_narrative_pdf() -> Path:
    path = OUT_DIR / "sonography_abdomen_redacted.pdf"
    c = canvas.Canvas(str(path), pagesize=A4)
    _, h = A4
    c.setFont("Helvetica-Bold", 13)
    c.drawString(42, h - 55, "RADIANT IMAGING & ULTRASOUND DIAGNOSTICS")
    c.setFont("Helvetica", 9)
    c.drawString(42, h - 75, "Patient Name: REDACTED PATIENT D  |  Report No: RAD-2026-4412  |  Date: 15-Nov-2026")
    c.setFont("Helvetica-Bold", 10)
    c.drawString(42, h - 105, "ULTRASOUND / SONOGRAPHY OF WHOLE ABDOMEN")
    c.setFont("Helvetica", 9.5)
    lines = [
        "LIVER: Normal in size and echotexture. No focal lesion seen.",
        "GALL BLADDER: Well distended, wall thickness normal, no calculi.",
        "KIDNEYS: Both kidneys normal in size, shape and cortical echogenicity. No hydronephrosis.",
        "IMPRESSION: Unremarkable abdominal sonography study.",
    ]
    y = h - 130
    for ln in lines:
        c.drawString(42, y, ln)
        y -= 20
    c.setFont("Helvetica", 8)
    c.drawString(42, 48, "Dr. K. Menon, MD (Radiology)  |  Page 1 of 1")
    c.showPage()
    c.save()
    return path


def make_clinical_docx_fixture() -> Path:
    path = OUT_DIR / "real_style_medical_report.docx"
    d = Document()
    d.add_heading("CITY DIAGNOSTIC CENTRE — BIOCHEMISTRY REPORT", level=1)
    d.add_paragraph("Patient Name: REDACTED PATIENT C | Report No: CDC-2026-5521 | Date: 12-Nov-2026")
    tbl = d.add_table(rows=5, cols=4)
    rows = [
        ("Test Name", "Result", "Unit", "Reference Range"),
        ("Haemoglobin (Hb)", "12.8", "gm/dL", "12.0 - 15.5"),
        ("HbA1c", "5.9", "%", "4.0 - 5.6"),
        ("Serum Calcium", "9.1", "mg/dL", "8.4 - 10.2"),
        ("ESR", "12", "mm/hr", "0 - 20"),
    ]
    for i, r in enumerate(rows):
        for j, val in enumerate(r):
            tbl.rows[i].cells[j].text = val
    d.add_paragraph("Verified by Dr. S. Nair, MD Pathology")
    d.save(path)
    return path


def make_mixed_unit_and_ambiguous_cbc_pdf() -> Path:
    """Dedicated V5 regression fixture testing:
    - Explicit x10^3/uL values vs cells/cu.mm reference ranges -> reconciled to NORMAL (zero false LOW!)
    - Omitted unit absolute count (3.70 vs 2000 - 7000) -> flagged UNIT_AMBIGUOUS (never false LOW!)
    """
    path = OUT_DIR / "mixed_unit_and_ambiguous_cbc.pdf"
    c = canvas.Canvas(str(path), pagesize=A4)
    _, h = A4
    c.setFont("Helvetica-Bold", 13)
    c.drawString(42, h - 55, "METROPOLIS HEALTHCARE LTD — CBC DIFFERENTIAL UNIT TEST")
    c.setFont("Helvetica", 9)
    c.drawString(42, h - 75, "Patient Name : REDACTED PATIENT U  |  Lab ID : MTR-UNIT-2026-01  |  Date : 18-Nov-2026")
    _draw_table(
        c,
        h - 115,
        "COMPLETE BLOOD COUNT (CBC) - MIXED UNITS",
        [
            ("Absolute Neutrophil Count", "3.70", "x10^3/uL", "2000 - 7000"),
            ("Absolute Lymphocyte Count", "2.10", "10^9/L", "1000 - 3000"),
            ("Absolute Monocyte Count", "0.45", "", "200 - 1000"),
            ("Absolute Eosinophil Count", "0.18", "", "40 - 440"),
            ("Haemoglobin (Hb)", "14.4", "gm/dL", "13.0 - 17.0"),
        ],
    )
    c.setFont("Helvetica", 8)
    c.drawString(42, 48, "Dr. Meera Deshmukh, MD (Pathology)  |  Page 1 of 1")
    c.showPage()
    c.save()
    return path


def make_patient_mismatch_pdf() -> Path:
    """De-identified fixture with an explicitly different fictional patient name for mismatch testing."""
    path = OUT_DIR / "patient_mismatch_report.pdf"
    c = canvas.Canvas(str(path), pagesize=A4)
    _, h = A4
    c.setFont("Helvetica-Bold", 13)
    c.drawString(42, h - 55, "APOLLO DIAGNOSTICS — CLINICAL REPORT")
    c.setFont("Helvetica", 9)
    c.drawString(42, h - 75, "Patient Name : Vikramaditya Deshpande  |  Lab ID : APL-2026-7712  |  Date : 19-Nov-2026")
    _draw_table(
        c,
        h - 115,
        "BIOCHEMISTRY PANEL",
        [
            ("Haemoglobin (Hb)", "13.8", "g/dL", "13.0 - 17.0"),
            ("HbA1c", "5.4", "%", "4.0 - 5.6"),
            ("LDL Cholesterol", "96", "mg/dL", "< 100"),
        ],
    )
    c.setFont("Helvetica", 8)
    c.drawString(42, 48, "Dr. S. Kulkarni, MD Pathology  |  Page 1 of 1")
    c.showPage()
    c.save()
    return path


def make_all() -> dict[str, Path]:
    return {
        "metropolis_7page": make_metropolis_7page_redacted(),
        "uk_unknown_lab": make_international_unknown_lab_pdf(),
        "sonography_pdf": make_sonography_narrative_pdf(),
        "clinical_docx": make_clinical_docx_fixture(),
        "mixed_unit_cbc": make_mixed_unit_and_ambiguous_cbc_pdf(),
        "patient_mismatch": make_patient_mismatch_pdf(),
    }


if __name__ == "__main__":
    for k, v in make_all().items():
        print(k, v, v.stat().st_size)
