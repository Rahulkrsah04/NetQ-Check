# NetQ Check

**Smart Compliance for Packaged Commodities**

> Scan. Verify. Comply.

A full-stack compliance inspection web application for screening packaged commodity labels against the **Legal Metrology (Packaged Commodities) Rules, 2011** (India).

**Official Live Website:** https://netq-check.onrender.com/ *(Hosted on Render; `https://rahulkrsah04.github.io/NetQ-Check/` redirects here. Initial Render Free wake-up may take 20–50 seconds after idle sleep.)*

---

## Key Features

- **Multi-Image Upload & Live Camera Capture** — Supports Front, Back, and additional side/panel label images via drag-and-drop (`react-dropzone`) or live device camera (`LiveCameraScanner`), with client-side quality diagnostics (resolution, lighting, blur) and rotation controls.
- **OpenCV Image Preprocessing & Orientation Recovery** — Server-side Python pipeline (`python-backend/image_processor.py`, `python-backend/ocr/orientation.py`) performs controlled aspect-preserving scaling, adaptive contrast normalization, and Tesseract OSD orientation recovery while preserving original bounding-box coordinate frames.
- **Python Tesseract OCR, Noise Guard & Normalization** — Server-side OCR extraction (`pytesseract` + Tesseract `eng` + Pillow + OpenCV), multi-image declaration parsing (`python-backend/parser/`), clipped-fragment / noise rejection, OCR line-confidence propagation, and canonical unit/currency/date/contact normalization (`python-backend/normalization/`). The selected Browser Tesseract.js mode is also supported; academic sample simulations are disabled in production and cannot be saved as real inspections.
- **Python Legal Metrology Compliance Engine (`PC_RULES_2011_V1`)** — Evaluates `REQ_01` through `REQ_10` in Python (`python-backend/compliance/`) with `PASS`, `FAIL`, `REVIEW`, and `NOT_APPLICABLE` outcomes, product-category applicability rules, and manual-review propagation.
- **Inspector Review & Visual Evidence Mapping** — Inspectors can manually verify or correct uncertain or missing declarations; edits preserve `originalValue`, clear noise flags safely, re-run canonical normalization and compliance evaluation, and link declarations to persisted image regions (`/api/images/<image_id>`).
- **SQLite Persistence & SHA-256 Local Image Storage** — Atomically stores users, products, scans, uploaded images (with SHA-256 checksums, allowed-extension validation, path-traversal checks, and rollback file cleanup), declarations, compliance assessments, reports, and audit logs (`python-backend/database/`, `python-backend/persistence_service.py`).
- **Unified PDF Compliance Reports** — Dynamically imported client-side PDF generation via `jsPDF` (`src/services/reportService.js`) consuming unified assessment data so the Product Summary, Detailed Checklist, manual overrides, and persisted SQLite records stay consistent while clearly marking `[Verified]`, `[Needs Manual Review]`, `Not Detected (Rejected OCR Noise)`, and `Missing / Not Detected`.
- **Server-Side Authentication, RBAC & Hardening** — SQLite-backed user accounts (`users` table) with salted `werkzeug.security` password hashes, HMAC-SHA256 signed session tokens (`HttpOnly` cookie + Bearer header), `INSPECTOR` / `SUPERVISOR` / `ADMIN` RBAC enforcement, sliding-window per-IP rate limiting, explicit CORS allowlists, and HTTP security headers.
- **Dark & Bright Themes** — Full interface support for Dark and Bright themes with Deep Teal + Navy NetQ Check branding.

---

## Updated review build

- Evidence-based label readability: OCR-region pixel dimensions, contrast and sharpness, optional user-provided same-plane ruler calibration. Only single-line regions with supported orientation yield a millimetre estimate. The physical font check remains a manual review, not a certification.
- Native editable DOCX and XLSX reports with recorded declarations, compliance findings, follow-up information and embedded evidence thumbnails. PDF also includes supporting photos when retrievable.
- Violation follow-up: open non-compliant/review inspections; authorized supervisors or administrators update status and officer remarks; the dashboard and audit log show tracked cases.
- Authoritative server-side evaluation when saving new inspections; secure cookie session restoration without persisted bearer tokens; cross-origin mutation checks.
- Legacy Express server and unused Firebase removed. See [architecture and requirements traceability](docs/COMPLETION.md) for the production checklist and remaining verification steps.

## Technology Stack

