"""Reproducible Health Risk ML Training, Evaluation, Calibration & Model Card Pipeline.

Dataset: UCI Heart Disease (Cleveland, Hungarian, Switzerland, VA Long Beach — 920 records)
Source: https://archive.ics.uci.edu/ml/machine-learning-databases/heart-disease/
License: Creative Commons Attribution 4.0 International (CC BY 4.0)
Authors: Andras Janosi, William Steinbrunn, Matthias Pfisterer, Robert Detrano.

HONESTY BOUNDARY:
This is a real, evaluated, calibrated ML research model predicting angiographic coronary artery
disease presence in historical clinical cohorts. It is NOT an actuarially valid insurance premium,
claim probability, or standalone clinical diagnosis. No on-the-fly retraining on customer uploads.
"""
from __future__ import annotations
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.calibration import CalibratedClassifierCV
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.model_selection import StratifiedKFold, train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

ML_DIR = Path(__file__).resolve().parent
DATA_DIR = ML_DIR / "data"
ARTIFACTS_DIR = ML_DIR / "artifacts"
ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)

COLUMNS = [
    "age",
    "sex",
    "cp",
    "trestbps",
    "chol",
    "fbs",
    "restecg",
    "thalach",
    "exang",
    "oldpeak",
    "slope",
    "ca",
    "thal",
    "num",
]
FULL_FEATURES = COLUMNS[:-1]
LAB_SUBSET_FEATURES = ["age", "trestbps", "chol", "fbs"]

COHORT_FILES = [
    ("cleveland", "processed.cleveland.data"),
    ("hungarian", "processed.hungarian.data"),
    ("switzerland", "processed.switzerland.data"),
    ("va_long_beach", "processed.va.data"),
]


def expected_calibration_error(y_true: np.ndarray, y_prob: np.ndarray, n_bins: int = 10) -> float:
    bins = np.linspace(0.0, 1.0, n_bins + 1)
    ece = 0.0
    for i in range(n_bins):
        mask = (y_prob >= bins[i]) & (y_prob < bins[i + 1] if i < n_bins - 1 else y_prob <= bins[i + 1])
        if np.any(mask):
            ece += (np.sum(mask) / len(y_true)) * abs(float(np.mean(y_true[mask])) - float(np.mean(y_prob[mask])))
    return round(float(ece), 4)


def bootstrap_ci(y_true: np.ndarray, y_prob: np.ndarray, metric_fn, n_boot: int = 200, seed: int = 42) -> list[float]:
    rng = np.random.default_rng(seed)
    vals = []
    n = len(y_true)
    for _ in range(n_boot):
        idx = rng.integers(0, n, size=n)
        if len(np.unique(y_true[idx])) < 2:
            continue
        vals.append(float(metric_fn(y_true[idx], y_prob[idx])))
    if not vals:
        return [0.0, 0.0]
    return [round(float(np.percentile(vals, 2.5)), 4), round(float(np.percentile(vals, 97.5)), 4)]


def load_uci_dataset() -> tuple[pd.DataFrame, dict]:
    frames = []
    provenance = []
    for cohort, fname in COHORT_FILES:
        path = DATA_DIR / fname
        if not path.exists():
            continue
        raw_bytes = path.read_bytes()
        df = pd.read_csv(path, header=None, names=COLUMNS, na_values=["?"])
        df["cohort"] = cohort
        frames.append(df)
        provenance.append(
            {
                "cohort": cohort,
                "filename": fname,
                "rows": int(len(df)),
                "sha256": hashlib.sha256(raw_bytes).hexdigest(),
                "source_url": f"https://archive.ics.uci.edu/ml/machine-learning-databases/heart-disease/{fname}",
                "license": "CC BY 4.0",
            }
        )
    if not frames:
        raise FileNotFoundError(f"No UCI Heart Disease files found in {DATA_DIR}")

    full = pd.concat(frames, ignore_index=True)
    for col in COLUMNS:
        full[col] = pd.to_numeric(full[col], errors="coerce")

    # Data quality fixes: cholesterol == 0 or trestbps == 0 in Switzerland/VA are missing codings, not real 0 mg/dL!
    full.loc[full["chol"] <= 0, "chol"] = np.nan
    full.loc[full["trestbps"] <= 0, "trestbps"] = np.nan

    # Binary target: num > 0 indicates presence of angiographic heart disease
    full["target"] = (full["num"] > 0).astype(int)
    # Remove exact duplicate rows to prevent patient leakage across splits
    before_dedup = len(full)
    full = full.drop_duplicates(subset=FULL_FEATURES + ["target"]).reset_index(drop=True)
    dedup_removed = before_dedup - len(full)

    quality = {
        "total_rows_raw": before_dedup,
        "duplicates_removed": dedup_removed,
        "total_rows_clean": int(len(full)),
        "positive_rate": round(float(full["target"].mean()), 4),
        "missing_fraction_by_feature": {
            c: round(float(full[c].isna().mean()), 4) for c in FULL_FEATURES
        },
        "cohorts": provenance,
    }
    return full, quality


