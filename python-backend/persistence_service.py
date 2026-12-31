"""
NetQ Check — Phase 10G SQLite Persistence & On-Disk Image Storage Service
Provides atomic transaction persistence for scans, products, on-disk images,
declarations, Python compliance assessments, audit logs, and legacy localStorage migration.
"""

from __future__ import annotations

import hashlib
import os
import re
import sqlite3
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from database.db import DatabaseManager, get_default_db_path, utc_now_iso
from database.repositories.base import from_json, require_non_empty_str, to_json, translate_sqlite_error


ALLOWED_IMAGE_EXTENSIONS = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
}

MIME_TO_EXTENSION = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/webp": ".webp",
    "image/bmp": ".bmp",
    "image/tiff": ".tiff",
}


MAX_IMAGE_UPLOAD_BYTES = 12 * 1024 * 1024  # 12 MB per uploaded image file


class PersistenceValidationError(ValueError):
    """Raised when incoming inspection or image data fails validation."""


class UnauthorizedRecordError(PermissionError):
    """Raised when a scoped user tries to link or modify another user's record."""


class DuplicateInspectionError(ValueError):
    """Raised when an inspection with the same scan_id or assessment_id already exists."""

    def __init__(self, message: str, existing_scan_id: Optional[str] = None, existing_assessment_id: Optional[str] = None):
        super().__init__(message)
        self.existing_scan_id = existing_scan_id
        self.existing_assessment_id = existing_assessment_id


def get_uploads_dir() -> Path:
    env_dir = os.environ.get("NETQ_UPLOADS_DIR")
    base = Path(env_dir) if env_dir else (Path(__file__).resolve().parent / "uploads" / "images")
    base.mkdir(parents=True, exist_ok=True)
    return base.resolve()


def get_database_manager() -> DatabaseManager:
    db_path = os.environ.get("NETQ_DB_PATH") or get_default_db_path()
    manager = DatabaseManager(db_path)
    manager.initialize()
    return manager


def _sanitize_segment(value: str, fallback: str = "item") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", (value or "").strip())
    cleaned = cleaned.strip("._-")
    return cleaned or fallback


def _resolve_extension(filename: Optional[str], content_type: Optional[str]) -> str:
    if filename:
        ext = Path(filename).suffix.lower()
        if ext in ALLOWED_IMAGE_EXTENSIONS:
            return ext
    if content_type:
        ct = content_type.split(";")[0].strip().lower()
        if ct in MIME_TO_EXTENSION:
            return MIME_TO_EXTENSION[ct]
    return ".png"


def _clamp_confidence(value: Any) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return 0.0
    if 1.0 < num <= 100.0:
        num = num / 100.0
    return max(0.0, min(1.0, num))


def _normalize_db_status(status_val: Any) -> str:
    raw = str(status_val or "").strip().upper()
    if raw == "COMPLIANT":
        return "COMPLIANT"
    if raw == "NON_COMPLIANT":
        return "NON_COMPLIANT"
    if raw in ("NEEDS_REVIEW", "REVIEW_REQUIRED", "REVIEW"):
        return "NEEDS_REVIEW"
    return "NEEDS_REVIEW"


def _resolve_valid_user_id(conn: sqlite3.Connection, candidate_uid: Optional[str]) -> Optional[str]:
    if not candidate_uid:
        return None
    row = conn.execute("SELECT uid FROM users WHERE uid = ?", (str(candidate_uid),)).fetchone()
    return str(row["uid"]) if row else None


def _normalize_declarations_list(scan_id: str, declarations_input: Any) -> List[Dict[str, Any]]:
    """Convert either a dict keyed by field_key or a list of declaration objects into SQLite rows."""
    items: List[Dict[str, Any]] = []
    if isinstance(declarations_input, dict):
        entries = list(declarations_input.items())
    elif isinstance(declarations_input, list):
        entries = [(entry.get("fieldKey") or entry.get("field_key"), entry) for entry in declarations_input if isinstance(entry, dict)]
    else:
        return items

    for raw_key, entry in entries:
        if not raw_key or not isinstance(entry, dict):
            continue
        field_key = str(raw_key).strip()
        if not field_key:
            continue

        is_manual_edit = bool(entry.get("isManualEdit") or entry.get("is_manual_edit") or entry.get("manualOverride"))

        if is_manual_edit and "value" in entry:
            raw_val = entry.get("value")
            norm_val = entry.get("normalizedValue")
            if norm_val is None:
                norm_val = entry.get("normalized_value")
            if norm_val is None:
                norm_val = raw_val
        else:
            raw_val = entry.get("rawValue")
            if raw_val is None:
                raw_val = entry.get("raw_value")
            if raw_val is None:
                raw_val = entry.get("value")

            norm_val = entry.get("normalizedValue")
            if norm_val is None:
                norm_val = entry.get("normalized_value")
            if norm_val is None:
                norm_val = entry.get("value")

        orig_val = entry.get("originalValue")
        if orig_val is None:
            orig_val = entry.get("original_value")
        if orig_val is None:
            orig_val = raw_val

        status = str(entry.get("status") or ("MANUALLY_VERIFIED" if is_manual_edit else "NOT_DETECTED"))
        image_region = entry.get("imageRegion")
        if image_region is None:
            image_region = entry.get("image_region")
        if image_region is None and isinstance(entry.get("evidence"), dict):
            image_region = entry["evidence"].get("bbox") or entry["evidence"].get("boundingBox")

        src_img_id = entry.get("sourceImageId") or entry.get("source_image_id")
        if not src_img_id and isinstance(entry.get("evidence"), dict):
            src_img_id = entry["evidence"].get("sourceImageId")

        src_img_type = entry.get("sourceImageType") or entry.get("source_image_type")
        if not src_img_type and isinstance(entry.get("evidence"), dict):
            src_img_type = entry["evidence"].get("sourceImageType")

        decl_id = entry.get("declarationId") or entry.get("declaration_id") or f"DECL-{scan_id}-{field_key}"
        items.append(
            {
                "declaration_id": str(decl_id),
                "scan_id": scan_id,
                "field_key": field_key,
                "raw_value": None if raw_val is None else str(raw_val),
                "normalized_value": None if norm_val is None else str(norm_val),
                "original_value": None if orig_val is None else str(orig_val),
                "confidence": _clamp_confidence(entry.get("confidence", 0.0)),
                "status": status,
                "manual_verification_required": bool(
                    entry.get("manualVerificationRequired") or entry.get("manual_verification_required")
                ),
                "rejected_as_noise": bool(entry.get("rejectedAsNoise") or entry.get("rejected_as_noise")),
                "is_manual_edit": is_manual_edit,
                "source_image_id": None if src_img_id is None else str(src_img_id),
                "source_image_type": None if src_img_type is None else str(src_img_type),
                "image_region": image_region,
            }
        )
    return items


def _detect_image_extension_from_bytes(image_bytes: bytes) -> Optional[str]:
    """Verify binary image signature via magic bytes so non-image payloads cannot be written."""
    if len(image_bytes) < 4:
        return None
    if image_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if image_bytes.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if len(image_bytes) >= 12 and image_bytes[:4] == b"RIFF" and image_bytes[8:12] == b"WEBP":
        return ".webp"
    if image_bytes.startswith(b"BM"):
        return ".bmp"
    if image_bytes.startswith((b"II*\x00", b"MM\x00*")):
        return ".tiff"
    return None


def _write_image_to_disk(
    uploads_dir: Path,
    scan_id: str,
    image_id: str,
    image_bytes: bytes,
    filename: Optional[str],
    content_type: Optional[str],
) -> Tuple[Path, str]:
    if not image_bytes:
        raise PersistenceValidationError(f"Uploaded image '{image_id}' is empty.")
    if len(image_bytes) > MAX_IMAGE_UPLOAD_BYTES:
        raise PersistenceValidationError(
            f"Uploaded image '{image_id}' exceeds the {MAX_IMAGE_UPLOAD_BYTES // (1024 * 1024)} MB per-file limit."
        )

    detected_ext = _detect_image_extension_from_bytes(image_bytes)
    if detected_ext is None:
        raise PersistenceValidationError(
            f"Uploaded image '{image_id}' is corrupted or not a supported PNG, JPG, WEBP, BMP, or TIFF image."
        )

    safe_scan = _sanitize_segment(scan_id, "scan")
    safe_img = _sanitize_segment(image_id, "img")
    ext = detected_ext or _resolve_extension(filename, content_type)
    scan_dir = (uploads_dir / safe_scan).resolve()
    if uploads_dir not in scan_dir.parents and scan_dir != uploads_dir:
        raise PersistenceValidationError("Invalid scan upload directory.")
    scan_dir.mkdir(parents=True, exist_ok=True)

    target_path = (scan_dir / f"{safe_img}{ext}").resolve()
    if scan_dir not in target_path.parents:
        raise PersistenceValidationError("Invalid image file path.")

    sha256 = hashlib.sha256(image_bytes).hexdigest()
    target_path.write_bytes(image_bytes)
    return target_path, sha256


