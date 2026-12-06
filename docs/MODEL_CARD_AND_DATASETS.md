# Model Card & Dataset Provenance — InsuraLife Health Risk ML (`uci_cvd_v1`)

## 1. Dataset Provenance & Licensing
- **Dataset**: UCI Heart Disease (4 clinical cohorts: Cleveland, Hungarian, Switzerland, VA Long Beach)
- **Source**: https://archive.ics.uci.edu/ml/machine-learning-databases/heart-disease/
- **License**: Creative Commons Attribution 4.0 International (**CC BY 4.0**)
- **Original Authors**: Andras Janosi (Hungarian Institute of Cardiology), William Steinbrunn (University Hospital Zurich), Matthias Pfisterer (University Hospital Basel), Robert Detrano (V.A. Medical Center Long Beach & Cleveland Clinic Foundation).
- **Downloaded Files & SHA-256**:
  - `processed.cleveland.data` — 303 rows — `a74b7efa387bc9d108d7d0115d831fe9b414b29ae7124f331b622b4efa0427c8`
  - `processed.hungarian.data` — 294 rows — `d1ad108f785768cd3d7e82dc522e6f5a61eea93cccfb3a46ee8076f73fc3d796`
  - `processed.switzerland.data` — 123 rows — `834a405ccf5b66ab4056bb77794adc8df0b7125186454c0a1d002d33c6c3b314`
  - `processed.va.data` — 200 rows — `e7c93d8d0d2acdadfa4c5e8de768e2191e7f618b952e29623f1f0d5949ff6b8f`
- **Cleaning & Leakage Prevention**:
  - Total raw rows: 920 → exact duplicates removed: 2 → clean rows: **918** (positive prevalence: **55.34%**).
  - Non-physiological zero codings (`chol <= 0`, `trestbps <= 0`) converted to `NaN` and median-imputed strictly inside scikit-learn `Pipeline` (zero train/test leakage).
  - Stratified 70% / 15% / 15% split (`642 train / 138 val / 138 held-out test`) stratified jointly on `(hospital_cohort, target)`.

## 2. Validation Model Comparison (n = 138)

| Candidate Family | Val ROC-AUC (95% CI) | Val PR-AUC | F1 | Precision | Recall | Brier | ECE |
|---|---|---|---|---|---|---|---|
| **Logistic Regression (Selected)** | **0.8699** [0.8099, 0.9294] | 0.8928 | 0.8133 | 0.8472 | 0.7821 | 0.1438 | 0.0626 |
| Random Forest | 0.8682 [0.8088, 0.9285] | 0.9022 | 0.7947 | 0.8219 | 0.7692 | 0.1488 | 0.0916 |
| Gradient Boosting | 0.8592 [0.8038, 0.9185] | 0.8837 | 0.7925 | 0.7778 | 0.8077 | 0.1559 | 0.0831 |

## 3. Held-Out Test Performance (n = 138, 5-Fold Sigmoid Platt Calibration)

| Evaluation Regime | Test ROC-AUC (95% CI) | Test PR-AUC (95% CI) | F1 | Precision | Recall | Brier | ECE |
|---|---|---|---|---|---|---|---|
| **Full 13 Clinical Features (`uci_cvd_v1`)** | **0.8824** [0.8228, 0.9364] | **0.8922** [0.8284, 0.9420] | 0.8354 | 0.8049 | 0.8684 | 0.1349 | 0.0858 |
| **4 Basic Lab Features (`age, trestbps, chol, fbs`)** | **0.6876** [0.6060, 0.7793] | **0.7434** [0.6286, 0.8441] | 0.6667 | 0.6500 | 0.6842 | 0.2226 | 0.0661 |

> **Transparency Note:** Discrimination drops by ~0.195 ROC-AUC when only basic lab/BP fields are available without cardiac workup features. Therefore, when only PDF lab biomarkers are supplied, inference explicitly labels `PARTIAL_LAB_SUBSET_MODEL` and preserves `engine.risk_from_evidence` as the clearly labeled teaching index.

## 4. Subgroup Fairness Audit (Held-Out Test Set)

| Subgroup | n | Positive Rate | ROC-AUC | F1 | Brier |
|---|---|---|---|---|---|
| `sex_female` | 26 | 26.9% | 0.9850 | 0.7273 | 0.0753 |
| `sex_male` | 112 | 61.6% | 0.8514 | 0.8435 | 0.1487 |
| `age_under_50` | 49 | 40.8% | 0.9552 | 0.8108 | 0.0973 |
| `age_50_to_60` | 56 | 48.2% | 0.8544 | 0.7619 | 0.1764 |
| `age_over_60` | 33 | 87.9% | 0.6724 | 0.9310 | 0.1200 |

## 5. Limitations, Non-Goals & Governance
- **Cohort Shift**: UCI Heart Disease (1988, ~79% male, referred cardiology patients) does NOT represent general Indian health-insurance policyholders; female sample size (`n=26`) and `age_over_60` AUC (`0.6724`) reflect real subgroup variance.
- **Not Actuarial Pricing**: Angiographic disease presence is NOT claim probability, morbidity cost, or IRDAI-approved premium loading.
- **No Unreviewed Online Retraining**: Customer uploads never trigger automatic retraining. Model promotion and rollback (`POST /api/ml/rollback`) require insurer governance credentials and are hash-chain audited.
- **CV Forgery Detection Status**: Intentionally disabled (`cv_forgery_model: DISABLED_UNVALIDATED`) because no validated clinical document forgery dataset/model is trained in this repository.
