# NetQ Check

**Smart Compliance for Packaged Commodities**

> Scan. Verify. Comply.

A full-stack web application for screening packaged commodity labels against the **Legal Metrology (Packaged Commodities) Rules, 2011** (India).

---

## Key Features

- **Multi-Image Upload & Live Camera Capture** — Supports Front, Back, and additional side/panel label images via drag-and-drop or live device camera.
- **OpenCV Image Preprocessing & Orientation Recovery** — Python backend (`python-backend/image_processor.py`, `python-backend/ocr/orientation.py`) performs controlled aspect-preserving scaling, adaptive contrast handling, and OSD orientation recovery while preserving original bounding-box coordinate frames.
- **Python Tesseract OCR Pipeline** — Server-side OCR extraction (`pytesseract` + Tesseract `eng`), multi-image declaration parsing, noise rejection, and canonical normalization (`python-backend/parser/`, `python-backend/normalization/`).
- **Legal Metrology Compliance Engine (`PC_RULES_2011_V1`)** — Evaluates `REQ_01` through `REQ_10` in Python (`python-backend/compliance/`) with PASS, FAIL, REVIEW, and NOT_APPLICABLE statuses, category applicability, and manual-review propagation.
- **Manual Verification & Evidence Viewer** — Inspectors can manually verify or correct uncertain/missing declarations while preserving original OCR values, confidence scores, source image IDs, bounding boxes, and rejection reasons, backed by persisted server image URLs.
- **SQLite Persistence & On-Disk Image Storage** — Stores products, scans, uploaded images (with SHA-256 checksums and path-traversal validation), declarations, compliance assessments, and audit logs atomically (`python-backend/database/`, `python-backend/persistence_service.py`).
- **PDF Compliance Reports** — Client-side PDF report generation via `jsPDF` distinguishing verified fields, manual-review fields, rejected noise, and missing declarations (`src/services/reportService.js`).
- **Server-Side Auth, RBAC & Hardening** — SQLite-backed users with salted `werkzeug.security` password hashes, HMAC-SHA256 `HttpOnly` cookie + Bearer session tokens, `INSPECTOR` / `SUPERVISOR` / `ADMIN` access control, per-IP rate limiting, and configurable CORS allowlists.
- **Dark & Bright Themes** — Full application support for Dark and Bright themes with Deep Teal + Navy NetQ Check branding.

---

## Technology Stack

| Layer | Technology |
|---|---|
| Frontend | React 18 + Vite 5 + React Router (`HashRouter`) |
| Styling & UI | Tailwind CSS 3, Headless UI, Lucide React, Recharts |
| Backend API & Static Host | Python 3.11 + Flask + Gunicorn (`python-backend/app.py`) |
| Image Processing & OCR | OpenCV (`opencv-python-headless`), Pillow, `pytesseract` + Tesseract OCR (`eng`) |
| Database & File Storage | SQLite (WAL mode, `PRAGMA foreign_keys = ON`) + on-disk image storage |
| PDF Generation | `jspdf` (dynamically chunked client-side export) |
| Deployment | Single multi-stage Docker container (`Dockerfile`, `render.yaml`) |

---

## Local Development Setup

### Prerequisites
- **Node.js** 18+ (20 recommended)
- **Python** 3.11+
- **Tesseract OCR** (`tesseract` binary with English `eng` language data)

### 1. Install dependencies

```bash
git clone https://github.com/Rahulkrsah04/NetQ-Check.git
cd NetQ-Check
npm install

cd python-backend
pip install -r requirements.txt
cd ..
```

### 2. Configure environment

```bash
cp .env.example .env
```

Set `TESSERACT_CMD` if `tesseract` is not on your system `PATH` (for example on Windows: `C:\Program Files\Tesseract-OCR\tesseract.exe`), and set `NETQ_ENABLE_DEMO_AUTH=true` if you want 1-click academic demo sign-in enabled locally.

### 3. Run the Python backend

```bash
cd python-backend
python app.py
# Listens on http://127.0.0.1:5001
```

### 4. Run the Vite frontend

```bash
npm run dev
# Opens http://localhost:5173 (proxies /health, /preprocess, /ocr, /compliance, /api to 127.0.0.1:5001)
```

---

## Production Build & Docker / Render Deployment

