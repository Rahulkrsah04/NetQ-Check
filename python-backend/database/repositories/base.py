"""Shared helpers and exceptions for NetQ Check SQLite repositories."""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Optional


class RepositoryError(Exception):
    """Base exception for repository layer errors."""


class RepositoryValidationError(RepositoryError, ValueError):
    """Raised when input data fails validation before or during persistence."""


class DuplicateRecordError(RepositoryError):
    """Raised when attempting to insert a record with an existing unique identifier."""


class RecordNotFoundError(RepositoryError):
    """Raised when a required target record does not exist."""


def require_non_empty_str(value: Any, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise RepositoryValidationError(f"Field '{field_name}' must be a non-empty string.")
    return value.strip()


def to_json(value: Any, default: Any = None) -> Optional[str]:
    if value is None:
        return None if default is None else json.dumps(default)
    return json.dumps(value, ensure_ascii=False)


def from_json(raw: Optional[str], default: Any = None) -> Any:
    if raw is None or raw == "":
        return default
    return json.loads(raw)


def translate_sqlite_error(exc: sqlite3.IntegrityError, context: str) -> RepositoryError:
    msg = str(exc)
    lowered = msg.lower()
    if "unique constraint" in lowered or "primary key" in lowered:
        return DuplicateRecordError(f"Duplicate identifier during {context}: {msg}")
    if "foreign key constraint" in lowered:
        return RepositoryValidationError(f"Referential integrity violation during {context}: {msg}")
    if "check constraint" in lowered or "not null constraint" in lowered:
        return RepositoryValidationError(f"Invalid field value during {context}: {msg}")
    return RepositoryError(f"Database integrity error during {context}: {msg}")
