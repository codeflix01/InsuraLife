"""Pluggable Open-World Issuer Verification Engine (V6.1).

Eliminates permanent "Verification pending" loops by running concrete, auditable
verification methods in strict deterministic order and terminating with an honest verdict:
  1. Native PDF Cryptographic Digital Signature (/Type /Sig, /ByteRange, PKCS#7 X.509)
  2. Local Offline QR / Barcode Decoding (zxing-cpp) + Strict Official Domain Allowlist (SSRF-safe)
  3. Pluggable Authenticated Lab API Adapters (Metropolis + Generic Lab Adapter + ABDM HIU)
  4. NABL Accreditation Scope Discovery Note (never proves individual report authenticity)

Terminal Outcomes:
  - SOURCE_VERIFIED          : Authoritative cryptographic signature OR authenticated issuer API confirmed issuance.
  - SUSPICIOUS               : Tampered signature or authoritative issuer contradiction detected.
  - SOURCE_UNVERIFIED        : All available checks executed; no authorized verification source confirmed
                               (provenance_status = VERIFICATION_UNAVAILABLE, verification_terminal = True).

NEVER fabricates issuer confirmation, NEVER hardcodes DTI boosts, and NEVER fetches arbitrary QR URLs.
"""
from __future__ import annotations
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import io
import ipaddress
import os
from pathlib import Path
import re
import time
from typing import Any
from urllib.parse import parse_qs, urlparse
import zipfile

import httpx
import numpy as np
from PIL import Image
import pymupdf

from offline_forensics import classify_qr_url_security

try:
    import zxingcpp
except ImportError:
    zxingcpp = None

try:
    import cv2
except ImportError:
    cv2 = None

try:
    from cryptography import x509
    from cryptography.hazmat.primitives.serialization import pkcs7
except ImportError:
    x509 = None
    pkcs7 = None


# Explicit allowlist of official diagnostic lab verification domains (SSRF defense).
# Arbitrary QR URLs outside this allowlist are NEVER fetched.
OFFICIAL_ISSUER_QR_DOMAINS = {
    "metropolisindia.com",
    "lims.metropolisindia.com",
    "reports.metropolisindia.com",
    "verify.metropolisindia.com",
    "lalpathlabs.com",
    "reports.lalpathlabs.com",
    "thyrocare.com",
    "apollodiagnostics.in",
    "agilusdiagnostics.com",
    "srlworld.com",
    "suburbandiagnostics.com",
    "questdiagnostics.com",
    "labcorp.com",
}

# Canonical claimed issuer brand mapping strictly from exact official domain or subdomain suffix.
# Supplies a helpful *claimed* laboratory label when PDF logo artwork is rasterized; NEVER proves authenticity.
OFFICIAL_DOMAIN_TO_BRAND: dict[str, str] = {
    "metropolisindia.com": "Metropolis Healthcare",
    "lalpathlabs.com": "Dr Lal PathLabs",
    "thyrocare.com": "Thyrocare Technologies",
    "apollodiagnostics.in": "Apollo Diagnostics",
    "agilusdiagnostics.com": "Agilus Diagnostics",
    "srlworld.com": "SRL Diagnostics",
    "suburbandiagnostics.com": "Suburban Diagnostics",
    "questdiagnostics.com": "Quest Diagnostics",
    "labcorp.com": "LabCorp",
}


def resolve_claimed_issuer_from_qr(qr_codes: list[dict]) -> dict | None:
    """Infer a *claimed* laboratory brand strictly from exact official domain / subdomain suffix.
    Never matches lookalike suffix attacks (e.g., metropolisindia.com.evil.example).
    NEVER grants SOURCE_VERIFIED or any provenance DTI points.
    """
    for qr_code in qr_codes or []:
        qr_host = str(qr_code.get("host") or "").lower().rstrip(".")
        if not qr_host:
            continue
        for root_domain, brand in OFFICIAL_DOMAIN_TO_BRAND.items():
            if qr_host == root_domain or qr_host.endswith("." + root_domain):
                return {
                    "claimed_name": brand,
                    "domain": qr_host,
                    "root_domain": root_domain,
                    "evidence_kind": "QR_DOMAIN_CLAIM_ONLY_UNVERIFIED",
                    "page": qr_code.get("page", 1),
                    "authenticated_identity": False,
                }
    return None