def _cleanup_written_files(paths: List[Path], uploads_dir: Path) -> None:
    for path in paths:
        try:
            if path.exists() and path.is_file():
                path.unlink()
            parent = path.parent
            if parent.exists() and parent != uploads_dir and not any(parent.iterdir()):
                parent.rmdir()
        except OSError:
            pass


def _build_image_public_url(image_id: str) -> str:
    return f"/api/images/{image_id}"


def save_complete_inspection(
    payload: Dict[str, Any],
    uploaded_files: Optional[Dict[str, Tuple[str, bytes, Optional[str]]]] = None,
    *,
    db_manager: Optional[DatabaseManager] = None,
    uploads_dir: Optional[Path] = None,
    owner_scope_uid: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Atomically persist product, scan, on-disk images, declarations,
    Python compliance assessment, and audit log in a single SQLite transaction.
    Rolls back all DB writes and deletes newly written files on any error.
    """
    db = db_manager or get_database_manager()
    img_root = uploads_dir or get_uploads_dir()
    uploaded_files = uploaded_files or {}
    now = utc_now_iso()

    scan_input = payload.get("scan") if isinstance(payload.get("scan"), dict) else {}
    product_input = payload.get("product") if isinstance(payload.get("product"), dict) else {}
    assessment_input = payload.get("assessment") if isinstance(payload.get("assessment"), dict) else {}
    actor = payload.get("actor") if isinstance(payload.get("actor"), dict) else {}
    images_meta = payload.get("images") if isinstance(payload.get("images"), list) else []

    if not assessment_input:
        raise PersistenceValidationError("Missing 'assessment' object from Python compliance evaluation.")

    raw_overall_status = assessment_input.get("overallStatus") or assessment_input.get("overall_status")
    require_non_empty_str(raw_overall_status, "overallStatus")
    db_overall_status = _normalize_db_status(raw_overall_status)

    scan_id = str(
        scan_input.get("scanId")
        or scan_input.get("scan_id")
        or payload.get("scanId")
        or payload.get("scan_id")
        or f"SCAN-{uuid.uuid4().hex[:12].upper()}"
    ).strip()
    assessment_id = str(
        assessment_input.get("assessmentId")
        or assessment_input.get("assessment_id")
        or f"ASM-{uuid.uuid4().hex[:12].upper()}"
    ).strip()
    category = str(
        scan_input.get("category")
        or assessment_input.get("category")
        or payload.get("category")
        or "GENERAL_PACKAGED"
    ).strip()

    # Check duplicate scan_id or assessment_id before writing files
    conn = db.connect()
    try:
        existing_scan = conn.execute("SELECT scan_id FROM scans WHERE scan_id = ?", (scan_id,)).fetchone()
        if existing_scan:
            existing_asm = conn.execute(
                "SELECT assessment_id FROM compliance_assessments WHERE scan_id = ?", (scan_id,)
            ).fetchone()
            raise DuplicateInspectionError(
                f"Scan '{scan_id}' has already been persisted.",
                existing_scan_id=scan_id,
                existing_assessment_id=existing_asm["assessment_id"] if existing_asm else None,
            )
        existing_asm_row = conn.execute(
            "SELECT assessment_id, scan_id FROM compliance_assessments WHERE assessment_id = ?",
            (assessment_id,),
        ).fetchone()
        if existing_asm_row:
            raise DuplicateInspectionError(
                f"Assessment '{assessment_id}' has already been persisted.",
                existing_scan_id=existing_asm_row["scan_id"],
                existing_assessment_id=assessment_id,
            )
    finally:
        conn.close()

    # Write uploaded image binaries to disk first (tracked for cleanup on rollback)
    written_paths: List[Path] = []
    image_rows: List[Dict[str, Any]] = []
    seen_image_ids = set()

    for idx, meta in enumerate(images_meta):
        if not isinstance(meta, dict):
            continue
        image_id = str(meta.get("imageId") or meta.get("image_id") or f"IMG-{idx + 1:02d}").strip()
        unique_image_id = f"{scan_id}__{image_id}" if not image_id.startswith(f"{scan_id}__") else image_id
        if unique_image_id in seen_image_ids:
            continue
        seen_image_ids.add(unique_image_id)

        file_tuple = uploaded_files.get(image_id) or uploaded_files.get(unique_image_id)
        if file_tuple is not None:
            orig_name, raw_bytes, mime_type = file_tuple
            disk_path, sha256 = _write_image_to_disk(
                img_root, scan_id, unique_image_id, raw_bytes, orig_name or meta.get("fileName"), mime_type
            )
            written_paths.append(disk_path)
            file_path_str = str(disk_path)
            file_name = orig_name or meta.get("fileName") or disk_path.name
        else:
            file_path_str = str(meta.get("filePath") or meta.get("file_path") or "").strip()
            if not file_path_str or file_path_str.startswith("data:") or file_path_str.startswith("blob:"):
                _cleanup_written_files(written_paths, img_root)
                raise PersistenceValidationError(
                    f"Image '{image_id}' must be uploaded as binary file data (data:/blob: URLs are not permitted)."
                )
            expected_scan_dir = (img_root / _sanitize_segment(scan_id, "scan")).resolve()
            resolved_existing = Path(file_path_str).expanduser().resolve()
            if (
                (expected_scan_dir not in resolved_existing.parents)
                or not resolved_existing.is_file()
            ):
                _cleanup_written_files(written_paths, img_root)
                raise PersistenceValidationError(
                    f"Image '{image_id}' must reference a binary upload belonging to scan '{scan_id}'."
                )
            file_path_str = str(resolved_existing)
            sha256 = meta.get("sha256")
            file_name = meta.get("fileName") or meta.get("file_name") or resolved_existing.name

        image_rows.append(
            {
                "image_id": unique_image_id,
                "logical_image_id": image_id,
                "scan_id": scan_id,
                "image_type": str(meta.get("imageType") or meta.get("image_type") or "Front Label"),
                "file_name": file_name,
                "file_path": file_path_str,
                "sha256": sha256,
                "width": meta.get("width"),
                "height": meta.get("height"),
                "quality_score": meta.get("qualityScore") if meta.get("qualityScore") is not None else meta.get("quality_score"),
                "quality_status": meta.get("qualityStatus") or meta.get("quality_status"),
                "applied_rotation": int(meta.get("appliedRotation") or meta.get("applied_rotation") or 0),
                "preprocess_meta": meta.get("preprocessMeta") or meta.get("preprocess_meta") or {},
                "created_at": now,
            }
        )

    for key, (orig_name, raw_bytes, mime_type) in uploaded_files.items():
        unique_image_id = f"{scan_id}__{key}" if not key.startswith(f"{scan_id}__") else key
        if unique_image_id in seen_image_ids:
            continue
        seen_image_ids.add(unique_image_id)
        disk_path, sha256 = _write_image_to_disk(img_root, scan_id, unique_image_id, raw_bytes, orig_name, mime_type)
        written_paths.append(disk_path)
        image_rows.append(
            {
                "image_id": unique_image_id,
                "logical_image_id": key,
                "scan_id": scan_id,
                "image_type": "Additional Label",
                "file_name": orig_name or disk_path.name,
                "file_path": str(disk_path),
                "sha256": sha256,
                "width": None,
                "height": None,
                "quality_score": None,
                "quality_status": None,
                "applied_rotation": 0,
                "preprocess_meta": {},
                "created_at": now,
            }
        )

    logical_to_unique = {row["logical_image_id"]: row["image_id"] for row in image_rows}
    declarations_rows = _normalize_declarations_list(scan_id, payload.get("declarations"))
    for decl in declarations_rows:
        src = decl.get("source_image_id")
        if src is None:
            continue
        # Only link images belonging to this inspection. OCR may retain a
        # removed/replaced image ID or a logical ID from an earlier scan.
        resolved = logical_to_unique.get(src)
        if resolved is None and src in seen_image_ids:
            resolved = src
        if resolved is None and f"{scan_id}__{src}" in seen_image_ids:
            resolved = f"{scan_id}__{src}"
        decl["source_image_id"] = resolved
        if resolved is None:
            # Preserve the declaration and its assessment, but do not claim
            # visual evidence from an unavailable or unrelated image.
            decl["source_image_type"] = None
            decl["image_region"] = None

    product_id: Optional[str] = None
    if product_input:
        product_id = str(product_input.get("productId") or product_input.get("product_id") or "").strip() or None
        if not product_id and (product_input.get("name") or product_input.get("productName")):
            product_id = f"PRD-{uuid.uuid4().hex[:10].upper()}"

    candidate_uid = actor.get("userId") or actor.get("user_id") or scan_input.get("scannedById")
    user_name = str(actor.get("userName") or actor.get("user_name") or scan_input.get("scannedBy") or "Inspector")
    user_role = str(actor.get("userRole") or actor.get("user_role") or "INSPECTOR")

    raw_ocr_data = scan_input.get("rawOcrData") or scan_input.get("raw_ocr_data") or {}
    raw_ocr_text = scan_input.get("rawOcrText") or scan_input.get("raw_ocr_text") or ""
    normalized_data = scan_input.get("normalizedData") or scan_input.get("normalized_data") or payload.get("declarations") or {}

    rule_set_version = str(
        assessment_input.get("ruleSetVersion") or assessment_input.get("rule_set_version") or "PC_RULES_2011_V1"
    )
    engine_version = str(
        assessment_input.get("engineVersion") or assessment_input.get("engine_version") or "python-10f"
    )
    compliance_score = float(
        assessment_input.get("complianceScore")
        if assessment_input.get("complianceScore") is not None
        else assessment_input.get("compliance_score", 0.0)
    )
    summary_obj = dict(assessment_input.get("summary") or {})
    summary_obj.setdefault("complianceScore", compliance_score)
    summary_obj["originalOverallStatus"] = str(raw_overall_status)

    try:
        with db.transaction() as conn:
            resolved_uid = _resolve_valid_user_id(conn, candidate_uid)

            # 1. Upsert product if provided
            if product_id:
                existing_prod = conn.execute(
                    "SELECT product_id, total_scans FROM products WHERE product_id = ?", (product_id,)
                ).fetchone()
                prod_name = str(
                    product_input.get("productName")
                    or product_input.get("name")
                    or "Unnamed Product"
                ).strip()
                prod_brand = product_input.get("brand")
                prod_mfr = product_input.get("manufacturer")
                prod_cat = str(product_input.get("categoryId") or product_input.get("category") or category)
                prod_generic = product_input.get("genericName") or product_input.get("generic_name")
                first_thumb = image_rows[0]["file_path"] if image_rows else product_input.get("thumbnailPath")

                if existing_prod:
                    if owner_scope_uid:
                        foreign_scan = conn.execute(
                            "SELECT 1 FROM scans WHERE product_id = ? AND COALESCE(user_id, '') != ? LIMIT 1",
                            (product_id, str(owner_scope_uid)),
                        ).fetchone()
                        if foreign_scan is not None:
                            raise UnauthorizedRecordError(
                                f"Inspector is not authorized to update product '{product_id}'."
                            )
                    new_total = int(existing_prod["total_scans"] or 0) + 1
                    conn.execute(
                        """
                        UPDATE products
                        SET product_name = ?, generic_name = ?, category_id = ?, manufacturer = ?, brand = ?,
                            thumbnail_path = COALESCE(?, thumbnail_path), latest_status = ?,
                            total_scans = ?, last_scanned_at = ?, updated_at = ?
                        WHERE product_id = ?
                        """,
                        (
                            prod_name,
                            prod_generic,
                            prod_cat,
                            prod_mfr,
                            prod_brand,
                            first_thumb,
                            db_overall_status,
                            new_total,
                            now,
                            now,
                            product_id,
                        ),
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO products (
                            product_id, product_name, generic_name, category_id, manufacturer, brand,
                            thumbnail_path, latest_status, total_scans, last_scanned_at, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            product_id,
                            prod_name,
                            prod_generic,
                            prod_cat,
                            prod_mfr,
                            prod_brand,
                            first_thumb,
                            db_overall_status,
                            1,
                            now,
                            now,
                            now,
                        ),
                    )

            # 2. Insert scan
            conn.execute(
                """
                INSERT INTO scans (
                    scan_id, product_id, user_id, user_name, user_role, category, status,
                    rule_set_version, engine_version, raw_ocr_text, raw_ocr_json, normalized_data_json,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    scan_id,
                    product_id,
                    resolved_uid,
                    user_name,
                    user_role,
                    category,
                    db_overall_status,
                    rule_set_version,
                    engine_version,
                    raw_ocr_text,
                    to_json(raw_ocr_data, {}),
                    to_json(normalized_data, {}),
                    scan_input.get("createdAt") or now,
                    now,
                ),
            )

            # 3. Insert images
            for img in image_rows:
                conn.execute(
                    """
                    INSERT INTO images (
                        image_id, scan_id, image_type, file_name, file_path, sha256,
                        width, height, quality_score, quality_status, applied_rotation,
                        preprocess_meta_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        img["image_id"],
                        scan_id,
                        img["image_type"],
                        img["file_name"],
                        img["file_path"],
                        img["sha256"],
                        img["width"],
                        img["height"],
                        img["quality_score"],
                        img["quality_status"],
                        img["applied_rotation"],
                        to_json(img["preprocess_meta"], {}),
                        img["created_at"],
                    ),
                )

            # 4. Insert declarations
            for decl in declarations_rows:
                conn.execute(
                    """
                    INSERT INTO declarations (
                        declaration_id, scan_id, field_key, raw_value, normalized_value, original_value,
                        confidence, status, manual_verification_required, rejected_as_noise, is_manual_edit,
                        source_image_id, source_image_type, image_region_json, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        decl["declaration_id"],
                        scan_id,
                        decl["field_key"],
                        decl["raw_value"],
                        decl["normalized_value"],
                        decl["original_value"],
                        decl["confidence"],
                        decl["status"],
                        1 if decl["manual_verification_required"] else 0,
                        1 if decl["rejected_as_noise"] else 0,
                        1 if decl["is_manual_edit"] else 0,
                        decl["source_image_id"],
                        decl["source_image_type"],
                        to_json(decl["image_region"], None),
                        now,
                        now,
                    ),
                )

            # 5. Insert compliance assessment
            conn.execute(
                """
                INSERT INTO compliance_assessments (
                    assessment_id, scan_id, product_id, user_id, overall_status,
                    summary_json, checks_json, issues_json, review_items_json,
                    rule_set_version, engine_version, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    assessment_id,
                    scan_id,
                    product_id,
                    resolved_uid,
                    db_overall_status,
                    to_json(summary_obj, {}),
                    to_json(assessment_input.get("checks"), []),
                    to_json(assessment_input.get("issues"), []),
                    to_json(assessment_input.get("reviewItems") or assessment_input.get("review_items"), []),
                    rule_set_version,
                    engine_version,
                    assessment_input.get("assessedAt") or assessment_input.get("created_at") or now,
                ),
            )

            # 6. Record audit log
            audit_id = f"AUD-{uuid.uuid4().hex[:12].upper()}"
            conn.execute(
                """
                INSERT INTO audit_logs (
                    audit_id, user_id, user_name, user_role,
                    action, entity_type, entity_id, metadata_json, timestamp
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    audit_id,
                    resolved_uid,
                    user_name,
                    user_role,
                    "INSPECTION_SAVED",
                    "ASSESSMENT",
                    assessment_id,
                    to_json(
                        {
                            "scanId": scan_id,
                            "productId": product_id,
                            "overallStatus": str(raw_overall_status),
                            "complianceScore": compliance_score,
                            "imageCount": len(image_rows),
                            "declarationCount": len(declarations_rows),
                        },
                        {},
                    ),
                    now,
                ),
            )
    except sqlite3.IntegrityError as exc:
        _cleanup_written_files(written_paths, img_root)
        raise translate_sqlite_error(exc, "save_complete_inspection") from exc
    except Exception:
        _cleanup_written_files(written_paths, img_root)
        raise

    result = get_inspection(assessment_id, db_manager=db)
    if result is None:
        raise RuntimeError(f"Saved inspection '{assessment_id}' could not be reloaded.")
    return result


