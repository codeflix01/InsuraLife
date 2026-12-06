# InsuraLife V6 — Data Provenance & Dataset Manifest

Full machine-readable manifest: [dataset_manifest.json](file:///C:/Users/Prasheeta%20Bang/.gemini/antigravity/scratch/InsuraLife_Autonomous_Demo/backend/evaluation/dataset_manifest.json)

## 1. Clinical Research ML Dataset
- **Dataset:** UCI Heart Disease (Cleveland, Hungarian, Switzerland, VA Long Beach)
- **Source:** `https://archive.ics.uci.edu/ml/machine-learning-databases/heart-disease/`
- **License:** Creative Commons Attribution 4.0 International (CC BY 4.0)
- **Size:** 920 raw rows → 918 deduplicated rows (exact duplicate removal prevents patient leakage across splits).
- **Data Cleaning:** Missing codings (`?`) and zero codings (`chol <= 0`, `trestbps <= 0`) converted to `NaN` and median-imputed strictly inside cross-validation pipelines.
- **Zero Private User Leakage:** InsuraLife NEVER trains or fine-tunes models on private customer uploads or real patient PHI.

## 2. Document Extraction & Adversarial Evaluation Suite
- **Source:** De-identified synthetic generators in `backend/tests/fixtures/make_redacted_fixtures.py` plus 6 canonical synthetic reports in `sample-reports/`.
- **Coverage:** 7-page Metropolis-structure multi-panel report (47 observations + Page 7 explanatory notes), mixed/omitted-unit CBC differentials, unseen UK NHS clinical lab, sonography written narrative, unverified clinical DOCX, patient mismatch PDF, blank PDF, tampered HMAC PDF, verified baseline PDF, and embedded PDF prompt-injection payloads.
- **Privacy Guarantee:** Zero real patient PHI is committed to Git, stored in evaluation artifacts, or included in packaged ZIP archives.
