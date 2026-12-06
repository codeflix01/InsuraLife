# Running InsuraLife V5 on Windows (PowerShell)

## Prerequisites
- **Python 3.12+**
- **Node.js 20+** (use `npm.cmd` in PowerShell if execution policy blocks `npm.ps1`)
- Optional: **Tesseract OCR** (only needed for scanned image JPG/PNG or image-only PDF reports)
- Optional: **Ollama** (only needed if you want local LLM phrasing over grounded InsuraBot retrieval; deterministic grounded RAG works out of the box)

---

## 1. Backend Setup (FastAPI + SQLite + Calibrated ML)

```powershell
cd InsuraLife_Autonomous_Demo\backend
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt
Copy-Item .env.example .env
```

Start the API server (`PUBLIC_DEMO` or `SANDBOX` mode):
```powershell
.\.venv\Scripts\uvicorn.exe main:app --host 127.0.0.1 --port 8000 --reload
```
Health check: open `http://127.0.0.1:8000/api/health` (expected `ok: true`, `version: "5.0.0"`).

---

## 2. Frontend Setup (React + Vite)

```powershell
cd InsuraLife_Autonomous_Demo\frontend
npm.cmd install
npm.cmd run dev -- --host 127.0.0.1 --port 5173
```
Open `http://127.0.0.1:5173` in your browser.

Production frontend build check:
```powershell
npm.cmd run build
```

---

## 3. Running Automated Tests & Benchmarks

```powershell
cd InsuraLife_Autonomous_Demo\backend
.\.venv\Scripts\pytest.exe -vv
.\.venv\Scripts\python.exe ml/eval_doc_extraction.py
```

Verify zero scikit-learn version warnings on ML model load:
```powershell
.\.venv\Scripts\python.exe -W error::UserWarning -c "from ml.inference import predict_cardiac_risk; print(predict_cardiac_risk({'age': 48, 'SBP': 142, 'TOTAL_CHOLESTEROL': 230, 'HBA1C': 6.6}))"
```

---

## 4. Runtime Modes (`INSURALIFE_MODE`)

| Mode | Purpose | Demo Accounts | Sandbox Partner Confirm | JWT Secret Requirement |
|---|---|---|---|---|
| `PUBLIC_DEMO` (default) | Local evaluation & walkthroughs | Enabled (`customer` / `Demo@123`) | Enabled (explicitly labeled simulation) | Fallback allowed locally |
| `SANDBOX` | Staging / partner sandbox testing | Enabled if `INSURALIFE_ALLOW_DEMO_MODE=true` | Enabled (explicitly labeled simulation) | Custom secret recommended |
| `PRODUCTION` | Hardened production deployment | **Disabled (403)** | **Disabled (403)** | **Mandatory `>=32`-char secret** |

> **Privacy Reminder:** Never place real patient PHI PDFs into the Git repository or shared ZIP archives. Keep any private regression PDFs inside `private-test-fixtures/` (excluded by `.gitignore` and packaging scripts).
