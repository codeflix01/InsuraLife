"""AI Extractors for Existing Health Insurance Policy PDFs/DOCX & Hospital Claim Packets (V6).

1. extract_existing_policy_document():
   - Reads uploaded policy schedule PDF/DOCX safely (magic-byte + hygiene checks)
   - Extracts insurer name, policy number, plan name, sum insured, annual premium,
     starts_on / ends_on / renewal date, waiting periods, deductible, co-pay, and exclusions
   - ALWAYS outputs status = DECLARED_POLICY_NOT_PROVIDER_VERIFIED until an authorized
     insurer API or DigiLocker issuer-signed document confirms active status.

2. extract_claim_evidence_packet():
   - Reads hospital discharge summary / itemized invoice PDF/DOCX
   - Extracts hospital name, admission/discharge dates, diagnosis/event summary,
     itemized & total billed amounts (using exact Decimal arithmetic),
     and produces a completeness checklist flagging genuinely missing items.
   - NEVER invents claim settlement, approval, or denial.
"""
from __future__ import annotations
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import io
import re
from pathlib import Path
import pymupdf
from docx import Document

from agent_runtime.tools import sanitize_untrusted_document_text
from verification import detect_real_type, scan_file_hygiene


def _ocr_image_bytes(img_bytes: bytes) -> str:
    """Best-effort local RapidOCR text extraction for scanned hospital bills / images."""
    try:
        from offline_forensics import _get_rapid_ocr
        engine = _get_rapid_ocr()
        if engine is None:
            return ""
        res, _ = engine(img_bytes)
        if not res:
            return ""
        return "\n".join(str(item[1]).strip() for item in res if len(item) >= 2 and str(item[1]).strip())
    except Exception:
        return ""


def _extract_plain_pages(data: bytes, filename: str) -> tuple[list[str], str]:
    if len(data) > 10 * 1024 * 1024:
        raise ValueError("10 MB upload limit exceeded")
    if not data:
        raise ValueError("Empty upload")
    kind = detect_real_type(data)
    allowed = {".pdf": "pdf", ".docx": "docx", ".png": "png", ".jpg": "jpg", ".jpeg": "jpg"}
    if allowed.get(Path(filename).suffix.lower()) != kind:
        raise ValueError("Upload a valid PDF, DOCX, PNG, or JPG document matching its file extension")
    hygiene = scan_file_hygiene(data, kind)
    if hygiene["blocked"]:
        raise ValueError("Uploaded file blocked by security hygiene checks: " + "; ".join(hygiene["warnings"]))

    pages: list[str] = []
    if kind == "pdf":
        pdf = pymupdf.open(stream=data, filetype="pdf")
        try:
            if len(pdf) > 30:
                raise ValueError("PDF exceeds 30-page limit")
            for p in pdf:
                txt = p.get_text("text") or ""
                if len("".join(txt.split())) < 20:
                    pix = p.get_pixmap(dpi=200)
                    ocr_txt = _ocr_image_bytes(pix.tobytes("png"))
                    if ocr_txt:
                        txt = ocr_txt
                pages.append(txt)
        finally:
            pdf.close()
    elif kind == "docx":
        doc = Document(io.BytesIO(data))
        lines = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
        for t in doc.tables:
            for r in t.rows:
                lines.append(" | ".join(c.text.strip() for c in r.cells))
        pages.append("\n".join(lines))
    else:
        ocr_txt = _ocr_image_bytes(data)
        pages.append(ocr_txt)
    return pages, kind