| Layer | Implemented Technology |
|---|---|
| Frontend | React 18, Vite 6 (`HashRouter`), Tailwind CSS 3 |
| Frontend UI & Tooling | Headless UI, Lucide React, Recharts, `react-dropzone`, `react-hot-toast`, `date-fns` |
| Backend API & Static Host | Python 3.11+, Flask (`ProxyFix`, Flask-CORS), Gunicorn |
| Image Processing & OCR | Tesseract OCR (`pytesseract`, `eng`), OpenCV (`opencv-python-headless`), Pillow, NumPy |
| Compliance & Normalization | Python rule engine (`python-backend/compliance/`, `parser/`, `normalization/`) |
| Database | SQLite (`sqlite3`, WAL mode, `PRAGMA foreign_keys = ON`, schema migrations) |
| Image File Storage | Local filesystem (`NETQ_UPLOADS_DIR` / `python-backend/uploads/images`) with SHA-256 checksums |
| Reporting | Client-side PDF (jsPDF), authenticated server-generated DOCX and XLSX |
| Containerization & Hosting | Single multi-stage Docker build (`Dockerfile`, `render.yaml`) |

> **Architecture note:** NetQ Check uses **Python + Flask + SQLite** as its sole backend, authentication, compliance, and persistence layer. It does **not** use Firebase Auth, Firebase Firestore, a Node.js/Express backend server. Browser Tesseract.js is an optional OCR mode, not a separate persistence layer. Node.js is used only at build/development time for Vite bundling and JavaScript unit tests.

---

## Architecture Overview

```text
React 18 + Vite UI (src/)
   │  AuthContext -> /api/auth/* (HMAC-SHA256 HttpOnly cookie + Bearer session)
   │  ScanProduct -> Multi-image upload / camera + quality diagnostics
   ▼
Python Flask API (python-backend/app.py)
   ├─► /ocr/extract         -> OpenCV + Pillow + Orientation Recovery + pytesseract (Tesseract)
   ├─► /ocr/parse           -> Declaration extraction, clipped-noise guard, bbox/confidence map
   ├─► /ocr/normalize       -> Canonical units (g/kg/ml/L), currency (INR), dates, contacts
   ├─► /compliance/evaluate -> PC_RULES_2011_V1 (REQ_01..REQ_10) + applicability + scoring
   └─► /api/inspections     -> Atomic SQLite transaction + SHA-256 local disk image storage
          │
          ▼
SQLite DB + On-Disk Images ──► /api/inspections, /api/images/<id>, /api/audit-logs
          │
          ▼
PDF Report Export (src/services/reportService.js + jsPDF)
```

- **Same-Origin Production Serving:** In production (`Dockerfile`), Flask serves the compiled Vite SPA (`dist/`) from `/` and handles all `/health`, `/preprocess`, `/ocr/*`, `/compliance/*`, and `/api/*` API routes on a single domain and port.
- **Local Development Proxy:** During development, `vite.config.js` proxies `/health`, `/preprocess`, `/ocr`, `/compliance`, and `/api` from `http://localhost:5173` directly to Flask on `http://127.0.0.1:5001`.

---

## Local Development Setup

### Prerequisites
- **Python** 3.11+
- **Tesseract OCR** (`tesseract` binary installed with English `eng` language data)
- **Node.js** 18+ (`20` recommended — required for Vite frontend build/dev server and JS test suite)

### 1. Install dependencies

```bash
git clone https://github.com/Rahulkrsah04/NetQ-Check.git
cd NetQ-Check
npm ci

cd python-backend
pip install -r requirements.txt
cd ..
```

### 2. Configure environment variables

> **Important:** `python-backend/app.py` reads directly from process environment variables (it does not load `.env` via `python-dotenv`). Export backend variables in your shell before starting `app.py`. Copy `.env.example` to `.env` only if you need optional `VITE_*` frontend overrides.

**Windows (PowerShell):**

```powershell
cd python-backend
$env:TESSERACT_CMD = "C:\Program Files\Tesseract-OCR\tesseract.exe"
$env:NETQ_ENABLE_DEMO_AUTH = "true"   # optional: enables academic demo sign-in personas
python app.py
# Backend listens on http://127.0.0.1:5001
```

**macOS / Linux (Bash/Zsh):**

```bash
cd python-backend
export TESSERACT_CMD="$(which tesseract)"
export NETQ_ENABLE_DEMO_AUTH=true     # optional: enables academic demo sign-in personas
python app.py
# Backend listens on http://127.0.0.1:5001
```

### 3. Run the React + Vite frontend

In a separate terminal at the repository root:

```bash
npm run dev
# Opens http://localhost:5173 (proxies /health, /preprocess, /ocr, /compliance, /api -> 127.0.0.1:5001)
```

---

## Production Build & Docker / Render Deployment

The repository provides a single multi-stage [Dockerfile](Dockerfile) that builds the Vite bundle (`dist/`) in Stage 1 (`node:20-slim`) and runs Flask + Gunicorn + OpenCV + Tesseract (`python:3.11-slim`) in Stage 2, serving both the frontend and backend API on `$PORT`.

### Environment Variables

