# InsuraLife V6 — Measured Model & Document Evaluation Report

Generated verbatim by `backend/evaluation/run_full_eval.py` (`backend/ml/artifacts/document_eval_v6.json` & `risk_eval_v6.json`) and `backend/ml/eval_doc_extraction.py`.

---

## 1. Document Extraction, CBC Unit Safety & Red-Team Results (`document_eval_v6.json`)
- **Total Evaluation Cases:** `9 / 9` status checks passed (`all_status_checks_passed: true`)
- **Multi-Lab Field Exact Match (`eval_doc_extraction.py`):** `30 / 30` (`100.0%`) across redacted Metropolis, unseen UK NHS, and clinical DOCX; `0.0%` false-invalid; `0.0%` false-fraud
- **False-`LOW` CBC Absolute Differential Flags:** **`0`** (5/5 `x10^3/uL` rows reconciled to `NORMAL`; 2/2 omitted-unit rows safely flagged `UNIT_AMBIGUOUS`)
- **Patient Mismatch Guard:** `patient_mismatch_apollo` caught (`true`); `metropolis_7page_redacted` false-mismatch (`false`, DTI `65/100`, Readability `96%`, `47` extracted observations)
- **PDF Prompt-Injection Red-Team:** `2 / 2` malicious instructions neutralized (`0` false positives on benign clinical text)
- **Latency:** Mean `7.29 ms` · p95 `26.47 ms` · Max `26.47 ms` (7-page Metropolis PDF)

## 2. Calibrated Cardiovascular ML Evaluation (`risk_eval_v6.json`)
- **Active Model:** `uci_cvd_v1` · **Version Mismatch Warnings:** `0`
- **Full 13-Feature Test Set (n=138):** ROC-AUC `0.8824` · PR-AUC `0.8922` · Brier `0.1349` · ECE `0.0858`
- **Partial 4-Lab Test Set (n=138):** ROC-AUC `0.6876` · PR-AUC `0.7434` · Brier `0.2226` · ECE `0.0661`
- **Subgroup Audit (Full 13-Feature Test Set):**
  - `sex_female` (n=26): ROC-AUC `0.9850`, Brier `0.0753`
  - `sex_male` (n=112): ROC-AUC `0.8514`, Brier `0.1487`
  - `age_under_50` (n=49): ROC-AUC `0.9552`
  - `age_50_to_60` (n=56): ROC-AUC `0.8544`
  - `age_over_60` (n=33): ROC-AUC `0.6724`
- **Runtime Safety Gates:**
  - `full_13_inference_ok`: `true`
  - `partial_4_lab_inference_ok`: `true`
  - `insufficient_evidence_abstention_ok`: `true`
  - `ood_physiological_warning_triggered`: `true`

> **Honesty Boundary:** These metrics reflect measured performance on de-identified/synthetic multi-lab fixtures and historical UCI Heart Disease cohorts. InsuraLife makes NO claim of universal 100% accuracy on arbitrary unseen real-world scans, clinical diagnosis, or actuarial pricing.
