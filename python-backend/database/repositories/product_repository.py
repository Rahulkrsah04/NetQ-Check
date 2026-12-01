"""SQLite repository for NetQ Check master products catalog."""

from __future__ import annotations

import sqlite3
from typing import Any, Dict, List, Optional

from ..db import DatabaseManager, utc_now_iso
from .base import RecordNotFoundError, RepositoryValidationError, require_non_empty_str, translate_sqlite_error


class ProductRepository:
    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def create_product(self, data: Dict[str, Any]) -> Dict[str, Any]:
        product_id = require_non_empty_str(data.get("product_id"), "product_id")
        product_name = require_non_empty_str(data.get("product_name"), "product_name")
        category_id = require_non_empty_str(data.get("category_id"), "category_id")
        total_scans = int(data.get("total_scans", 0))
        if total_scans < 0:
            raise RepositoryValidationError("total_scans cannot be negative.")

        now = utc_now_iso()
        try:
            with self.db.transaction() as conn:
                conn.execute(
                    """
                    INSERT INTO products (
                        product_id, product_name, generic_name, category_id,
                        manufacturer, brand, thumbnail_path, latest_status,
                        total_scans, last_scanned_at, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        product_id,
                        product_name,
                        data.get("generic_name"),
                        category_id,
                        data.get("manufacturer"),
                        data.get("brand"),
                        data.get("thumbnail_path"),
                        data.get("latest_status"),
                        total_scans,
                        data.get("last_scanned_at"),
                        data.get("created_at") or now,
                        now,
                    ),
                )
        except sqlite3.IntegrityError as exc:
            raise translate_sqlite_error(exc, "create_product") from exc

        return self.get_product_by_id(product_id)  # type: ignore[return-value]

    def get_product_by_id(self, product_id: str) -> Optional[Dict[str, Any]]:
        conn = self.db.connect()
        try:
            row = conn.execute("SELECT * FROM products WHERE product_id = ?", (product_id,)).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    def list_products(self) -> List[Dict[str, Any]]:
        conn = self.db.connect()
        try:
            rows = conn.execute("SELECT * FROM products ORDER BY updated_at DESC").fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def search_products(
        self,
        search: str = "",
        category_id: str = "ALL",
        status: str = "ALL",
    ) -> List[Dict[str, Any]]:
        clauses: List[str] = []
        params: List[Any] = []

        if search and search.strip():
            like = f"%{search.strip()}%"
            clauses.append("(product_name LIKE ? OR brand LIKE ? OR manufacturer LIKE ? OR product_id LIKE ?)")
            params.extend([like, like, like, like])
        if category_id and category_id != "ALL":
            clauses.append("category_id = ?")
            params.append(category_id)
        if status and status != "ALL":
            clauses.append("latest_status = ?")
            params.append(status)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        conn = self.db.connect()
        try:
            rows = conn.execute(
                f"SELECT * FROM products {where_sql} ORDER BY updated_at DESC",
                params,
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def update_product(self, product_id: str, updates: Dict[str, Any]) -> Dict[str, Any]:
        allowed_fields = {
            "product_name",
            "generic_name",
            "category_id",
            "manufacturer",
            "brand",
            "thumbnail_path",
            "latest_status",
            "total_scans",
            "last_scanned_at",
        }
        filtered = {k: v for k, v in updates.items() if k in allowed_fields}
        if not filtered:
            existing = self.get_product_by_id(product_id)
            if existing is None:
                raise RecordNotFoundError(f"Product '{product_id}' not found.")
            return existing

        filtered["updated_at"] = utc_now_iso()
        set_clause = ", ".join(f"{col} = ?" for col in filtered.keys())
        params = list(filtered.values()) + [product_id]

        try:
            with self.db.transaction() as conn:
                cur = conn.execute(f"UPDATE products SET {set_clause} WHERE product_id = ?", params)
                if cur.rowcount == 0:
                    raise RecordNotFoundError(f"Product '{product_id}' not found.")
        except sqlite3.IntegrityError as exc:
            raise translate_sqlite_error(exc, "update_product") from exc

        return self.get_product_by_id(product_id)  # type: ignore[return-value]

    def delete_product(self, product_id: str) -> bool:
        try:
            with self.db.transaction() as conn:
                cur = conn.execute("DELETE FROM products WHERE product_id = ?", (product_id,))
                return cur.rowcount > 0
        except sqlite3.IntegrityError as exc:
            raise translate_sqlite_error(exc, "delete_product") from exc