| Variable | Purpose |
|---|---|
| `PORT` | Server listen port (default `5001`, set automatically by Render) |
| `TESSERACT_CMD` | Path to the `tesseract` binary (e.g. `/usr/bin/tesseract` in Docker) |
| `NETQ_DB_PATH` | SQLite database file path (e.g. `/var/data/netq_check.sqlite3` on persistent disk) |
| `NETQ_UPLOADS_DIR` | Directory for persisted label images (e.g. `/var/data/uploads/images`) |
| `NETQ_AUTH_SECRET` | Optional external secret key for HMAC-SHA256 session tokens; otherwise generated beside the SQLite DB |
| `NETQ_ENABLE_DEMO_AUTH` | Set `"true"` to enable `/api/auth/demo-login` academic demo personas, `"false"` to disable |
| `NETQ_DEMO_INSPECTOR_PASSWORD`, `NETQ_DEMO_SUPERVISOR_PASSWORD`, `NETQ_DEMO_ADMIN_PASSWORD` | Optional custom passwords for seeded demo user accounts (`auth_service.py`) |
| `ALLOWED_ORIGINS` | Comma-separated CORS allowlist when frontend and backend use separate origins |
| `LOG_LEVEL` | Backend log level (`INFO` recommended) |

### Render Deployment Notes

- **Official Live Deployment:** [https://netq-check.onrender.com/](https://netq-check.onrender.com/) (GitHub Pages at `https://rahulkrsah04.github.io/NetQ-Check/` serves only a lightweight redirect notice forwarding to Render).
- **Free Plan (`$0/month`):** Deploy directly from `Dockerfile` on branch `deploy/render-production` (`--workers 1 --threads 2`, `OMP_THREAD_LIMIT=1`). Free web services spin down after inactivity and use ephemeral local storage (SQLite DB and uploaded images reset on container sleep or redeploy).
- **Free-only Blueprint:** `render.yaml` uses `plan: free`, no disk or paid database, and marks storage as ephemeral. Accounts, sessions, inspections, audit records and images can be lost on an idle shutdown, restart or deploy. The temporary storage notice is available in Settings. Export reports before leaving; use the live site for demonstration, not authoritative archival records. A long-term deployment requires separately configured durable storage. The free configuration keeps the generated signing secret beside the database so old sessions are invalidated when the instance data is lost.

---

## Testing & Build Verification

```bash
# 1. Python backend tests (OpenCV preprocessing, Tesseract OCR, parser, normalization, compliance, SQLite, API, auth/RBAC)
cd python-backend
python -m unittest discover -p "test_*.py" -v
cd ..

# 2. Frontend unified JS test suite + Phase 10E/10G/10I + JS/Python parity check
npm test
node src/services/__tests__/phase10ePythonPipeline.test.js
node src/services/__tests__/phase10gCompliancePersistence.test.js
node src/services/__tests__/phase10iReportConsistency.test.js
node scripts/verifyComplianceParity.mjs

# 3. Production Vite build
npm run build
```

---

## Project Structure

```text
Dockerfile                   Multi-stage Node (Vite build) + Python/Flask/Gunicorn/Tesseract image
render.yaml                  Render Blueprint (free Docker web service; ephemeral storage)
.env.example                 Environment variable reference template
.dockerignore                Excludes node_modules, dist, DB files, uploads, benchmarks, and Python tests
python-backend/
  app.py                     Flask REST API, static Vite SPA host, ProxyFix, error handlers
  auth_service.py            SQLite users, salted password hashing, HMAC-SHA256 sessions, RBAC
  security.py                CORS allowlist, per-IP sliding-window rate limiter, security headers
  image_processor.py         OpenCV label validation and preprocessing pipeline
  persistence_service.py     Atomic SQLite transactions, SHA-256 local disk storage, audit queries
  ocr/                       Tesseract OCR engine, confidence extraction, orientation recovery, bbox map
  parser/                    10-field declaration extractors, noise guard, fusion, evidence mapper
  normalization/             Canonical unit, INR price, date, manufacturer, and contact normalizers
  compliance/                PC_RULES_2011_V1 rule registry (REQ_01..REQ_10), applicability, scoring
  database/                  SQLite schema, WAL connection/transaction manager, repositories
  test_*.py                  Python unit and Flask API integration tests
src/
  components/                Navigation, RBAC route guards, upload, live camera, evidence viewer, UI
  contexts/                  AuthContext (Flask session state) & ThemeContext (Dark/Bright)
  layouts/                   PublicLayout & DashboardLayout (AppLayouts.jsx)
  pages/                     Landing, Login, Dashboard, ScanProduct, ComplianceResult, History, Reports, etc.
  services/                  Python OCR/compliance/persistence clients, jsPDF report builder, JS tests
scripts/
  runAllTests.js             Unified JS test runner
  verifyComplianceParity.mjs Cross-runtime JS vs Python compliance parity suite
```

---

## Legal Disclaimer

This system provides automated preliminary compliance screening based on available label images and extracted declarations. It is intended for academic demonstration and screening assistance only and does not constitute official Legal Metrology certification or a legally binding determination.

**NetQ Check is not a legal authority.**
