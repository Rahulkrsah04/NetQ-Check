"""SQLite repository for NetQ Check users and roles."""

from __future__ import annotations

import sqlite3
from typing import Any, Dict, List, Optional

from ..db import DatabaseManager, utc_now_iso
from .base import RecordNotFoundError, RepositoryValidationError, require_non_empty_str, translate_sqlite_error

VALID_ROLES = {"INSPECTOR", "SUPERVISOR", "ADMIN"}


class UserRepository:
    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def create_user(self, data: Dict[str, Any]) -> Dict[str, Any]:
        uid = require_non_empty_str(data.get("uid"), "uid")
        email = require_non_empty_str(data.get("email"), "email").lower()
        display_name = require_non_empty_str(data.get("display_name"), "display_name")
        role = require_non_empty_str(data.get("role", "INSPECTOR"), "role").upper()
        if role not in VALID_ROLES:
            raise RepositoryValidationError(f"Invalid role '{role}'. Expected one of {sorted(VALID_ROLES)}.")

        now = utc_now_iso()
        try:
            with self.db.transaction() as conn:
                conn.execute(
                    """
                    INSERT INTO users (
                        uid, email, password_hash, display_name, role,
                        designation, organization, badge_number, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        uid,
                        email,
                        data.get("password_hash"),
                        display_name,
                        role,
                        data.get("designation"),
                        data.get("organization"),
                        data.get("badge_number"),
                        data.get("created_at") or now,
                        now,
                    ),
                )
        except sqlite3.IntegrityError as exc:
            raise translate_sqlite_error(exc, "create_user") from exc

        return self.get_user_by_id(uid)  # type: ignore[return-value]

    def get_user_by_id(self, uid: str) -> Optional[Dict[str, Any]]:
        conn = self.db.connect()
        try:
            row = conn.execute("SELECT * FROM users WHERE uid = ?", (uid,)).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    def get_user_by_email(self, email: str) -> Optional[Dict[str, Any]]:
        conn = self.db.connect()
        try:
            row = conn.execute("SELECT * FROM users WHERE email = ?", (email.strip().lower(),)).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    def list_users(self) -> List[Dict[str, Any]]:
        conn = self.db.connect()
        try:
            rows = conn.execute("SELECT * FROM users ORDER BY created_at DESC").fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def update_user_role(self, uid: str, new_role: str) -> Dict[str, Any]:
        role = require_non_empty_str(new_role, "role").upper()
        if role not in VALID_ROLES:
            raise RepositoryValidationError(f"Invalid role '{role}'.")
        now = utc_now_iso()
        with self.db.transaction() as conn:
            cur = conn.execute(
                "UPDATE users SET role = ?, updated_at = ? WHERE uid = ?",
                (role, now, uid),
            )
            if cur.rowcount == 0:
                raise RecordNotFoundError(f"User '{uid}' not found.")
        return self.get_user_by_id(uid)  # type: ignore[return-value]

    def delete_user(self, uid: str) -> bool:
        with self.db.transaction() as conn:
            cur = conn.execute("DELETE FROM users WHERE uid = ?", (uid,))
            return cur.rowcount > 0
