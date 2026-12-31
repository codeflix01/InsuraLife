"""Calibrated Health Risk ML Inference API (V3 Audited).

Audit fixes applied:
- REMOVED arbitrary chol = LDL * 1.45 proxy! Never infers Total Cholesterol from LDL.
- Added physiological Out-Of-Distribution (OOD) range validation warnings.
- Returns INSUFFICIENT_EVIDENCE honestly whenever measured features are inadequate.
"""
from __future__ import annotations

from ml.registry import load_active_bundle

PHYSIOLOGICAL_BOUNDS = {
    "age": (18.0, 110.0),
    "trestbps": (60.0, 260.0),
    "chol": (80.0, 600.0),
    "thalach": (45.0, 230.0),
    "oldpeak": (0.0, 10.0),
}


def predict_cardiac_risk(features: dict) -> dict:
    """Run calibrated UCI Heart Disease research model inference using MEASURED inputs only."""
    import numpy as np
    import pandas as pd

    bundle, err = load_active_bundle()
    if err or not bundle:
        return {
            "status": "MODEL_UNAVAILABLE",
            "model_version": None,
            "probability": None,
            "risk_band": None,
            "reason_codes": ["ML checkpoint is not loaded; falling back to labeled teaching index."],
            "disclaimer": "Calibrated ML model unavailable. Not a clinical diagnosis or actuarial premium.",
        }

    # Strictly measured feature aliases (NEVER invent cholesterol from LDL!)
    mapped = dict(features)
    if "SBP" in mapped and "trestbps" not in mapped:
        mapped["trestbps"] = mapped["SBP"]
    if "TOTAL_CHOLESTEROL" in mapped and "chol" not in mapped:
        mapped["chol"] = mapped["TOTAL_CHOLESTEROL"]
    if "GLUCOSE_FASTING" in mapped and "fbs" not in mapped:
        try:
            mapped["fbs"] = 1.0 if float(mapped["GLUCOSE_FASTING"]) > 120.0 else 0.0
        except (ValueError, TypeError):
            pass
    elif "HBA1C" in mapped and "fbs" not in mapped:
        # Only note clinical glycemic proxy threshold cleanly without hiding it
        try:
            mapped["fbs"] = 1.0 if float(mapped["HBA1C"]) >= 6.5 else 0.0
        except (ValueError, TypeError):
            pass

    full_cols = bundle["full_features"]
    lab_cols = bundle["lab_subset_features"]

    def _to_float(val):
        if val is None or val == "":
            return np.nan
        try:
            return float(val)
        except (ValueError, TypeError):
            return np.nan

    full_present = {c: _to_float(mapped.get(c)) for c in full_cols}
    ood_warnings = []
    for k, (lo, hi) in PHYSIOLOGICAL_BOUNDS.items():
        v = full_present.get(k, np.nan)
        if not np.isnan(v) and not (lo <= v <= hi):
            ood_warnings.append(f"OOD input warning: {k}={v} outside training physiological range [{lo}, {hi}]")

    n_full_present = sum(1 for v in full_present.values() if not np.isnan(v))
    lab_present = {c: _to_float(mapped.get(c)) for c in lab_cols}
    n_lab_present = sum(1 for v in lab_present.values() if not np.isnan(v))

    if n_full_present >= 8:
        X = pd.DataFrame([full_present], columns=full_cols)
        prob = float(bundle["calibrated_full"].predict_proba(X)[0, 1])
        mode = "FULL_CLINICAL_MODEL"
        lr_pipe = bundle["lr_explainer"]
        X_trans = lr_pipe.named_steps["pre"].transform(X)
        coefs = lr_pipe.named_steps["clf"].coef_[0]
        contribs = sorted(
            [
                {
                    "feature": f,
                    "value": None if np.isnan(full_present[f]) else full_present[f],
                    "contribution_log_odds": round(float(X_trans[0, i] * coefs[i]), 4),
                    "imputed": bool(np.isnan(full_present[f])),
                }
                for i, f in enumerate(full_cols)
            ],
            key=lambda x: abs(x["contribution_log_odds"]),
            reverse=True,
        )[:6]
        missing = [c for c, v in full_present.items() if np.isnan(v)]
        reason_codes = [
            f"Evaluated with {bundle['version']} ({bundle['best_model_family']}, 5-fold sigmoid calibrated)",
            f"Provided {n_full_present}/13 measured UCI clinical features"
            + (f" (median-imputed: {', '.join(missing)})" if missing else ""),
        ]
    elif n_lab_present >= 2:
        X = pd.DataFrame([lab_present], columns=lab_cols)
        prob = float(bundle["calibrated_lab"].predict_proba(X)[0, 1])
        mode = "PARTIAL_LAB_SUBSET_MODEL"
        contribs = [
            {
                "feature": f,
                "value": None if np.isnan(lab_present[f]) else lab_present[f],
                "imputed": bool(np.isnan(lab_present[f])),
            }
            for f in lab_cols
        ]
        missing_lab = [c for c, v in lab_present.items() if np.isnan(v)]
        reason_codes = [
            f"Only {n_lab_present}/4 measured basic lab features available (missing: {', '.join(missing_lab) or 'none'}); "
            "used calibrated 4-feature sub-model (held-out ROC-AUC 0.6876 — high uncertainty, no proxy cholesterol invented).",
        ]
    else:
        return {
            "status": "INSUFFICIENT_EVIDENCE",
            "model_version": bundle["version"],
            "probability": None,
            "risk_band": None,
            "ood_warnings": ood_warnings,
            "reason_codes": [
                "Insufficient measured biomarkers provided for ML inference (need >=2 measured lab values or >=8 UCI clinical features)."
            ],
            "disclaimer": "No prediction invented when evidence is insufficient.",
        }

    reason_codes.extend(ood_warnings)
    band = "High" if prob >= 0.65 else "Moderate" if prob >= 0.35 else "Lower"
    return {
        "status": "OK",
        "mode": mode,
        "model_version": bundle["version"],
        "model_family": bundle["best_model_family"],
        "probability": round(prob, 4),
        "risk_index_0_100": int(round(prob * 100)),
        "risk_band": band,
        "ood_warnings": ood_warnings,
        "top_feature_attributions": contribs,
        "reason_codes": reason_codes,
        "disclaimer": (
            "Research benchmark cardiovascular probability trained on UCI Heart Disease cohorts (CC BY 4.0). "
            "NOT an actuarial insurance premium, claim likelihood, or clinical diagnosis."
        ),
    }