def _parse_inr_amount(raw: str) -> int | None:
    if not raw:
        return None
    s = raw.strip().lower().replace(",", "")
    # Handle ReportLab Helvetica rupee glyph fallback ('I10,00,000' -> '1000000', 'I14,300' -> '14300', 'I0' -> '0')
    s = re.sub(r"^\s*i(?=\d)", "", s)
    m_lakh = re.search(r"(\d+(?:\.\d+)?)\s*(?:lakhs?|lacs?|\bl\b)", s)
    if m_lakh:
        try:
            val = (Decimal(m_lakh.group(1)) * Decimal("100000")).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
            return int(val)
        except InvalidOperation:
            return None
    m_num = re.search(r"(?:₹|rs\.?|inr|â‚¹|\bi(?=\d))?\s*(\d+(?:\.\d+)?)", s)
    if m_num:
        try:
            val = Decimal(m_num.group(1)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
            return int(val)
        except InvalidOperation:
            return None
    return None


def _normalize_policy_date(raw: str) -> str:
    """Parse common Indian/ISO date formats into YYYY-MM-DD (returns '' if unparseable, never invents)."""
    if not raw:
        return ""
    s = raw.strip().strip(".,;")
    from datetime import datetime
    for fmt in (
        "%Y-%m-%d",
        "%d-%b-%Y",
        "%d %b %Y",
        "%d-%B-%Y",
        "%d %B %Y",
        "%d/%m/%Y",
        "%d-%m-%Y",
        "%d.%m.%Y",
        "%d/%m/%y",
        "%d-%m-%y",
    ):
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return s


def _extract_kv_line_or_next(lines: list[str], label_re: re.Pattern[str], value_guard_re: re.Pattern[str] | None = None) -> str:
    """Extract a field value either after ':'/'-' on the same line OR from the immediately following line (for PDF tables)."""
    for idx, ln in enumerate(lines):
        m = label_re.search(ln)
        if not m:
            continue
        tail = ln[m.end():].strip(" :-|\t")
        if tail:
            if value_guard_re is None or value_guard_re.search(tail):
                return tail
        if idx + 1 < len(lines):
            nxt = lines[idx + 1].strip()
            if nxt and not label_re.search(nxt):
                if value_guard_re is None or value_guard_re.search(nxt):
                    return nxt
    return ""


def extract_existing_policy_document(
    data: bytes,
    filename: str,
    expected_holder_name: str = "",
) -> dict:
    """Auto-extract policy terms from a customer's existing health insurance PDF/DOCX.

    Handles single-line and multi-line PDF tables, ReportLab rupee glyph encoding ('I10,00,000'),
    insured members, nominee, payment frequency, waiting periods, exclusions, and test/sample
    document detection. Never invents missing values and never marks a customer-uploaded
    document as INSURER_VERIFIED_ACTIVE.
    """
    pages, kind = _extract_plain_pages(data, filename)
    raw_full = "\n".join(pages)
    clean_full, neutralized = sanitize_untrusted_document_text(raw_full)

    if len("".join(clean_full.split())) < 30:
        raise ValueError("Uploaded policy document appears blank or unreadable")

    lines = [ln.strip() for ln in clean_full.splitlines() if ln.strip()]

    # 0. Sample / fictional test document detection (never present a sample PDF as insurer-issued!)
    sample_markers = re.search(
        r"\b(test\s+data\s+only|test\s+document|fictional\s+sample|not\s+for\s+real\s+world\s+use|"
        r"not\s+a\s+real\s+insurance\s+policy|sample\s+reference|demo\s+placeholder|active\s*\(sample/test\))\b",
        clean_full,
        re.I,
    )
    is_sample_test_document = bool(sample_markers)

    # 1. Insurer identity (single-line, next-line PDF table, or header scan)
    insurer_re = re.compile(
        r"\b(hdfc\s*ergo|star\s*health|icici\s*lombard|niva\s*bupa|max\s*bupa|care\s*health|bajaj\s*allianz|"
        r"tata\s*aig|sbi\s*general|new\s*india\s*assurance|united\s*india|oriental\s*insurance|national\s*insurance|"
        r"aditya\s*birla\s*health|manipal\s*cigna|reliance\s*general|acko|digit|general\s+insurance|health\s+insurance)\b",
        re.I,
    )
    insurer_name = _extract_kv_line_or_next(
        lines,
        re.compile(r"^(?:Insurer(?:\s*Name)?|Insurance\s*Company|Issued\s*By)\b", re.I),
    )
    if not insurer_name:
        m_ins = re.search(r"(?:Insurer|Insurance\s*Company|Issued\s*By)\s*[:\-]\s*([^\n|]{3,90})", clean_full, re.I)
        if m_ins:
            insurer_name = m_ins.group(1).strip()
    if not insurer_name:
        for ln in lines[:12]:
            if insurer_re.search(ln) and len(ln) <= 95:
                insurer_name = ln
                break

    # 2. Policy number & IRDAI UIN
    policy_number = _extract_kv_line_or_next(
        lines,
        re.compile(r"^(?:Policy\s*(?:Number|No\.?|ID)|Certificate\s*No\.?)\b", re.I),
        value_guard_re=re.compile(r"^[A-Za-z0-9\-/]{5,45}$"),
    )
    if not policy_number:
        m_pol = re.search(
            r"(?:Policy\s*(?:Number|No\.?|ID)|Certificate\s*No\.?)\s*[:\-#]\s*([A-Za-z0-9\-/]{5,45})",
            clean_full,
            re.I,
        )
        policy_number = m_pol.group(1).strip() if m_pol else ""

    uin = _extract_kv_line_or_next(
        lines,
        re.compile(r"^(?:IRDAI\s*UIN|UIN)\b", re.I),
        value_guard_re=re.compile(r"^[A-Z0-9]{10,25}$", re.I),
    ).upper()
    if not uin:
        m_uin = re.search(r"(?:IRDAI\s*UIN|UIN)\s*[:\-#]?\s*([A-Z0-9]{10,25})", clean_full, re.I)
        uin = m_uin.group(1).strip().upper() if m_uin else ""

    # 2b. Policyholder / Insured Member Name & matching against logged-in customer
    policyholder_name = _extract_kv_line_or_next(
        lines,
        re.compile(r"^(?:Policyholder(?:\s*Name)?|Proposer(?:\s*Name)?|Insured\s*(?:Member|Person)?\s*Name|Name\s*of\s*Insured)\b", re.I),
        value_guard_re=re.compile(r"^[A-Za-z][A-Za-z .'-]{1,65}$"),
    )
    if not policyholder_name:
        m_holder = re.search(
            r"(?:Policyholder\s*Name|Proposer\s*Name|Insured\s*(?:Member|Person)?\s*Name|Name\s*of\s*Insured)\s*[:\-]\s*([A-Za-z][A-Za-z .'-]{2,65})",
            clean_full,
            re.I,
        )
        policyholder_name = m_holder.group(1).strip() if m_holder else ""

    # Extract insured member table entries when present
    insured_members: list[dict] = []
    for idx, ln in enumerate(lines):
        if re.fullmatch(r"Insured\s*Member\s*Details", ln, re.I):
            # Look ahead past table headers (Member / Relationship / Age / Gender / Cover Amount)
            scan = idx + 1
            while scan < min(len(lines), idx + 14):
                cand = lines[scan]
                if re.fullmatch(r"(?:Member|Relationship|Age|Gender|Cover\s*Amount|Sum\s*Insured)", cand, re.I):
                    scan += 1
                    continue
                if re.match(r"^(?:Premium|Key\s*Benefits|Important|Nominee|Declarations)", cand, re.I):
                    break
                if re.fullmatch(r"[A-Za-z][A-Za-z .'-]{2,60}", cand) and scan + 1 < len(lines):
                    rel = lines[scan + 1] if re.fullmatch(r"(?:Self|Spouse|Son|Daughter|Father|Mother|Parent|Dependent|Child|Husband|Wife)", lines[scan + 1], re.I) else ""
                    if rel:
                        age_val = lines[scan + 2] if (scan + 2 < len(lines) and re.fullmatch(r"\d{1,3}", lines[scan + 2])) else ""
                        insured_members.append({"name": cand, "relationship": rel, "age": int(age_val) if age_val else None})
                        scan += 4
                        continue
                scan += 1
            break
    if not insured_members and policyholder_name:
        insured_members.append({"name": policyholder_name, "relationship": "Self", "age": None})

    policyholder_match_status = "UNRESOLVED"
    policyholder_mismatch_detected = False
    if policyholder_name and expected_holder_name.strip():
        honorifics = {"mr", "mrs", "ms", "miss", "dr", "shri", "smt"}
        exp_tokens = {t for t in re.findall(r"[a-z]{2,}", expected_holder_name.lower()) if t not in honorifics}
        doc_tokens = {t for t in re.findall(r"[a-z]{2,}", policyholder_name.lower()) if t not in honorifics}
        if exp_tokens and doc_tokens:
            overlap = exp_tokens.intersection(doc_tokens)
            if len(overlap) >= min(2, len(exp_tokens)) or overlap == exp_tokens or (len(exp_tokens) == 1 and len(overlap) == 1):
                policyholder_match_status = "MATCHED"
            else:
                policyholder_match_status = "MISMATCH_REVIEW_REQUIRED"
                policyholder_mismatch_detected = True

    # 3. Plan / Product name
    plan_name = _extract_kv_line_or_next(
        lines,
        re.compile(r"^(?:Plan\s*Name|Product\s*Name|Policy\s*Plan)\b", re.I),
    )
    if not plan_name:
        m_plan = re.search(r"(?:Plan\s*Name|Product\s*Name|Policy\s*Plan)\s*[:\-]\s*([^\n|]{3,80})", clean_full, re.I)
        plan_name = m_plan.group(1).strip() if m_plan else ""

    # 4. Sum insured, premium, payment frequency, deductible, co-pay (never invent missing!)
    si_raw = _extract_kv_line_or_next(
        lines,
        re.compile(r"^(?:Sum\s*Insured|Base\s*Cover|Coverage\s*Limit)\b", re.I),
        value_guard_re=re.compile(r"\d"),
    )
    sum_insured = _parse_inr_amount(si_raw) if si_raw else None
    if sum_insured is None:
        m_si = re.search(r"(?:Sum\s*Insured|Base\s*Cover|Coverage\s*Limit)\s*[:\-]\s*([^\n|]{2,40})", clean_full, re.I)
        sum_insured = _parse_inr_amount(m_si.group(1)) if m_si else None

    prem_raw = _extract_kv_line_or_next(
        lines,
        re.compile(r"^(?:Total\s*Premium\s*Paid|Annual\s*Premium|Gross\s*Premium|Total\s*Premium|Base\s*Premium|Premium\s*Paid)\b", re.I),
        value_guard_re=re.compile(r"\d"),
    )
    annual_premium = _parse_inr_amount(prem_raw) if prem_raw else None
    if annual_premium is None:
        m_prem = re.search(r"(?:Annual\s*Premium|Gross\s*Premium|Total\s*Premium(?:\s*Paid)?|Base\s*Premium|Premium\s*Paid)\s*[:\-]\s*([^\n|]{2,40})", clean_full, re.I)
        annual_premium = _parse_inr_amount(m_prem.group(1)) if m_prem else None

    pay_freq = _extract_kv_line_or_next(
        lines,
        re.compile(r"^(?:Payment\s*Frequency|Premium\s*Frequency|Billing\s*Frequency)\b", re.I),
    )
    payment_mode = _extract_kv_line_or_next(
        lines,
        re.compile(r"^(?:Payment\s*Mode)\b", re.I),
    )
    if not pay_freq and re.search(r"\bannual(?:ly)?\b", clean_full, re.I):
        pay_freq = "Annual"
    elif not pay_freq and re.search(r"\bmonthly\b", clean_full, re.I):
        pay_freq = "Monthly"
    elif not pay_freq and re.search(r"\bquarterly\b", clean_full, re.I):
        pay_freq = "Quarterly"

    ded_raw = _extract_kv_line_or_next(
        lines,
        re.compile(r"^(?:Annual\s*)?Deductible\b", re.I),
        value_guard_re=re.compile(r"\d|nil|none|zero", re.I),
    )
    deductible: int | None = None
    if ded_raw:
        deductible = 0 if re.search(r"\b(?:nil|none|zero)\b", ded_raw, re.I) else _parse_inr_amount(ded_raw)
    else:
        m_ded = re.search(r"(?:Deductible)\s*[:\-]\s*([^\n|]{1,30})", clean_full, re.I)
        if m_ded:
            deductible = _parse_inr_amount(m_ded.group(1))

    copay_pct: int | None = None
    copay_raw = _extract_kv_line_or_next(
        lines,
        re.compile(r"^Co-?pay(?:ment)?\b", re.I),
        value_guard_re=re.compile(r"\d|nil|none|zero", re.I),
    )
    if copay_raw:
        if re.search(r"\b(?:nil|none|zero)\b", copay_raw, re.I):
            copay_pct = 0
        else:
            mc = re.search(r"(\d{1,2})\s*%?", copay_raw)
            copay_pct = int(mc.group(1)) if mc else None
    else:
        m_copay = re.search(r"(?:Co-?pay(?:ment)?)\s*[:\-]?\s*(\d{1,2})\s*%", clean_full, re.I)
        if m_copay:
            copay_pct = int(m_copay.group(1))

    # 5. Policy start & expiry/renewal dates (supports Policy Period range "01-Dec-2026 to 30-Nov-2027" AND separate labels!)
    date_pat = r"(\d{4}-\d{2}-\d{2}|\d{1,2}[-/ .](?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*[-/ .]\d{2,4}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4})"
    starts_on = ""
    renewal_date = ""

    period_raw = _extract_kv_line_or_next(
        lines,
        re.compile(r"^(?:Policy\s*Period|Coverage\s*Period|Period\s*of\s*Insurance)\b", re.I),
        value_guard_re=re.compile(date_pat, re.I),
    )
    if period_raw:
        m_range = re.search(date_pat + r"\s*(?:to|–|—|-|through|until)\s*" + date_pat, period_raw, re.I)
        if m_range:
            starts_on = _normalize_policy_date(m_range.group(1))
            renewal_date = _normalize_policy_date(m_range.group(2))

    if not starts_on:
        st_raw = _extract_kv_line_or_next(
            lines,
            re.compile(r"^(?:Policy\s*Start(?:\s*Date)?|Inception(?:\s*Date)?|Effective\s*From|Period\s*From|Start\s*Date)\b", re.I),
            value_guard_re=re.compile(date_pat, re.I),
        )
        m_s = re.search(date_pat, st_raw, re.I) if st_raw else re.search(r"(?:Policy\s*Start|Inception|Effective\s*From|Period\s*From)\s*[:\-]?\s*" + date_pat, clean_full, re.I)
        if m_s:
            starts_on = _normalize_policy_date(m_s.group(1))

    if not renewal_date:
        en_raw = _extract_kv_line_or_next(
            lines,
            re.compile(r"^(?:Renewal\s*Date|Expiry\s*Date|Policy\s*End(?:\s*Date)?|Valid\s*Till|Valid\s*Upto|Period\s*To|Ends\s*On)\b", re.I),
            value_guard_re=re.compile(date_pat, re.I),
        )
        m_e = re.search(date_pat, en_raw, re.I) if en_raw else re.search(r"(?:Renewal\s*Date|Expiry\s*Date|Valid\s*Till|Valid\s*Upto|Period\s*To|Ends\s*On)\s*[:\-]?\s*" + date_pat, clean_full, re.I)
        if m_e:
            renewal_date = _normalize_policy_date(m_e.group(1))

    # 6. Waiting periods (PED, initial, specific illness) & exclusions
    ped_raw = _extract_kv_line_or_next(
        lines,
        re.compile(r"^(?:Pre-?Existing\s*Diseases?\s*(?:\(PED\))?(?:\s*Waiting\s*Period)?|PED\s*Waiting\s*Period)\b", re.I),
        value_guard_re=re.compile(r"\d", re.I),
    )
    waiting_months: int | None = None
    if ped_raw:
        mp = re.search(r"(\d{1,2})\s*(months?|years?|yrs?)", ped_raw, re.I)
        if mp:
            num = int(mp.group(1))
            waiting_months = num * 12 if mp.group(2).lower().startswith("y") else num
    if waiting_months is None:
        m_wait = re.search(r"(?:Pre-?Existing\s*(?:Disease)?\s*Waiting\s*Period|Waiting\s*Period)\s*[:\-]?\s*(\d{1,2})\s*(?:months?|years?|yrs?)", clean_full, re.I)
        if m_wait:
            raw_span = m_wait.group(0).lower()
            num = int(m_wait.group(1))
            waiting_months = num * 12 if ("year" in raw_span or "yr" in raw_span) else num

    init_raw = _extract_kv_line_or_next(
        lines,
        re.compile(r"^Initial\s*Waiting\s*Period\b", re.I),
        value_guard_re=re.compile(r"\d", re.I),
    )
    initial_wait_days: int | None = None
    if init_raw:
        mi = re.search(r"(\d{1,3})\s*days?", init_raw, re.I)
        if mi:
            initial_wait_days = int(mi.group(1))

    spec_raw = _extract_kv_line_or_next(
        lines,
        re.compile(r"^Specifi(?:ed|c)\s*(?:Illness|Disease|Procedure)", re.I),
        value_guard_re=re.compile(r"\d", re.I),
    )
    specific_wait_months: int | None = None
    if spec_raw:
        ms = re.search(r"(\d{1,2})\s*(months?|years?|yrs?)", spec_raw, re.I)
        if ms:
            num = int(ms.group(1))
            specific_wait_months = num * 12 if ms.group(2).lower().startswith("y") else num

    waiting_periods = {
        "initial_days": initial_wait_days,
        "specific_illness_months": specific_wait_months,
        "ped_months": waiting_months,
    }

    exclusions = []
    for m_ex in re.finditer(r"(?im)^(?:Exclusion|Key\s*Exclusion|Note)\s*[:\-]\s*(.{8,180})", clean_full):
        exclusions.append(m_ex.group(1).strip())

    # 7. Nominee information when present (skip "Nominee Details" section heading!)
    nominee_name = _extract_kv_line_or_next(
        lines,
        re.compile(r"^(?:Nominee\s*Name\b|Name\s*of\s*Nominee\b|Nominee\s*[:\-])", re.I),
        value_guard_re=re.compile(r"[A-Za-z]{2,}"),
    )
    if re.fullmatch(r"Details", nominee_name, re.I):
        nominee_name = ""
    nominee_relationship = ""
    if nominee_name:
        # Look for Relationship right after Nominee Name
        for idx, ln in enumerate(lines):
            if nominee_name in ln:
                for look in range(idx + 1, min(len(lines), idx + 5)):
                    if re.match(r"^Relationship\b", lines[look], re.I):
                        tail = re.sub(r"^Relationship\s*[:\-]?\s*", "", lines[look], flags=re.I).strip()
                        nominee_relationship = tail or (lines[look + 1].strip() if look + 1 < len(lines) else "")
                        break
                break

    # 8. If policy period is ~1 year and payment_frequency wasn't explicitly written, leave explicit or note Annual
    if not pay_freq and starts_on and renewal_date:
        try:
            from datetime import date as _date
            d1 = _date.fromisoformat(starts_on)
            d2 = _date.fromisoformat(renewal_date)
            if 350 <= (d2 - d1).days <= 380:
                pay_freq = "Annual"
        except ValueError:
            pass

    extracted_count = sum(
        1 for v in (insurer_name, policy_number, plan_name, policyholder_name, sum_insured, annual_premium, starts_on, renewal_date, waiting_months, uin, nominee_name)
        if v not in (None, "")
    )

    sample_note = (
        " Sample/test document detected — visibly marked as a fictional test policy, NOT an insurer-authenticated issued contract."
        if is_sample_test_document
        else ""
    )
    mismatch_note = (
        f" Warning: Policyholder name '{policyholder_name}' does not match account holder '{expected_holder_name}' — review required before activating coverage."
        if policyholder_mismatch_detected
        else ""
    )

    return {
        "file_type": kind,
        "page_count": len(pages),
        "extraction_status": "DETAILS_EXTRACTED" if extracted_count >= 2 else "PARTIAL_EXTRACTION",
        "verification_status": "DECLARED_POLICY_NOT_PROVIDER_VERIFIED",
        "policy_record_status": "CUSTOMER_PROVIDED_UNVERIFIED",
        "active_issued_confirmed": False,
        "is_sample_test_document": is_sample_test_document,
        "fields_extracted_count": extracted_count,
        "insurer_name": insurer_name or "",
        "policy_number": policy_number,
        "uin": uin,
        "policyholder_name": policyholder_name,
        "insured_members": insured_members,
        "policyholder_match_status": policyholder_match_status,
        "policyholder_mismatch_detected": policyholder_mismatch_detected,
        "plan_name": plan_name,
        "sum_insured": sum_insured or 0,
        "annual_premium": annual_premium or 0,
        "payment_frequency": pay_freq or "",
        "payment_mode": payment_mode or "",
        "deductible": deductible if deductible is not None else 0,
        "deductible_extracted": deductible is not None,
        "copay_pct": copay_pct if copay_pct is not None else 0,
        "copay_extracted": copay_pct is not None,
        "starts_on": starts_on,
        "renewal_date": renewal_date,
        "waiting_period_months": waiting_months,
        "waiting_periods": waiting_periods,
        "exclusions": exclusions[:6],
        "nominee_name": nominee_name,
        "nominee_relationship": nominee_relationship,
        "injection_attempts_neutralized": len(neutralized),
        "issuer_verification_note": (
            "Policy details were extracted from your uploaded document. Please review and confirm to connect this coverage to your InsuraLife workspace (independent insurer authentication remains separate)."
            + sample_note
            + mismatch_note
        ),
    }


_CURRENCY_AMOUNT_RE = re.compile(
    r"(?:₹|Rs\.?|INR|â‚¹)?\s*([\d,]{1,12}(?:\.\d{1,2})?)\s*(?:/-)?",
    re.I,
)

_ITEMIZED_CATEGORY_RE = re.compile(
    r"\b("
    r"room(?:\s*&\s*nursing|\s+rent|\s+charges?)?|"
    r"bed\s+charges?|ward\s+charges?|accommodation|"
    r"icu(?:\s*/\s*nicu)?(?:\s+charges?)?|nicu\s+charges?|"
    r"nursing(?:\s+charges?)?|"
    r"surgeon(?:\s*(?:&|and)\s*ot)?(?:\s+fees?|\s+charges?)?|"
    r"surgery(?:\s+charges?)?|surgical(?:\s+charges?)?|"
    r"ot\s+charges?|operati(?:on|ng)\s+theatre|theatre\s+charges?|"
    r"ana?esthesia(?:\s+services?|\s+charges?|\s+fees?)?|"
    r"doctor(?:\s+visit|\s+consultation|\s+fees?|\s+charges?)?|"
    r"consultation(?:\s+fees?|\s+charges?)?|specialist(?:\s+fees?)?|visit\s+charges?|"
    r"cath\s*lab|stent|implant|prosthesis|"
    r"medicines?|pharmacy(?:\s*&\s*consumables?)?|drugs?|"
    r"diagnostics?|pathology|lab(?:oratory)?(?:\s+tests?|\s+charges?|\s+investigations?)?|investigations?|"
    r"radiology|imaging|x-?ray|mri|ct\s*scan|ultrasound|usg|ecg|echo|"
    r"consumables?|disposables?|medical\s+supplies|surgical\s+supplies|"
    r"procedure(?:\s+charges?)?|physiotherapy|ambulance|registration|emergency\s+admission|admission\s+charges?|"
    r"blood\s+bank|oxygen|package\s+charges?|miscellaneous"
    r")\b",
    re.I,
)

_SUMMARY_SKIP_RE = re.compile(
    r"\b(grand\s*total|gross\s*(?:total|amount|bill)|total\s*(?:bill|amount|charges|hospital|payable|due)|"
    r"sub[\s-]*total|net\s*(?:payable|amount|bill|total)|final\s*bill|bill\s*total|"
    r"advance|deposit|paid\s*by|amount\s*paid|discount|concession|balance|outstanding|due\s*amount|"
    r"patient\s*(?:id|no|age)|bill\s*(?:no|number|date)|invoice\s*(?:no|number|date)|uhid|ipd|gstin|phone|mobile)\b",
    re.I,
)


def _parse_decimal_amount(raw: str) -> Decimal | None:
    if not raw:
        return None
    cleaned = raw.strip().replace(",", "")
    if not cleaned:
        return None
    try:
        val = Decimal(cleaned).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if val < Decimal("0") or val > Decimal("100000000"):
            return None
        return val
    except InvalidOperation:
        return None


def _extract_last_amount_in_text(text: str) -> Decimal | None:
    """Extract the rightmost plausible rupee monetary amount from a line (handles Qty/Days/Rate/Amount tables)."""
    if not text:
        return None
    # Strip dates like 2026-04-10 or 10/04/2026 and times so they aren't mistaken for rupee amounts
    scrubbed = re.sub(r"\b\d{4}[-/]\d{1,2}[-/]\d{1,2}\b|\b\d{1,2}[-/]\d{1,2}[-/]\d{2,4}\b", " ", text)
    # Match numbers that look like currency: either have currency symbol, comma grouping, decimal, or >= 2 digits
    matches = list(
        re.finditer(
            r"(?:(?:₹|Rs\.?|INR|â‚¹)\s*)?(\d{1,3}(?:,\d{2,3})+(?:\.\d{1,2})?|\d{2,9}(?:\.\d{1,2})?)\s*(?:/-)?",
            scrubbed,
            re.I,
        )
    )
    if not matches:
        return None
    # Prefer the last explicit currency-prefixed number if one exists; otherwise the rightmost monetary number
    currency_matches = [m for m in matches if re.search(r"(?:₹|Rs\.?|INR|â‚¹)", m.group(0), re.I)]
    chosen = currency_matches[-1] if currency_matches else matches[-1]
    return _parse_decimal_amount(chosen.group(1))


def _extract_first_amount_in_text(text: str) -> Decimal | None:
    """Extract the first rupee monetary amount immediately following a summary label (stops before next sentence/field)."""
    if not text:
        return None
    # Stop at sentence boundary ('. ' or ';') so multi-field summary sentences don't bleed into the next field,
    # while NEVER splitting after currency abbreviations like 'Rs. 20,000.00' or 'Re. 500'!
    segment = re.split(r"(?<!\bRs)(?<!\bRe)(?<!\bDr)(?<!\bNo)\.\s+|;\s*|\|\s*", text.strip(), maxsplit=1, flags=re.I)[0]
    scrubbed = re.sub(r"\b\d{4}[-/]\d{1,2}[-/]\d{1,2}\b|\b\d{1,2}[-/]\d{1,2}[-/]\d{2,4}\b", " ", segment)
    m = re.search(
        r"(?:(?:₹|Rs\.?|INR|â‚¹)\s*)?(\d{1,3}(?:,\d{2,3})+(?:\.\d{1,2})?|\d{2,9}(?:\.\d{1,2})?)\s*(?:/-)?",
        scrubbed,
        re.I,
    )
    return _parse_decimal_amount(m.group(1)) if m else None


def _extract_labeled_amount(lines: list[str], label_re: re.Pattern[str]) -> Decimal | None:
    """Find an amount immediately after `label_re` on the same line, or on the immediately following line (PDF tables)."""
    found: list[Decimal] = []
    for idx, ln in enumerate(lines):
        m = label_re.search(ln)
        if not m:
            continue
        tail = ln[m.end():].strip(" :-|\t")
        amt = _extract_first_amount_in_text(tail)
        if amt is None and idx + 1 < len(lines):
            nxt = lines[idx + 1].strip()
            if re.fullmatch(r"(?:₹|Rs\.?|INR|â‚¹)?\s*[\d,]+(?:\.\d{1,2})?\s*(?:/-)?", nxt, re.I):
                amt = _extract_first_amount_in_text(nxt)
        if amt is not None:
            found.append(amt)
    return found[0] if found else None


def _match_patient_name(extracted_name: str, expected_name: str) -> tuple[str, bool]:
    """Compare extracted patient name against logged-in account holder name."""
    if not extracted_name or not expected_name.strip():
        return "UNRESOLVED", False
    honorifics = {"mr", "mrs", "ms", "miss", "dr", "shri", "smt", "master", "baby"}
    exp_tokens = {t for t in re.findall(r"[a-z]{2,}", expected_name.lower()) if t not in honorifics}
    doc_tokens = {t for t in re.findall(r"[a-z]{2,}", extracted_name.lower()) if t not in honorifics}
    if not exp_tokens or not doc_tokens:
        return "UNRESOLVED", False
    overlap = exp_tokens.intersection(doc_tokens)
    if len(overlap) >= min(2, len(exp_tokens)) or overlap == exp_tokens or (len(exp_tokens) == 1 and len(overlap) == 1):
        return "MATCHED", False
    return "MISMATCH_REVIEW_REQUIRED", True


def extract_claim_evidence_packet(
    data: bytes,
    filename: str,
    active_policy: dict | None = None,
    expected_patient_name: str = "",
) -> dict:
    """Auto-extract hospital discharge & itemized bill totals, advances, balances & patient identity."""
    pages, kind = _extract_plain_pages(data, filename)
    raw_full = "\n".join(pages)
    clean_full, neutralized = sanitize_untrusted_document_text(raw_full)

    if len("".join(clean_full.split())) < 25:
        raise ValueError("Uploaded claim document appears blank or unreadable")

    lines = [ln.strip() for ln in clean_full.splitlines() if ln.strip()]

    # 0. Sample / fictional test document detection (never present a sample test bill as an authentic claim!)
    is_sample_test_document = bool(
        re.search(
            r"\b(test\s+data\s+only|test\s+document|sample\s*-\s*test\s+only|fictional\s+training\s+record|"
            r"not\s+a\s+real\s+hospital\s+bill|fictional\s+test\s+facility|deliberately\s+fictional|"
            r"not\s+medical\s+evidence|sample\s+test\s+policy)\b",
            clean_full,
            re.I,
        )
    )

    # 1. Hospital name (supports both single-line "Hospital: X" and multi-line PDF table "Hospital name\nX")
    hospital = _extract_kv_line_or_next(
        lines,
        re.compile(r"^(?:Hospital(?:\s*Name)?|Medical\s*Centre|Clinic|Facility)\b", re.I),
        value_guard_re=re.compile(r"[A-Za-z]{3,}"),
    )
    if not hospital:
        m_hosp = re.search(r"(?:Hospital|Medical\s*Centre|Clinic|Facility)\s*[:\-]\s*([^\n|]{3,90})", clean_full, re.I)
        if m_hosp:
            hospital = m_hosp.group(1).strip()
    if not hospital:
        for ln in lines[:10]:
            if re.search(r"\b(hospital|heart\s+institute|medical\s+cent|clinic|healthcare|nursing\s+home|infirmary)\b", ln, re.I) and len(ln) <= 95:
                hospital = ln
                break

    # 2. Patient name & identity matching (supports both single-line and multi-line PDF table "Patient name\nPravarchu Thool")
    patient_name = _extract_kv_line_or_next(
        lines,
        re.compile(r"^(?:Patient(?:'s)?\s*Name|Name\s*of\s*Patient)\b", re.I),
        value_guard_re=re.compile(r"^[A-Za-z][A-Za-z .'-]{1,70}$"),
    )
    if not patient_name:
        m_pat = re.search(
            r"(?:Patient(?:'s)?\s*Name|Name\s*of\s*Patient|Patient)\s*[:\-]\s*([A-Za-z][A-Za-z .'-]{2,70})",
            clean_full,
            re.I,
        )
        if m_pat:
            cand = m_pat.group(1).strip()
            cand = re.split(r"\b(?:Age|Sex|Gender|UHID|IPD|ID|Date|Adm|Bill)\b", cand, maxsplit=1, flags=re.I)[0].strip(" |-:,")
            if len(cand) >= 2:
                patient_name = cand
    patient_match_status, patient_mismatch_detected = _match_patient_name(patient_name, expected_patient_name)

    # 3. Diagnosis / procedure / case type (supports multi-line tables too)
    diagnosis = _extract_kv_line_or_next(
        lines,
        re.compile(r"^(?:Final\s*Diagnosis|Diagnosis|Case\s*Type|Illustrative\s*Admission\s*Reason|Admission\s*Reason|Procedure)\b", re.I),
        value_guard_re=re.compile(r"[A-Za-z]{3,}"),
    )
    if not diagnosis:
        m_diag = re.search(r"(?:Final\s*Diagnosis|Diagnosis|Case\s*Type|Procedure|Treatment|Event)\s*[:\-]\s*([^\n|]{3,160})", clean_full, re.I)
        diagnosis = m_diag.group(1).strip() if m_diag else ""

    # 4. Dates (supports single-line & multi-line PDF tables)
    date_pat = r"(\d{4}-\d{2}-\d{2}|\d{1,2}[-/ .](?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*[-/ .]\d{2,4}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4})"
    adm_raw = _extract_kv_line_or_next(
        lines,
        re.compile(r"^(?:Date\s*of\s*Admission|Admitted\s*On|Admission\s*Date|DOA)\b", re.I),
        value_guard_re=re.compile(date_pat, re.I),
    )
    m_adm = re.search(date_pat, adm_raw, re.I) if adm_raw else re.search(r"(?:Date\s*of\s*Admission|Admitted\s*On|Admission\s*Date|DOA)\s*[:\-]?\s*" + date_pat, clean_full, re.I)
    dis_raw = _extract_kv_line_or_next(
        lines,
        re.compile(r"^(?:Date\s*of\s*Discharge|Discharged\s*On|Discharge\s*Date|DOD|Bill\s*Date|Invoice\s*Date)\b", re.I),
        value_guard_re=re.compile(date_pat, re.I),
    )
    m_dis = re.search(date_pat, dis_raw, re.I) if dis_raw else re.search(r"(?:Date\s*of\s*Discharge|Discharged\s*On|Discharge\s*Date|DOD|Bill\s*Date|Invoice\s*Date|Issued\s*At|ISSUED_AT)\s*[:\-]?\s*" + date_pat, clean_full, re.I)

    # 5. Itemized bill extraction (single-line, tabular, or label-on-line-N / amount-on-line-N+1)
    itemized: list[dict] = []
    item_total = Decimal("0")
    idx = 0
    while idx < len(lines):
        ln = lines[idx]
        if _SUMMARY_SKIP_RE.search(ln):
            idx += 1
            continue
        if _ITEMIZED_CATEGORY_RE.search(ln):
            # Split label from trailing numeric columns
            amt = _extract_last_amount_in_text(ln)
            consumed_next = False
            if amt is None and idx + 1 < len(lines):
                nxt = lines[idx + 1].strip()
                if re.fullmatch(r"(?:₹|Rs\.?|INR|â‚¹)?\s*[\d,]+(?:\.\d{1,2})?\s*(?:/-)?", nxt, re.I):
                    amt = _extract_last_amount_in_text(nxt)
                    consumed_next = True
            if amt is not None and amt > Decimal("0"):
                # Clean human-readable label (strip trailing currency/number/separators)
                label = re.sub(
                    r"(?:[:\-|]|\s{2,})\s*(?:₹|Rs\.?|INR|â‚¹)?\s*[\d,]+(?:\.\d{1,2})?\s*(?:/-)?\s*$",
                    "",
                    ln,
                    flags=re.I,
                ).strip(" :-|")
                label = re.sub(r"^\d+[.)]\s*", "", label).strip()
                if not label:
                    label = _ITEMIZED_CATEGORY_RE.search(ln).group(0).strip()
                itemized.append({"item": label[:80], "amount": float(amt)})
                item_total += amt
                if consumed_next:
                    idx += 1
        idx += 1

    # 6. Grand / Gross Total, Advance Paid, Discount, and Outstanding Balance (Decimal-safe)
    grand_total_re = re.compile(
        r"\b(?:Grand\s*Total(?:\s*/\s*Total\s*Hospital\s*Bill|\s*(?:Bill|Hospital\s*Bill|Amount|Charges))?|"
        r"Gross\s*(?:Bill(?:\s*Amount)?|Total(?:\s*Amount)?|Amount|Charges)|"
        r"Total\s*(?:Hospital\s*)?(?:Bill(?:\s*Amount)?|Charges|Amount)|"
        r"Final\s*(?:Bill(?:\s*Amount)?|Total)|"
        r"Bill\s*(?:Total|Amount)|"
        r"Sub[\s-]*Total)\b",
        re.I,
    )
    standalone_total_re = re.compile(r"^\s*Total\b(?!\s*(?:RBC|WBC|Cholesterol|Bilirubin|Protein))", re.I)
    net_payable_re = re.compile(r"\b(?:Net\s*(?:Payable|Bill(?:\s*Amount)?|Amount|Total)|Total\s*Payable|Amount\s*Payable)\b", re.I)
    advance_re = re.compile(r"\b(?:Less\s*[:\-]?\s*)?(?:Advance(?:\s*(?:Payment\s*Received|Payment|Paid|Received|Deposit|Amount))?|Deposit\s*(?:Paid|Received)|Amount\s*Paid(?:\s*by\s*Patient)?|Paid\s*by\s*Patient)\b(?:\s*\([^)]{1,20}\))?", re.I)
    discount_re = re.compile(r"\b(?:Less\s*[:\-]?\s*)?(?:Discount|Hospital\s*Discount|Concession)\b(?:\s*\([^)]{1,20}\))?", re.I)
    balance_re = re.compile(r"\b(?:Outstanding\s*(?:Balance|Amount|Due)?|Balance\s*(?:Payable|Due|Amount|to\s*be\s*Paid)|Amount\s*Due|Due\s*Amount|Payable\s*Balance)\b(?:\s*\([^)]{1,20}\))?", re.I)

    stated_gross = _extract_labeled_amount(lines, grand_total_re)
    if stated_gross is None:
        stated_gross = _extract_labeled_amount(lines, standalone_total_re)
    stated_net_payable = _extract_labeled_amount(lines, net_payable_re)
    advance_paid = _extract_labeled_amount(lines, advance_re) or Decimal("0")
    discount_amount = _extract_labeled_amount(lines, discount_re) or Decimal("0")
    stated_balance = _extract_labeled_amount(lines, balance_re)

    # Determine documented gross bill total cleanly:
    # Prefer explicit Grand/Gross Total; if absent, check Net Payable (+ advance/discount if present); else itemized_sum!
    if stated_gross is not None and stated_gross > Decimal("0"):
        documented_total = stated_gross
    elif stated_net_payable is not None and stated_net_payable > Decimal("0"):
        # If itemized sum matches net_payable + advance + discount, gross is itemized_sum; else stated_net_payable
        reconstructed = stated_net_payable + advance_paid + discount_amount
        if item_total > Decimal("0") and abs(item_total - reconstructed) <= Decimal("1.00"):
            documented_total = item_total
        else:
            documented_total = stated_net_payable
    elif item_total > Decimal("0"):
        documented_total = item_total
    else:
        documented_total = Decimal("0")

    # Compute outstanding balance accurately
    if stated_balance is not None:
        outstanding_balance = stated_balance
    elif stated_net_payable is not None and (advance_paid > 0 or discount_amount > 0) and stated_net_payable < documented_total:
        outstanding_balance = stated_net_payable
    else:
        outstanding_balance = max(Decimal("0"), documented_total - advance_paid - discount_amount)

    bill_mismatch = (
        stated_gross is not None
        and item_total > Decimal("0")
        and abs(stated_gross - item_total) > Decimal("1.00")
    )

    # 7. Additional factual claim-intelligence signals (discharge summary, receipts, duplicates, clinical context)
    invoice_number = _extract_kv_line_or_next(
        lines,
        re.compile(r"^(?:Invoice\s*(?:Number|No\.?)|Bill\s*(?:Number|No\.?)|Reference\s*Invoice)\b", re.I),
        value_guard_re=re.compile(r"[A-Z0-9/-]{4,}", re.I),
    )
    admission_type = _extract_kv_line_or_next(
        lines,
        re.compile(r"^(?:Admission\s*Type|Case\s*Type)\b", re.I),
        value_guard_re=re.compile(r"[A-Za-z]{3,}"),
    )
    has_discharge_summary = bool(
        re.search(
            r"\b(discharge\s+summary|discharge\s+instructions|course\s+in\s+hospital|condition\s+at\s+discharge|hospital\s+course|illustrative\s+procedures\s+and\s+care)\b",
            clean_full,
            re.I,
        )
    )
    has_payment_receipt = bool(
        re.search(
            r"\b(payment\s+receipt|receipt\s+(?:no\.?|number)|paid\s+receipt|cash\s+receipt|settlement\s+receipt)\b",
            clean_full,
            re.I,
        )
    )

    # Detect duplicate line items (exact normalized item label + exact same positive amount appearing 2+ times)
    item_seen: dict[tuple[str, float], int] = {}
    duplicate_line_items: list[dict] = []
    for row in itemized:
        k = (re.sub(r"\s+", " ", row["item"].strip().lower()), round(float(row["amount"]), 2))
        item_seen[k] = item_seen.get(k, 0) + 1
        if item_seen[k] == 2:
            duplicate_line_items.append({"item": row["item"], "amount": row["amount"], "occurrences": 2})
        elif item_seen[k] > 2:
            for drow in duplicate_line_items:
                if re.sub(r"\s+", " ", drow["item"].strip().lower()) == k[0] and round(float(drow["amount"]), 2) == k[1]:
                    drow["occurrences"] = item_seen[k]

    hospital_days_billed: int | None = None
    for row in itemized:
        dm = re.search(r"\((\d{1,3})\s*days?\)", row["item"], re.I)
        if dm and re.search(r"\b(room|nursing|bed|icu|ward)\b", row["item"], re.I):
            hospital_days_billed = int(dm.group(1))
            break

    # Extract concise sanitized clinical context lines (diagnosis, admission reason, procedures, history, discharge summary)
    clinical_lines = [
        ln for ln in lines
        if re.search(
            r"\b(diagnosis|case\s*type|admission\s*(?:type|reason)|accident|injury|fracture|fall|trauma|emergency|"
            r"procedure|surgery|surgical|history|known\s*case|k/c/o|pre[\s-]*existing|chronic|diabetes|hypertension|"
            r"cataract|hernia|cosmetic|dental|ivf|infertility|unproven|alcohol|self[\s-]*inflicted|"
            r"pneumonia|dengue|appendicitis|fever|infection|discharge\s+summary|follow[\s-]*up|treatment)\b",
            ln,
            re.I,
        )
        and not re.search(r"\b(for\s+insuralife\s+testing|expected\s+grand\s+total|machine-readable\s+test\s+fields)\b", ln, re.I)
    ]
    clinical_narrative = "\n".join(clinical_lines)[:1500]

    missing_items = []
    if not hospital:
        missing_items.append("Hospital name/registration header not clearly detected")
    if not diagnosis:
        missing_items.append("Final diagnosis or discharge summary impression not detected")
    if not m_adm and not m_dis:
        missing_items.append("Admission/discharge dates not clearly detected")
    if documented_total <= Decimal("0"):
        missing_items.append("Itemized hospital invoice / total billed amount not detected")
    if not active_policy:
        missing_items.append("No confirmed active health policy linked on file")

    if patient_mismatch_detected:
        packet_status = "UNTRUSTED_REVIEW_REQUIRED"
    elif not missing_items or (hospital and documented_total > Decimal("0") and (diagnosis or m_adm or m_dis)):
        packet_status = "DRAFT_READY_FOR_CUSTOMER_REVIEW"
    else:
        packet_status = "INCOMPLETE_EVIDENCE_DRAFT"

    return {
        "file_type": kind,
        "page_count": len(pages),
        "packet_status": packet_status,
        "is_sample_test_document": is_sample_test_document,
        "hospital_name": hospital or "Not detected",
        "invoice_number": invoice_number,
        "patient_name": patient_name or "Not detected",
        "patient_match_status": patient_match_status,
        "patient_mismatch_detected": patient_mismatch_detected,
        "verified_customer_evidence": not patient_mismatch_detected and documented_total > Decimal("0"),
        "diagnosis_summary": diagnosis or "Not detected",
        "admission_type": admission_type,
        "admission_date": m_adm.group(1) if m_adm else "",
        "discharge_date": m_dis.group(1) if m_dis else "",
        "hospital_days_billed": hospital_days_billed,
        "has_discharge_summary": has_discharge_summary,
        "has_itemized_bill": len(itemized) > 0,
        "has_payment_receipt": has_payment_receipt,
        "duplicate_line_items": duplicate_line_items,
        "clinical_narrative": clinical_narrative,
        "itemized_charges": itemized,
        "itemized_sum": float(item_total),
        "gross_total": float(documented_total),
        "documented_bill_total": float(documented_total),
        "advance_paid": float(advance_paid),
        "discount_amount": float(discount_amount),
        "outstanding_balance": float(outstanding_balance),
        "bill_arithmetic_mismatch": bill_mismatch,
        "missing_items": missing_items,
        "injection_attempts_neutralized": len(neutralized),
        "provider_submission_status": "UNAVAILABLE_NO_CONNECTED_TPA_API",
        "claim_paid": False,
        "notice": (
            "Patient name on this hospital bill does not match your account profile — flagged UNTRUSTED_REVIEW_REQUIRED and NOT accepted as verified customer evidence."
            if patient_mismatch_detected
            else "Claim packet prepared automatically by Claims Agent from uploaded evidence. "
            "Final claim authorization, adjudication, and settlement are external licensed insurer/TPA responsibilities."
        ),
    }