def list_inspections(
    *,
    search: str = "",
    category: str = "ALL",
    status: str = "ALL",
    user_id: Optional[str] = None,
    limit: int = 200,
    db_manager: Optional[DatabaseManager] = None,
) -> List[Dict[str, Any]]:
    db = db_manager or get_database_manager()
    clauses: List[str] = []
    params: List[Any] = []

    if user_id:
        clauses.append("s.user_id = ?")
        params.append(str(user_id))
    if category and category != "ALL":
        clauses.append("s.category = ?")
        params.append(category)
    if status and status != "ALL":
        clauses.append("a.overall_status = ?")
        params.append(_normalize_db_status(status))
    if search and search.strip():
        like = f"%{search.strip()}%"
        clauses.append(
            "(s.scan_id LIKE ? OR a.assessment_id LIKE ? OR p.product_name LIKE ? OR p.brand LIKE ? OR s.user_name LIKE ?)"
        )
        params.extend([like, like, like, like, like])

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(max(1, int(limit)))

    conn = db.connect()
    try:
        rows = conn.execute(
            f"""
            SELECT
                s.scan_id,
                s.product_id,
                s.category,
                s.user_name,
                s.user_id,
                s.status AS scan_status,
                s.created_at AS scan_created_at,
                p.product_name,
                p.brand AS product_brand,
                p.manufacturer AS product_manufacturer,
                a.assessment_id,
                a.overall_status,
                a.summary_json,
                a.rule_set_version,
                a.engine_version,
                a.created_at AS assessed_at,
                (SELECT COUNT(*) FROM images i WHERE i.scan_id = s.scan_id) AS image_count,
                (SELECT COUNT(*) FROM declarations d WHERE d.scan_id = s.scan_id) AS declaration_count
            FROM scans s
            LEFT JOIN products p ON p.product_id = s.product_id
            LEFT JOIN compliance_assessments a ON a.scan_id = s.scan_id
            {where_sql}
            ORDER BY s.created_at DESC
            LIMIT ?
            """,
            params,
        ).fetchall()

        results: List[Dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            summary = from_json(item.pop("summary_json", None), {})
            display_status = summary.get("originalOverallStatus") or item["overall_status"] or "PENDING"
            results.append(
                {
                    "scanId": item["scan_id"],
                    "assessmentId": item["assessment_id"],
                    "productId": item["product_id"],
                    "productName": item["product_name"] or "Unnamed Product",
                    "brand": item["product_brand"] or "",
                    "manufacturer": item["product_manufacturer"] or "",
                    "category": item["category"],
                    "scannedBy": item["user_name"] or "Inspector",
                    "scannedById": item["user_id"],
                    "scanStatus": item["scan_status"],
                    "overallStatus": display_status,
                    "complianceScore": summary.get("complianceScore", 0),
                    "summary": summary,
                    "ruleSetVersion": item["rule_set_version"],
                    "engineVersion": item["engine_version"],
                    "createdAt": item["scan_created_at"],
                    "assessedAt": item["assessed_at"],
                    "imageCount": item["image_count"],
                    "declarationCount": item["declaration_count"],
                }
            )
        return results
    finally:
        conn.close()


def get_inspection(
    target_id: str,
    *,
    db_manager: Optional[DatabaseManager] = None,
) -> Optional[Dict[str, Any]]:
    db = db_manager or get_database_manager()
    conn = db.connect()
    try:
        asm_row = conn.execute(
            "SELECT * FROM compliance_assessments WHERE assessment_id = ? OR scan_id = ?",
            (target_id, target_id),
        ).fetchone()
        scan_id = asm_row["scan_id"] if asm_row else target_id

        scan_row = conn.execute("SELECT * FROM scans WHERE scan_id = ?", (scan_id,)).fetchone()
        if not scan_row:
            return None

        product_row = None
        if scan_row["product_id"]:
            product_row = conn.execute(
                "SELECT * FROM products WHERE product_id = ?", (scan_row["product_id"],)
            ).fetchone()

        image_rows = conn.execute(
            "SELECT * FROM images WHERE scan_id = ? ORDER BY created_at ASC", (scan_id,)
        ).fetchall()
        decl_rows = conn.execute(
            "SELECT * FROM declarations WHERE scan_id = ? ORDER BY field_key ASC", (scan_id,)
        ).fetchall()

        scan_data = {
            "scanId": scan_row["scan_id"],
            "productId": scan_row["product_id"],
            "category": scan_row["category"],
            "scannedBy": scan_row["user_name"] or "Inspector",
            "scannedById": scan_row["user_id"],
            "status": scan_row["status"],
            "rawOcrText": scan_row["raw_ocr_text"],
            "rawOcrData": from_json(scan_row["raw_ocr_json"], {}),
            "normalizedData": from_json(scan_row["normalized_data_json"], {}),
            "createdAt": scan_row["created_at"],
            "updatedAt": scan_row["updated_at"],
        }

        product_data = None
        if product_row:
            product_data = {
                "productId": product_row["product_id"],
                "name": product_row["product_name"],
                "productName": product_row["product_name"],
                "genericName": product_row["generic_name"],
                "brand": product_row["brand"],
                "category": product_row["category_id"],
                "manufacturer": product_row["manufacturer"],
                "latestStatus": product_row["latest_status"],
                "totalScans": product_row["total_scans"],
                "createdAt": product_row["created_at"],
                "updatedAt": product_row["updated_at"],
            }

        images_list: List[Dict[str, Any]] = []
        for row in image_rows:
            img_id = row["image_id"]
            logical_id = img_id.split("__", 1)[1] if img_id.startswith(f"{scan_id}__") else img_id
            images_list.append(
                {
                    "imageId": img_id,
                    "logicalImageId": logical_id,
                    "scanId": row["scan_id"],
                    "imageType": row["image_type"],
                    "fileName": row["file_name"],
                    "sha256": row["sha256"],
                    "width": row["width"],
                    "height": row["height"],
                    "qualityScore": row["quality_score"],
                    "qualityStatus": row["quality_status"],
                    "appliedRotation": row["applied_rotation"],
                    "preprocessMeta": from_json(row["preprocess_meta_json"], {}),
                    "url": _build_image_public_url(img_id),
                    "createdAt": row["created_at"],
                }
            )

        declarations_map: Dict[str, Dict[str, Any]] = {}
        declarations_list: List[Dict[str, Any]] = []
        for row in decl_rows:
            region = from_json(row["image_region_json"], None)
            is_rejected = bool(row["rejected_as_noise"])
            status_val = str(row["status"] or "NOT_DETECTED")
            display_val = (
                None
                if (is_rejected or status_val == "NOT_DETECTED")
                else (row["normalized_value"] if row["normalized_value"] is not None else row["raw_value"])
            )
            is_manual = bool(row["is_manual_edit"])
            item = {
                "declarationId": row["declaration_id"],
                "scanId": row["scan_id"],
                "fieldKey": row["field_key"],
                "value": display_val,
                "rawValue": row["raw_value"],
                "normalizedValue": row["normalized_value"],
                "originalValue": row["original_value"],
                "confidence": row["confidence"],
                "status": status_val,
                "manualVerificationRequired": bool(row["manual_verification_required"]),
                "rejectedAsNoise": is_rejected,
                "isManualEdit": is_manual,
                "manualOverride": is_manual,
                "sourceImageId": row["source_image_id"],
                "sourceImageType": row["source_image_type"],
                "imageRegion": region,
                "createdAt": row["created_at"],
                "updatedAt": row["updated_at"],
            }
            declarations_map[row["field_key"]] = item
            declarations_list.append(item)

        assessment_data = None
        if asm_row:
            summary = from_json(asm_row["summary_json"], {})
            assessment_data = {
                "assessmentId": asm_row["assessment_id"],
                "scanId": asm_row["scan_id"],
                "productId": asm_row["product_id"],
                "category": scan_row["category"],
                "overallStatus": summary.get("originalOverallStatus") or asm_row["overall_status"],
                "complianceScore": summary.get("complianceScore", 0),
                "summary": summary,
                "checks": from_json(asm_row["checks_json"], []),
                "issues": from_json(asm_row["issues_json"], []),
                "reviewItems": from_json(asm_row["review_items_json"], []),
                "ruleSetVersion": asm_row["rule_set_version"],
                "engineVersion": asm_row["engine_version"],
                "assessedAt": asm_row["created_at"],
            }

        return {
            "scan": scan_data,
            "product": product_data,
            "images": images_list,
            "declarations": declarations_map,
            "declarationList": declarations_list,
            "assessment": assessment_data,
        }
    finally:
        conn.close()


def get_image_record(
    image_id: str,
    *,
    db_manager: Optional[DatabaseManager] = None,
    uploads_dir: Optional[Path] = None,
) -> Optional[Dict[str, Any]]:
    db = db_manager or get_database_manager()
    img_root = uploads_dir or get_uploads_dir()
    conn = db.connect()
    try:
        row = conn.execute(
            """
            SELECT i.*, s.user_id AS owner_user_id
            FROM images i
            JOIN scans s ON s.scan_id = i.scan_id
            WHERE i.image_id = ?
            """,
            (image_id,),
        ).fetchone()
        if not row:
            return None
        file_path = Path(row["file_path"]).resolve()
        if img_root not in file_path.parents and file_path.parent != img_root:
            return None
        if not file_path.is_file():
            return None
        ext = file_path.suffix.lower()
        return {
            "imageId": row["image_id"],
            "scanId": row["scan_id"],
            "ownerUserId": row["owner_user_id"],
            "filePath": str(file_path),
            "fileName": row["file_name"] or file_path.name,
            "mimeType": ALLOWED_IMAGE_EXTENSIONS.get(ext, "application/octet-stream"),
            "sha256": row["sha256"],
        }
    finally:
        conn.close()


def migrate_legacy_localstorage(
    payload: Dict[str, Any],
    *,
    actor: Optional[Dict[str, Any]] = None,
    db_manager: Optional[DatabaseManager] = None,
) -> Dict[str, Any]:
    """
    Explicit migration path for legacy localStorage products, scans, and assessments.
    Intentionally excludes auth/session/user credentials and never stores Base64 image blobs.
    Idempotent: existing product_ids, scan_ids, and assessment_ids are skipped safely.
    """
    db = db_manager or get_database_manager()
    now = utc_now_iso()
    actor = actor or {}
    products = payload.get("products") if isinstance(payload.get("products"), list) else []
    scans = payload.get("scans") if isinstance(payload.get("scans"), list) else []
    assessments = payload.get("assessments") if isinstance(payload.get("assessments"), list) else []

    assessments_by_scan: Dict[str, Dict[str, Any]] = {}
    for asm in assessments:
        if isinstance(asm, dict) and asm.get("scanId"):
            assessments_by_scan[str(asm["scanId"])] = asm

    migrated_products = 0
    migrated_scans = 0
    migrated_assessments = 0
    skipped_scans = 0

    with db.transaction() as conn:
        for prod in products:
            if not isinstance(prod, dict):
                continue
            pid = str(prod.get("productId") or prod.get("id") or "").strip()
            if not pid:
                continue
            exists = conn.execute("SELECT 1 FROM products WHERE product_id = ?", (pid,)).fetchone()
            if exists:
                continue
            conn.execute(
                """
                INSERT INTO products (
                    product_id, product_name, generic_name, category_id, manufacturer, brand,
                    thumbnail_path, latest_status, total_scans, last_scanned_at, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pid,
                    str(prod.get("productName") or prod.get("name") or "Legacy Product"),
                    prod.get("genericName"),
                    str(prod.get("categoryId") or prod.get("category") or "GENERAL_PACKAGED"),
                    prod.get("manufacturer"),
                    prod.get("brand"),
                    None,
                    _normalize_db_status(prod.get("latestStatus")) if prod.get("latestStatus") else None,
                    int(prod.get("totalScans") or 0),
                    prod.get("lastScannedAt"),
                    prod.get("createdAt") or now,
                    prod.get("updatedAt") or now,
                ),
            )
            migrated_products += 1

        for scan in scans:
            if not isinstance(scan, dict):
                continue
            sid = str(scan.get("scanId") or scan.get("id") or "").strip()
            if not sid:
                continue
            exists = conn.execute("SELECT 1 FROM scans WHERE scan_id = ?", (sid,)).fetchone()
            if exists:
                skipped_scans += 1
                continue

            pid = scan.get("productId")
            if pid:
                prod_exists = conn.execute("SELECT 1 FROM products WHERE product_id = ?", (pid,)).fetchone()
                if not prod_exists:
                    pid = None

            asm = assessments_by_scan.get(sid)
            scan_status = _normalize_db_status(
                (asm.get("overallStatus") if asm else None) or scan.get("status") or "NEEDS_REVIEW"
            )
            conn.execute(
                """
                INSERT INTO scans (
                    scan_id, product_id, user_id, user_name, user_role, category, status,
                    rule_set_version, engine_version, raw_ocr_text, raw_ocr_json, normalized_data_json,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sid,
                    pid,
                    None,
                    str(scan.get("scannedBy") or "Legacy Inspector"),
                    "INSPECTOR",
                    str(scan.get("category") or "GENERAL_PACKAGED"),
                    scan_status,
                    str((asm or {}).get("ruleSetVersion") or "PC_RULES_2011_V1"),
                    str((asm or {}).get("engineVersion") or "legacy-js-migrated"),
                    "",
                    to_json(scan.get("rawOcrData") or {}, {}),
                    to_json(scan.get("normalizedData") or scan.get("extractedData") or {}, {}),
                    scan.get("createdAt") or now,
                    now,
                ),
            )
            migrated_scans += 1

            decl_source = scan.get("normalizedData") or scan.get("extractedData")
            for decl in _normalize_declarations_list(sid, decl_source):
                conn.execute(
                    """
                    INSERT OR IGNORE INTO declarations (
                        declaration_id, scan_id, field_key, raw_value, normalized_value, original_value,
                        confidence, status, manual_verification_required, rejected_as_noise, is_manual_edit,
                        source_image_id, source_image_type, image_region_json, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        decl["declaration_id"],
                        sid,
                        decl["field_key"],
                        decl["raw_value"],
                        decl["normalized_value"],
                        decl["original_value"],
                        decl["confidence"],
                        decl["status"],
                        1 if decl["manual_verification_required"] else 0,
                        1 if decl["rejected_as_noise"] else 0,
                        1 if decl["is_manual_edit"] else 0,
                        None,
                        decl["source_image_type"],
                        to_json(decl["image_region"], None),
                        now,
                        now,
                    ),
                )

            if asm:
                aid = str(asm.get("assessmentId") or asm.get("id") or f"ASM-MIG-{sid}").strip()
                asm_exists = conn.execute(
                    "SELECT 1 FROM compliance_assessments WHERE assessment_id = ? OR scan_id = ?",
                    (aid, sid),
                ).fetchone()
                if not asm_exists:
                    raw_asm_status = asm.get("overallStatus") or "REVIEW_REQUIRED"
                    asm_summary = dict(asm.get("summary") or {})
                    asm_summary.setdefault("complianceScore", float(asm.get("complianceScore") or 0.0))
                    asm_summary["originalOverallStatus"] = str(raw_asm_status)
                    conn.execute(
                        """
                        INSERT INTO compliance_assessments (
                            assessment_id, scan_id, product_id, user_id, overall_status,
                            summary_json, checks_json, issues_json, review_items_json,
                            rule_set_version, engine_version, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            aid,
                            sid,
                            pid,
                            None,
                            _normalize_db_status(raw_asm_status),
                            to_json(asm_summary, {}),
                            to_json(asm.get("checks") or [], []),
                            to_json(asm.get("issues") or [], []),
                            to_json(asm.get("reviewItems") or [], []),
                            str(asm.get("ruleSetVersion") or "PC_RULES_2011_V1"),
                            str(asm.get("engineVersion") or "legacy-js-migrated"),
                            asm.get("assessedAt") or now,
                        ),
                    )
                    migrated_assessments += 1

        conn.execute(
            """
            INSERT INTO audit_logs (
                audit_id, user_id, user_name, user_role,
                action, entity_type, entity_id, metadata_json, timestamp
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"AUD-MIG-{uuid.uuid4().hex[:10].upper()}",
                None,
                str(actor.get("userName") or "Inspector"),
                str(actor.get("userRole") or "INSPECTOR"),
                "LOCALSTORAGE_MIGRATED",
                "SYSTEM",
                "SQLITE_MIGRATION",
                to_json(
                    {
                        "migratedProducts": migrated_products,
                        "migratedScans": migrated_scans,
                        "migratedAssessments": migrated_assessments,
                        "skippedScans": skipped_scans,
                    },
                    {},
                ),
                now,
            ),
        )

        # Optional legacy reports & audit logs migration (strictly idempotent)
        legacy_reports = payload.get("reports") if isinstance(payload.get("reports"), list) else []
        for rep in legacy_reports:
            if not isinstance(rep, dict):
                continue
            rid = str(rep.get("reportId") or rep.get("id") or "").strip()
            sid = str(rep.get("scanId") or "").strip()
            aid = str(rep.get("assessmentId") or "").strip()
            if not rid or not sid:
                continue
            rep_exists = conn.execute("SELECT 1 FROM reports WHERE report_id = ?", (rid,)).fetchone()
            if rep_exists:
                continue
            if not aid:
                asm_row = conn.execute("SELECT assessment_id FROM compliance_assessments WHERE scan_id = ?", (sid,)).fetchone()
                aid = str(asm_row["assessment_id"]) if asm_row else ""
            if not aid:
                continue
            scan_row = conn.execute("SELECT product_id FROM scans WHERE scan_id = ?", (sid,)).fetchone()
            asm_valid = conn.execute("SELECT 1 FROM compliance_assessments WHERE assessment_id = ?", (aid,)).fetchone()
            if not scan_row or not asm_valid:
                continue
            conn.execute(
                """
                INSERT OR IGNORE INTO reports (
                    report_id, assessment_id, scan_id, product_id,
                    generated_by, generated_by_id, title, pdf_path, pdf_sha256, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rid,
                    aid,
                    sid,
                    scan_row["product_id"],
                    str(rep.get("generatedBy") or actor.get("userName") or "Inspector"),
                    None,
                    str(rep.get("title") or f"Compliance Inspection Report - {sid}"),
                    None,
                    None,
                    rep.get("createdAt") or now,
                ),
            )

        legacy_audit = payload.get("auditLogs") if isinstance(payload.get("auditLogs"), list) else []
        for log_item in legacy_audit[:500]:
            if not isinstance(log_item, dict):
                continue
            log_id = str(log_item.get("auditId") or "").strip()
            if not log_id:
                continue
            conn.execute(
                """
                INSERT OR IGNORE INTO audit_logs (
                    audit_id, user_id, user_name, user_role,
                    action, entity_type, entity_id, metadata_json, timestamp
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    log_id,
                    None,
                    str(log_item.get("userName") or "Legacy Inspector"),
                    str(log_item.get("userRole") or "INSPECTOR"),
                    str(log_item.get("action") or "LEGACY_EVENT"),
                    str(log_item.get("entityType") or "SYSTEM"),
                    str(log_item.get("entityId") or "N/A"),
                    to_json(log_item.get("metadata") or {}, {}),
                    log_item.get("timestamp") or now,
                ),
            )

    return {
        "migratedProducts": migrated_products,
        "migratedScans": migrated_scans,
        "migratedAssessments": migrated_assessments,
        "skippedScans": skipped_scans,
    }


def list_audit_logs(
    *,
    action: str = "ALL",
    entity_type: str = "ALL",
    search: str = "",
    limit: int = 200,
) -> List[Dict[str, Any]]:
    """Query persisted SQLite audit_logs ordered newest-first."""
    db = get_database_manager()
    safe_limit = max(1, min(int(limit or 200), 1000))
    clauses = ["1 = 1"]
    params: List[Any] = []

    if action and action.upper() != "ALL":
        clauses.append("UPPER(action) = ?")
        params.append(action.strip().upper())

    if entity_type and entity_type.upper() != "ALL":
        clauses.append("UPPER(entity_type) = ?")
        params.append(entity_type.strip().upper())

    if search and search.strip():
        like = f"%{search.strip()}%"
        clauses.append(
            "(user_name LIKE ? OR action LIKE ? OR entity_type LIKE ? OR entity_id LIKE ? OR COALESCE(metadata_json, '') LIKE ?)"
        )
        params.extend([like, like, like, like, like])

    sql = f"""
        SELECT audit_id, user_id, user_name, user_role, action, entity_type, entity_id, metadata_json, timestamp
        FROM audit_logs
        WHERE {' AND '.join(clauses)}
        ORDER BY timestamp DESC
        LIMIT ?
    """
    params.append(safe_limit)

    conn = db.connect()
    try:
        rows = conn.execute(sql, tuple(params)).fetchall()
        return [
            {
                "auditId": r["audit_id"],
                "userId": r["user_id"],
                "userName": r["user_name"],
                "userRole": r["user_role"],
                "action": r["action"],
                "entityType": r["entity_type"],
                "entityId": r["entity_id"],
                "metadata": from_json(r["metadata_json"], {}),
                "timestamp": r["timestamp"],
            }
            for r in rows
        ]
    finally:
        conn.close()


def _resolve_product_thumbnail_url(
    conn: sqlite3.Connection,
    product_id: str,
    *,
    user_id: Optional[str] = None,
) -> Optional[str]:
    if user_id:
        row = conn.execute(
            """
            SELECT i.image_id
            FROM images i
            JOIN scans s ON s.scan_id = i.scan_id
            WHERE s.product_id = ? AND s.user_id = ?
            ORDER BY i.created_at DESC
            LIMIT 1
            """,
            (product_id, str(user_id)),
        ).fetchone()
    else:
        row = conn.execute(
            """
            SELECT i.image_id
            FROM images i
            JOIN scans s ON s.scan_id = i.scan_id
            WHERE s.product_id = ?
            ORDER BY i.created_at DESC
            LIMIT 1
            """,
            (product_id,),
        ).fetchone()
    return _build_image_public_url(str(row["image_id"])) if row else None


def get_dashboard_summary(
    *,
    user_id: Optional[str] = None,
    recent_limit: int = 8,
    db_manager: Optional[DatabaseManager] = None,
) -> Dict[str, Any]:
    """Compute real SQLite inspection analytics and recent/pending queues scoped by role/owner."""
    all_inspections = list_inspections(user_id=user_id, limit=500, db_manager=db_manager)
    compliant_count = sum(1 for item in all_inspections if item.get("overallStatus") == "COMPLIANT")
    non_compliant_count = sum(1 for item in all_inspections if item.get("overallStatus") == "NON_COMPLIANT")
    needs_review_count = sum(
        1 for item in all_inspections if item.get("overallStatus") in ("NEEDS_REVIEW", "REVIEW_REQUIRED")
    )

    db = db_manager or get_database_manager()
    conn = db.connect()
    try:
        if user_id:
            row = conn.execute(
                "SELECT COUNT(DISTINCT product_id) AS cnt FROM scans WHERE user_id = ? AND product_id IS NOT NULL",
                (str(user_id),),
            ).fetchone()
        else:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM products").fetchone()
        total_products = int(row["cnt"] or 0) if row else 0
    finally:
        conn.close()

    pending_reviews = [
        item for item in all_inspections if item.get("overallStatus") in ("NEEDS_REVIEW", "REVIEW_REQUIRED")
    ]
    return {
        "metrics": {
            "totalProducts": total_products,
            "totalInspections": len(all_inspections),
            "compliantCount": compliant_count,
            "nonCompliantCount": non_compliant_count,
            "needsReviewCount": needs_review_count,
        },
        "recentInspections": all_inspections[: max(1, int(recent_limit))],
        "pendingReviews": pending_reviews[:20],
    }


def list_products(
    *,
    search: str = "",
    category: str = "ALL",
    status: str = "ALL",
    user_id: Optional[str] = None,
    limit: int = 200,
    db_manager: Optional[DatabaseManager] = None,
) -> List[Dict[str, Any]]:
    """Query registered products from SQLite with real scan counts, latest status, and image URLs."""
    db = db_manager or get_database_manager()
    clauses: List[str] = ["1 = 1"]
    params: List[Any] = []

    if user_id:
        clauses.append("EXISTS (SELECT 1 FROM scans su WHERE su.product_id = p.product_id AND su.user_id = ?)")
        params.append(str(user_id))
    if category and category != "ALL":
        clauses.append("p.category_id = ?")
        params.append(category)
    if search and search.strip():
        like = f"%{search.strip()}%"
        clauses.append(
            "(p.product_id LIKE ? OR p.product_name LIKE ? OR COALESCE(p.brand, '') LIKE ? OR COALESCE(p.manufacturer, '') LIKE ?)"
        )
        params.extend([like, like, like, like])

    safe_limit = max(1, min(int(limit or 200), 500))
    conn = db.connect()
    try:
        rows = conn.execute(
            f"""
            SELECT * FROM products p
            WHERE {' AND '.join(clauses)}
            ORDER BY COALESCE(p.last_scanned_at, p.updated_at, p.created_at) DESC
            LIMIT ?
            """,
            (*params, safe_limit),
        ).fetchall()

        results: List[Dict[str, Any]] = []
        for row in rows:
            pid = str(row["product_id"])
            if user_id:
                scan_rows = conn.execute(
                    """
                    SELECT s.status, s.created_at, a.overall_status, a.summary_json
                    FROM scans s
                    LEFT JOIN compliance_assessments a ON a.scan_id = s.scan_id
                    WHERE s.product_id = ? AND s.user_id = ?
                    ORDER BY s.created_at DESC
                    """,
                    (pid, str(user_id)),
                ).fetchall()
            else:
                scan_rows = conn.execute(
                    """
                    SELECT s.status, s.created_at, a.overall_status, a.summary_json
                    FROM scans s
                    LEFT JOIN compliance_assessments a ON a.scan_id = s.scan_id
                    WHERE s.product_id = ?
                    ORDER BY s.created_at DESC
                    """,
                    (pid,),
                ).fetchall()

            total_scans = len(scan_rows) if scan_rows else int(row["total_scans"] or 0)
            latest_status = row["latest_status"] or "NEEDS_REVIEW"
            last_scanned = row["last_scanned_at"]
            if scan_rows:
                top_summary = from_json(scan_rows[0]["summary_json"], {})
                latest_status = top_summary.get("originalOverallStatus") or scan_rows[0]["overall_status"] or scan_rows[0]["status"]
                last_scanned = scan_rows[0]["created_at"]

            if status and status != "ALL":
                norm_filter = _normalize_db_status(status)
                if _normalize_db_status(latest_status) != norm_filter:
                    continue

            thumb_url = _resolve_product_thumbnail_url(conn, pid, user_id=user_id)
            results.append(
                {
                    "productId": pid,
                    "productName": row["product_name"],
                    "name": row["product_name"],
                    "genericName": row["generic_name"] or "",
                    "categoryId": row["category_id"],
                    "manufacturer": row["manufacturer"] or "",
                    "brand": row["brand"] or "",
                    "image": thumb_url,
                    "latestStatus": latest_status,
                    "totalScans": total_scans,
                    "lastScannedAt": last_scanned,
                    "createdAt": row["created_at"],
                    "updatedAt": row["updated_at"],
                }
            )
        return results
    finally:
        conn.close()


def get_product_detail(
    product_id: str,
    *,
    user_id: Optional[str] = None,
    db_manager: Optional[DatabaseManager] = None,
) -> Tuple[Optional[Dict[str, Any]], bool]:
    """
    Fetch product metadata and chronological scan timeline from SQLite.
    Returns (detail, access_denied) to cleanly differentiate 404 vs 403 ownership denial.
    """
    db = db_manager or get_database_manager()
    conn = db.connect()
    try:
        prod_row = conn.execute("SELECT * FROM products WHERE product_id = ?", (product_id,)).fetchone()
        if not prod_row:
            return None, False

        if user_id:
            total_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM scans WHERE product_id = ?",
                (product_id,),
            ).fetchone()
            owned_scans = conn.execute(
                """
                SELECT s.*, a.assessment_id, a.overall_status, a.summary_json, a.checks_json
                FROM scans s
                LEFT JOIN compliance_assessments a ON a.scan_id = s.scan_id
                WHERE s.product_id = ? AND s.user_id = ?
                ORDER BY s.created_at DESC
                """,
                (product_id, str(user_id)),
            ).fetchall()
            if (total_row["cnt"] if total_row else 0) > 0 and not owned_scans:
                return None, True
            scan_rows = owned_scans
        else:
            scan_rows = conn.execute(
                """
                SELECT s.*, a.assessment_id, a.overall_status, a.summary_json, a.checks_json
                FROM scans s
                LEFT JOIN compliance_assessments a ON a.scan_id = s.scan_id
                WHERE s.product_id = ?
                ORDER BY s.created_at DESC
                """,
                (product_id,),
            ).fetchall()

        scans_out: List[Dict[str, Any]] = []
        for s_row in scan_rows:
            sid = str(s_row["scan_id"])
            summary = from_json(s_row["summary_json"], {})
            norm_data = from_json(s_row["normalized_data_json"], {})
            decl_rows = conn.execute(
                "SELECT * FROM declarations WHERE scan_id = ?", (sid,)
            ).fetchall()
            for dr in decl_rows:
                fk = str(dr["field_key"])
                val = dr["normalized_value"] if dr["normalized_value"] is not None else dr["raw_value"]
                if dr["rejected_as_noise"] or dr["status"] == "NOT_DETECTED":
                    val = None
                norm_data.setdefault(fk, {})
                if isinstance(norm_data[fk], dict):
                    norm_data[fk]["value"] = val
                    norm_data[fk]["normalizedValue"] = dr["normalized_value"]
                    norm_data[fk]["originalValue"] = dr["original_value"]
                    norm_data[fk]["confidence"] = dr["confidence"]
                    norm_data[fk]["status"] = dr["status"]

            display_status = summary.get("originalOverallStatus") or s_row["overall_status"] or s_row["status"]
            scans_out.append(
                {
                    "scanId": sid,
                    "assessmentId": s_row["assessment_id"],
                    "productId": product_id,
                    "userId": s_row["user_id"],
                    "userName": s_row["user_name"] or "Inspector",
                    "userRole": s_row["user_role"] or "INSPECTOR",
                    "category": s_row["category"],
                    "status": display_status,
                    "ruleSetVersion": s_row["rule_set_version"],
                    "engineVersion": s_row["engine_version"],
                    "normalizedData": norm_data,
                    "summary": summary,
                    "checks": from_json(s_row["checks_json"], []),
                    "createdAt": s_row["created_at"],
                    "updatedAt": s_row["updated_at"],
                }
            )

        latest_status = prod_row["latest_status"] or "NEEDS_REVIEW"
        last_scanned = prod_row["last_scanned_at"]
        if scans_out:
            latest_status = scans_out[0]["status"]
            last_scanned = scans_out[0]["createdAt"]

        product_out = {
            "productId": str(prod_row["product_id"]),
            "productName": prod_row["product_name"],
            "name": prod_row["product_name"],
            "genericName": prod_row["generic_name"] or "",
            "categoryId": prod_row["category_id"],
            "manufacturer": prod_row["manufacturer"] or "",
            "brand": prod_row["brand"] or "",
            "image": _resolve_product_thumbnail_url(conn, str(prod_row["product_id"]), user_id=user_id),
            "latestStatus": latest_status,
            "totalScans": len(scans_out) if scans_out else int(prod_row["total_scans"] or 0),
            "lastScannedAt": last_scanned,
            "createdAt": prod_row["created_at"],
            "updatedAt": prod_row["updated_at"],
        }
        return {"product": product_out, "scans": scans_out}, False
    finally:
        conn.close()


def update_inspection_declarations(
    target_id: str,
    declarations_patch: Dict[str, Any],
    *,
    actor: Dict[str, Any],
    category: Optional[str] = None,
    db_manager: Optional[DatabaseManager] = None,
) -> Optional[Dict[str, Any]]:
    """
    Update declarations for an existing inspection, re-run Python compliance evaluation,
    atomically update SQLite declarations, scan, assessment, and product latest_status,
    and log DATA_EDITED to audit_logs.
    """
    from compliance import RULE_SET_VERSION, evaluate_compliance

    existing = get_inspection(target_id, db_manager=db_manager)
    if existing is None:
        return None

    scan_id = existing["scan"]["scanId"]
    assessment = existing.get("assessment") or {}
    assessment_id = assessment.get("assessmentId") or f"ASM-{scan_id}"
    product_id = existing["scan"].get("productId")
    effective_category = category or existing["scan"].get("category") or "GENERAL_PACKAGED"
    rule_set_version = existing["scan"].get("ruleSetVersion") or RULE_SET_VERSION

    merged_decls: Dict[str, Any] = dict(existing.get("declarations") or {})
    for field_key, raw_entry in (declarations_patch or {}).items():
        if not field_key:
            continue
        prev_field = dict(merged_decls.get(field_key) or {})
        if isinstance(raw_entry, dict):
            new_val = raw_entry.get("value")
            has_text = new_val is not None and str(new_val).strip() != ""
            merged_decls[field_key] = {
                **prev_field,
                **raw_entry,
                "fieldKey": field_key,
                "originalValue": prev_field.get("originalValue") or raw_entry.get("originalValue") or prev_field.get("value"),
                "value": new_val if has_text else None,
                "normalizedValue": str(new_val).strip() if has_text else None,
                "rawValue": str(new_val).strip() if has_text else None,
                "confidence": max(float(prev_field.get("confidence") or 0.0), 0.90) if has_text else 0.0,
                "status": "MANUALLY_VERIFIED" if has_text else "NOT_DETECTED",
                "isManualEdit": has_text,
                "manualOverride": has_text,
                "rejectedAsNoise": False,
                "manualVerificationRequired": not has_text,
            }
        else:
            has_text = raw_entry is not None and str(raw_entry).strip() != ""
            merged_decls[field_key] = {
                **prev_field,
                "fieldKey": field_key,
                "originalValue": prev_field.get("originalValue") or prev_field.get("value"),
                "value": str(raw_entry).strip() if has_text else None,
                "normalizedValue": str(raw_entry).strip() if has_text else None,
                "rawValue": str(raw_entry).strip() if has_text else None,
                "confidence": max(float(prev_field.get("confidence") or 0.0), 0.90) if has_text else 0.0,
                "status": "MANUALLY_VERIFIED" if has_text else "NOT_DETECTED",
                "isManualEdit": has_text,
                "manualOverride": has_text,
                "rejectedAsNoise": False,
                "manualVerificationRequired": not has_text,
            }

    re_evaluated = evaluate_compliance(
        merged_decls,
        effective_category,
        rule_set_version=rule_set_version,
    )
    eval_norm = re_evaluated.get("normalizedData") or {}
    final_decls: Dict[str, Any] = {}
    all_keys = set(merged_decls.keys()) | set(eval_norm.keys())
    for k in all_keys:
        prev_f = merged_decls.get(k) or {}
        norm_f = eval_norm.get(k) or {}
        combined = {**prev_f, **norm_f}
        if prev_f.get("originalValue") is not None:
            combined["originalValue"] = prev_f["originalValue"]
        if prev_f.get("sourceImageId") and not combined.get("sourceImageId"):
            combined["sourceImageId"] = prev_f["sourceImageId"]
        if prev_f.get("sourceImageType") and not combined.get("sourceImageType"):
            combined["sourceImageType"] = prev_f["sourceImageType"]
        if prev_f.get("imageRegion") and not combined.get("imageRegion"):
            combined["imageRegion"] = prev_f["imageRegion"]
        if prev_f.get("isManualEdit") or prev_f.get("manualOverride"):
            combined["isManualEdit"] = True
            combined["manualOverride"] = True
            if combined.get("value") is not None and str(combined.get("value")).strip():
                combined["status"] = "MANUALLY_VERIFIED"
        final_decls[k] = combined

    raw_overall_status = re_evaluated.get("overallStatus") or "NEEDS_REVIEW"
    db_overall_status = _normalize_db_status(raw_overall_status)
    compliance_score = float(re_evaluated.get("complianceScore") or 0.0)
    summary_obj = dict(re_evaluated.get("summary") or {})
    summary_obj["complianceScore"] = compliance_score
    summary_obj["originalOverallStatus"] = str(raw_overall_status)
    summary_obj["passedCount"] = int(re_evaluated.get("passedCount", summary_obj.get("pass", 0)) or 0)
    summary_obj["failedCount"] = int(re_evaluated.get("failedCount", summary_obj.get("fail", 0)) or 0)
    summary_obj["reviewCount"] = int(re_evaluated.get("reviewCount", summary_obj.get("review", 0)) or 0)
    # Preserve evidence coverage percentage if previously recorded
    old_cov = (assessment.get("summary") or {}).get("evidenceCoverage")
    if old_cov is not None:
        summary_obj["evidenceCoverage"] = old_cov

    decl_rows = _normalize_declarations_list(scan_id, final_decls)
    db = db_manager or get_database_manager()
    now = utc_now_iso()
    user_id = actor.get("userId")
    user_name = str(actor.get("userName") or "Inspector")
    user_role = str(actor.get("userRole") or "INSPECTOR")

    with db.transaction() as conn:
        resolved_uid = _resolve_valid_user_id(conn, user_id)
        for decl in decl_rows:
            conn.execute(
                """
                INSERT INTO declarations (
                    declaration_id, scan_id, field_key, raw_value, normalized_value, original_value,
                    confidence, status, manual_verification_required, rejected_as_noise, is_manual_edit,
                    source_image_id, source_image_type, image_region_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(scan_id, field_key) DO UPDATE SET
                    raw_value = excluded.raw_value,
                    normalized_value = excluded.normalized_value,
                    original_value = COALESCE(declarations.original_value, excluded.original_value),
                    confidence = excluded.confidence,
                    status = excluded.status,
                    manual_verification_required = excluded.manual_verification_required,
                    rejected_as_noise = excluded.rejected_as_noise,
                    is_manual_edit = excluded.is_manual_edit,
                    source_image_id = COALESCE(excluded.source_image_id, declarations.source_image_id),
                    source_image_type = COALESCE(excluded.source_image_type, declarations.source_image_type),
                    image_region_json = COALESCE(excluded.image_region_json, declarations.image_region_json),
                    updated_at = excluded.updated_at
                """,
                (
                    decl["declaration_id"],
                    scan_id,
                    decl["field_key"],
                    decl["raw_value"],
                    decl["normalized_value"],
                    decl["original_value"],
                    decl["confidence"],
                    decl["status"],
                    1 if decl["manual_verification_required"] else 0,
                    1 if decl["rejected_as_noise"] else 0,
                    1 if decl["is_manual_edit"] else 0,
                    decl["source_image_id"],
                    decl["source_image_type"],
                    to_json(decl["image_region"], None),
                    now,
                    now,
                ),
            )

        conn.execute(
            """
            UPDATE scans
            SET normalized_data_json = ?, status = ?, updated_at = ?
            WHERE scan_id = ?
            """,
            (to_json(final_decls, {}), db_overall_status, now, scan_id),
        )

        if assessment.get("assessmentId"):
            conn.execute(
                """
                UPDATE compliance_assessments
                SET overall_status = ?, summary_json = ?, checks_json = ?, issues_json = ?, review_items_json = ?
                WHERE assessment_id = ?
                """,
                (
                    db_overall_status,
                    to_json(summary_obj, {}),
                    to_json(re_evaluated.get("checks") or [], []),
                    to_json(re_evaluated.get("issues") or [], []),
                    to_json(re_evaluated.get("reviewItems") or [], []),
                    assessment_id,
                ),
            )

        if product_id:
            updated_prod_name = (final_decls.get("productName") or {}).get("normalizedValue") or (final_decls.get("productName") or {}).get("value")
            updated_brand = (final_decls.get("brand") or {}).get("normalizedValue") or (final_decls.get("brand") or {}).get("value")
            updated_mfr = (final_decls.get("manufacturer") or {}).get("normalizedValue") or (final_decls.get("manufacturer") or {}).get("value")
            conn.execute(
                """
                UPDATE products
                SET latest_status = ?,
                    product_name = COALESCE(?, product_name),
                    brand = COALESCE(?, brand),
                    manufacturer = COALESCE(?, manufacturer),
                    updated_at = ?
                WHERE product_id = ?
                """,
                (
                    db_overall_status,
                    str(updated_prod_name).strip() if updated_prod_name else None,
                    str(updated_brand).strip() if updated_brand else None,
                    str(updated_mfr).strip() if updated_mfr else None,
                    now,
                    product_id,
                ),
            )

        conn.execute(
            """
            INSERT INTO audit_logs (
                audit_id, user_id, user_name, user_role,
                action, entity_type, entity_id, metadata_json, timestamp
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"AUD-{uuid.uuid4().hex[:12].upper()}",
                resolved_uid,
                user_name,
                user_role,
                "DATA_EDITED",
                "SCAN",
                scan_id,
                to_json(
                    {
                        "assessmentId": assessment_id,
                        "editedFields": sorted(list((declarations_patch or {}).keys())),
                        "overallStatus": str(raw_overall_status),
                        "complianceScore": compliance_score,
                    },
                    {},
                ),
                now,
            ),
        )

    return get_inspection(scan_id, db_manager=db)


def create_report_record(
    payload: Dict[str, Any],
    *,
    actor: Dict[str, Any],
    db_manager: Optional[DatabaseManager] = None,
) -> Tuple[Optional[Dict[str, Any]], bool]:
    """
    Persist a generated PDF compliance report entry in SQLite `reports` and log REPORT_GENERATED.
    Returns (report_record, access_denied). Raises PersistenceValidationError if target missing.
    """
    scan_id = str(payload.get("scanId") or "").strip()
    assessment_id = str(payload.get("assessmentId") or "").strip()
    if not scan_id and not assessment_id:
        raise PersistenceValidationError("Either 'scanId' or 'assessmentId' is required to record a report.")

    db = db_manager or get_database_manager()
    now = utc_now_iso()
    user_id = actor.get("userId")
    user_name = str(actor.get("userName") or "Inspector")
    user_role = str(actor.get("userRole") or "INSPECTOR")

    with db.transaction() as conn:
        if scan_id:
            scan_row = conn.execute("SELECT * FROM scans WHERE scan_id = ?", (scan_id,)).fetchone()
        else:
            asm_lookup = conn.execute(
                "SELECT scan_id FROM compliance_assessments WHERE assessment_id = ?", (assessment_id,)
            ).fetchone()
            scan_row = (
                conn.execute("SELECT * FROM scans WHERE scan_id = ?", (asm_lookup["scan_id"],)).fetchone()
                if asm_lookup
                else None
            )

        if not scan_row:
            return None, False

        if user_role == "INSPECTOR" and str(scan_row["user_id"] or "") != str(user_id or ""):
            return None, True

        sid = str(scan_row["scan_id"])
        asm_row = conn.execute(
            "SELECT assessment_id, product_id FROM compliance_assessments WHERE scan_id = ?",
            (sid,),
        ).fetchone()
        if not asm_row:
            raise PersistenceValidationError(f"Compliance assessment for scan '{sid}' was not found.")

        aid = str(asm_row["assessment_id"])
        pid = asm_row["product_id"] or scan_row["product_id"]
        if (assessment_id and assessment_id != aid) or (payload.get("productId") and payload["productId"] != pid):
            raise PersistenceValidationError("Report identifiers must belong to the same inspection.")
        report_id = str(payload.get("reportId") or f"RPT-{uuid.uuid4().hex[:10].upper()}").strip()
        title = str(payload.get("title") or f"Compliance Inspection Report - {sid}").strip()
        resolved_uid = _resolve_valid_user_id(conn, user_id)

        conn.execute(
            """
            INSERT INTO reports (
                report_id, assessment_id, scan_id, product_id,
                generated_by, generated_by_id, title, pdf_path, pdf_sha256, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                report_id,
                aid,
                sid,
                pid,
                user_name,
                resolved_uid,
                title,
                None,
                payload.get("pdfSha256"),
                now,
            ),
        )

        conn.execute(
            """
            INSERT INTO audit_logs (
                audit_id, user_id, user_name, user_role,
                action, entity_type, entity_id, metadata_json, timestamp
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"AUD-{uuid.uuid4().hex[:12].upper()}",
                resolved_uid,
                user_name,
                user_role,
                "REPORT_GENERATED",
                "REPORT",
                report_id,
                to_json({"scanId": sid, "assessmentId": aid, "title": title, "format": payload.get("format", "pdf")}, {}),
                now,
            ),
        )

        return {
            "reportId": report_id,
            "assessmentId": aid,
            "scanId": sid,
            "productId": pid,
            "generatedBy": user_name,
            "generatedById": resolved_uid,
            "title": title,
            "createdAt": now,
        }, False


def list_reports(
    *,
    search: str = "",
    category: str = "ALL",
    status: str = "ALL",
    user_id: Optional[str] = None,
    limit: int = 200,
    db_manager: Optional[DatabaseManager] = None,
) -> Dict[str, Any]:
    """List SQLite inspections eligible for report download along with persisted report generation logs."""
    inspections = list_inspections(
        search=search,
        category=category,
        status=status,
        user_id=user_id,
        limit=limit,
        db_manager=db_manager,
    )
    db = db_manager or get_database_manager()
    conn = db.connect()
    try:
        if user_id:
            rep_rows = conn.execute(
                """
                SELECT r.*
                FROM reports r
                JOIN scans s ON s.scan_id = r.scan_id
                WHERE s.user_id = ? OR r.generated_by_id = ?
                ORDER BY r.created_at DESC
                LIMIT 200
                """,
                (str(user_id), str(user_id)),
            ).fetchall()
        else:
            rep_rows = conn.execute(
                "SELECT * FROM reports ORDER BY created_at DESC LIMIT 200"
            ).fetchall()

        generated_reports = [
            {
                "reportId": r["report_id"],
                "assessmentId": r["assessment_id"],
                "scanId": r["scan_id"],
                "productId": r["product_id"],
                "generatedBy": r["generated_by"],
                "generatedById": r["generated_by_id"],
                "title": r["title"],
                "createdAt": r["created_at"],
            }
            for r in rep_rows
        ]
        return {
            "inspections": inspections,
            "generatedReports": generated_reports,
            "generatedCount": len(generated_reports),
        }
    finally:
        conn.close()


