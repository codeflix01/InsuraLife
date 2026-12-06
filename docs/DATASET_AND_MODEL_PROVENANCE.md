# InsuraLife V8 — Dataset & Model Provenance

Machine-readable manifest: [datasets/manifest.yaml](../datasets/manifest.yaml)  
Verification command: `.\backend\.venv\Scripts\python.exe scripts\setup_data.py --verify-licenses --verify-hashes` (exits `0`, `errors: []`).

## Verified Dataset Checksums
| Dataset | License | Local Path | Verified SHA-256 | Status |
|---|---|---|---|---|
| UCI Heart Disease — Cleveland (303 rows) | `CC BY 4.0` | `backend/ml/data/processed.cleveland.data` | `a74b7efa387bc9d108d7d0115d831fe9b414b29ae7124f331b622b4efa0427c8` | Verified (`sha256_matched: true`) |
| UCI Heart Disease — Hungarian (294 rows) | `CC BY 4.0` | `backend/ml/data/processed.hungarian.data` | `d1ad108f785768cd3d7e82dc522e6f5a61eea93cccfb3a46ee8076f73fc3d796` | Verified (`sha256_matched: true`) |
| UCI Heart Disease — Switzerland (123 rows) | `CC BY 4.0` | `backend/ml/data/processed.switzerland.data` | `834a405ccf5b66ab4056bb77794adc8df0b7125186454c0a1d002d33c6c3b314` | Verified (`sha256_matched: true`) |
| UCI Heart Disease — VA Long Beach (200 rows) | `CC BY 4.0` | `backend/ml/data/processed.va.data` | `e7c93d8d0d2acdadfa4c5e8de768e2191e7f618b952e29623f1f0d5949ff6b8f` | Verified (`sha256_matched: true`) |
| InsuraLife Multi-Lab De-Identified Fixtures | Internal Synthetic | `backend/tests/fixtures/make_redacted_fixtures.py` | Dynamically generated (0 PHI) | Verified |
| IBM DocLayNet v1.2 / PhysioNet | `CDLA-Permissive-1.0` / Credentialed DUA | Gated / Optional | Skipped by default under `--skip-gated` | `SKIPPED_GATED` |

## Trained Model Cards & Measured Metrics
- **Active Checkpoint:** `backend/ml/artifacts/uci_cvd_v1.joblib` (rollback: `uci_cvd_logreg_v1.joblib`), pinned `scikit-learn==1.9.1`, `joblib==1.6.0` (**0 version mismatch warnings** under `-W error::UserWarning`).
- **Held-Out Test Metrics (n = 138, deduplicated 918 rows, 5-fold sigmoid calibrated):**
  - 13 clinical features: ROC-AUC **`0.8824`** (`[0.8228, 0.9364]`), PR-AUC **`0.8922`**, Brier **`0.1349`**, ECE **`0.0858`**.
  - 4 basic lab features: ROC-AUC **`0.6876`** (`[0.6060, 0.7793]`), PR-AUC **`0.7434`**, Brier **`0.2226`**, ECE **`0.0661`**.
- **Document Extraction Evaluation (`document_eval_v6.json` + `eval_doc_extraction.py`):**
  - Multi-lab exact field match: `30/30` (`100%`), `0.0%` false-invalid, `0.0%` false-fraud, `0` false-`LOW` CBC differential flags, `2/2` PDF prompt injections neutralized.
- **Intended Use Limit:** `uci_cvd_v1` is a historical cardiovascular research benchmark—NEVER an IRDAI actuarial pricing engine, future heart-attack guarantee, or clinical diagnosis.