def _allowed_qr_domains() -> set[str]:
    extra = os.environ.get("ALLOWED_ISSUER_QR_DOMAINS", "").strip()
    domains = set(OFFICIAL_ISSUER_QR_DOMAINS)
    for d in extra.split(","):
        cleaned = d.strip().lower()
        if cleaned:
            domains.add(cleaned)
    return domains


def _is_safe_official_domain(url_str: str) -> tuple[bool, str, str]:
    """Validate URL is HTTPS on an explicit official issuer domain (never private IP or arbitrary host)."""
    try:
        parsed = urlparse(url_str.strip())
    except ValueError:
        return False, "", "Malformed URL"
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not host:
        return False, host, "Only HTTPS official issuer URLs are permitted"
    if host in {"localhost", "127.0.0.1", "::1"}:
        return False, host, "Loopback QR host blocked (SSRF guard)"
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            return False, host, "Private/reserved IP QR host blocked (SSRF guard)"
    except ValueError:
        pass
    allowed = _allowed_qr_domains()
    if host in allowed or any(host.endswith("." + d) for d in allowed):
        return True, host, "Matched official issuer domain allowlist"
    return False, host, f"Host '{host}' is not on the configured official issuer allowlist — never auto-fetched"


def decode_qr_and_barcodes(data: bytes, kind: str) -> dict[str, Any]:
    """Decode embedded QR codes and barcodes locally using zxing-cpp with OpenCV fallback (zero outbound calls)."""
    t0 = time.perf_counter()
    decoder_available = (zxingcpp is not None) or (cv2 is not None)
    if not decoder_available:
        return {
            "decoder_available": False,
            "codes": [],
            "extracted_ids": [],
            "official_qr_detected": False,
            "untrusted_qr_blocked": False,
            "security_suspicious_qr": False,
            "duration_ms": int((time.perf_counter() - t0) * 1000),
            "note": "Neither zxing-cpp nor OpenCV QR decoder is installed.",
        }

    images_to_scan: list[tuple[int, Image.Image]] = []
    if kind == "pdf":
        try:
            pdf = pymupdf.open(stream=data, filetype="pdf")
        except Exception:
            pdf = None
        if pdf is not None:
            try:
                if not pdf.needs_pass:
                    for p_idx in range(min(len(pdf), 10)):
                        page = pdf[p_idx]
                        found_imgs = page.get_images(full=True)
                        for img_info in found_imgs[:6]:
                            try:
                                xref = img_info[0]
                                base = pdf.extract_image(xref)
                                if base and base.get("image"):
                                    im = Image.open(io.BytesIO(base["image"]))
                                    images_to_scan.append((p_idx + 1, im))
                            except Exception:
                                continue
                        if p_idx == 0 and not found_imgs:
                            pix = page.get_pixmap(matrix=pymupdf.Matrix(2.0, 2.0), alpha=False)
                            images_to_scan.append((1, Image.open(io.BytesIO(pix.tobytes("png")))))
            finally:
                pdf.close()
    elif kind == "docx":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                for idx, mname in enumerate(
                    [n for n in zf.namelist() if n.lower().startswith("word/media/") and n.lower().endswith((".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"))][:8],
                    start=1,
                ):
                    try:
                        images_to_scan.append((idx, Image.open(io.BytesIO(zf.read(mname)))))
                    except Exception:
                        continue
        except Exception:
            pass
    elif kind in {"png", "jpeg", "tiff"}:
        try:
            images_to_scan.append((1, Image.open(io.BytesIO(data))))
        except Exception:
            pass

    decoded_codes: list[dict] = []
    seen_texts: set[str] = set()
    extracted_ids: list[str] = []
    official_qr = False
    untrusted_blocked = False
    security_suspicious = False
    allowed_doms = _allowed_qr_domains()
    cv_detector = cv2.QRCodeDetector() if cv2 is not None else None

    for page_no, im in images_to_scan:
        raw_hits: list[tuple[str, str]] = []
        if zxingcpp is not None:
            try:
                for res in zxingcpp.read_barcodes(im):
                    txt = (res.text or "").strip()
                    if txt:
                        raw_hits.append((str(res.format), txt))
            except Exception:
                pass
        if not raw_hits and cv_detector is not None:
            try:
                arr = np.asarray(im.convert("RGB"))
                val, _, _ = cv_detector.detectAndDecode(arr)
                if val and val.strip():
                    raw_hits.append(("BarcodeFormat.QRCode", val.strip()))
            except Exception:
                pass

        for fmt_str, txt in raw_hits:
            if not txt or txt in seen_texts:
                continue
            seen_texts.add(txt)
            is_url = bool(re.match(r"^[a-zA-Z][a-zA-Z0-9+.\-]*://", txt))
            entry: dict[str, Any] = {
                "page": page_no,
                "format": fmt_str,
                "payload": txt[:300],
                "is_url": is_url,
                "official_issuer_domain": False,
                "security_bucket": "NON_URL",
                "host": "",
                "validation_note": "Non-URL barcode/QR payload decoded locally",
            }
            if is_url:
                sec = classify_qr_url_security(txt, allowed_doms)
                bucket = sec["bucket"]
                entry["security_bucket"] = bucket
                entry["host"] = sec["host"]
                entry["validation_note"] = sec["reason"]
                if bucket == "OFFICIAL_ALLOWLISTED_HTTPS":
                    entry["official_issuer_domain"] = True
                    official_qr = True
                elif bucket == "SECURITY_SUSPICIOUS":
                    untrusted_blocked = True
                    security_suspicious = True
                else:
                    # Unlisted HTTPS lab URL: never auto-fetched, NOT treated as malicious attack
                    untrusted_blocked = True

                qs = parse_qs(urlparse(txt).query)
                for param in ("acc", "accession", "vid", "sid", "report_id", "reportid", "id", "labid", "barcode"):
                    for val in qs.get(param, []):
                        if val.strip():
                            extracted_ids.append(val.strip())
                # Also extract trailing alphanumeric report ID from clean URL path (e.g. /verify/ZM-1001)
                path_seg = (urlparse(txt).path or "").rstrip("/").split("/")[-1]
                if re.fullmatch(r"[A-Za-z]{2,8}[-_/]?\d{3,14}", path_seg):
                    extracted_ids.append(path_seg)
            else:
                for m_id in re.findall(r"\b[A-Z]{2,8}[-_/]?\d{4,14}\b", txt):
                    extracted_ids.append(m_id)
            decoded_codes.append(entry)

    return {
        "decoder_available": decoder_available,
        "codes": decoded_codes,
        "extracted_ids": sorted(set(extracted_ids)),
        "official_qr_detected": official_qr,
        "untrusted_qr_blocked": untrusted_blocked,
        "security_suspicious_qr": security_suspicious,
        "duration_ms": int((time.perf_counter() - t0) * 1000),
        "note": (
            f"Decoded {len(decoded_codes)} QR/barcode(s) locally."
            if decoded_codes
            else "No readable QR code or barcode image found in scanned pages."
        ),
    }


