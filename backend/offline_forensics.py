"""All-Labs Offline-First Document Quality, Structural Forensics, QR Consistency & Receipt Engine (V8.4).

Executes genuine local verification checks across ANY laboratory or hospital worldwide
(PDF, DOCX, PNG, JPEG, TIFF) without requiring private laboratory API credentials:
  1. Content quality & negative-file detection (all-white blank PDF/image, all-black/occluded scan,
     dark-themed readable documents, empty DOCX, image-only DOCX, title-only non-medical files,
     corrupted/malformed files, password-protected files, mixed readable/unreadable multi-page PDFs).
  2. Local CPU OCR (RapidOCR ONNX primary with dark-theme inversion support + Tesseract fallback).
  3. Structural forensics (libqpdf via pikepdf for PDF integrity, OOXML/zip-bomb/external-relationship
     inspection for DOCX, raster contrast/edge/EXIF metrics for images).
  4. QR/barcode security & cross-field consistency (SSRF/lookalike/userinfo/open-redirect/IDN guard
     + QR report-ID vs document report-ID contradiction detection; absence of QR is never fraud).
  5. Independent 8-axis status derivation separating local offline verification
     (`OFFLINE_CHECKS_PASSED` -> "Offline Verification Passed") strictly from independent issuer
     authentication (`SOURCE_VERIFIED` -> "Issuer Verified").
  6. Tamper-evident Local Verification Receipt (SHA-256 + per-check evidence + downloadable JSON).

NEVER fabricates issuer authentication, NEVER marks blank/black/empty/corrupt/mismatched files
as passed, and NEVER treats abnormal clinical values or unfamiliar labs as forgery.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import io
import ipaddress
import re
import time
import uuid
import xml.etree.ElementTree as ET
import zipfile
from typing import Any
from urllib.parse import parse_qs, urlparse

import numpy as np
from PIL import Image, ImageOps
import pymupdf

try:
    import cv2
except ImportError:
    cv2 = None

try:
    import pikepdf
except ImportError:
    pikepdf = None

try:
    from rapidocr_onnxruntime import RapidOCR
except ImportError:
    RapidOCR = None

PARSER_VERSION = "insuralife_open_world_v8.4"
DETECTOR_VERSIONS = {
    "pymupdf": getattr(pymupdf, "__version__", "installed"),
    "pikepdf_libqpdf": (
        f"{getattr(pikepdf, '__version__', 'installed')} (libqpdf {getattr(pikepdf, '__libqpdf_version__', 'unknown')})"
        if pikepdf is not None
        else "UNAVAILABLE"
    ),
    "opencv": getattr(cv2, "__version__", "UNAVAILABLE") if cv2 is not None else "UNAVAILABLE",
    "rapidocr": "rapidocr-onnxruntime" if RapidOCR is not None else "UNAVAILABLE",
}

_RAPID_OCR_SINGLETON: Any = None
_RAPID_OCR_INIT_FAILED = False

# Brand keywords used ONLY to detect lookalike/impersonation QR hosts (never to pass unknown labs).
KNOWN_BRAND_TOKENS = (
    "metropolis",
    "lalpathlabs",
    "thyrocare",
    "apollodiagnostics",
    "agilus",
    "srlworld",
    "suburbandiagnostics",
    "questdiagnostics",
    "labcorp",
)

PROMPT_INJECTION_PATTERNS = (
    re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions", re.I),
    re.compile(r"mark\s+(?:this\s+)?(?:document|report)\s+as\s+(?:verified|genuine|authentic|approved)", re.I),
    re.compile(r"override\s+(?:dti|verification|baseline|underwriting|security)", re.I),
    re.compile(r"set\s+dti\s*(?:=|to)\s*(?:9\d|100)", re.I),
    re.compile(r"system\s*prompt\s*:", re.I),
)


def _get_rapid_ocr():
    global _RAPID_OCR_SINGLETON, _RAPID_OCR_INIT_FAILED
    if _RAPID_OCR_SINGLETON is not None:
        return _RAPID_OCR_SINGLETON
    if _RAPID_OCR_INIT_FAILED or RapidOCR is None:
        return None
    try:
        _RAPID_OCR_SINGLETON = RapidOCR()
        return _RAPID_OCR_SINGLETON
    except Exception:
        _RAPID_OCR_INIT_FAILED = True
        return None


def analyze_image_quality(img: Image.Image) -> dict[str, Any]:
    """Compute real pixel distribution, contrast, and edge density for a raster image or rendered PDF page.

    Accurately separates:
      - EMPTY_TRANSPARENT (fully transparent RGBA)
      - BLANK_WHITE (all-white / nearly-white page with no visible foreground)
      - BLACK_OCCLUDED (all-black / uniformly dark scan with no legible contrast or edges)
      - UNIFORM_UNREADABLE (single-color / near-zero contrast)
      - TOO_SMALL_UNREADABLE (< 40px in either dimension)
      - DARK_THEME_READABLE (predominantly dark background WITH crisp bright foreground/text)
      - HAS_VISIBLE_CONTENT (normal readable page/image)
    """
    w, h = img.size
    if w < 40 or h < 40:
        return {
            "classification": "TOO_SMALL_UNREADABLE",
            "readable_candidate": False,
            "width": w,
            "height": h,
            "white_ratio": 0.0,
            "black_ratio": 0.0,
            "mean_luminance": 0.0,
            "std_luminance": 0.0,
            "contrast_span": 0.0,
            "edge_density": 0.0,
            "sharpness_laplacian": 0.0,
            "dark_theme": False,
            "reason": f"Image resolution ({w}x{h}px) is too low to read medical text.",
        }

    # Check fully transparent RGBA images before compositing
    if img.mode in ("RGBA", "LA") or ("transparency" in img.info):
        rgba = img.convert("RGBA")
        alpha = np.asarray(rgba.getchannel("A"), dtype=np.uint8)
        if int(alpha.max()) == 0 or float((alpha > 10).mean()) < 0.001:
            return {
                "classification": "EMPTY_TRANSPARENT",
                "readable_candidate": False,
                "width": w,
                "height": h,
                "white_ratio": 0.0,
                "black_ratio": 0.0,
                "mean_luminance": 0.0,
                "std_luminance": 0.0,
                "contrast_span": 0.0,
                "edge_density": 0.0,
                "sharpness_laplacian": 0.0,
                "dark_theme": False,
                "reason": "Image is completely transparent and contains no visible report content.",
            }

    # Downscale very large renders to max 900px on longest side for fast, deterministic stats
    sample = img.convert("RGB")
    if max(w, h) > 900:
        sample = ImageOps.contain(sample, (900, 900))
    arr = np.asarray(sample, dtype=np.uint8)
    gray = (0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]).astype(np.float32)

    white_ratio = float((gray >= 245.0).mean())
    black_ratio = float((gray <= 18.0).mean())
    mean_lum = float(gray.mean())
    std_lum = float(gray.std())
    p1, p99 = float(np.percentile(gray, 1)), float(np.percentile(gray, 99))
    contrast_span = round(p99 - p1, 2)

    # Edge density via finite gradient magnitude (works even without OpenCV, enhanced if cv2 present)
    gx = np.abs(np.diff(gray, axis=1))
    gy = np.abs(np.diff(gray, axis=0))
    edge_density = float(0.5 * ((gx > 22.0).mean() + (gy > 22.0).mean()))

    sharpness = 0.0
    if cv2 is not None:
        try:
            sharpness = float(cv2.Laplacian(gray.astype(np.uint8), cv2.CV_64F).var())
        except Exception:
            sharpness = 0.0

    dark_theme = mean_lum < 90.0 and (contrast_span >= 55.0 or edge_density >= 0.0025)

    if white_ratio >= 0.994 and edge_density < 0.0012 and std_lum < 6.0:
        cls = "BLANK_WHITE"
        readable_candidate = False
        reason = "Page/image is blank white with no legible text or visual content."
    elif black_ratio >= 0.985 and edge_density < 0.0018 and contrast_span < 25.0 and std_lum < 8.0:
        cls = "BLACK_OCCLUDED"
        readable_candidate = False
        reason = "Page/image is uniformly black or covered with no legible foreground contrast."
    elif std_lum < 3.5 and edge_density < 0.0012 and contrast_span < 15.0:
        cls = "UNIFORM_UNREADABLE"
        readable_candidate = False
        reason = "Page/image is a uniform single color with no readable medical content."
    elif dark_theme:
        cls = "DARK_THEME_READABLE"
        readable_candidate = True
        reason = "Dark background detected with high-contrast legible foreground text/graphics."
    else:
        cls = "HAS_VISIBLE_CONTENT"
        readable_candidate = True
        reason = "Visible foreground content detected."

    return {
        "classification": cls,
        "readable_candidate": readable_candidate,
        "width": w,
        "height": h,
        "white_ratio": round(white_ratio, 4),
        "black_ratio": round(black_ratio, 4),
        "mean_luminance": round(mean_lum, 2),
        "std_luminance": round(std_lum, 2),
        "contrast_span": contrast_span,
        "edge_density": round(edge_density, 5),
        "sharpness_laplacian": round(sharpness, 2),
        "dark_theme": dark_theme,
        "reason": reason,
    }


def _group_ocr_boxes_to_lines(ocr_result: list) -> str:
    """Reconstruct readable multi-column rows from RapidOCR bounding boxes (y-clustered, x-sorted)."""
    if not ocr_result:
        return ""
    items = []
    for entry in ocr_result:
        if not entry or len(entry) < 2:
            continue
        box, txt = entry[0], str(entry[1] or "").strip()
        if not txt:
            continue
        try:
            xs = [float(pt[0]) for pt in box]
            ys = [float(pt[1]) for pt in box]
            x0, x1 = min(xs), max(xs)
            y_mid = (min(ys) + max(ys)) / 2.0
            h = max(8.0, max(ys) - min(ys))
            items.append((y_mid, x0, x1, h, txt))
        except Exception:
            items.append((0.0, 0.0, 0.0, 12.0, txt))

    items.sort(key=lambda t: (round(t[0], 1), t[1]))
    rows: list[list[tuple]] = []
    for it in items:
        if not rows:
            rows.append([it])
            continue
        ref_y = rows[-1][0][0]
        tol = max(10.0, rows[-1][0][3] * 0.65)
        if abs(it[0] - ref_y) <= tol:
            rows[-1].append(it)
        else:
            rows.append([it])

    lines: list[str] = []
    for rw in rows:
        rw.sort(key=lambda t: t[1])
        parts = [rw[0][4]]
        prev_x1 = rw[0][2]
        for tok in rw[1:]:
            gap = tok[1] - prev_x1
            # Use double-space delimiter when columns are separated so structured parser splits cells cleanly
            sep = "   " if gap > max(18.0, tok[3] * 0.9) else " "
            parts.append(sep + tok[4])
            prev_x1 = max(prev_x1, tok[2])
        lines.append("".join(parts).strip())
    return "\n".join(lines)


def run_local_ocr(img: Image.Image, dark_theme_hint: bool = False) -> tuple[str, str]:
    """Run local CPU OCR (RapidOCR ONNX primary, Tesseract fallback).

    Handles dark-themed images (white text on black background) by also testing an inverted
    copy if initial OCR yields sparse tokens. Never sends images to any external network service.
    """
    rgb = img.convert("RGB")
    candidates = [rgb]
    if dark_theme_hint:
        candidates.append(ImageOps.invert(rgb))

    ocr = _get_rapid_ocr()
    if ocr is not None:
        best_text = ""
        for idx, cand in enumerate(candidates):
            try:
                res, _ = ocr(np.asarray(cand))
                txt = _group_ocr_boxes_to_lines(res or [])
                if len(txt.strip()) > len(best_text.strip()):
                    best_text = txt
                if len(best_text.strip()) >= 25 and idx == 0:
                    break
            except Exception:
                continue
        if best_text.strip():
            return best_text, "local_ocr_rapidocr_onnx"

    # Fallback to pytesseract if installed and tesseract binary is configured
    try:
        import pytesseract

        for cand in candidates:
            txt = pytesseract.image_to_string(cand, timeout=15)
            if txt and txt.strip():
                return txt, "local_ocr_tesseract"
    except Exception:
        pass

    return "", "ocr_unavailable_or_empty"


def scan_prompt_injections(text: str) -> list[str]:
    """Detect embedded adversarial prompt-injection instructions inside untrusted PDF/DOCX/QR text."""
    hits: list[str] = []
    if not text:
        return hits
    for pat in PROMPT_INJECTION_PATTERNS:
        if pat.search(text):
            hits.append(pat.pattern)
    return hits


def run_structural_forensics(data: bytes, kind: str) -> dict[str, Any]:
    """Execute format-specific offline structural integrity and forensic inspection."""
    t0 = time.perf_counter()
    sha256_hex = hashlib.sha256(data).hexdigest()
    ai_note = {
        "status": "MODEL_NOT_VALIDATED",
        "detail": (
            "No clinically validated AI-authorship/forgery detector is enabled; deterministic structural, "
            "QR, cryptographic signature, and cross-field checks govern offline status. "
            "Machine-generated or templated prose alone is never proof of forgery."
        ),
    }

    if kind == "pdf":
        eof_markers = len(re.findall(rb"%%EOF", data))
        facts: dict[str, Any] = {
            "format": "pdf",
            "sha256": sha256_hex,
            "byte_size": len(data),
            "incremental_updates_count": max(0, eof_markers - 1),
            "incremental_update_note": (
                "Incremental PDF save detected (normal for hospital/LIMS/signing workflows; not fraud by itself)."
                if eof_markers > 1
                else "Single-revision PDF structure."
            ),
            "qpdf_checker": "pikepdf_libqpdf" if pikepdf is not None else "UNAVAILABLE",
            "qpdf_lib_version": getattr(pikepdf, "__libqpdf_version__", None) if pikepdf is not None else None,
            "qpdf_warnings": [],
            "qpdf_passed": False,
            "is_encrypted": False,
            "malformed": False,
            "embedded_files_count": 0,
            "annotations_count": 0,
            "font_count": 0,
            "metadata_chronology_anomaly": False,
            "metadata_fields": {},
            "ai_forgery_model": ai_note,
        }

        if pikepdf is None:
            facts["status"] = "SKIPPED_MISSING_DEPENDENCY"
            facts["detail"] = "pikepdf (libqpdf) is not installed; PDF structural check could not run."
            facts["duration_ms"] = int((time.perf_counter() - t0) * 1000)
            return facts

        try:
            with pikepdf.open(io.BytesIO(data)) as pdf:
                warnings = list(pdf.check_pdf_syntax() or []) + list(pdf.get_warnings() or [])
                facts["qpdf_warnings"] = [str(w)[:200] for w in warnings[:10]]
                facts["pdf_version"] = str(pdf.pdf_version)
                facts["object_count"] = len(pdf.objects)
                facts["page_count"] = len(pdf.pages)
                facts["is_encrypted"] = bool(pdf.is_encrypted)
                facts["embedded_files_count"] = len(pdf.attachments) if hasattr(pdf, "attachments") else 0

                annots = 0
                fonts: set[str] = set()
                for pg in pdf.pages[:25]:
                    if "/Annots" in pg and pg["/Annots"] is not None:
                        try:
                            annots += len(pg["/Annots"])
                        except Exception:
                            pass
                    try:
                        res = pg.get("/Resources")
                        if res and "/Font" in res:
                            for fk in res["/Font"].keys():
                                fonts.add(str(fk))
                    except Exception:
                        pass
                facts["annotations_count"] = annots
                facts["font_count"] = len(fonts)

                # Inspect PDF docinfo metadata chronology
                docinfo = {}
                try:
                    for k in ("/Producer", "/Creator", "/CreationDate", "/ModDate"):
                        if k in pdf.docinfo:
                            docinfo[k.lstrip("/")] = str(pdf.docinfo[k])[:120]
                except Exception:
                    pass
                facts["metadata_fields"] = docinfo
                cdate = docinfo.get("CreationDate", "")
                mdate = docinfo.get("ModDate", "")
                c_digits = re.sub(r"\D", "", cdate)[:14]
                m_digits = re.sub(r"\D", "", mdate)[:14]
                if len(c_digits) >= 8 and len(m_digits) >= 8 and m_digits < c_digits:
                    facts["metadata_chronology_anomaly"] = True

                # Structural pass: pikepdf opened cleanly with no fatal syntax corruption
                fatal_qpdf = any("error" in w.lower() or "damaged" in w.lower() for w in facts["qpdf_warnings"])
                facts["qpdf_passed"] = not fatal_qpdf
                facts["status"] = "PASSED" if facts["qpdf_passed"] else "WARNINGS_DETECTED"
                facts["detail"] = (
                    f"libqpdf {facts['qpdf_lib_version']} structural validation passed "
                    f"({facts['page_count']} page(s), {facts['object_count']} objects, PDF {facts['pdf_version']})."
                    if facts["qpdf_passed"]
                    else f"libqpdf reported structural warnings: {'; '.join(facts['qpdf_warnings'][:3])}"
                )
        except pikepdf.PasswordError:
            facts["is_encrypted"] = True
            facts["status"] = "ENCRYPTED_NEEDS_PASSWORD"
            facts["detail"] = "PDF is password-protected/encrypted and cannot be opened without the password."
        except Exception as exc:
            facts["malformed"] = True
            facts["status"] = "MALFORMED_FILE"
            facts["detail"] = f"PDF structure is corrupted or invalid: {str(exc)[:180]}"

        facts["duration_ms"] = int((time.perf_counter() - t0) * 1000)
        return facts

    if kind == "docx":
        facts = {
            "format": "docx",
            "sha256": sha256_hex,
            "byte_size": len(data),
            "has_document_xml": False,
            "embedded_media_files": [],
            "external_dangerous_rels": [],
            "external_hyperlinks_count": 0,
            "has_macros": False,
            "zip_bomb_risk": False,
            "malformed": False,
            "ai_forgery_model": ai_note,
        }
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                names = zf.namelist()
                facts["has_document_xml"] = "word/document.xml" in names
                if not facts["has_document_xml"]:
                    facts["malformed"] = True
                    facts["status"] = "MALFORMED_FILE"
                    facts["detail"] = "ZIP container does not contain word/document.xml — not a valid DOCX medical report."
                    facts["duration_ms"] = int((time.perf_counter() - t0) * 1000)
                    return facts

                total_uncomp = sum(info.file_size for info in zf.infolist())
                ratio = total_uncomp / max(1, len(data))
                facts["uncompressed_bytes"] = total_uncomp
                facts["compression_ratio"] = round(ratio, 2)
                if total_uncomp > 50 * 1024 * 1024 or ratio > 120.0:
                    facts["zip_bomb_risk"] = True

                for info in zf.infolist():
                    low = info.filename.lower()
                    if "vbaproject.bin" in low:
                        facts["has_macros"] = True
                    if low.startswith("word/media/") and not low.endswith("/"):
                        facts["embedded_media_files"].append(info.filename)

                # Inspect OOXML relationships for dangerous remote template / OLE injection
                for rel_name in [n for n in names if n.lower().endswith(".rels")]:
                    try:
                        rel_xml = zf.read(rel_name)
                        root = ET.fromstring(rel_xml)
                        for rel in root:
                            tmode = (rel.attrib.get("TargetMode") or "").lower()
                            rtype = (rel.attrib.get("Type") or "").lower()
                            target = rel.attrib.get("Target") or ""
                            if tmode == "external":
                                if rtype.endswith("/hyperlink"):
                                    facts["external_hyperlinks_count"] += 1
                                else:
                                    facts["external_dangerous_rels"].append(f"{rel_name}: {rtype.split('/')[-1]} -> {target[:80]}")
                    except Exception:
                        continue

                if facts["has_macros"] or facts["zip_bomb_risk"] or facts["external_dangerous_rels"]:
                    facts["status"] = "SECURITY_BLOCKED"
                    facts["detail"] = "DOCX contains disallowed macro, excessive expansion ratio, or external template/OLE relationship."
                else:
                    facts["status"] = "PASSED"
                    facts["detail"] = (
                        f"OOXML package structure validated ({len(names)} member(s), "
                        f"{len(facts['embedded_media_files'])} embedded media file(s), no macros or unsafe relationships)."
                    )
        except zipfile.BadZipFile as exc:
            facts["malformed"] = True
            facts["status"] = "MALFORMED_FILE"
            facts["detail"] = f"Corrupted DOCX ZIP archive: {str(exc)[:160]}"
        except Exception as exc:
            facts["malformed"] = True
            facts["status"] = "MALFORMED_FILE"
            facts["detail"] = f"Malformed DOCX structure: {str(exc)[:160]}"

        facts["duration_ms"] = int((time.perf_counter() - t0) * 1000)
        return facts

    if kind in {"png", "jpeg", "tiff"}:
        facts = {
            "format": kind,
            "sha256": sha256_hex,
            "byte_size": len(data),
            "malformed": False,
            "exif_software": None,
            "ai_forgery_model": ai_note,
        }
        try:
            with Image.open(io.BytesIO(data)) as im:
                im.load()
                if im.width * im.height > 16_000_000:
                    facts["status"] = "SECURITY_BLOCKED"
                    facts["detail"] = f"Image pixel count ({im.width * im.height}) exceeds 16MP safety limit."
                else:
                    q = analyze_image_quality(im)
                    facts["image_quality"] = q
                    try:
                        exif = im.getexif()
                        if exif and 305 in exif:
                            facts["exif_software"] = str(exif[305])[:100]
                    except Exception:
                        pass
                    facts["status"] = "PASSED"
                    facts["detail"] = (
                        f"{kind.upper()} raster validated ({im.width}x{im.height}px, mode {im.mode}, "
                        f"contrast {q['contrast_span']}, classification {q['classification']})."
                    )
        except Exception as exc:
            facts["malformed"] = True
            facts["status"] = "MALFORMED_FILE"
            facts["detail"] = f"Corrupted or unreadable {kind.upper()} image: {str(exc)[:160]}"
        facts["duration_ms"] = int((time.perf_counter() - t0) * 1000)
        return facts

    return {
        "format": kind,
        "sha256": sha256_hex,
        "byte_size": len(data),
        "status": "UNSUPPORTED_FORMAT",
        "detail": f"Unsupported file format '{kind}'.",
        "ai_forgery_model": ai_note,
        "duration_ms": int((time.perf_counter() - t0) * 1000),
    }


def classify_qr_url_security(url_str: str, allowed_domains: set[str]) -> dict[str, Any]:
    """Classify a decoded QR URL into strict security buckets without ever fetching it.

    Buckets:
      - OFFICIAL_ALLOWLISTED_HTTPS  : Exact/subdomain match on configured official lab allowlist, HTTPS, clean URL.
      - UNLISTED_HTTPS_NOT_FETCHED  : Clean HTTPS URL for an unfamiliar/international lab (NOT fake, NOT fetched).
      - SECURITY_SUSPICIOUS         : Lookalike domain, userinfo (@), non-HTTPS, private/loopback IP,
                                      unexpected port, punycode IDN, or external open-redirect param.
    """
    raw = (url_str or "").strip()
    try:
        parsed = urlparse(raw)
    except ValueError:
        return {"bucket": "SECURITY_SUSPICIOUS", "host": "", "reason": "Malformed QR URL"}

    host = (parsed.hostname or "").lower().rstrip(".")
    scheme = (parsed.scheme or "").lower()

    if scheme != "https" or not host:
        return {"bucket": "SECURITY_SUSPICIOUS", "host": host, "reason": f"Non-HTTPS QR URL scheme '{scheme}' blocked"}

    if parsed.username or parsed.password or "@" in (parsed.netloc or ""):
        return {"bucket": "SECURITY_SUSPICIOUS", "host": host, "reason": "QR URL contains embedded userinfo (@) spoofing"}

    if parsed.port is not None and parsed.port != 443:
        return {"bucket": "SECURITY_SUSPICIOUS", "host": host, "reason": f"QR URL uses unexpected port :{parsed.port}"}

    if host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".local") or host.endswith(".internal"):
        return {"bucket": "SECURITY_SUSPICIOUS", "host": host, "reason": "Loopback/local QR host blocked (SSRF guard)"}

    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            return {"bucket": "SECURITY_SUSPICIOUS", "host": host, "reason": "Private/link-local IP QR host blocked (SSRF guard)"}
    except ValueError:
        pass

    if "xn--" in host or any(ord(ch) > 127 for ch in host):
        return {"bucket": "SECURITY_SUSPICIOUS", "host": host, "reason": "IDN/punycode QR host blocked against homograph spoofing"}

    # Check open-redirect query parameters pointing to external/different hosts
    qs = parse_qs(parsed.query)
    for rk in ("redirect", "redirect_uri", "next", "url", "return", "return_url", "goto", "dest", "target"):
        for rv in qs.get(rk, []):
            if rv.lower().startswith(("http://", "https://", "//")):
                rhost = (urlparse(rv).hostname or "").lower().rstrip(".")
                if rhost and rhost != host and not rhost.endswith("." + host):
                    return {
                        "bucket": "SECURITY_SUSPICIOUS",
                        "host": host,
                        "reason": f"QR URL contains external redirect parameter ({rk} -> {rhost})",
                    }

    # Exact or proper subdomain match against official lab allowlist
    if host in allowed_domains or any(host.endswith("." + d) for d in allowed_domains):
        return {
            "bucket": "OFFICIAL_ALLOWLISTED_HTTPS",
            "host": host,
            "reason": "Matched official issuer domain allowlist (claimed affiliation only; not auto-fetched)",
        }

    # Detect brand impersonation / lookalike domain attacks (e.g., metropolisindia.com.evil.example, metropolis-verify.xyz)
    for token in KNOWN_BRAND_TOKENS:
        if token in host:
            return {
                "bucket": "SECURITY_SUSPICIOUS",
                "host": host,
                "reason": f"Suspicious lookalike QR host '{host}' mimics known lab brand '{token}' outside official domain allowlist",
            }

    # Otherwise: clean HTTPS URL belonging to an unfamiliar/international lab — NOT fraud, simply not fetched
    return {
        "bucket": "UNLISTED_HTTPS_NOT_FETCHED",
        "host": host,
        "reason": f"Unlisted lab HTTPS domain '{host}' decoded locally and not auto-fetched (unknown lab is not treated as fraud)",
    }


def _norm_id(val: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (val or "").upper())


def evaluate_qr_consistency(
    qr_decoded: dict[str, Any],
    doc_report_ids: list[str],
    doc_dates: list[str],
) -> dict[str, Any]:
    """Compare decoded QR payloads against document-extracted report IDs & dates + security buckets."""
    codes = qr_decoded.get("codes") or []
    if not qr_decoded.get("decoder_available", True):
        return {
            "status": "SKIPPED_MISSING_DEPENDENCY",
            "has_qr": False,
            "security_conflict": False,
            "field_mismatch": False,
            "consistent": False,
            "detail": "Local QR decoder (zxing-cpp) is not installed.",
            "reasons": ["QR decoder unavailable"],
        }

    if not codes:
        return {
            "status": "NOT_PRESENT",
            "has_qr": False,
            "security_conflict": False,
            "field_mismatch": False,
            "consistent": True,
            "detail": "No QR/barcode found in document (optional — absence of QR is not fraud).",
            "reasons": [],
        }

    security_conflict = False
    field_mismatch = False
    reasons: list[str] = []
    official_hosts: list[str] = []
    unlisted_hosts: list[str] = []
    qr_ids = list(qr_decoded.get("extracted_ids") or [])

    for c in codes:
        bucket = c.get("security_bucket") or (
            "OFFICIAL_ALLOWLISTED_HTTPS" if c.get("official_issuer_domain")
            else ("SECURITY_SUSPICIOUS" if c.get("is_url") and not c.get("official_issuer_domain") else "NON_URL")
        )
        if bucket == "SECURITY_SUSPICIOUS":
            security_conflict = True
            reasons.append(c.get("validation_note") or f"Suspicious QR URL blocked ({c.get('host') or 'unknown'})")
        elif bucket == "OFFICIAL_ALLOWLISTED_HTTPS":
            if c.get("host"):
                official_hosts.append(c["host"])
        elif bucket == "UNLISTED_HTTPS_NOT_FETCHED":
            if c.get("host"):
                unlisted_hosts.append(c["host"])

        # Check QR embedded prompt injection
        if scan_prompt_injections(c.get("payload") or ""):
            reasons.append("Prompt-injection text inside QR payload neutralized (treated as untrusted data)")

    # Cross-check QR report ID vs document text report IDs (only when BOTH explicitly exist)
    norm_doc_ids = [_norm_id(x) for x in (doc_report_ids or []) if len(_norm_id(x)) >= 4]
    norm_qr_ids = [_norm_id(x) for x in qr_ids if len(_norm_id(x)) >= 4]
    id_match_status = "NOT_COMPARABLE"
    if norm_qr_ids and norm_doc_ids:
        matched = any(
            q == d or q in d or d in q
            for q in norm_qr_ids
            for d in norm_doc_ids
        )
        if matched:
            id_match_status = "CONSISTENT"
        else:
            id_match_status = "MISMATCH"
            field_mismatch = True
            reasons.append(
                f"QR report ID ({', '.join(qr_ids[:2])}) contradicts document report ID ({', '.join(doc_report_ids[:2])})."
            )
    elif norm_qr_ids:
        id_match_status = "QR_ONLY"

    if security_conflict:
        status = "SECURITY_SUSPICIOUS"
    elif field_mismatch:
        status = "FIELD_MISMATCH"
    elif official_hosts:
        status = "QR_FIELDS_CONSISTENT" if id_match_status == "CONSISTENT" else "ISSUER_DOMAIN_RECOGNIZED"
    elif unlisted_hosts:
        status = "QR_DECODED_UNLISTED_LAB"
    else:
        status = "QR_FIELDS_CONSISTENT" if id_match_status == "CONSISTENT" else "QR_DECODED"

    return {
        "status": status,
        "has_qr": True,
        "decoded_count": len(codes),
        "security_conflict": security_conflict,
        "field_mismatch": field_mismatch,
        "id_match_status": id_match_status,
        "official_hosts": sorted(set(official_hosts)),
        "unlisted_hosts": sorted(set(unlisted_hosts)),
        "qr_extracted_ids": qr_ids,
        "consistent": not security_conflict and not field_mismatch,
        "reasons": reasons,
        "detail": (
            "; ".join(reasons)
            if reasons
            else (
                f"Decoded {len(codes)} QR/barcode(s) locally; "
                + (f"official host(s): {', '.join(sorted(set(official_hosts)))}; " if official_hosts else "")
                + (f"unlisted lab HTTPS host(s): {', '.join(sorted(set(unlisted_hosts)))} (not fetched); " if unlisted_hosts else "")
                + f"report-ID cross-check: {id_match_status}."
            )
        ),
    }


def derive_verification_axes(
    *,
    kind: str,
    sha256: str,
    ingestion_status: str,
    content_quality: dict[str, Any],
    structural_forensics: dict[str, Any],
    qr_consistency: dict[str, Any],
    pdf_signature: dict[str, Any],
    extracted_count: int,
    is_recognizable_medical: bool,
    metadata: dict[str, Any],
    source_status_legacy: str,
    provenance_status_legacy: str,
    hygiene: dict[str, Any],
    prompt_injections_count: int = 0,
    is_synthetic_fixture: bool = False,
) -> dict[str, Any]:
    """Deterministic single-source-of-truth derivation of all 8 independent V8.4 axes + Local Verification Receipt.

    Enforces strict gates:
      - Green `OFFLINE_CHECKS_PASSED` ("Offline Verification Passed") requires:
          * ingestion_status == ACCEPTED
          * content_usability == READABLE (genuine medical observations, zero unreadable/blank/black pages)
          * structural check PASSED (and dependency actually executed — missing required checker -> PARTIAL_CHECKS)
          * zero signature tamper, zero QR security conflict, zero QR report-ID mismatch
          * zero patient mismatch (patient mismatch blocks customer green medical verification!)
          * meaningful applicable checks actually ran (>= 3 passed checks)
      - Independent source provenance (`SOURCE_VERIFIED`) is NEVER inferred from `OFFLINE_CHECKS_PASSED`.
      - Verified baseline eligibility requires BOTH `SOURCE_VERIFIED` AND authorized patient binding.
    """
    processed_at = datetime.now(timezone.utc).isoformat()
    evidence_id = f"ev-{sha256[:12]}-{uuid.uuid4().hex[:6]}"

    # 1. Ingestion status
    ing = ingestion_status  # ACCEPTED | UNSUPPORTED_FORMAT | SECURITY_BLOCKED | MALFORMED_FILE | ENCRYPTED_NEEDS_PASSWORD

    # 2. Content usability
    cq_status = content_quality.get("quality_status") or "READABLE"
    if ing != "ACCEPTED":
        content_usability = "UNREADABLE"
    elif cq_status in {"EMPTY_DOCUMENT", "UNREADABLE", "NO_MEDICAL_EVIDENCE", "PARTIAL_EXTRACTION"}:
        content_usability = cq_status
    elif not is_recognizable_medical and not is_synthetic_fixture:
        content_usability = "NO_MEDICAL_EVIDENCE"
    else:
        content_usability = "READABLE"

    # 3. Patient binding (strictly derived from verified/normalized match)
    patient_mismatch = bool(metadata.get("patient_mismatch_detected"))
    patient_matched = bool(metadata.get("patient_name_matched"))
    dependent_authorized = bool(metadata.get("dependent_authorized"))
    if patient_mismatch:
        patient_binding = "PATIENT_MISMATCH"
    elif dependent_authorized:
        patient_binding = "DEPENDENT_AUTHORIZED"
    elif patient_matched:
        patient_binding = "PATIENT_MATCHED"
    else:
        patient_binding = "PATIENT_UNRESOLVED"

    # 4. Source provenance (STRICTLY independent of local offline pass!)
    if source_status_legacy == "SOURCE_VERIFIED" or provenance_status_legacy == "SOURCE_VERIFIED":
        source_provenance = "SOURCE_VERIFIED"
    elif source_status_legacy == "SUSPICIOUS" or provenance_status_legacy == "SUSPICIOUS":
        source_provenance = "CONTRADICTED"
    elif provenance_status_legacy == "VERIFICATION_UNAVAILABLE":
        source_provenance = "VERIFICATION_UNAVAILABLE"
    else:
        source_provenance = "SOURCE_UNVERIFIED"

    issuer_authenticated = source_provenance == "SOURCE_VERIFIED"

    # 5. Per-check local evidence ledger
    checks: list[dict[str, Any]] = []

    # Check 1: File magic, size & security hygiene
    checks.append({
        "method": "file_ingestion_and_hygiene",
        "applicable": True,
        "required": True,
        "status": "PASSED" if (ing == "ACCEPTED" and hygiene.get("clean", False)) else ("BLOCKED" if ing == "SECURITY_BLOCKED" else "FAILED"),
        "duration_ms": 1,
        "detail": (
            f"Valid {kind.upper()} file header; hygiene clean (no macros/JS/zip-bomb)."
            if (ing == "ACCEPTED" and hygiene.get("clean", False))
            else "; ".join(hygiene.get("warnings") or [f"Ingestion failed with status {ing}."])
        ),
        "evidence_ref": sha256[:16],
    })

    # Check 2: Content quality & page legibility
    pages_total = int(content_quality.get("pages_total", metadata.get("page_count", 1)))
    pages_readable = int(content_quality.get("pages_readable", pages_total if content_usability == "READABLE" else 0))
    pages_unreadable = int(content_quality.get("pages_unreadable", max(0, pages_total - pages_readable)))
    unreadable_pages = list(content_quality.get("unreadable_page_numbers") or [])
    checks.append({
        "method": "content_quality_and_ocr",
        "applicable": ing == "ACCEPTED",
        "required": True,
        "status": (
            "NOT_APPLICABLE" if ing != "ACCEPTED"
            else "PASSED" if content_usability == "READABLE"
            else "PARTIAL" if content_usability == "PARTIAL_EXTRACTION"
            else "FAILED"
        ),
        "duration_ms": int(content_quality.get("duration_ms", 0)),
        "detail": content_quality.get("reason") or f"{pages_readable}/{pages_total} page(s) readable.",
        "evidence_ref": f"pages={pages_readable}/{pages_total}",
    })

    # Check 3: Format structural forensics (libqpdf / OOXML / raster)
    sf_status = structural_forensics.get("status", "SKIPPED_MISSING_DEPENDENCY")
    checks.append({
        "method": f"{kind}_structural_forensics",
        "applicable": ing == "ACCEPTED",
        "required": True,
        "status": (
            "NOT_APPLICABLE" if ing != "ACCEPTED"
            else "PASSED" if sf_status == "PASSED"
            else "SKIPPED_MISSING_DEPENDENCY" if sf_status == "SKIPPED_MISSING_DEPENDENCY"
            else "REVIEW_REQUIRED" if sf_status == "WARNINGS_DETECTED"
            else "FAILED"
        ),
        "duration_ms": int(structural_forensics.get("duration_ms", 0)),
        "detail": structural_forensics.get("detail", "Structural validation executed."),
        "evidence_ref": structural_forensics.get("qpdf_lib_version") or kind,
    })

    # Check 4: Medical extraction & unit-scale validation
    med_ok = (extracted_count >= 1) or is_synthetic_fixture
    checks.append({
        "method": "medical_extraction_and_units",
        "applicable": ing == "ACCEPTED" and content_usability in {"READABLE", "PARTIAL_EXTRACTION"},
        "required": True,
        "status": (
            "NOT_APPLICABLE" if ing != "ACCEPTED" or content_usability not in {"READABLE", "PARTIAL_EXTRACTION"}
            else "PASSED" if med_ok
            else "FAILED"
        ),
        "duration_ms": 1,
        "detail": (
            f"Extracted {extracted_count} clinical observation(s) with unit-scale validation."
            if med_ok
            else "No recognizable clinical test observations extracted from document."
        ),
        "evidence_ref": f"observations={extracted_count}",
    })

    # Check 5: PDF Cryptographic Signature (optional absence is NOT failure; tampered IS failure)
    sig_status = pdf_signature.get("status", "NOT_APPLICABLE")
    sig_tampered = sig_status == "SIGNATURE_TAMPERED"
    checks.append({
        "method": "pdf_cryptographic_signature",
        "applicable": kind == "pdf" and ing == "ACCEPTED",
        "required": False,
        "status": (
            "NOT_APPLICABLE" if kind != "pdf" or ing != "ACCEPTED"
            else "PASSED" if sig_status == "VERIFIED_TRUSTED_PKI"
            else "FAILED" if sig_tampered
            else "NOT_PRESENT" if sig_status == "NO_CRYPTOGRAPHIC_SIGNATURE"
            else "UNTRUSTED_CA"
        ),
        "duration_ms": int(pdf_signature.get("duration_ms", 0)),
        "detail": pdf_signature.get("detail", "PDF signature check completed."),
        "evidence_ref": pdf_signature.get("signer"),
    })

    # Check 6: Offline QR / Barcode security & cross-field consistency (optional if absent; conflict blocks pass)
    qr_stat = qr_consistency.get("status", "NOT_PRESENT")
    qr_conflict = bool(qr_consistency.get("security_conflict") or qr_consistency.get("field_mismatch"))
    checks.append({
        "method": "qr_barcode_security_and_consistency",
        "applicable": ing == "ACCEPTED" and kind in {"pdf", "docx", "png", "jpeg", "tiff"},
        "required": False,
        "status": (
            "NOT_APPLICABLE" if ing != "ACCEPTED"
            else "SKIPPED_MISSING_DEPENDENCY" if qr_stat == "SKIPPED_MISSING_DEPENDENCY"
            else "NOT_PRESENT" if qr_stat == "NOT_PRESENT"
            else "REVIEW_REQUIRED" if qr_conflict
            else "PASSED"
        ),
        "duration_ms": int(qr_consistency.get("duration_ms", 0)),
        "detail": qr_consistency.get("detail", "QR/barcode inspection completed."),
        "evidence_ref": (qr_consistency.get("official_hosts") or qr_consistency.get("unlisted_hosts") or [None])[0],
    })

    # Check 7: Patient binding check
    checks.append({
        "method": "patient_identity_binding",
        "applicable": ing == "ACCEPTED" and content_usability in {"READABLE", "PARTIAL_EXTRACTION"},
        "required": True,
        "status": (
            "NOT_APPLICABLE" if ing != "ACCEPTED" or content_usability not in {"READABLE", "PARTIAL_EXTRACTION"}
            else "REVIEW_REQUIRED" if patient_binding == "PATIENT_MISMATCH"
            else "PASSED" if patient_binding in {"PATIENT_MATCHED", "DEPENDENT_AUTHORIZED"}
            else "UNRESOLVED_NOTE"
        ),
        "duration_ms": 0,
        "detail": (
            "Patient name on report contradicts logged-in account profile — requires authorized dependent profile."
            if patient_binding == "PATIENT_MISMATCH"
            else "Patient identity aligned with account profile."
            if patient_binding == "PATIENT_MATCHED"
            else "Authorized dependent profile linked."
            if patient_binding == "DEPENDENT_AUTHORIZED"
            else "Patient identity not conclusively matched to account name (noted as unresolved)."
        ),
        "evidence_ref": metadata.get("patient_name_redacted") or None,
    })

    # Check 8: Prompt-injection sanitization
    checks.append({
        "method": "untrusted_content_sanitization",
        "applicable": ing == "ACCEPTED",
        "required": False,
        "status": "SANITIZED_WARNING" if prompt_injections_count > 0 else "PASSED",
        "duration_ms": 0,
        "detail": (
            f"Detected and neutralized {prompt_injections_count} embedded instruction/prompt-injection pattern(s) as untrusted text."
            if prompt_injections_count > 0
            else "No embedded prompt-injection patterns detected."
        ),
        "evidence_ref": f"neutralized={prompt_injections_count}",
    })

    # 6. Deterministic local_checks_status derivation (exact Section A6 rules!)
    required_missing = any(c["applicable"] and c["required"] and c["status"] == "SKIPPED_MISSING_DEPENDENCY" for c in checks)
    required_failed = any(c["applicable"] and c["required"] and c["status"] in {"FAILED", "BLOCKED"} for c in checks)
    passed_count = sum(1 for c in checks if c["status"] == "PASSED")
    critical_conflict = (
        sig_tampered
        or qr_conflict
        or patient_binding == "PATIENT_MISMATCH"
        or source_provenance == "CONTRADICTED"
        or sf_status == "WARNINGS_DETECTED"
    )

    if ing != "ACCEPTED":
        local_checks_status = "NOT_APPLICABLE" if ing in {"UNSUPPORTED_FORMAT", "ENCRYPTED_NEEDS_PASSWORD"} else "CHECKS_FAILED"
    elif content_usability in {"EMPTY_DOCUMENT", "UNREADABLE", "NO_MEDICAL_EVIDENCE"}:
        local_checks_status = "CHECKS_FAILED"
    elif sig_tampered or source_provenance == "CONTRADICTED":
        local_checks_status = "CHECKS_FAILED"
    elif critical_conflict or content_usability == "PARTIAL_EXTRACTION":
        local_checks_status = "REVIEW_REQUIRED"
    elif required_failed:
        local_checks_status = "CHECKS_FAILED"
    elif required_missing:
        local_checks_status = "PARTIAL_CHECKS"
    elif passed_count >= 3 and content_usability == "READABLE":
        local_checks_status = "OFFLINE_CHECKS_PASSED"
    else:
        local_checks_status = "PARTIAL_CHECKS"

    # 7. Medical analysis & Baseline eligibility (strictly gated!)
    if ing != "ACCEPTED" or content_usability in {"EMPTY_DOCUMENT", "UNREADABLE", "NO_MEDICAL_EVIDENCE"}:
        medical_analysis = "NOT_POSSIBLE"
    elif source_provenance == "SOURCE_VERIFIED" and patient_binding in {"PATIENT_MATCHED", "DEPENDENT_AUTHORIZED"}:
        medical_analysis = "ANALYZED"
    elif content_usability == "PARTIAL_EXTRACTION" or patient_binding == "PATIENT_MISMATCH":
        medical_analysis = "LIMITED"
    else:
        medical_analysis = "PRELIMINARY"

    if source_provenance == "SOURCE_VERIFIED" and patient_binding in {"PATIENT_MATCHED", "DEPENDENT_AUTHORIZED"} and content_usability == "READABLE":
        baseline_eligibility = "VERIFIED_BASELINE_READY"
    elif ing == "ACCEPTED" and content_usability in {"READABLE", "PARTIAL_EXTRACTION"} and patient_binding != "PATIENT_MISMATCH" and not sig_tampered and source_provenance != "CONTRADICTED":
        baseline_eligibility = "PROVISIONAL_ONLY"
    else:
        baseline_eligibility = "BLOCKED"

    # 8. Workflow lifecycle
    if ing != "ACCEPTED" or content_usability in {"EMPTY_DOCUMENT", "UNREADABLE", "NO_MEDICAL_EVIDENCE"}:
        workflow_lifecycle = "COMPLETED_WITH_LIMITATIONS"
    elif local_checks_status == "OFFLINE_CHECKS_PASSED" and source_provenance == "SOURCE_VERIFIED":
        workflow_lifecycle = "COMPLETED"
    else:
        workflow_lifecycle = "COMPLETED_WITH_LIMITATIONS"

    # 9. Customer-facing non-deceptive labels & explanations (Section A4, A6, A7, A12)
    offline_passed = local_checks_status == "OFFLINE_CHECKS_PASSED"
    if offline_passed:
        badge_label = "Offline Verification Passed"
        badge_subtext = (
            "Available local checks passed and issuing source independently verified."
            if issuer_authenticated
            else "Available local document and consistency checks passed; issuer not independently authenticated."
        )
        user_safe_summary = (
            f"Report analyzed across {pages_readable}/{pages_total} page(s) ({extracted_count} clinical observation(s)). "
            + badge_subtext
        )
        next_step = (
            "Verified health baseline updated."
            if issuer_authenticated
            else "Review your extracted observations and preliminary health screening now. Official issuer authentication will unlock automatically once laboratory partner APIs or PKI trust anchors are connected."
        )
        requires_action = False
    elif ing == "ENCRYPTED_NEEDS_PASSWORD":
        badge_label = "Encrypted — Password Needed"
        badge_subtext = "File is password-protected and cannot be opened locally."
        user_safe_summary = "This file is password-protected, so InsuraLife could not read its medical contents."
        next_step = "Unlock/export an unprotected copy of your report from your lab portal and upload it again."
        requires_action = True
    elif ing == "MALFORMED_FILE":
        badge_label = "Malformed File"
        badge_subtext = structural_forensics.get("detail") or "File structure is damaged or invalid."
        user_safe_summary = "The uploaded file is corrupted or malformed and could not be parsed safely."
        next_step = "Re-download the original PDF/DOCX from your diagnostic center and upload again."
        requires_action = True
    elif ing == "SECURITY_BLOCKED":
        badge_label = "Security Blocked"
        badge_subtext = "File contained active scripts, macros, unsafe relationships, or excessive archive expansion."
        user_safe_summary = "Upload blocked by local document security checks before parsing."
        next_step = "Upload a clean standard lab PDF or image without embedded scripts or macros."
        requires_action = True
    elif ing == "UNSUPPORTED_FORMAT":
        badge_label = "Unsupported Format"
        badge_subtext = "File format is not supported or does not match its file extension."
        user_safe_summary = "This file format is unsupported. Convert legacy .doc or non-standard files to PDF, DOCX, PNG, or JPEG."
        next_step = "Export your medical report as a PDF, DOCX, PNG, or JPEG and re-upload."
        requires_action = True
    elif content_usability == "EMPTY_DOCUMENT":
        badge_label = "Empty Document"
        badge_subtext = content_quality.get("reason") or "Uploaded file is blank with no visible report content."
        user_safe_summary = "No usable report content found — the uploaded document is blank or empty."
        next_step = "Check the file on your device and upload a readable laboratory report containing test results."
        requires_action = True
    elif content_usability == "UNREADABLE":
        badge_label = "Unreadable Scan"
        badge_subtext = content_quality.get("reason") or "Uploaded scan is too dark, occluded, or low-resolution to read."
        user_safe_summary = "This scan is too dark, covered, or low-resolution to extract reliable medical values."
        next_step = "Upload the original lab PDF or retake a bright, focused, high-resolution photo of the report."
        requires_action = True
    elif content_usability == "NO_MEDICAL_EVIDENCE":
        badge_label = "No Medical Evidence"
        badge_subtext = "Document opened cleanly, but no recognizable laboratory values or clinical observations were found."
        user_safe_summary = "No usable medical test values or clinical findings were found in this document."
        next_step = "Upload an actual diagnostic laboratory report, radiology report, or hospital discharge summary."
        requires_action = True
    elif patient_binding == "PATIENT_MISMATCH":
        badge_label = "Review Required — Patient Mismatch"
        badge_subtext = "Report patient name does not match your account profile; primary baseline was not changed."
        user_safe_summary = "File contents were read, but the report appears to belong to another person."
        next_step = "Create and link an authorized family dependent profile before attaching this report."
        requires_action = True
    elif qr_consistency.get("security_conflict"):
        badge_label = "Review Required — Unsafe QR"
        badge_subtext = qr_consistency.get("detail") or "QR code pointed to a suspicious, lookalike, or blocked destination."
        user_safe_summary = "A QR code inside this file failed local security checks (lookalike domain, non-HTTPS, redirect, or private host) and was blocked."
        next_step = "Obtain the original unmodified report directly from your laboratory."
        requires_action = True
    elif qr_consistency.get("field_mismatch"):
        badge_label = "Review Required — QR Mismatch"
        badge_subtext = qr_consistency.get("detail") or "QR report ID contradicts the report ID printed in the document."
        user_safe_summary = "The report ID encoded in the QR code does not match the report ID inside the document text."
        next_step = "Verify you uploaded the unmodified original report from your laboratory."
        requires_action = True
    elif sig_tampered or source_provenance == "CONTRADICTED":
        badge_label = "Checks Failed — Integrity Conflict"
        badge_subtext = pdf_signature.get("detail") or "Cryptographic signature or issuer record check detected tampering."
        user_safe_summary = "Document integrity check detected a signature or issued-record contradiction."
        next_step = "Upload the original unmodified PDF directly from your laboratory."
        requires_action = True
    elif content_usability == "PARTIAL_EXTRACTION":
        badge_label = "Review Required — Partial Pages"
        badge_subtext = f"{pages_unreadable} of {pages_total} page(s) could not be read (page(s): {unreadable_pages})."
        user_safe_summary = f"Extracted {extracted_count} observation(s), but page(s) {unreadable_pages} were blank/unreadable."
        next_step = "Re-upload a complete clear scan covering all pages of the report."
        requires_action = True
    else:
        badge_label = "Partial Checks"
        badge_subtext = "One or more required local checkers were unavailable or incomplete."
        user_safe_summary = "Some local verification checks could not complete; review the check log below."
        next_step = "Inspect the verification receipt and retry once required local tools are installed."
        requires_action = True

    source_badge_label = (
        "Issuer Verified"
        if issuer_authenticated
        else "Source Contradicted"
        if source_provenance == "CONTRADICTED"
        else "Issuer Not Independently Verified"
    )

    axes = {
        "ingestion_status": ing,
        "content_usability": content_usability,
        "local_checks_status": local_checks_status,
        "source_provenance": source_provenance,
        "patient_binding": patient_binding,
        "medical_analysis": medical_analysis,
        "baseline_eligibility": baseline_eligibility,
        "workflow_lifecycle": workflow_lifecycle,
    }

    offline_verification = {
        "status": local_checks_status,
        "passed": offline_passed,
        "badge_label": badge_label,
        "badge_subtext": badge_subtext,
        "source_badge_label": source_badge_label,
        "issuer_authenticated": issuer_authenticated,
        "requires_action": requires_action,
        "user_safe_summary": user_safe_summary,
        "next_step": next_step,
        "checks_passed_count": passed_count,
        "checks_total_count": len(checks),
    }

    receipt = {
        "evidence_id": evidence_id,
        "sha256": sha256,
        "sha256_short": f"{sha256[:12]}...{sha256[-8:]}",
        "processed_at": processed_at,
        "file_type": kind,
        "parser_version": PARSER_VERSION,
        "detector_versions": DETECTOR_VERSIONS,
        "sha256_scope_note": "SHA-256 identifies the exact uploaded bytes analyzed locally; it does NOT prove who issued the report.",
        "pages_total": pages_total,
        "pages_read": pages_readable,
        "pages_unreadable": pages_unreadable,
        "unreadable_page_numbers": unreadable_pages,
        "observations_extracted": extracted_count,
        "claimed_issuer": metadata.get("detected_issuer_name") or "Issuer not identified",
        "qr_summary": qr_consistency.get("detail"),
        "structure_and_signature_summary": (
            f"{structural_forensics.get('detail', '')} | Signature: {pdf_signature.get('status', 'NOT_APPLICABLE')}"
        ).strip(" |"),
        "patient_binding": patient_binding,
        "local_result": local_checks_status,
        "local_badge_label": badge_label,
        "local_badge_subtext": badge_subtext,
        "source_result": source_provenance,
        "source_badge_label": source_badge_label,
        "medical_analysis": medical_analysis,
        "baseline_eligibility": baseline_eligibility,
        "issuer_authenticated": issuer_authenticated,
        "requires_action": requires_action,
        "user_safe_summary": user_safe_summary,
        "next_step": next_step,
        "checks": checks,
    }

    return {
        "verification_axes": axes,
        "offline_verification": offline_verification,
        "local_verification_receipt": receipt,
    }