def _make_candidates(feature_names: list[str]) -> dict[str, Pipeline]:
    pre = ColumnTransformer(
        [
            (
                "num",
                Pipeline(
                    [
                        ("impute", SimpleImputer(strategy="median")),
                        ("scale", StandardScaler()),
                    ]
                ),
                feature_names,
            )
        ]
    )
    return {
        "logistic_regression": Pipeline(
            [("pre", pre), ("clf", LogisticRegression(max_iter=1000, class_weight="balanced", C=0.8, random_state=42))]
        ),
        "random_forest": Pipeline(
            [
                ("pre", pre),
                (
                    "clf",
                    RandomForestClassifier(
                        n_estimators=220, max_depth=6, min_samples_leaf=5, class_weight="balanced", random_state=42
                    ),
                ),
            ]
        ),
        "gradient_boosting": Pipeline(
            [
                ("pre", pre),
                ("clf", GradientBoostingClassifier(n_estimators=120, max_depth=3, learning_rate=0.06, random_state=42)),
            ]
        ),
    }


def _evaluate_binary(y_true: np.ndarray, y_prob: np.ndarray, threshold: float = 0.5) -> dict:
    y_pred = (y_prob >= threshold).astype(int)
    return {
        "roc_auc": round(float(roc_auc_score(y_true, y_prob)), 4),
        "roc_auc_ci95": bootstrap_ci(y_true, y_prob, roc_auc_score),
        "pr_auc": round(float(average_precision_score(y_true, y_prob)), 4),
        "pr_auc_ci95": bootstrap_ci(y_true, y_prob, average_precision_score),
        "f1": round(float(f1_score(y_true, y_pred, zero_division=0)), 4),
        "precision": round(float(precision_score(y_true, y_pred, zero_division=0)), 4),
        "recall": round(float(recall_score(y_true, y_pred, zero_division=0)), 4),
        "brier_score": round(float(brier_score_loss(y_true, y_prob)), 4),
        "ece": expected_calibration_error(y_true, y_prob),
        "n_eval": int(len(y_true)),
    }


def _subgroup_audit(df_test: pd.DataFrame, y_true: np.ndarray, y_prob: np.ndarray) -> dict:
    audit = {}
    for label, mask in [
        ("sex_female", (df_test["sex"] == 0).to_numpy()),
        ("sex_male", (df_test["sex"] == 1).to_numpy()),
        ("age_under_50", (df_test["age"] < 50).to_numpy()),
        ("age_50_to_60", ((df_test["age"] >= 50) & (df_test["age"] <= 60)).to_numpy()),
        ("age_over_60", (df_test["age"] > 60).to_numpy()),
    ]:
        n = int(np.sum(mask))
        if n >= 10 and len(np.unique(y_true[mask])) == 2:
            y_pred = (y_prob[mask] >= 0.5).astype(int)
            audit[label] = {
                "n": n,
                "positive_rate": round(float(np.mean(y_true[mask])), 4),
                "roc_auc": round(float(roc_auc_score(y_true[mask], y_prob[mask])), 4),
                "f1": round(float(f1_score(y_true[mask], y_pred, zero_division=0)), 4),
                "brier": round(float(brier_score_loss(y_true[mask], y_prob[mask])), 4),
            }
        else:
            audit[label] = {"n": n, "note": "Insufficient positive/negative samples for reliable subgroup AUC"}
    return audit


