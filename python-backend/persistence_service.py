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


class PersistenceValidationError(ValueError):
    """Raised when incoming inspection or image data fails validation."""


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

    safe_scan = _sanitize_segment(scan_id, "scan")
    safe_img = _sanitize_segment(image_id, "img")
    ext = _resolve_extension(filename, content_type)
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
            file_path_str = str(meta.get("filePath") or meta.get("file_path") or "")
            if not file_path_str or file_path_str.startswith("data:") or file_path_str.startswith("blob:"):
                _cleanup_written_files(written_paths, img_root)
                raise PersistenceValidationError(
                    f"Image '{image_id}' must be uploaded as binary file data (data:/blob: URLs are not permitted)."
                )
            sha256 = meta.get("sha256")
            file_name = meta.get("fileName") or meta.get("file_name") or Path(file_path_str).name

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
        if src and src in logical_to_unique:
            decl["source_image_id"] = logical_to_unique[src]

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
    limit: int = 200,
    db_manager: Optional[DatabaseManager] = None,
) -> List[Dict[str, Any]]:
    db = db_manager or get_database_manager()
    clauses: List[str] = []
    params: List[Any] = []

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
        row = conn.execute("SELECT * FROM images WHERE image_id = ?", (image_id,)).fetchone()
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

