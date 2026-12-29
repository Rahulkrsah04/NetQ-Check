"""
NetQ Check — Server-Side Authentication, SQLite User Store & RBAC
Implements:
  - SQLite-backed users with salted werkzeug.security password hashes
  - HMAC-SHA256 signed session tokens delivered via HttpOnly cookies and Bearer tokens
  - Strict role enforcement (INSPECTOR, SUPERVISOR, ADMIN)
  - Privilege-escalation prevention on registration and role-switching
  - Environment-gated academic demo accounts (zero hardcoded production passwords)
"""

from __future__ import annotations

import base64
from functools import wraps
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import threading
import time
import uuid
from typing import Any, Callable, Dict, Iterable, Optional

from flask import Response, g, jsonify, request
from werkzeug.security import check_password_hash, generate_password_hash

from database.db import DatabaseManager, get_default_db_path, utc_now_iso
from database.repositories.base import to_json


SESSION_COOKIE_NAME = "netq_session"
SESSION_TTL_SECONDS = 8 * 60 * 60  # 8 hours

VALID_ROLES = ("INSPECTOR", "SUPERVISOR", "ADMIN")

DEMO_PERSONAS: Dict[str, Dict[str, str]] = {
    "INSPECTOR": {
        "uid": "USR-INSP-01",
        "email": "inspector@netqcheck.gov.in",
        "displayName": "Raj Kumar",
        "role": "INSPECTOR",
        "designation": "Legal Metrology Inspector",
        "organization": "Department of Consumer Affairs (Delhi Zone)",
        "badgeNumber": "LMI-DL-2024-88",
        "passwordEnv": "NETQ_DEMO_INSPECTOR_PASSWORD",
    },
    "SUPERVISOR": {
        "uid": "USR-SUP-01",
        "email": "supervisor@netqcheck.gov.in",
        "displayName": "Priya Sharma",
        "role": "SUPERVISOR",
        "designation": "Senior Enforcement Officer",
        "organization": "Legal Metrology Enforcement Division",
        "badgeNumber": "SEO-DL-2022-14",
        "passwordEnv": "NETQ_DEMO_SUPERVISOR_PASSWORD",
    },
    "ADMIN": {
        "uid": "USR-ADM-01",
        "email": "admin@netqcheck.gov.in",
        "displayName": "Anil Mehta",
        "role": "ADMIN",
        "designation": "System Administrator",
        "organization": "National Informatics & Compliance Hub",
        "badgeNumber": "ADM-HQ-2021-01",
        "passwordEnv": "NETQ_DEMO_ADMIN_PASSWORD",
    },
}

_PROCESS_FALLBACK_SECRET = secrets.token_urlsafe(48)
_SECRET_LOCK = threading.Lock()
_PERSISTED_SECRET_CACHE: Dict[str, bytes] = {}
_REVOKED_JTIS: set[str] = set()
_REVOKED_EXPIRIES: Dict[str, int] = {}
_REVOKED_LOCK = threading.Lock()


def _resolve_revocation_db(db: Optional[DatabaseManager] = None) -> Optional[DatabaseManager]:
    if db is not None:
        return None if str(db.db_path) == ":memory:" else db
    db_path = get_default_db_path()
    if str(db_path) == ":memory:":
        return None
    return DatabaseManager(db_path)


def _ensure_revoked_tokens_table(conn: Any) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS revoked_tokens (
            jti TEXT PRIMARY KEY,
            expires_at INTEGER NOT NULL,
            revoked_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_revoked_tokens_expires ON revoked_tokens(expires_at)"
    )


def cleanup_expired_revocations(
    db: Optional[DatabaseManager] = None,
    now_ts: Optional[int] = None,
) -> int:
    """Remove expired JWT revocation entries from memory cache and SQLite store."""
    now = int(now_ts if now_ts is not None else time.time())
    with _REVOKED_LOCK:
        expired_keys = [k for k, exp in _REVOKED_EXPIRIES.items() if exp <= now]
        for k in expired_keys:
            _REVOKED_EXPIRIES.pop(k, None)
            _REVOKED_JTIS.discard(k)

    target_db = _resolve_revocation_db(db)
    if target_db is None:
        return len(expired_keys)

    try:
        with target_db.transaction() as conn:
            _ensure_revoked_tokens_table(conn)
            cur = conn.execute("DELETE FROM revoked_tokens WHERE expires_at <= ?", (now,))
            return int(cur.rowcount or 0)
    except Exception:
        return len(expired_keys)