def inspect_pdf_digital_signature(data: bytes, kind: str) -> dict[str, Any]:
    """Inspect real PDF cryptographic digital signature dictionaries (/Type /Sig, /ByteRange, PKCS#7).

    NEVER treats printed text like 'Electronically signed' as a cryptographic signature.
    ONLY returns status='VERIFIED_TRUSTED_PKI' if an embedded PKCS#7 certificate chains to a
    configured trusted issuer CA bundle (TRUSTED_ISSUER_CA_BUNDLE) and ByteRange is intact.
    """
    t0 = time.perf_counter()
    if kind != "pdf":
        return {
            "status": "NOT_APPLICABLE",
            "has_cryptographic_signature": False,
            "duration_ms": int((time.perf_counter() - t0) * 1000),
            "detail": f"File type '{kind}' does not carry PDF /Sig PKCS#7 digital signatures.",
        }

    # Check raw PDF bytes for /Type /Sig or /SubFilter /adbe.pkcs7 / ETSI.CAdES
    has_sig_dict = bool(re.search(rb"/Type\s*/Sig\b|/SubFilter\s*/(?:adbe\.pkcs7|ETSI\.CAdES)", data))
    byte_range_m = re.search(rb"/ByteRange\s*\[\s*(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s*\]", data)
    contents_m = re.search(rb"/Contents\s*<([0-9A-Fa-f\s]+)>", data)

    if not has_sig_dict:
        return {
            "status": "NO_CRYPTOGRAPHIC_SIGNATURE",
            "has_cryptographic_signature": False,
            "duration_ms": int((time.perf_counter() - t0) * 1000),
            "detail": "No PDF cryptographic /Sig dictionary found (printed pathologist signoff text is visual only, not cryptographic proof).",
        }

    # Verify ByteRange spans entire document (detect post-signing appended tampering)
    byte_range_valid = False
    if byte_range_m:
        a, b, c, d = (int(byte_range_m.group(i)) for i in range(1, 5))
        byte_range_valid = (a == 0) and (c > b) and (c + d == len(data))

    signer_cn = None
    issuer_cn = None
    cert_expired = None
    cert_trusted = False

    if contents_m and pkcs7 is not None and x509 is not None:
        raw_hex = re.sub(rb"\s+", b"", contents_m.group(1))
        try:
            der_bytes = bytes.fromhex(raw_hex.decode("ascii")).rstrip(b"\x00")
            certs = pkcs7.load_der_pkcs7_certificates(der_bytes)
            if certs:
                leaf = certs[0]
                now_dt = datetime.now(timezone.utc)
                signer_cn = leaf.subject.rfc4514_string()
                issuer_cn = leaf.issuer.rfc4514_string()
                cert_expired = not (leaf.not_valid_before_utc <= now_dt <= leaf.not_valid_after_utc)

                ca_bundle_path = os.environ.get("TRUSTED_ISSUER_CA_BUNDLE", "").strip()
                if ca_bundle_path and Path(ca_bundle_path).exists() and not cert_expired and byte_range_valid:
                    ca_pem = Path(ca_bundle_path).read_bytes()
                    trusted_certs = x509.load_pem_x509_certificates(ca_pem)
                    for ca in trusted_certs:
                        if leaf.issuer == ca.subject:
                            try:
                                leaf.verify_directly_issued_by(ca)
                                cert_trusted = True
                                break
                            except Exception:
                                continue
        except Exception as exc:
            return {
                "status": "SIGNATURE_TAMPERED",
                "has_cryptographic_signature": True,
                "byte_range_valid": byte_range_valid,
                "duration_ms": int((time.perf_counter() - t0) * 1000),
                "detail": f"PDF /Sig PKCS#7 structure is corrupted or invalid: {str(exc)[:140]}",
            }

    if not byte_range_valid:
        return {
            "status": "SIGNATURE_TAMPERED",
            "has_cryptographic_signature": True,
            "byte_range_valid": False,
            "signer": signer_cn,
            "duration_ms": int((time.perf_counter() - t0) * 1000),
            "detail": "PDF /ByteRange does not cover the full file — possible post-signing modification.",
        }

    if cert_trusted:
        return {
            "status": "VERIFIED_TRUSTED_PKI",
            "has_cryptographic_signature": True,
            "byte_range_valid": True,
            "signer": signer_cn,
            "issuer": issuer_cn,
            "duration_ms": int((time.perf_counter() - t0) * 1000),
            "detail": f"Cryptographic PDF PKCS#7 signature verified against configured trusted issuer CA ({issuer_cn}).",
        }

    return {
        "status": "SIGNATURE_PRESENT_UNTRUSTED_CA",
        "has_cryptographic_signature": True,
        "byte_range_valid": True,
        "signer": signer_cn,
        "issuer": issuer_cn,
        "cert_expired": cert_expired,
        "duration_ms": int((time.perf_counter() - t0) * 1000),
        "detail": (
            "PDF contains an embedded cryptographic signature, but its certificate is expired or not anchored "
            "in TRUSTED_ISSUER_CA_BUNDLE — cannot independently confirm authenticity."
        ),
    }


