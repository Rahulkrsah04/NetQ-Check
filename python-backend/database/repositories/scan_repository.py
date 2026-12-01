"""SQLite repository for scans, image metadata (file_path + sha256 only), and declarations."""

from __future__ import annotations

import sqlite3
from typing import Any, Dict, List, Optional

from ..db import DatabaseManager, utc_now_iso
from .base import (
    RecordNotFoundError,
    RepositoryValidationError,
    from_json,
    require_non_empty_str,
    to_json,
    translate_sqlite_error,
)


class ScanRepository:
    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def create_scan(self, data: Dict[str, Any]) -> Dict[str, Any]:
        scan_id = require_non_empty_str(data.get("scan_id"), "scan_id")
        category = require_non_empty_str(data.get("category"), "category")
        status = require_non_empty_str(data.get("status", "NEEDS_REVIEW"), "status")
        rule_set_version = require_non_empty_str(data.get("rule_set_version", "PC_RULES_2011_V1"), "rule_set_version")
        engine_version = require_non_empty_str(data.get("engine_version", "3.0.0"), "engine_version")

        now = utc_now_iso()
        try:
            with self.db.transaction() as conn:
                conn.execute(
                    """
                    INSERT INTO scans (
                        scan_id, product_id, user_id, user_name, user_role,
                        category, status, rule_set_version, engine_version,
                        raw_ocr_text, raw_ocr_json, normalized_data_json, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        scan_id,
                        data.get("product_id"),
                        data.get("user_id"),
                        data.get("user_name"),
                        data.get("user_role"),
                        category,
                        status,
                        rule_set_version,
                        engine_version,
                        data.get("raw_ocr_text"),
                        to_json(data.get("raw_ocr_data")),
                        to_json(data.get("normalized_data")),
                        data.get("created_at") or now,
                        now,
                    ),
                )
        except sqlite3.IntegrityError as exc:
            raise translate_sqlite_error(exc, "create_scan") from exc

        return self.get_scan_by_id(scan_id)  # type: ignore[return-value]

    def get_scan_by_id(self, scan_id: str) -> Optional[Dict[str, Any]]:
        conn = self.db.connect()
        try:
            row = conn.execute("SELECT * FROM scans WHERE scan_id = ?", (scan_id,)).fetchone()
            return self._deserialize_scan(row) if row else None
        finally:
            conn.close()

    def list_scans(self) -> List[Dict[str, Any]]:
        conn = self.db.connect()
        try:
            rows = conn.execute("SELECT * FROM scans ORDER BY created_at DESC").fetchall()
            return [self._deserialize_scan(r) for r in rows]
        finally:
            conn.close()

    def list_scans_by_product(self, product_id: str) -> List[Dict[str, Any]]:
        conn = self.db.connect()
        try:
            rows = conn.execute(
                "SELECT * FROM scans WHERE product_id = ? ORDER BY created_at DESC",
                (product_id,),
            ).fetchall()
            return [self._deserialize_scan(r) for r in rows]
        finally:
            conn.close()

    def update_scan_status(self, scan_id: str, status: str) -> Dict[str, Any]:
        clean_status = require_non_empty_str(status, "status")
        now = utc_now_iso()
        try:
            with self.db.transaction() as conn:
                cur = conn.execute(
                    "UPDATE scans SET status = ?, updated_at = ? WHERE scan_id = ?",
                    (clean_status, now, scan_id),
                )
                if cur.rowcount == 0:
                    raise RecordNotFoundError(f"Scan '{scan_id}' not found.")
        except sqlite3.IntegrityError as exc:
            raise translate_sqlite_error(exc, "update_scan_status") from exc
        return self.get_scan_by_id(scan_id)  # type: ignore[return-value]

    def delete_scan(self, scan_id: str) -> bool:
        with self.db.transaction() as conn:
            cur = conn.execute("DELETE FROM scans WHERE scan_id = ?", (scan_id,))
            return cur.rowcount > 0

    def add_scan_image(self, data: Dict[str, Any]) -> Dict[str, Any]:
        image_id = require_non_empty_str(data.get("image_id"), "image_id")
        scan_id = require_non_empty_str(data.get("scan_id"), "scan_id")
        image_type = require_non_empty_str(data.get("image_type"), "image_type")
        file_path = require_non_empty_str(data.get("file_path"), "file_path")
        sha256 = require_non_empty_str(data.get("sha256"), "sha256")
        if file_path.startswith("data:") or file_path.startswith("blob:"):
            raise RepositoryValidationError("Image binary/data URLs must not be stored in SQLite; store file_path.")

        now = utc_now_iso()
        try:
            with self.db.transaction() as conn:
                conn.execute(
                    """
                    INSERT INTO images (
                        image_id, scan_id, image_type, file_name, file_path, sha256,
                        width, height, quality_score, quality_status, applied_rotation,
                        preprocess_meta_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        image_id,
                        scan_id,
                        image_type,
                        data.get("file_name"),
                        file_path,
                        sha256,
                        data.get("width"),
                        data.get("height"),
                        data.get("quality_score"),
                        data.get("quality_status"),
                        int(data.get("applied_rotation", 0)),
                        to_json(data.get("preprocess_meta")),
                        data.get("created_at") or now,
                    ),
                )
        except sqlite3.IntegrityError as exc:
            raise translate_sqlite_error(exc, "add_scan_image") from exc

        conn = self.db.connect()
        try:
            row = conn.execute("SELECT * FROM images WHERE image_id = ?", (image_id,)).fetchone()
            return self._deserialize_image(row)  # type: ignore[arg-type]
        finally:
            conn.close()

    def get_images_by_scan(self, scan_id: str) -> List[Dict[str, Any]]:
        conn = self.db.connect()
        try:
            rows = conn.execute(
                "SELECT * FROM images WHERE scan_id = ? ORDER BY created_at ASC",
                (scan_id,),
            ).fetchall()
            return [self._deserialize_image(r) for r in rows]
        finally:
            conn.close()

    def save_declarations(self, scan_id: str, declarations: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        clean_scan_id = require_non_empty_str(scan_id, "scan_id")
        now = utc_now_iso()
        try:
            with self.db.transaction() as conn:
                for item in declarations:
                    decl_id = require_non_empty_str(item.get("declaration_id"), "declaration_id")
                    field_key = require_non_empty_str(item.get("field_key"), "field_key")
                    conf = float(item.get("confidence", 0.0))
                    if conf < 0.0 or conf > 1.0:
                        raise RepositoryValidationError(f"confidence for '{field_key}' must be between 0.0 and 1.0.")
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
                            original_value = excluded.original_value,
                            confidence = excluded.confidence,
                            status = excluded.status,
                            manual_verification_required = excluded.manual_verification_required,
                            rejected_as_noise = excluded.rejected_as_noise,
                            is_manual_edit = excluded.is_manual_edit,
                            source_image_id = excluded.source_image_id,
                            source_image_type = excluded.source_image_type,
                            image_region_json = excluded.image_region_json,
                            updated_at = excluded.updated_at
                        """,
                        (
                            decl_id,
                            clean_scan_id,
                            field_key,
                            item.get("raw_value"),
                            item.get("normalized_value"),
                            item.get("original_value"),
                            conf,
                            item.get("status", "NOT_DETECTED"),
                            1 if item.get("manual_verification_required") else 0,
                            1 if item.get("rejected_as_noise") else 0,
                            1 if item.get("is_manual_edit") else 0,
                            item.get("source_image_id"),
                            item.get("source_image_type"),
                            to_json(item.get("image_region")),
                            item.get("created_at") or now,
                            now,
                        ),
                    )
        except sqlite3.IntegrityError as exc:
            raise translate_sqlite_error(exc, "save_declarations") from exc

        return self.get_declarations_by_scan(clean_scan_id)

    def get_declarations_by_scan(self, scan_id: str) -> List[Dict[str, Any]]:
        conn = self.db.connect()
        try:
            rows = conn.execute(
                "SELECT * FROM declarations WHERE scan_id = ? ORDER BY field_key ASC",
                (scan_id,),
            ).fetchall()
            return [self._deserialize_declaration(r) for r in rows]
        finally:
            conn.close()

    @staticmethod
    def _deserialize_scan(row: sqlite3.Row) -> Dict[str, Any]:
        item = dict(row)
        item["raw_ocr_data"] = from_json(item.pop("raw_ocr_json", None), {})
        item["normalized_data"] = from_json(item.pop("normalized_data_json", None), {})
        return item

    @staticmethod
    def _deserialize_image(row: sqlite3.Row) -> Dict[str, Any]:
        item = dict(row)
        item["preprocess_meta"] = from_json(item.pop("preprocess_meta_json", None), {})
        return item

    @staticmethod
    def _deserialize_declaration(row: sqlite3.Row) -> Dict[str, Any]:
        item = dict(row)
        item["manual_verification_required"] = bool(item["manual_verification_required"])
        item["rejected_as_noise"] = bool(item["rejected_as_noise"])
        item["is_manual_edit"] = bool(item["is_manual_edit"])
        item["image_region"] = from_json(item.pop("image_region_json", None), None)
        return item
