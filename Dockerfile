# ============================================================
# Stage 1: Build React + Vite production bundle
# ============================================================
FROM node:20-slim AS frontend-builder

WORKDIR /build

COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

COPY index.html vite.config.js tailwind.config.js postcss.config.js ./
COPY public ./public
COPY src ./src

RUN npm run build


# ============================================================
# Stage 2: Python + Flask + Gunicorn + OpenCV + Tesseract
# ============================================================
FROM python:3.11-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    OMP_THREAD_LIMIT=1 \
    OPENBLAS_NUM_THREADS=1 \
    TESSERACT_CMD=/usr/bin/tesseract \
    NETQ_FRONTEND_DIST=/app/dist \
    NETQ_ENABLE_DEMO_AUTH=false \
    PORT=5001

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        tesseract-ocr \
        tesseract-ocr-eng \
        libglib2.0-0 \
        libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY python-backend/requirements.txt /app/python-backend/requirements.txt
RUN pip install --no-cache-dir -r /app/python-backend/requirements.txt

COPY python-backend /app/python-backend
COPY --from=frontend-builder /build/dist /app/dist

RUN mkdir -p /app/python-backend/uploads/images

WORKDIR /app/python-backend

EXPOSE 5001

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"5001\")}/health', timeout=4).read()"

# Single Gunicorn worker with 2 threads + OpenMP thread cap prevents SQLite WAL lock contention
# and keeps OpenCV + Tesseract comfortably inside 512 MB container memory limits.
CMD ["sh", "-c", "exec gunicorn --workers 1 --threads 2 --max-requests 250 --max-requests-jitter 25 --timeout 120 --access-logfile - --error-logfile - --bind 0.0.0.0:${PORT:-5001} app:app"]