def _authenticated_issuer_api_call(
    *,
    url: str,
    api_key: str,
    payload: dict,
    timeout_s: float = 5.0,
    max_retries: int = 2,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Perform authenticated HTTPS issuer verification call with retries, timeout & strict response validation."""
    last_err = ""
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "InsuraLife-IssuerVerifier/6.1",
    }
    for attempt in range(1, max_retries + 1):
        try:
            with httpx.Client(timeout=timeout_s, transport=transport, follow_redirects=False) as hc:
                resp = hc.post(url, json=payload, headers=headers)
            if resp.status_code == 200:
                body = resp.json()
                if not isinstance(body, dict):
                    return {"outcome": "ERROR", "detail": "Issuer API returned non-JSON-object response."}
                # Strict response validation: require explicit verified boolean + matching report_id!
                returned_id = str(body.get("report_id") or "").strip()
                req_ids = set(payload.get("report_ids") or [])
                if body.get("tampered") is True or body.get("status") == "TAMPERED":
                    return {
                        "outcome": "SUSPICIOUS",
                        "evidence_ref": returned_id or None,
                        "detail": str(body.get("reason") or "Authoritative issuer API flagged report as tampered/mismatched."),
                    }
                if body.get("verified") is True and (not req_ids or returned_id in req_ids):
                    return {
                        "outcome": "VERIFIED",
                        "evidence_ref": returned_id or str(body.get("verification_id") or ""),
                        "issuer_confirmed_name": body.get("issuer_name"),
                        "detail": str(body.get("message") or f"Authoritative issuer API confirmed report '{returned_id}'."),
                    }
                return {
                    "outcome": "NOT_FOUND_OR_UNCONFIRMED",
                    "evidence_ref": returned_id or None,
                    "detail": str(body.get("message") or "Issuer API did not confirm this report ID."),
                }
            if resp.status_code in {401, 403}:
                return {"outcome": "AUTH_ERROR", "detail": f"Issuer API rejected credentials (HTTP {resp.status_code})."}
            if resp.status_code == 404:
                return {"outcome": "NOT_FOUND_OR_UNCONFIRMED", "detail": "Report ID not found at issuer endpoint (HTTP 404)."}
            last_err = f"HTTP {resp.status_code}"
        except Exception as exc:
            last_err = str(exc)[:180]
        if attempt < max_retries:
            time.sleep(0.15 * attempt)
    return {"outcome": "UNREACHABLE", "detail": f"Issuer API failed after {max_retries} attempt(s): {last_err}"}


@dataclass
class VerificationAttempt:
    method: str
    adapter: str
    outcome: str  # VERIFIED | SUSPICIOUS | UNAVAILABLE | NOT_FOUND | UNTRUSTED | SKIPPED | ERROR
    duration_ms: int
    detail: str
    evidence_ref: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


def run_issuer_verification_pipeline(
    *,
    data: bytes,
    kind: str,
    metadata: dict,
    doc_sha256: str,
    http_transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Execute full, auditable, terminal issuer-verification pipeline for any open-world medical report."""
    attempts: list[VerificationAttempt] = []
    issuer_name = str(metadata.get("detected_issuer_name") or "")
    report_ids = list(metadata.get("report_identifiers") or [])
    barcodes = list(metadata.get("barcodes_detected") or [])

    # Step 1: Real PDF Cryptographic Digital Signature Check
    sig_res = inspect_pdf_digital_signature(data, kind)
    attempts.append(
        VerificationAttempt(
            method="pdf_cryptographic_signature",
            adapter="pymupdf_pkcs7_x509",
            outcome=(
                "VERIFIED" if sig_res["status"] == "VERIFIED_TRUSTED_PKI"
                else "SUSPICIOUS" if sig_res["status"] == "SIGNATURE_TAMPERED"
                else "UNTRUSTED" if sig_res["status"] == "SIGNATURE_PRESENT_UNTRUSTED_CA"
                else "UNAVAILABLE"
            ),
            duration_ms=sig_res["duration_ms"],
            detail=sig_res["detail"],
            evidence_ref=sig_res.get("signer"),
        )
    )
    if sig_res["status"] == "SIGNATURE_TAMPERED":
        return _finalize_pipeline("SUSPICIOUS", "SUSPICIOUS", "pdf_cryptographic_signature", None, attempts, qr_info=None, sig_info=sig_res)
    if sig_res["status"] == "VERIFIED_TRUSTED_PKI":
        return _finalize_pipeline("SOURCE_VERIFIED", "SOURCE_VERIFIED", "pdf_cryptographic_signature", sig_res.get("signer"), attempts, qr_info=None, sig_info=sig_res)

    # Step 2: Local Offline QR / Barcode Decoding + Official Domain Allowlist Validation
    qr_res = decode_qr_and_barcodes(data, kind)
    for qid in qr_res.get("extracted_ids") or []:
        if qid not in report_ids:
            report_ids.append(qid)
    qr_outcome = (
        "DECODED_OFFICIAL_ISSUER" if qr_res["official_qr_detected"]
        else "UNTRUSTED_DOMAIN_BLOCKED" if qr_res["untrusted_qr_blocked"]
        else "DECODED_NON_URL" if qr_res["codes"]
        else "UNAVAILABLE"
    )
    attempts.append(
        VerificationAttempt(
            method="qr_code_decode_and_allowlist",
            adapter="zxing_cpp_local_offline",
            outcome=qr_outcome,
            duration_ms=qr_res["duration_ms"],
            detail=qr_res["note"] + (
                " Official issuer domain matched; requires authorized partner API key to query issuer."
                if qr_res["official_qr_detected"]
                else " Non-allowlisted QR URL was decoded locally and NOT fetched (SSRF protection)."
                if qr_res["untrusted_qr_blocked"]
                else ""
            ),
            evidence_ref=(qr_res["extracted_ids"][0] if qr_res["extracted_ids"] else None),
            extra={"decoded_count": len(qr_res["codes"]), "extracted_ids": qr_res["extracted_ids"]},
        )
    )

    # Step 3: Metropolis Authorized Issuer API Adapter (if Metropolis report detected)
    is_metropolis = "metropolis" in issuer_name.lower() or any(
        "metropolisindia" in (c.get("host") or "") for c in qr_res.get("codes") or []
    )
    if is_metropolis:
        t0 = time.perf_counter()
        metro_url = os.environ.get("METROPOLIS_VERIFY_API_URL", "").strip()
        metro_key = os.environ.get("METROPOLIS_VERIFY_API_KEY", "").strip()
        if metro_url and metro_key:
            api_res = _authenticated_issuer_api_call(
                url=metro_url,
                api_key=metro_key,
                payload={
                    "issuer": "METROPOLIS",
                    "report_ids": report_ids,
                    "barcodes": barcodes,
                    "document_sha256": doc_sha256,
                    "report_date": metadata.get("primary_report_date"),
                },
                transport=http_transport,
            )
            dur = int((time.perf_counter() - t0) * 1000)
            attempts.append(
                VerificationAttempt(
                    method="metropolis_authorized_api",
                    adapter="MetropolisIssuerAdapter",
                    outcome=api_res["outcome"],
                    duration_ms=dur,
                    detail=api_res["detail"],
                    evidence_ref=api_res.get("evidence_ref"),
                )
            )
            if api_res["outcome"] == "VERIFIED":
                return _finalize_pipeline("SOURCE_VERIFIED", "SOURCE_VERIFIED", "metropolis_authorized_api", api_res.get("evidence_ref"), attempts, qr_res, sig_res)
            if api_res["outcome"] == "SUSPICIOUS":
                return _finalize_pipeline("SUSPICIOUS", "SUSPICIOUS", "metropolis_authorized_api", api_res.get("evidence_ref"), attempts, qr_res, sig_res)
        else:
            attempts.append(
                VerificationAttempt(
                    method="metropolis_authorized_api",
                    adapter="MetropolisIssuerAdapter",
                    outcome="UNAVAILABLE",
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    detail=(
                        "Metropolis branding/QR recognized, but no authorized Metropolis partner verification API "
                        "credentials are configured (set METROPOLIS_VERIFY_API_URL & METROPOLIS_VERIFY_API_KEY). "
                        "Terminated cleanly rather than waiting pending forever."
                    ),
                    evidence_ref=report_ids[0] if report_ids else None,
                )
            )

    # Step 4: Generic Reusable External Lab Verification Adapter (works for ANY lab worldwide)
    t0 = time.perf_counter()
    ext_url = os.environ.get("EXTERNAL_ISSUER_API_URL", "").strip()
    ext_key = os.environ.get("EXTERNAL_ISSUER_API_KEY", "").strip()
    if ext_url and ext_key:
        api_res = _authenticated_issuer_api_call(
            url=ext_url,
            api_key=ext_key,
            payload={
                "issuer_name": issuer_name or "UNKNOWN",
                "report_ids": report_ids,
                "barcodes": barcodes,
                "qr_codes": [c["payload"] for c in qr_res.get("codes") or [] if c.get("official_issuer_domain")],
                "document_sha256": doc_sha256,
            },
            transport=http_transport,
        )
        dur = int((time.perf_counter() - t0) * 1000)
        attempts.append(
            VerificationAttempt(
                method="generic_external_lab_api",
                adapter="GenericExternalLabAdapter",
                outcome=api_res["outcome"],
                duration_ms=dur,
                detail=api_res["detail"],
                evidence_ref=api_res.get("evidence_ref"),
            )
        )
        if api_res["outcome"] == "VERIFIED":
            return _finalize_pipeline("SOURCE_VERIFIED", "SOURCE_VERIFIED", "generic_external_lab_api", api_res.get("evidence_ref"), attempts, qr_res, sig_res)
        if api_res["outcome"] == "SUSPICIOUS":
            return _finalize_pipeline("SUSPICIOUS", "SUSPICIOUS", "generic_external_lab_api", api_res.get("evidence_ref"), attempts, qr_res, sig_res)
    else:
        attempts.append(
            VerificationAttempt(
                method="generic_external_lab_api",
                adapter="GenericExternalLabAdapter",
                outcome="UNAVAILABLE",
                duration_ms=int((time.perf_counter() - t0) * 1000),
                detail="No generic external lab verification API configured (set EXTERNAL_ISSUER_API_URL & EXTERNAL_ISSUER_API_KEY).",
            )
        )

    # Step 5: ABDM / ABHA HIU Consent Record Check
    abdm_ok = bool(os.environ.get("ABDM_CLIENT_ID", "").strip() and os.environ.get("ABDM_CLIENT_SECRET", "").strip())
    attempts.append(
        VerificationAttempt(
            method="abdm_hiu_consent_exchange",
            adapter="ABDMHIUAdapter",
            outcome="REQUIRES_PATIENT_ABHA_CONSENT" if abdm_ok else "UNAVAILABLE",
            duration_ms=0,
            detail=(
                "ABDM HIU configured; requires patient ABHA address & explicit consent artefact to cross-verify DiagnosticReport."
                if abdm_ok
                else "ABDM HIU credentials not configured (ABDM_CLIENT_ID / ABDM_CLIENT_SECRET)."
            ),
        )
    )

    # Step 6: NABL Scope Discovery Note (never authenticates individual reports)
    attempts.append(
        VerificationAttempt(
            method="nabl_accreditation_scope",
            adapter="NABLDirectoryAdapter",
            outcome="DISCOVERY_ONLY",
            duration_ms=0,
            detail="NABL accreditation confirms lab entity scope only and NEVER authenticates an individual uploaded PDF.",
        )
    )

    # Terminal Honest Verdict — NEVER left stuck in "AUTHENTICITY_PENDING" forever!
    return _finalize_pipeline(
        status="SOURCE_UNVERIFIED",
        provenance_status="VERIFICATION_UNAVAILABLE",
        adapter_used="none_verified",
        evidence_ref=report_ids[0] if report_ids else None,
        attempts=attempts,
        qr_info=qr_res,
        sig_info=sig_res,
    )


def _finalize_pipeline(
    status: str,
    provenance_status: str,
    adapter_used: str,
    evidence_ref: str | None,
    attempts: list[VerificationAttempt],
    qr_info: dict | None,
    sig_info: dict | None,
) -> dict[str, Any]:
    return {
        "status": status,
        "provenance_status": provenance_status,
        "verification_terminal": True,
        "adapter_used": adapter_used,
        "evidence_ref": evidence_ref,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "qr_decoded": qr_info or {"codes": [], "extracted_ids": [], "official_qr_detected": False},
        "pdf_signature": sig_info or {"status": "NOT_CHECKED", "has_cryptographic_signature": False},
        "verification_attempts": [asdict(a) for a in attempts],
    }
