"""SQLite repository for compliance rules, assessments, reports, and audit logs."""

from __future__ import annotations

import sqlite3
from typing import Any, Dict, List, Optional

from ..db import DatabaseManager, utc_now_iso
from .base import from_json, require_non_empty_str, to_json, translate_sqlite_error


class ComplianceRepository:
    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    # --- Compliance Rules ---
    def upsert_rule(self, data: Dict[str, Any]) -> Dict[str, Any]:
        rule_id = require_non_empty_str(data.get("rule_id"), "rule_id")
        rule_set_version = require_non_empty_str(data.get("rule_set_version", "PC_RULES_2011_V1"), "rule_set_version")
        name = require_non_empty_str(data.get("name"), "name")
        category = require_non_empty_str(data.get("category"), "category")
        requirement_type = require_non_empty_str(data.get("requirement_type", "MANDATORY"), "requirement_type")
        applicability = require_non_empty_str(data.get("applicability", "UNIVERSAL"), "applicability")
        validation_type = require_non_empty_str(data.get("validation_type", "PRESENCE"), "validation_type")
        severity = require_non_empty_str(data.get("severity", "HIGH"), "severity")
        now = utc_now_iso()

        try:
            with self.db.transaction() as conn:
                conn.execute(
                    """
                    INSERT INTO compliance_rules (
                        rule_id, rule_set_version, name, description, category,
                        requirement_type, applicability, validation_type, rule_reference,
                        severity, data_key, applicable_categories_json, required_evidence_json,
                        manual_verification_allowed, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(rule_id) DO UPDATE SET
                        rule_set_version = excluded.rule_set_version,
                        name = excluded.name,
                        description = excluded.description,
                        category = excluded.category,
                        requirement_type = excluded.requirement_type,
                        applicability = excluded.applicability,
                        validation_type = excluded.validation_type,
                        rule_reference = excluded.rule_reference,
                        severity = excluded.severity,
                        data_key = excluded.data_key,
                        applicable_categories_json = excluded.applicable_categories_json,
                        required_evidence_json = excluded.required_evidence_json,
                        manual_verification_allowed = excluded.manual_verification_allowed
                    """,
                    (
                        rule_id,
                        rule_set_version,
                        name,
                        data.get("description"),
                        category,
                        requirement_type,
                        applicability,
                        validation_type,
                        data.get("rule_reference"),
                        severity,
                        data.get("data_key"),
                        to_json(data.get("applicable_categories"), ["ALL"]),
                        to_json(data.get("required_evidence"), []),
                        1 if data.get("manual_verification_allowed", True) else 0,
                        data.get("created_at") or now,
                    ),
                )
        except sqlite3.IntegrityError as exc:
            raise translate_sqlite_error(exc, "upsert_rule") from exc

        conn = self.db.connect()
        try:
            row = conn.execute("SELECT * FROM compliance_rules WHERE rule_id = ?", (rule_id,)).fetchone()
            return self._deserialize_rule(row)  # type: ignore[arg-type]
        finally:
            conn.close()

    def get_rules(self, rule_set_version: Optional[str] = None) -> List[Dict[str, Any]]:
        conn = self.db.connect()
        try:
            if rule_set_version:
                rows = conn.execute(
                    "SELECT * FROM compliance_rules WHERE rule_set_version = ? ORDER BY rule_id ASC",
                    (rule_set_version,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM compliance_rules ORDER BY rule_id ASC").fetchall()
            return [self._deserialize_rule(r) for r in rows]
        finally:
            conn.close()

    # --- Compliance Assessments ---
    def save_assessment(self, data: Dict[str, Any]) -> Dict[str, Any]:
        assessment_id = require_non_empty_str(data.get("assessment_id"), "assessment_id")
        scan_id = require_non_empty_str(data.get("scan_id"), "scan_id")
        overall_status = require_non_empty_str(data.get("overall_status"), "overall_status")
        rule_set_version = require_non_empty_str(data.get("rule_set_version", "PC_RULES_2011_V1"), "rule_set_version")
        engine_version = require_non_empty_str(data.get("engine_version", "3.0.0"), "engine_version")
        now = utc_now_iso()

        try:
            with self.db.transaction() as conn:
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
                        data.get("product_id"),
                        data.get("user_id"),
                        overall_status,
                        to_json(data.get("summary"), {}),
                        to_json(data.get("checks"), []),
                        to_json(data.get("issues"), []),
                        to_json(data.get("review_items"), []),
                        rule_set_version,
                        engine_version,
                        data.get("created_at") or now,
                    ),
                )
        except sqlite3.IntegrityError as exc:
            raise translate_sqlite_error(exc, "save_assessment") from exc

        return self.get_assessment_by_id(assessment_id)  # type: ignore[return-value]

    def get_assessment_by_id(self, assessment_id: str) -> Optional[Dict[str, Any]]:
        conn = self.db.connect()
        try:
            row = conn.execute(
                "SELECT * FROM compliance_assessments WHERE assessment_id = ?",
                (assessment_id,),
            ).fetchone()
            return self._deserialize_assessment(row) if row else None
        finally:
            conn.close()

    def get_assessment_by_scan_id(self, scan_id: str) -> Optional[Dict[str, Any]]:
        conn = self.db.connect()
        try:
            row = conn.execute(
                "SELECT * FROM compliance_assessments WHERE scan_id = ?",
                (scan_id,),
            ).fetchone()
            return self._deserialize_assessment(row) if row else None
        finally:
            conn.close()

    # --- Reports ---
    def save_report(self, data: Dict[str, Any]) -> Dict[str, Any]:
        report_id = require_non_empty_str(data.get("report_id"), "report_id")
        assessment_id = require_non_empty_str(data.get("assessment_id"), "assessment_id")
        scan_id = require_non_empty_str(data.get("scan_id"), "scan_id")
        generated_by = require_non_empty_str(data.get("generated_by", "Inspector"), "generated_by")
        title = require_non_empty_str(data.get("title"), "title")
        now = utc_now_iso()

        try:
            with self.db.transaction() as conn:
                conn.execute(
                    """
                    INSERT INTO reports (
                        report_id, assessment_id, scan_id, product_id,
                        generated_by, generated_by_id, title, pdf_path, pdf_sha256, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        report_id,
                        assessment_id,
                        scan_id,
                        data.get("product_id"),
                        generated_by,
                        data.get("generated_by_id"),
                        title,
                        data.get("pdf_path"),
                        data.get("pdf_sha256"),
                        data.get("created_at") or now,
                    ),
                )
        except sqlite3.IntegrityError as exc:
            raise translate_sqlite_error(exc, "save_report") from exc

        return self.get_report_by_id(report_id)  # type: ignore[return-value]

    def get_report_by_id(self, report_id: str) -> Optional[Dict[str, Any]]:
        conn = self.db.connect()
        try:
            row = conn.execute("SELECT * FROM reports WHERE report_id = ?", (report_id,)).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    def list_reports(self) -> List[Dict[str, Any]]:
        conn = self.db.connect()
        try:
            rows = conn.execute("SELECT * FROM reports ORDER BY created_at DESC").fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    # --- Audit Logs ---
    def record_audit_log(self, data: Dict[str, Any]) -> Dict[str, Any]:
        audit_id = require_non_empty_str(data.get("audit_id"), "audit_id")
        user_name = require_non_empty_str(data.get("user_name", "System"), "user_name")
        user_role = require_non_empty_str(data.get("user_role", "SYSTEM"), "user_role")
        action = require_non_empty_str(data.get("action"), "action")
        entity_type = require_non_empty_str(data.get("entity_type"), "entity_type")
        entity_id = require_non_empty_str(data.get("entity_id", "N/A"), "entity_id")
        now = utc_now_iso()

        try:
            with self.db.transaction() as conn:
                conn.execute(
                    """
                    INSERT INTO audit_logs (
                        audit_id, user_id, user_name, user_role,
                        action, entity_type, entity_id, metadata_json, timestamp
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        audit_id,
                        data.get("user_id"),
                        user_name,
                        user_role,
                        action,
                        entity_type,
                        entity_id,
                        to_json(data.get("metadata"), {}),
                        data.get("timestamp") or now,
                    ),
                )
        except sqlite3.IntegrityError as exc:
            raise translate_sqlite_error(exc, "record_audit_log") from exc

        conn = self.db.connect()
        try:
            row = conn.execute("SELECT * FROM audit_logs WHERE audit_id = ?", (audit_id,)).fetchone()
            return self._deserialize_audit(row)  # type: ignore[arg-type]
        finally:
            conn.close()

    def query_audit_logs(
        self,
        action: str = "ALL",
        entity_type: str = "ALL",
        search: str = "",
        limit: int = 200,
    ) -> List[Dict[str, Any]]:
        clauses: List[str] = []
        params: List[Any] = []
        if action and action != "ALL":
            clauses.append("action = ?")
            params.append(action)
        if entity_type and entity_type != "ALL":
            clauses.append("entity_type = ?")
            params.append(entity_type)
        if search and search.strip():
            like = f"%{search.strip()}%"
            clauses.append("(audit_id LIKE ? OR user_name LIKE ? OR action LIKE ? OR entity_id LIKE ?)")
            params.extend([like, like, like, like])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(max(1, int(limit)))
        conn = self.db.connect()
        try:
            rows = conn.execute(
                f"SELECT * FROM audit_logs {where_sql} ORDER BY timestamp DESC LIMIT ?",
                params,
            ).fetchall()
            return [self._deserialize_audit(r) for r in rows]
        finally:
            conn.close()

    @staticmethod
    def _deserialize_rule(row: sqlite3.Row) -> Dict[str, Any]:
        item = dict(row)
        item["applicable_categories"] = from_json(item.pop("applicable_categories_json", None), [])
        item["required_evidence"] = from_json(item.pop("required_evidence_json", None), [])
        item["manual_verification_allowed"] = bool(item["manual_verification_allowed"])
        return item

    @staticmethod
    def _deserialize_assessment(row: sqlite3.Row) -> Dict[str, Any]:
        item = dict(row)
        item["summary"] = from_json(item.pop("summary_json", None), {})
        item["checks"] = from_json(item.pop("checks_json", None), [])
        item["issues"] = from_json(item.pop("issues_json", None), [])
        item["review_items"] = from_json(item.pop("review_items_json", None), [])
        return item

    @staticmethod
    def _deserialize_audit(row: sqlite3.Row) -> Dict[str, Any]:
        item = dict(row)
        item["metadata"] = from_json(item.pop("metadata_json", None), {})
        return item
