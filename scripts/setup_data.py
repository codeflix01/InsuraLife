"""Reproducible Dataset License & SHA-256 Verification / Public Setup CLI (InsuraLife V8).

Usage:
    python scripts/setup_data.py --verify-licenses --verify-hashes
    python scripts/setup_data.py --verify-licenses --download-public --verify-hashes
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = ROOT / "datasets" / "manifest.yaml"

APPROVED_PUBLIC_LICENSES = {
    "CC BY 4.0",
    "CDLA-Permissive-1.0",
    "MIT",
    "Apache-2.0",
    "Project-Internal-Deidentified-Synthetic",
    "PhysioNet-Credentialed-Health-Data-License",
}


def _parse_manifest_yaml(text: str) -> list[dict]:
    """Dependency-free parser for datasets/manifest.yaml entries."""
    try:
        import yaml  # type: ignore

        data = yaml.safe_load(text)
        return list(data.get("datasets") or [])
    except ImportError:
        pass

    entries: list[dict] = []
    current: dict | None = None
    for raw_line in text.splitlines():
        line = raw_line.rstrip()
        if not line or line.lstrip().startswith("#"):
            continue
        if re.match(r"^\s*-\s+id:\s*", line):
            if current:
                entries.append(current)
            current = {"id": line.split(":", 1)[1].strip().strip('"')}
            continue
        if current is not None and ":" in line:
            k, v = line.strip().split(":", 1)
            v = v.strip().strip('"')
            if v.lower() == "true":
                current[k] = True
            elif v.lower() == "false":
                current[k] = False
            else:
                current[k] = v
    if current:
        entries.append(current)
    return entries


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description="InsuraLife V8 Dataset Manifest Verifier & Downloader")
    parser.add_argument("--verify-licenses", action="store_true", help="Check all dataset licenses against approved list")
    parser.add_argument("--download-public", action="store_true", help="Download missing non-gated public files from official URLs")
    parser.add_argument("--verify-hashes", action="store_true", help="Verify SHA-256 checksums of local dataset files")
    parser.add_argument("--skip-gated", action="store_true", default=True, help="Skip gated/credentialed datasets (default: True)")
    args = parser.parse_args()

    if not MANIFEST_PATH.exists():
        print(f"ERROR: Manifest not found at {MANIFEST_PATH}", file=sys.stderr)
        return 1

    datasets = _parse_manifest_yaml(MANIFEST_PATH.read_text(encoding="utf-8"))
    report = {"manifest": str(MANIFEST_PATH), "checked": [], "errors": []}

    for ds in datasets:
        ds_id = ds.get("id", "unknown")
        gated = bool(ds.get("gated", False))
        lic = str(ds.get("license", ""))
        entry_res = {"id": ds_id, "gated": gated, "license": lic, "status": "OK"}

        if args.verify_licenses and lic not in APPROVED_PUBLIC_LICENSES:
            msg = f"Unapproved license '{lic}' for dataset {ds_id}"
            report["errors"].append(msg)
            entry_res["status"] = "LICENSE_ERROR"

        if gated and args.skip_gated:
            entry_res["status"] = "SKIPPED_GATED"
            report["checked"].append(entry_res)
            continue

        local_rel = str(ds.get("local_path", ""))
        local_path = ROOT / local_rel
        expected_hash = str(ds.get("sha256", ""))
        url = str(ds.get("official_url", ""))

        if args.download_public and not local_path.exists() and url.startswith("https://"):
            local_path.parent.mkdir(parents=True, exist_ok=True)
            urllib.request.urlretrieve(url, local_path)
            entry_res["downloaded"] = True

        if args.verify_hashes and expected_hash and len(expected_hash) == 64:
            if not local_path.exists():
                report["errors"].append(f"Missing local file for {ds_id}: {local_rel}")
                entry_res["status"] = "MISSING_FILE"
            else:
                actual = sha256_file(local_path)
                entry_res["sha256_matched"] = (actual == expected_hash)
                if actual != expected_hash:
                    report["errors"].append(f"SHA-256 mismatch for {ds_id}: expected {expected_hash}, got {actual}")
                    entry_res["status"] = "HASH_MISMATCH"

        report["checked"].append(entry_res)

    print(json.dumps(report, indent=2))
    return 1 if report["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
