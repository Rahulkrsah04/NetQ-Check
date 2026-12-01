# NetQ Check — Python Backend

Flask + Gunicorn backend powering OpenCV preprocessing, Tesseract OCR extraction, declaration parsing, canonical data normalization, Legal Metrology compliance evaluation (`PC_RULES_2011_V1`), SQLite persistence, server-side authentication/RBAC, and production Vite SPA serving.

## Setup

```bash
cd python-backend
pip install -r requirements.txt
python app.py
```

Default local address: `http://127.0.0.1:5001` (configure via `PORT` and `TESSERACT_CMD`).

## Key Modules

- `app.py` — Flask app, API routes, `ProxyFix`, safe error handlers, and `dist/` SPA static serving
- `auth_service.py` — SQLite `users` auth, salted password hashing, HMAC-SHA256 cookies/Bearer tokens, RBAC
- `security.py` — CORS allowlist (`ALLOWED_ORIGINS`), sliding-window rate limiter, security headers
- `image_processor.py` — Controlled OpenCV preprocessing and upload validation
- `ocr/` — `pytesseract` extraction, orientation detection, confidence scoring, coordinate remapping
- `parser/` — Rule-based field extractors, OCR noise guard, multi-image fusion, evidence mapping
- `normalization/` — Canonical units (`g`, `kg`, `mg`, `ml`, `L`, `pieces`), INR prices, dates, contacts
- `compliance/` — `REQ_01`–`REQ_10` rule registry, applicability, validators, assessment engine
- `database/` & `persistence_service.py` — SQLite WAL schema, atomic persistence, SHA-256 on-disk images

## API Endpoints

- `GET /health` & `GET /ocr/health` — Backend DB and Tesseract readiness checks
- `POST /api/auth/login`, `/api/auth/demo-login`, `/api/auth/register`, `/api/auth/logout`, `/api/auth/switch-role`, `GET /api/auth/me`
- `POST /preprocess` — OpenCV label preprocessing (authenticated)
- `POST /ocr/extract`, `/ocr/parse`, `/ocr/normalize` — OCR extraction, parsing, and normalization (authenticated)
- `POST /compliance/evaluate` — Python Legal Metrology compliance evaluation (authenticated)
- `POST /api/inspections`, `GET /api/inspections`, `GET /api/inspections/<target_id>`, `GET /api/images/<image_id>` — Inspection & image persistence (authenticated)
- `GET /api/audit-logs`, `POST /api/migration/localstorage` — Supervisor/Admin restricted endpoints

## Tests

```bash
cd python-backend
python -m unittest discover -p "test_*.py" -v
```