def is_token_revoked(jti: str, db: Optional[DatabaseManager] = None) -> bool:
    """Check whether a JWT ID is revoked in worker memory or persisted SQLite table."""
    if not jti:
        return False
    now = int(time.time())
    with _REVOKED_LOCK:
        if jti in _REVOKED_JTIS:
            exp = _REVOKED_EXPIRIES.get(jti)
            if exp is None or exp > now:
                return True
            _REVOKED_EXPIRIES.pop(jti, None)
            _REVOKED_JTIS.discard(jti)

    target_db = _resolve_revocation_db(db)
    if target_db is None:
        return False

    try:
        conn = target_db.connect()
        try:
            _ensure_revoked_tokens_table(conn)
            row = conn.execute(
                "SELECT expires_at FROM revoked_tokens WHERE jti = ?",
                (jti,),
            ).fetchone()
        finally:
            conn.close()
        if row is not None:
            exp_val = int(row["expires_at"])
            if exp_val > now:
                with _REVOKED_LOCK:
                    _REVOKED_JTIS.add(jti)
                    _REVOKED_EXPIRIES[jti] = exp_val
                return True
        return False
    except Exception:
        return False


def _resolve_auth_key_path() -> Optional[Path]:
    explicit = (os.environ.get("NETQ_AUTH_KEY_PATH") or "").strip()
    if explicit:
        return Path(explicit).expanduser().resolve()
    db_path = get_default_db_path()
    if str(db_path) == ":memory:":
        return None
    return Path(db_path).expanduser().resolve().parent / ".netq_auth_secret"


