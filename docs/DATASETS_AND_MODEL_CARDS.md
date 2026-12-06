# InsuraLife V6 — Datasets & Model Cards

## Model 1: Calibrated Cardiovascular Benchmark (`uci_cvd_v1` & rollback `uci_cvd_logreg_v1`)
- **Artifact Paths:** `backend/ml/artifacts/uci_cvd_v1.joblib` (active), `backend/ml/artifacts/uci_cvd_logreg_v1.joblib` (rollback candidate), `backend/ml/artifacts/uci_cvd_v1_card.json`.
- **Serialization Pin:** `scikit-learn==1.9.1`, `joblib==1.6.0` (verified `0` `InconsistentVersionWarning` under `-W error::UserWarning`).
- **Calibration:** 5-fold stratified sigmoid Platt scaling (`CalibratedClassifierCV`).
- **Held-Out Test Metrics (n = 138, patient-deduplicated cohort-stratified split):**
  - **Full 13 Clinical Features:** ROC-AUC `0.8824` (95% CI `[0.8228, 0.9364]`), PR-AUC `0.8922`, F1 `0.8354`, Brier `0.1349`, ECE `0.0858`.
  - **Basic 4 Lab Features (age, SBP, total cholesterol, fasting sugar):** ROC-AUC `0.6876` (95% CI `[0.6060, 0.7793]`), PR-AUC `0.7434`, Brier `0.2226`, ECE `0.0661`.
- **Safe Abstention & OOD Guards:**
  - Arbitrary `chol = LDL * 1.45` proxy was removed in audit; missing measured inputs return `INSUFFICIENT_EVIDENCE` (`probability: null`).
  - Out-of-range physiological values (e.g., `SBP=310`) trigger explicit `ood_warnings`.
- **Retraining & Rollback Commands:**
  - Train: `cd backend && .\.venv\Scripts\python.exe ml/train.py`
  - Evaluate: `cd backend && .\.venv\Scripts\python.exe evaluation/run_full_eval.py`
  - Rollback: `POST /api/ml/rollback` (`{"target_version": "uci_cvd_logreg_v1"}`)
- **Strict Non-Clinical / Non-Actuarial Limitation:** Historical 1988 referred cardiac cohorts (~79% male); NOT valid for regulated IRDAI actuarial pricing, claim probability, or clinical diagnosis.

## Model 2: Open-World Medical Document & Unit Normalization Engine (`document_engine_v6`)
- **Stack:** Native PyMuPDF geometry/table extraction + automatic Tesseract OCR fallback on sparse-text scanned pages + canonical clinical analyte/LOINC/UCUM mapping + CBC mixed-unit reconciliation (`x10^3/uL` vs `cells/cu.mm` + `UNIT_AMBIGUOUS`) + prompt-injection sanitizer.
- **Unsupported Settings:** Raw medical image diagnosis (ultrasound/MRI/CT/X-ray pixels) is NOT clinically validated; only accompanying written radiology narratives are extracted.
