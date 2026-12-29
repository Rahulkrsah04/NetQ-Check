-- ============================================================
-- NetQ Check — SQLite Database Schema (Phase 10A)
-- All timestamps stored as UTC ISO-8601 strings.
-- Binary image payloads are NOT stored in SQLite; store file_path + sha256.
-- ============================================================

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    description TEXT NOT NULL,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    uid TEXT PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT,
    display_name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('INSPECTOR', 'SUPERVISOR', 'ADMIN')),
    designation TEXT,
    organization TEXT,
    badge_number TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS products (
    product_id TEXT PRIMARY KEY,
    product_name TEXT NOT NULL,
    generic_name TEXT,
    category_id TEXT NOT NULL,
    manufacturer TEXT,
    brand TEXT,
    thumbnail_path TEXT,
    latest_status TEXT CHECK (latest_status IN ('COMPLIANT', 'NON_COMPLIANT', 'NEEDS_REVIEW') OR latest_status IS NULL),
    total_scans INTEGER NOT NULL DEFAULT 0 CHECK (total_scans >= 0),
    last_scanned_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS scans (
    scan_id TEXT PRIMARY KEY,
    product_id TEXT REFERENCES products(product_id) ON DELETE RESTRICT ON UPDATE CASCADE,
    user_id TEXT REFERENCES users(uid) ON DELETE SET NULL ON UPDATE CASCADE,
    user_name TEXT,
    user_role TEXT,
    category TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('COMPLIANT', 'NON_COMPLIANT', 'NEEDS_REVIEW', 'PENDING')),
    rule_set_version TEXT NOT NULL,
    engine_version TEXT NOT NULL,
    raw_ocr_text TEXT,
    raw_ocr_json TEXT,
    normalized_data_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS images (
    image_id TEXT PRIMARY KEY,
    scan_id TEXT NOT NULL REFERENCES scans(scan_id) ON DELETE CASCADE ON UPDATE CASCADE,
    image_type TEXT NOT NULL,
    file_name TEXT,
    file_path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    width INTEGER CHECK (width IS NULL OR width > 0),
    height INTEGER CHECK (height IS NULL OR height > 0),
    quality_score REAL CHECK (quality_score IS NULL OR (quality_score >= 0 AND quality_score <= 100)),
    quality_status TEXT,
    applied_rotation INTEGER NOT NULL DEFAULT 0 CHECK (applied_rotation IN (0, 90, 180, 270)),
    preprocess_meta_json TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS declarations (
    declaration_id TEXT PRIMARY KEY,
    scan_id TEXT NOT NULL REFERENCES scans(scan_id) ON DELETE CASCADE ON UPDATE CASCADE,
    field_key TEXT NOT NULL,
    raw_value TEXT,
    normalized_value TEXT,
    original_value TEXT,
    confidence REAL NOT NULL DEFAULT 0.0 CHECK (confidence >= 0.0 AND confidence <= 1.0),
    status TEXT NOT NULL DEFAULT 'NOT_DETECTED',
    manual_verification_required INTEGER NOT NULL DEFAULT 0 CHECK (manual_verification_required IN (0, 1)),
    rejected_as_noise INTEGER NOT NULL DEFAULT 0 CHECK (rejected_as_noise IN (0, 1)),
    is_manual_edit INTEGER NOT NULL DEFAULT 0 CHECK (is_manual_edit IN (0, 1)),
    source_image_id TEXT REFERENCES images(image_id) ON DELETE SET NULL ON UPDATE CASCADE,
    source_image_type TEXT,
    image_region_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (scan_id, field_key)
);

CREATE TABLE IF NOT EXISTS compliance_rules (
    rule_id TEXT PRIMARY KEY,
    rule_set_version TEXT NOT NULL,
    name TEXT NOT NULL,
    description TEXT,
    category TEXT NOT NULL,
    requirement_type TEXT NOT NULL CHECK (requirement_type IN ('MANDATORY', 'CONDITIONAL', 'INFORMATIONAL')),
    applicability TEXT NOT NULL,
    validation_type TEXT NOT NULL,
    rule_reference TEXT,
    severity TEXT NOT NULL CHECK (severity IN ('HIGH', 'MEDIUM', 'LOW')),
    data_key TEXT,
    applicable_categories_json TEXT,
    required_evidence_json TEXT,
    manual_verification_allowed INTEGER NOT NULL DEFAULT 1 CHECK (manual_verification_allowed IN (0, 1)),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS compliance_assessments (
    assessment_id TEXT PRIMARY KEY,
    scan_id TEXT NOT NULL UNIQUE REFERENCES scans(scan_id) ON DELETE CASCADE ON UPDATE CASCADE,
    product_id TEXT REFERENCES products(product_id) ON DELETE RESTRICT ON UPDATE CASCADE,
    user_id TEXT REFERENCES users(uid) ON DELETE SET NULL ON UPDATE CASCADE,
    overall_status TEXT NOT NULL CHECK (overall_status IN ('COMPLIANT', 'NON_COMPLIANT', 'NEEDS_REVIEW')),
    summary_json TEXT NOT NULL,
    checks_json TEXT NOT NULL,
    issues_json TEXT,
    review_items_json TEXT,
    rule_set_version TEXT NOT NULL,
    engine_version TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS reports (
    report_id TEXT PRIMARY KEY,
    assessment_id TEXT NOT NULL REFERENCES compliance_assessments(assessment_id) ON DELETE CASCADE ON UPDATE CASCADE,
    scan_id TEXT NOT NULL REFERENCES scans(scan_id) ON DELETE CASCADE ON UPDATE CASCADE,
    product_id TEXT REFERENCES products(product_id) ON DELETE RESTRICT ON UPDATE CASCADE,
    generated_by TEXT NOT NULL,
    generated_by_id TEXT REFERENCES users(uid) ON DELETE SET NULL ON UPDATE CASCADE,
    title TEXT NOT NULL,
    pdf_path TEXT,
    pdf_sha256 TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_logs (
    audit_id TEXT PRIMARY KEY,
    user_id TEXT,
    user_name TEXT NOT NULL,
    user_role TEXT NOT NULL,
    action TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    metadata_json TEXT,
    timestamp TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS revoked_tokens (
    jti TEXT PRIMARY KEY,
    expires_at INTEGER NOT NULL,
    revoked_at TEXT NOT NULL
);

-- Indexes for common inspection, compliance, and audit queries
CREATE INDEX IF NOT EXISTS idx_products_category ON products(category_id);
CREATE INDEX IF NOT EXISTS idx_products_status ON products(latest_status);
CREATE INDEX IF NOT EXISTS idx_scans_product_id ON scans(product_id);
CREATE INDEX IF NOT EXISTS idx_scans_status ON scans(status);
CREATE INDEX IF NOT EXISTS idx_scans_created_at ON scans(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_images_scan_id ON images(scan_id);
CREATE INDEX IF NOT EXISTS idx_images_sha256 ON images(sha256);
CREATE INDEX IF NOT EXISTS idx_declarations_scan_id ON declarations(scan_id);
CREATE INDEX IF NOT EXISTS idx_declarations_source_img ON declarations(source_image_id);
CREATE INDEX IF NOT EXISTS idx_rules_version ON compliance_rules(rule_set_version);
CREATE INDEX IF NOT EXISTS idx_assessments_product_id ON compliance_assessments(product_id);
CREATE INDEX IF NOT EXISTS idx_assessments_status ON compliance_assessments(overall_status);
CREATE INDEX IF NOT EXISTS idx_reports_assessment_id ON reports(assessment_id);
CREATE INDEX IF NOT EXISTS idx_reports_scan_id ON reports(scan_id);
CREATE INDEX IF NOT EXISTS idx_audit_timestamp ON audit_logs(timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_audit_action ON audit_logs(action);
CREATE INDEX IF NOT EXISTS idx_audit_entity ON audit_logs(entity_type, entity_id);
CREATE INDEX IF NOT EXISTS idx_revoked_tokens_expires ON revoked_tokens(expires_at);

-- Additive review workflow; existing inspection and evidence records remain unchanged.
CREATE TABLE IF NOT EXISTS inspection_followups (
    scan_id TEXT PRIMARY KEY REFERENCES scans(scan_id) ON DELETE CASCADE,
    status TEXT NOT NULL CHECK (status IN ('OPEN','UNDER_REVIEW','CORRECTIVE_ACTION_REQUIRED','RESOLVED')),
    remarks TEXT NOT NULL,
    updated_by TEXT REFERENCES users(uid) ON DELETE SET NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS image_calibrations (
    image_id TEXT PRIMARY KEY REFERENCES images(image_id) ON DELETE CASCADE,
    reference_pixels REAL NOT NULL CHECK (reference_pixels > 0),
    reference_mm REAL NOT NULL CHECK (reference_mm > 0),
    updated_by TEXT REFERENCES users(uid) ON DELETE SET NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_followup_status ON inspection_followups(status);
