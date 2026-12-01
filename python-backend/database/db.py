"""
NetQ Check — SQLite Connection, Migration & Transaction Manager (Phase 10A)
Uses Python's built-in sqlite3 with strict foreign-key enforcement,
UTC ISO-8601 timestamps, parameterized queries, and rollback-safe transactions.
"""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Optional

SCHEMA_VERSION = 1
DATABASE_DIR = Path(__file__).resolve().parent
SCHEMA_PATH = DATABASE_DIR / "schema.sql"
MIGRATIONS_DIR = DATABASE_DIR / "migrations"


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format with 'Z' suffix."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def get_default_db_path() -> Path:
    """Resolve SQLite database file path (respecting NETQ_DB_PATH env override)."""
    override = os.environ.get("NETQ_DB_PATH")
    if override:
        return Path(override)
    return DATABASE_DIR / "netq_check.sqlite3"


class DatabaseManager:
    """Manages SQLite connections, schema initialization, migrations, and transactions."""

    def __init__(self, db_path: Optional[str | Path] = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else get_default_db_path()
        if str(self.db_path) != ":memory:":
            self.db_path.parent.mkdir(parents=True, exist_ok=True)

    def connect(self) -> sqlite3.Connection:
        """Open a SQLite connection with foreign_keys=ON and Row factory enabled."""
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        if str(self.db_path) != ":memory:":
            conn.execute("PRAGMA journal_mode = WAL;")
        return conn

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """
        Execute operations inside an atomic transaction.
        Commits on clean exit, rolls back on any exception, and always closes connection.
        """
        conn = self.connect()
        try:
            conn.execute("BEGIN;")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def initialize(self) -> int:
        """
        Initialize schema and record schema version in schema_migrations.
        Idempotent: safe to call repeatedly on an existing database.
        Returns the active schema version.
        """
        schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
        with self.transaction() as conn:
            # Execute DDL statements safely while keeping explicit transaction semantics
            for statement in self._split_sql_statements(schema_sql):
                if statement.upper().startswith("PRAGMA "):
                    continue
                conn.execute(statement)

            existing = conn.execute(
                "SELECT version FROM schema_migrations WHERE version = ?",
                (SCHEMA_VERSION,),
            ).fetchone()
            if existing is None:
                conn.execute(
                    """
                    INSERT INTO schema_migrations (version, description, applied_at)
                    VALUES (?, ?, ?)
                    """,
                    (SCHEMA_VERSION, "Initial NetQ Check SQLite schema", utc_now_iso()),
                )
        return self.get_schema_version()

    def get_schema_version(self) -> int:
        """Return the highest applied schema migration version (0 if uninitialized)."""
        conn = self.connect()
        try:
            table = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='schema_migrations'"
            ).fetchone()
            if table is None:
                return 0
            row = conn.execute("SELECT COALESCE(MAX(version), 0) AS v FROM schema_migrations").fetchone()
            return int(row["v"]) if row else 0
        finally:
            conn.close()

    def list_tables(self) -> list[str]:
        """List all user tables in the SQLite database."""
        conn = self.connect()
        try:
            rows = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
            return [r["name"] for r in rows]
        finally:
            conn.close()

    @staticmethod
    def _split_sql_statements(sql_text: str) -> list[str]:
        statements: list[str] = []
        current: list[str] = []
        for line in sql_text.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("--"):
                continue
            current.append(line)
            if stripped.endswith(";"):
                stmt = "\n".join(current).strip().rstrip(";").strip()
                if stmt:
                    statements.append(stmt)
                current = []
        tail = "\n".join(current).strip().rstrip(";").strip()
        if tail:
            statements.append(tail)
        return statements