def train_and_register(version: str = "uci_cvd_v1") -> dict:
    df, quality = load_uci_dataset()

    # Patient-safe stratified split: 70% train, 15% validation, 15% held-out test
    # Stratify by cohort + target so every hospital cohort is represented cleanly without leakage
    strat_key = df["cohort"].astype(str) + "_" + df["target"].astype(str)
    train_df, temp_df = train_test_split(df, test_size=0.30, random_state=42, stratify=strat_key)
    temp_strat = temp_df["cohort"].astype(str) + "_" + temp_df["target"].astype(str)
    val_df, test_df = train_test_split(temp_df, test_size=0.50, random_state=42, stratify=temp_strat)

    y_train = train_df["target"].to_numpy()
    y_val = val_df["target"].to_numpy()
    y_test = test_df["target"].to_numpy()

    # 1. Train & compare all 3 candidate models on FULL 13 clinical features
    candidates = _make_candidates(FULL_FEATURES)
    val_comparison = {}
    best_name = None
    best_val_auc = -1.0
    fitted_raw = {}

    for name, pipe in candidates.items():
        pipe.fit(train_df[FULL_FEATURES], y_train)
        val_prob = pipe.predict_proba(val_df[FULL_FEATURES])[:, 1]
        metrics = _evaluate_binary(y_val, val_prob)
        val_comparison[name] = metrics
        fitted_raw[name] = pipe
        if metrics["roc_auc"] > best_val_auc:
            best_val_auc = metrics["roc_auc"]
            best_name = name

    # Calibrate best model using 5-fold CV on train+val (keeping test strictly untouched!)
    train_val_df = pd.concat([train_df, val_df], ignore_index=True)
    y_train_val = train_val_df["target"].to_numpy()

    best_base = _make_candidates(FULL_FEATURES)[best_name]
    calibrated_full = CalibratedClassifierCV(
        best_base, method="sigmoid", cv=StratifiedKFold(n_splits=5, shuffle=True, random_state=42)
    )
    calibrated_full.fit(train_val_df[FULL_FEATURES], y_train_val)
    test_prob_full = calibrated_full.predict_proba(test_df[FULL_FEATURES])[:, 1]
    full_test_metrics = _evaluate_binary(y_test, test_prob_full)
    subgroup_metrics = _subgroup_audit(test_df, y_test, test_prob_full)

    # Also fit a transparent Logistic Regression explainer on train+val for exact additive feature contributions
    lr_explainer = _make_candidates(FULL_FEATURES)["logistic_regression"]
    lr_explainer.fit(train_val_df[FULL_FEATURES], y_train_val)

    # 2. Train & calibrate LAB-SUBSET (4-feature) model honestly so we can show measured performance
    # when only basic blood-panel/BP features are extracted from a PDF
    lab_base = _make_candidates(LAB_SUBSET_FEATURES)["logistic_regression"]
    calibrated_lab = CalibratedClassifierCV(
        lab_base, method="sigmoid", cv=StratifiedKFold(n_splits=5, shuffle=True, random_state=42)
    )
    calibrated_lab.fit(train_val_df[LAB_SUBSET_FEATURES], y_train_val)
    test_prob_lab = calibrated_lab.predict_proba(test_df[LAB_SUBSET_FEATURES])[:, 1]
    lab_test_metrics = _evaluate_binary(y_test, test_prob_lab)

    # Save versioned artifact bundle
    artifact_path = ARTIFACTS_DIR / f"{version}.joblib"
    bundle = {
        "version": version,
        "sklearn_version": sklearn.__version__,
        "best_model_family": best_name,
        "full_features": FULL_FEATURES,
        "lab_subset_features": LAB_SUBSET_FEATURES,
        "calibrated_full": calibrated_full,
        "lr_explainer": lr_explainer,
        "calibrated_lab": calibrated_lab,
        "feature_medians": {c: float(train_val_df[c].median()) for c in FULL_FEATURES},
        "feature_stds": {c: float(train_val_df[c].std() or 1.0) for c in FULL_FEATURES},
    }
    joblib.dump(bundle, artifact_path)

    # Also save an explicit baseline logistic-regression version (uci_cvd_logreg_v1) so rollback is genuinely testable!
    alt_version = "uci_cvd_logreg_v1"
    alt_cal = CalibratedClassifierCV(
        _make_candidates(FULL_FEATURES)["logistic_regression"],
        method="sigmoid",
        cv=StratifiedKFold(n_splits=5, shuffle=True, random_state=42),
    )
    alt_cal.fit(train_val_df[FULL_FEATURES], y_train_val)
    alt_metrics = _evaluate_binary(y_test, alt_cal.predict_proba(test_df[FULL_FEATURES])[:, 1])
    joblib.dump(
        {
            **bundle,
            "version": alt_version,
            "best_model_family": "logistic_regression",
            "calibrated_full": alt_cal,
        },
        ARTIFACTS_DIR / f"{alt_version}.joblib",
    )

    trained_at = datetime.now(timezone.utc).isoformat()
    model_card = {
        "version": version,
        "trained_at": trained_at,
        "selected_model_family": best_name,
        "calibration_method": "5-fold sigmoid Platt scaling (CalibratedClassifierCV)",
        "dataset_summary": quality,
        "splits": {
            "train_rows": int(len(train_df)),
            "val_rows": int(len(val_df)),
            "test_rows": int(len(test_df)),
            "strategy": "Stratified by (hospital_cohort, target) after exact-duplicate removal",
        },
        "validation_model_comparison": val_comparison,
        "heldout_test_metrics_full_13_features": full_test_metrics,
        "heldout_test_metrics_lab_4_features": lab_test_metrics,
        "subgroup_fairness_audit": subgroup_metrics,
        "limitations_and_intended_use": [
            "Trained on historical UCI Heart Disease clinical cohorts (1988, 920 patients, ~79% male); NOT representative of general Indian health insurance policyholders.",
            "Predicts angiographic coronary artery disease presence in referred cardiac patients — NOT actuarial claim probability, morbidity cost, or regulated insurance premium.",
            "The 4-feature basic lab subset (age, SBP, cholesterol, fasting sugar) has substantially lower discrimination than full 13-feature cardiac workups; partial inputs are flagged honestly.",
            "No automatic online retraining from unverified user uploads.",
        ],
        "artifact_file": artifact_path.name,
        "artifact_sha256": hashlib.sha256(artifact_path.read_bytes()).hexdigest(),
    }

    (ARTIFACTS_DIR / f"{version}_card.json").write_text(json.dumps(model_card, indent=2), encoding="utf8")

    registry = {
        "active_version": version,
        "previous_version": alt_version,
        "sklearn_version": sklearn.__version__,
        "updated_at": trained_at,
        "models": {
            version: {
                "version": version,
                "family": best_name,
                "status": "ACTIVE",
                "artifact_file": f"{version}.joblib",
                "card_file": f"{version}_card.json",
                "test_roc_auc": full_test_metrics["roc_auc"],
                "test_pr_auc": full_test_metrics["pr_auc"],
                "test_brier": full_test_metrics["brier_score"],
                "lab_subset_roc_auc": lab_test_metrics["roc_auc"],
                "trained_at": trained_at,
            },
            alt_version: {
                "version": alt_version,
                "family": "logistic_regression",
                "status": "ROLLBACK_CANDIDATE",
                "artifact_file": f"{alt_version}.joblib",
                "card_file": f"{version}_card.json",
                "test_roc_auc": alt_metrics["roc_auc"],
                "test_pr_auc": alt_metrics["pr_auc"],
                "test_brier": alt_metrics["brier_score"],
                "lab_subset_roc_auc": lab_test_metrics["roc_auc"],
                "trained_at": trained_at,
            },
        },
    }
    (ARTIFACTS_DIR / "registry.json").write_text(json.dumps(registry, indent=2), encoding="utf8")
    return model_card


if __name__ == "__main__":
    card = train_and_register()
    print(json.dumps({
        "version": card["version"],
        "selected_family": card["selected_model_family"],
        "full_13_test": card["heldout_test_metrics_full_13_features"],
        "lab_4_test": card["heldout_test_metrics_lab_4_features"],
    }, indent=2))