def get_auth_secret() -> bytes:
    """
    Resolve session signing secret cleanly without hardcoded defaults:
    1. NETQ_AUTH_SECRET environment variable if configured
    2. Persisted random secret next to SQLite data directory (.netq_auth_secret)
       so restarts/idle spin-ups keep active sessions valid across worker lifecycles
    3. Per-process random secret fallback if running strictly in-memory/read-only
    """
    configured = (os.environ.get("NETQ_AUTH_SECRET") or "").strip()
    if configured:
        return configured.encode("utf-8")

    key_path = _resolve_auth_key_path()
    if key_path is None:
        return _PROCESS_FALLBACK_SECRET.encode("utf-8")

    cache_key = str(key_path)
    with _SECRET_LOCK:
        cached = _PERSISTED_SECRET_CACHE.get(cache_key)
        if cached:
            return cached

        try:
            key_path.parent.mkdir(parents=True, exist_ok=True)
            if key_path.is_file():
                existing = key_path.read_text(encoding="utf-8").strip()
                if len(existing) >= 16:
                    secret_bytes = existing.encode("utf-8")
                    _PERSISTED_SECRET_CACHE[cache_key] = secret_bytes
                    return secret_bytes

            generated = secrets.token_urlsafe(48)
            try:
                fd = os.open(str(key_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                try:
                    os.write(fd, generated.encode("utf-8"))
                finally:
                    os.close(fd)
            except FileExistsError:
                generated = key_path.read_text(encoding="utf-8").strip() or generated

            try:
                os.chmod(str(key_path), 0o600)
            except OSError:
                pass

            secret_bytes = generated.encode("utf-8")
            _PERSISTED_SECRET_CACHE[cache_key] = secret_bytes
            return secret_bytes
        except OSError:
            return _PROCESS_FALLBACK_SECRET.encode("utf-8")


def is_demo_auth_enabled() -> bool:
    """Academic demo login is enabled only when NETQ_ENABLE_DEMO_AUTH is explicitly truthy."""
    raw = (os.environ.get("NETQ_ENABLE_DEMO_AUTH") or "").strip().lower()
    return raw in {"1", "true", "yes", "on"}


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _b64url_decode(encoded: str) -> bytes:
    padding = "=" * (-len(encoded) % 4)
    return base64.urlsafe_b64decode(encoded + padding)


def _format_user_row(row: Any, active_role: Optional[str] = None, base_role: Optional[str] = None) -> Dict[str, Any]:
    stored_role = str(row["role"])
    effective_base = base_role or stored_role
    effective_role = active_role or stored_role
    return {
        "uid": str(row["uid"]),
        "email": str(row["email"]),
        "displayName": str(row["display_name"]),
        "role": effective_role,
        "baseRole": effective_base,
        "designation": row["designation"] or _default_designation(effective_role),
        "organization": row["organization"] or _default_organization(effective_role),
        "badgeNumber": row["badge_number"] or "LMI-REG-1001",
    }


def _default_designation(role: str) -> str:
    if role == "ADMIN":
        return "System Administrator"
    if role == "SUPERVISOR":
        return "Senior Enforcement Officer"
    return "Legal Metrology Inspector"


def _default_organization(role: str) -> str:
    if role == "ADMIN":
        return "National Informatics & Compliance Hub"
    if role == "SUPERVISOR":
        return "Legal Metrology Enforcement Division"
    return "Legal Metrology Inspection Division"


def ensure_seed_users(db: DatabaseManager) -> None:
    """
    Idempotently seed demo user profiles into SQLite users table.
    Password hashes are populated only if environment password variables are supplied;
    no hardcoded password literals are stored in source code.
    """
    now = utc_now_iso()
    shared_demo_pw = (os.environ.get("NETQ_DEMO_PASSWORD") or "").strip()

    with db.transaction() as conn:
        for role, persona in DEMO_PERSONAS.items():
            raw_pw = (os.environ.get(persona["passwordEnv"]) or shared_demo_pw).strip()
            pw_hash = generate_password_hash(raw_pw) if raw_pw else None
            existing = conn.execute(
                "SELECT uid, password_hash FROM users WHERE uid = ? OR email = ?",
                (persona["uid"], persona["email"]),
            ).fetchone()
            if existing is None:
                conn.execute(
                    """
                    INSERT INTO users (
                        uid, email, password_hash, display_name, role,
                        designation, organization, badge_number, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        persona["uid"],
                        persona["email"],
                        pw_hash,
                        persona["displayName"],
                        role,
                        persona["designation"],
                        persona["organization"],
                        persona["badgeNumber"],
                        now,
                        now,
                    ),
                )
            elif pw_hash and not existing["password_hash"]:
                conn.execute(
                    "UPDATE users SET password_hash = ?, updated_at = ? WHERE uid = ?",
                    (pw_hash, now, existing["uid"]),
                )


def record_server_audit(
    db: DatabaseManager,
    action: str,
    entity_type: str,
    entity_id: str,
    user: Optional[Dict[str, Any]] = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> None:
    now = utc_now_iso()
    actor = user or {}
    with db.transaction() as conn:
        conn.execute(
            """
            INSERT INTO audit_logs (
                audit_id, user_id, user_name, user_role,
                action, entity_type, entity_id, metadata_json, timestamp
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"AUD-{uuid.uuid4().hex[:12].upper()}",
                actor.get("uid"),
                str(actor.get("displayName") or actor.get("email") or "System"),
                str(actor.get("role") or "SYSTEM"),
                action,
                entity_type,
                entity_id or "N/A",
                to_json(metadata or {}, {}),
                now,
            ),
        )


def issue_session_token(user: Dict[str, Any], ttl_seconds: int = SESSION_TTL_SECONDS) -> str:
    now = int(time.time())
    payload = {
        "uid": user["uid"],
        "email": user["email"],
        "displayName": user["displayName"],
        "role": user["role"],
        "baseRole": user.get("baseRole") or user["role"],
        "designation": user.get("designation") or _default_designation(user["role"]),
        "organization": user.get("organization") or _default_organization(user["role"]),
        "badgeNumber": user.get("badgeNumber") or "",
        "iat": now,
        "exp": now + ttl_seconds,
        "jti": uuid.uuid4().hex,
    }
    payload_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    payload_b64 = _b64url_encode(payload_bytes)
    sig = hmac.new(get_auth_secret(), payload_b64.encode("ascii"), hashlib.sha256).digest()
    return f"{payload_b64}.{_b64url_encode(sig)}"


def verify_session_token_detailed(token: Optional[str]) -> tuple[Optional[Dict[str, Any]], Optional[str], Optional[str]]:
    """
    Validate HMAC-SHA256 session token and return (payload, error_code, error_message).
    Distinguishes missing, expired, revoked, and malformed/invalid-signature tokens.
    """
    if not token or not isinstance(token, str) or not token.strip():
        return None, "UNAUTHORIZED", "Authentication required. Please sign in to access this endpoint."
    if "." not in token:
        return None, "UNAUTHORIZED", "Invalid session token format. Please sign in again."
    parts = token.strip().split(".", 1)
    if len(parts) != 2:
        return None, "UNAUTHORIZED", "Invalid session token format. Please sign in again."
    payload_b64, sig_b64 = parts
    try:
        expected_sig = hmac.new(get_auth_secret(), payload_b64.encode("ascii"), hashlib.sha256).digest()
        provided_sig = _b64url_decode(sig_b64)
        if not hmac.compare_digest(expected_sig, provided_sig):
            return None, "UNAUTHORIZED", "Session signature is no longer valid. Please sign in again."
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        if not isinstance(payload, dict):
            return None, "UNAUTHORIZED", "Invalid session payload. Please sign in again."
        if int(payload.get("exp") or 0) <= int(time.time()):
            return None, "SESSION_EXPIRED", "Your session has expired. Please sign in again."
        jti = str(payload.get("jti") or "")
        if jti and is_token_revoked(jti):
            return None, "UNAUTHORIZED", "Session has been signed out or revoked. Please sign in again."
        if payload.get("role") not in VALID_ROLES:
            return None, "UNAUTHORIZED", "Invalid session role claims. Please sign in again."
        return payload, None, None
    except Exception:
        return None, "UNAUTHORIZED", "Invalid session credentials. Please sign in again."


def verify_session_token(token: Optional[str]) -> Optional[Dict[str, Any]]:
    payload, _, _ = verify_session_token_detailed(token)
    return payload


def revoke_session_token(token: Optional[str], db: Optional[DatabaseManager] = None) -> None:
    payload = verify_session_token(token)
    if payload and payload.get("jti"):
        jti = str(payload["jti"])
        exp = int(payload.get("exp") or (int(time.time()) + SESSION_TTL_SECONDS))
        with _REVOKED_LOCK:
            _REVOKED_JTIS.add(jti)
            _REVOKED_EXPIRIES[jti] = exp
        target_db = _resolve_revocation_db(db)
        if target_db is not None:
            now_ts = int(time.time())
            try:
                with target_db.transaction() as conn:
                    _ensure_revoked_tokens_table(conn)
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO revoked_tokens (jti, expires_at, revoked_at)
                        VALUES (?, ?, ?)
                        """,
                        (jti, exp, utc_now_iso()),
                    )
                    conn.execute("DELETE FROM revoked_tokens WHERE expires_at <= ?", (now_ts,))
            except Exception:
                pass


def extract_request_token() -> Optional[str]:
    auth_header = request.headers.get("Authorization", "").strip()
    if auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
        if token:
            return token
    cookie_token = request.cookies.get(SESSION_COOKIE_NAME)
    if cookie_token:
        return cookie_token
    return None


def attach_session_cookie(response: Response, token: str, ttl_seconds: int = SESSION_TTL_SECONDS) -> Response:
    response.set_cookie(
        SESSION_COOKIE_NAME,
        value=token,
        max_age=ttl_seconds,
        httponly=True,
        samesite="Lax",
        secure=bool(request.is_secure),
        path="/",
    )
    return response


def clear_session_cookie(response: Response) -> Response:
    response.delete_cookie(SESSION_COOKIE_NAME, path="/", samesite="Lax")
    return response


def inspect_request_auth() -> tuple[Optional[Dict[str, Any]], Optional[str], Optional[str]]:
    token = extract_request_token()
    return verify_session_token_detailed(token)


def get_authenticated_user() -> Optional[Dict[str, Any]]:
    token = extract_request_token()
    return verify_session_token(token)


def validate_role_transition(base_role: str, target_role: str) -> tuple[bool, Optional[str]]:
    if target_role not in VALID_ROLES:
        return False, f"Invalid target role '{target_role}'."
    if base_role == "INSPECTOR" and target_role != "INSPECTOR":
        return False, "Unauthorized: Field inspectors cannot elevate session privileges."
    if base_role == "SUPERVISOR" and target_role == "ADMIN":
        return False, "Unauthorized: Supervisors cannot elevate to administrative status."
    return True, None


def authenticate_with_password(db: DatabaseManager, email: str, password: str) -> Optional[Dict[str, Any]]:
    clean_email = (email or "").strip().lower()
    if not clean_email or len(clean_email) > 254 or not password or len(password) > 128:
        return None
    conn = db.connect()
    try:
        row = conn.execute(
            """
            SELECT uid, email, password_hash, display_name, role, designation, organization, badge_number
            FROM users WHERE LOWER(email) = ?
            """,
            (clean_email,),
        ).fetchone()
    finally:
        conn.close()

    if row is None or not row["password_hash"]:
        return None
    if not check_password_hash(str(row["password_hash"]), password):
        return None
    return _format_user_row(row)


def authenticate_demo_persona(db: DatabaseManager, role: str) -> Optional[Dict[str, Any]]:
    clean_role = (role or "INSPECTOR").strip().upper()
    if clean_role not in DEMO_PERSONAS:
        return None
    ensure_seed_users(db)
    persona = DEMO_PERSONAS[clean_role]
    conn = db.connect()
    try:
        row = conn.execute(
            """
            SELECT uid, email, display_name, role, designation, organization, badge_number
            FROM users WHERE uid = ?
            """,
            (persona["uid"],),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    return _format_user_row(row)


def register_inspector_account(
    db: DatabaseManager,
    *,
    email: str,
    password: str,
    display_name: Optional[str] = None,
) -> tuple[Optional[Dict[str, Any]], Optional[str], int]:
    clean_email = (email or "").strip().lower()
    if not clean_email or "@" not in clean_email or len(clean_email) > 254:
        return None, "Please enter a valid email address.", 400
    if not password or not password.strip() or len(password) < 6:
        return None, "Password must be at least 6 characters.", 400
    if len(password) > 128:
        return None, "Password must not exceed 128 characters.", 400

    clean_name = (display_name or clean_email.split("@")[0].replace(".", " ")).strip()[:120]
    if not clean_name:
        clean_name = "Inspector"

    now = utc_now_iso()
    uid = f"USR-{uuid.uuid4().hex[:10].upper()}"
    badge = f"LMI-{secrets.randbelow(9000) + 1000}"
    pw_hash = generate_password_hash(password)

    # Public self-registration is strictly scoped to INSPECTOR to block privilege escalation
    role = "INSPECTOR"

    with db.transaction() as conn:
        existing = conn.execute("SELECT 1 FROM users WHERE LOWER(email) = ?", (clean_email,)).fetchone()
        if existing is not None:
            return None, "An account with this email already exists.", 409
        conn.execute(
            """
            INSERT INTO users (
                uid, email, password_hash, display_name, role,
                designation, organization, badge_number, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                uid,
                clean_email,
                pw_hash,
                clean_name,
                role,
                _default_designation(role),
                _default_organization(role),
                badge,
                now,
                now,
            ),
        )
        row = conn.execute(
            """
            SELECT uid, email, display_name, role, designation, organization, badge_number
            FROM users WHERE uid = ?
            """,
            (uid,),
        ).fetchone()
    return _format_user_row(row), None, 201


def require_auth(fn: Callable) -> Callable:
    """Require a valid server-side session token (cookie or Bearer header)."""

    @wraps(fn)
    def wrapper(*args, **kwargs):
        user, err_code, err_msg = inspect_request_auth()
        if user is None:
            return (
                jsonify(
                    {
                        "success": False,
                        "code": err_code or "UNAUTHORIZED",
                        "error": err_msg or "Authentication required. Please sign in to access this endpoint.",
                    }
                ),
                401,
            )
        g.current_user = user
        return fn(*args, **kwargs)

    return wrapper


def require_roles(*allowed_roles: Iterable[str]) -> Callable:
    """Require authentication and an authorized role in allowed_roles (ADMIN implicitly permitted)."""
    flat_roles = set()
    for r in allowed_roles:
        if isinstance(r, str):
            flat_roles.add(r.upper())
        else:
            for item in r:
                flat_roles.add(str(item).upper())

    def decorator(fn: Callable) -> Callable:
        @wraps(fn)
        def wrapper(*args, **kwargs):
            user, err_code, err_msg = inspect_request_auth()
            if user is None:
                return (
                    jsonify(
                        {
                            "success": False,
                            "code": err_code or "UNAUTHORIZED",
                            "error": err_msg or "Authentication required. Please sign in to access this endpoint.",
                        }
                    ),
                    401,
                )
            g.current_user = user
            role = str(user.get("role") or "").upper()
            if role != "ADMIN" and role not in flat_roles:
                return (
                    jsonify(
                        {
                            "success": False,
                            "code": "FORBIDDEN",
                            "error": f"Role '{role}' is not authorized to perform this action.",
                        }
                    ),
                    403,
                )
            return fn(*args, **kwargs)

        return wrapper

    return decorator
