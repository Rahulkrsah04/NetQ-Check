# NetQ-Check review build — architecture and verification

## Architecture
```text
React/Vite (responsive) ── same-origin Flask API ── SQLite (WAL)
              │                 │                        │
              │                 ├─ OpenCV / Tesseract     ├─ users, scans, products
              │                 ├─ parser & normalization├─ images, declarations
              │                 ├─ configured rule engine├─ assessments, reports
              │                 └─ review & export        └─ follow-ups, calibration, audit
              ├─ Optional browser Tesseract
              └─ PDF export + authenticated DOCX/XLSX download
Stored original label images ── authenticated evidence endpoints
```

The authoritative assessment is recomputed in Flask on new inspection saves, rather than accepting a client-computed status. Original images are saved separately from SQLite with SHA-256 hashes. Two additive tables, `inspection_followups` and `image_calibrations`, are created idempotently by the existing schema initializer; existing rows are preserved. No local user database is included in this delivery.

## Requirement traceability

| Requirement | Implementation | Verification / limitation |
|---|---|---|
| Responsive web & mobile app | React pages and responsive CSS | Existing browser report; new UI browser smoke pending |
| Label scanning / mandatory declarations | ScanProduct, OCR routes, parser | Existing OCR and API regression fixtures |
| Rule-based screening | compliance/rule_registry.py, assessment_engine.py | Rule engine regressions; no independent legal certification |
| Missing/non-standard/conflicting values | parser/fusion.py, validators, review flags | Multiple-label fusion and validation tests; cannot determine intent to mislead |
| Font size/readability | inspection_extensions.py, InspectionReviewPanel | Region measurement and stored calibration tests; physical gauge still required |
| PDF report | reportService.js, linked evidence API | PDF consistency tests; new browser photo rendering pending |
| Editable formats | native python-docx / openpyxl exports | Actual Office documents and embedded image archive entries tested |
| Dashboard | Dashboard.jsx + /api/dashboard | Follow-up counts scoped by inspector; existing scan statistics |
| Search/retrieval/history | SQLite APIs, History, Products, Reports | Existing regression suite |
| Supporting evidence | authenticated image retrieval, Office/PDF attachments | Office attachment tests; PDF client retrieval depends on valid session |
| Secure authentication and roles | auth_service.py, security.py, AuthContext | Token, cross-owner, role, CSRF-origin, forged score tests |
| Enforcement tracking | follow-up endpoints, review panel, audit log | Inspector opens a case; supervisor/admin update; no official government action dispatched |
| Deployment documentation | Dockerfile, render.yaml, this document | Review branch CI required before deploying |

## API additions
- `GET /api/inspections/:id/readability`: stored image-based evidence measurements.
- `PUT /api/inspections/:id/calibration`: finite positive reference pixel and millimetre lengths, scoped to the inspection's image; records an audit entry.
- `GET /api/inspections/:id/followup`: latest case and remarks.
- `PATCH /api/inspections/:id/followup`: create OPEN or privileged status update, with audit entry.
- `POST /api/inspections/:id/export/docx` or `/export/xlsx`: document generated from stored assessment, records export in reports and audit.
- `GET /api/dashboard`: includes scoped follow-up counts.

## Local run (Windows)
Install Node 20+, Python 3.11+, and Tesseract OCR with English language data. Use a new directory, or keep a backup of the old source and data.

```powershell
npm ci
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r python-backend/requirements.txt
$env:TESSERACT_CMD = "C:\Program Files\Tesseract-OCR\tesseract.exe"
$env:NETQ_ENABLE_DEMO_AUTH = "false"
cd python-backend
..\.venv\Scripts\python.exe app.py
```

In another terminal at the project root, run `npm run dev`. Open http://localhost:5173 and register a test inspector. Set storage environment variables explicitly if reusing an existing database; do not overwrite that database with test data. Use a private strong authentication secret; the app can create an isolated local secret when unset. To use a real supervisor/admin in production, the system operator must provision credentials securely (do not expose demo sign-in).

## Deployment gate
The Render service currently points at its own production branch. Do not push there first. Push a dedicated review branch, create a PR into the production branch and wait for source and Linux Docker checks. The free-only Render Blueprint avoids any persistent disk or paid database. On Render Free, SQLite and files are lost when the instance is replaced or spins down. The app explicitly warns users when NETQ_EPHEMERAL_STORAGE is true; use it for demonstrations and export reports before the service shuts down. Back up the existing database and images via an authorized process, and confirm storage paths and secret configuration before merging. Deploy only after passing CI; verify health, register/login, upload one label, download reports, and confirm restart persistence. Physical camera and font-gauge checks require actual hardware. No legal compliance certification is claimed.

## Security boundaries
Bearer fallback tokens live in runtime memory; same-origin browser refresh authenticates using the HttpOnly session cookie. State-changing browser requests reject untrusted Origin (including null) or cross-site requests without a trusted Origin. Rate counts are bounded but in-memory and reset after process replacement; multi-worker scaling needs shared limiting. Email password reset requires external delivery infrastructure. The existing Legal Metrology rule configuration must be reviewed against current authoritative rule text before official use.

## Review-build verification results

- Clean npm install, ESLint: zero errors / warnings; 502/502 master JS tests, 6/6 Python pipeline JS tests, 11/11 persistence JS tests, 3/3 report consistency tests, 18/18 JS/Python parity scenarios.
- Python: 77/77 tests (including cross-owner review/export, calibrated measurement, genuine Office artifacts with embedded photos, cross-origin protection, and server-calculated assessment).
- Vite production build passed; npm audit reported 0 advisories.
- Python audit identified one Pillow upstream advisory (CVE-2026-137940, no fix version reported at audit time). The affected ImageMath integer division/modulo operation is not used by this app; still track the upstream fix and reassess before release.
- Local browser re-verification was attempted but Chromium's executable was missing; the alternate Playwright browser download was blocked. Real camera, mobile UI behavior for new components, and PDF client photo rendering still require browser verification.
- GitHub Actions successfully ran both source verification and Linux Docker verification for the Phase 5 snapshot; see PR #1. Free-host storage must not be confused with the persistent Docker volume exercised in CI.