The repository uses a single multi-stage [Dockerfile](Dockerfile) that builds the React/Vite bundle (`dist/`) and serves both the frontend SPA and Python/Tesseract/SQLite backend through Gunicorn on `$PORT`.

### Environment Variables

| Variable | Purpose |
|---|---|
| `PORT` | Server listen port (default `5001`, injected automatically by Render) |
| `TESSERACT_CMD` | Path to `tesseract` binary (e.g. `/usr/bin/tesseract` in Docker) |
| `NETQ_DB_PATH` | SQLite database file path (e.g. `/var/data/netq_check.sqlite3` on persistent disk) |
| `NETQ_UPLOADS_DIR` | Directory for uploaded original product images (e.g. `/var/data/uploads/images`) |
| `NETQ_AUTH_SECRET` | Secret key for HMAC-SHA256 session tokens (`generateValue: true` in `render.yaml`) |
| `NETQ_ENABLE_DEMO_AUTH` | Set `"true"` to enable `/api/auth/demo-login` for academic demos, `"false"` to disable |
| `ALLOWED_ORIGINS` | Comma-separated CORS origins (leave unset for same-origin single-container hosting) |
| `LOG_LEVEL` | Backend logging level (`INFO` recommended) |

### Render Deployment Notes

- **Free Tier (`$0/month`):** Deploys directly from `Dockerfile` on branch `deploy/render-production` (`--workers 1 --threads 2`, `OMP_THREAD_LIMIT=1`). Free web services sleep after 15 minutes of inactivity and use ephemeral storage (SQLite DB and uploaded images reset on container sleep/restart).
- **Starter Plan (`render.yaml` Blueprint):** Configures a 1 GB Render Persistent Disk at `/var/data` (`NETQ_DB_PATH` and `NETQ_UPLOADS_DIR`) so inspection history and uploaded images persist across restarts and redeployments.

---

## Testing & Build Verification

```bash
# 1. Python backend test suites (OCR, parser, normalization, compliance, SQLite, API, auth/RBAC)
cd python-backend
python -m unittest discover -p "test_*.py" -v
cd ..

# 2. Frontend unified JS test suite + Phase 10E/10G + JS/Python parity check
npm test
node src/services/__tests__/phase10ePythonPipeline.test.js
node src/services/__tests__/phase10gCompliancePersistence.test.js
node scripts/verifyComplianceParity.mjs

# 3. Production Vite build
npm run build
```

---

## Project Structure

```text
Dockerfile                 Multi-stage Node (Vite build) + Python/Gunicorn/Tesseract image
render.yaml                Render Blueprint (Docker Web Service + /var/data Persistent Disk)
.env.example               Documented environment configuration template
python-backend/
  app.py                   Flask API + static React SPA serving + ProxyFix + error handlers
  auth_service.py          SQLite users auth, salted hashes, signed sessions, RBAC
  security.py              CORS allowlist, per-IP rate limiting, HTTP security headers
  image_processor.py       OpenCV label preprocessing & validation
  persistence_service.py   Atomic inspection transactions, SHA-256 image storage, audit queries
  ocr/                     Tesseract engine, confidence, orientation recovery, bbox mapping
  parser/                  Declaration extraction, noise guard, multi-image fusion, evidence map
  normalization/           Canonical unit, currency, date, manufacturer & contact normalization
  compliance/              PC_RULES_2011_V1 rules (REQ_01..REQ_10), applicability & scoring
  database/                SQLite schema, connection/WAL manager, migrations, repositories
src/
  components/              Navigation, auth route guards, upload, live camera, evidence gallery, UI
  contexts/                AuthContext (server sessions) & ThemeContext (Dark/Bright)
  layouts/                 PublicLayout & DashboardLayout
  pages/                   Landing, Login, Dashboard, ScanProduct, ComplianceResult, History, etc.
  services/                Python OCR/compliance/persistence clients, PDF report generator, tests
scripts/
  runAllTests.js           Unified JS test runner
  verifyComplianceParity.mjs  JS vs Python compliance parity suite
```

---

## Legal Disclaimer

This system provides automated preliminary compliance screening based on available label images and extracted declarations. It is intended for academic demonstration and screening assistance only and does not constitute official Legal Metrology certification or legally binding determination.

**NetQ Check is not a legal authority.**
