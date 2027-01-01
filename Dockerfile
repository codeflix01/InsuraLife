# syntax=docker/dockerfile:1

# ---------------- Stage 1: Build React (Vite) Frontend ----------------
FROM node:22-slim AS frontend-build
WORKDIR /app/frontend

COPY frontend/package*.json ./
RUN npm ci

COPY frontend/ ./
RUN npm run build


# ---------------- Stage 2: Python 3.12 FastAPI + OCR + AI Runtime ----------------
FROM python:3.12-slim-bookworm AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    OMP_NUM_THREADS=1 \
    OPENBLAS_NUM_THREADS=1 \
    MKL_NUM_THREADS=1 \
    ORT_LOGGING_LEVEL=3 \
    INSURALIFE_FRONTEND_DIST=/app/frontend/dist

WORKDIR /app

# Native OS libraries required for Tesseract OCR, RapidOCR ONNX, OpenCV, zxing-cpp, PyMuPDF, pikepdf
RUN apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr \
    tesseract-ocr-eng \
    libgl1 \
    libglib2.0-0 \
    libsm6 \
    libxext6 \
    libxrender1 \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --upgrade pip && pip install --no-cache-dir -r backend/requirements.txt

# Copy full InsuraLife backend, knowledge base, sample reports, datasets, and built React SPA
COPY backend/ ./backend/
COPY knowledge-base/ ./knowledge-base/
COPY sample-reports/ ./sample-reports/
COPY datasets/ ./datasets/
COPY --from=frontend-build /app/frontend/dist ./frontend/dist

# Pre-build deterministic UCI ML checkpoints against container scikit-learn so cold requests never retrain at runtime
RUN cd /app/backend && python -m ml.train

# Ensure clean isolated demo state directory exists and is writable
RUN mkdir -p /tmp/insuralife_demo_state && chmod 777 /tmp/insuralife_demo_state

WORKDIR /app/backend

EXPOSE 10000

# Bind dynamically to Render's $PORT; single worker fits Render Free Tier 512MB and 65s keep-alive prevents proxy 502 socket races
CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT:-10000} --proxy-headers --forwarded-allow-ips='*' --timeout-keep-alive 65"]
