"""
NetQ Check — Flask + OpenCV Preprocessing Backend
Exposes:
  GET  /health     — backend availability and Python/OpenCV versions
  POST /preprocess — controlled OpenCV label image preprocessing for OCR
"""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version as pkg_version
import json
import logging
import os
from pathlib import Path
import platform
import re
import time
import uuid
import cv2
import numpy as np
from flask import Flask, Response, g, jsonify, request, send_file, send_from_directory
from flask_cors import CORS
from werkzeug.middleware.proxy_fix import ProxyFix

from auth_service import (
    attach_session_cookie,
    authenticate_demo_persona,
    authenticate_with_password,
    clear_session_cookie,
    ensure_seed_users,
    extract_request_token,
    get_authenticated_user,
    is_demo_auth_enabled,
    issue_session_token,
    record_server_audit,
    register_inspector_account,
    require_auth,
    require_roles,
    revoke_session_token,
    validate_role_transition,
)
from image_processor import ImageValidationError, preprocess_label_image
from compliance import RULE_SET_VERSION, evaluate_compliance
from normalization import normalize_extracted_data
from ocr import PythonOcrEngine, build_ocr_response
from parser import fuse_multi_image_declarations, parse_ocr_declarations
from persistence_service import (
    DuplicateInspectionError,
    PersistenceValidationError,
    UnauthorizedRecordError,
    create_report_record,
    get_dashboard_summary,
    get_database_manager,
    get_image_record,
    get_inspection,
    get_product_detail,
    list_audit_logs,
    list_inspections,
    list_products,
    list_reports,
    migrate_legacy_localstorage,
    save_complete_inspection,
    update_inspection_declarations,
)
from security import apply_security_headers, get_allowed_origins, rate_limit
from inspection_extensions import (analyze_readability, set_calibration, followup_for,
    update_followup, followup_counts, build_editable_report)

APP_VERSION = "1.0.0"

logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("netq.backend")

BACKEND_DIR = Path(__file__).resolve().parent
FRONTEND_DIST_DIR = Path(
    os.environ.get("NETQ_FRONTEND_DIST") or (BACKEND_DIR.parent / "dist")
).resolve()


def get_flask_version() -> str:
    try:
        return pkg_version("flask")
    except PackageNotFoundError:
        return "unknown"

EXPOSE_HEADERS = [
    "X-OpenCV-Version",
    "X-Preprocess-Width",
    "X-Preprocess-Height",
    "X-Original-Width",
    "X-Original-Height",
    "X-Preprocess-Resized",
    "X-Preprocess-Resize-Mode",
    "X-Preprocess-Threshold-Applied",
    "X-Preprocess-Pipeline",
    "X-Preprocess-Time-Ms",
    "X-Request-Id",
]

app = Flask(__name__, static_folder=None)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_port=1)
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024 * 1024  # 64 MB request envelope for multi-image inspections
app.config["MAX_FORM_MEMORY_SIZE"] = 32 * 1024 * 1024  # 32 MB for JSON metadata form part in Werkzeug 3.1+
CORS(
    app,
    resources={r"/*": {"origins": get_allowed_origins()}},
    supports_credentials=True,
    expose_headers=EXPOSE_HEADERS,
)
ocr_engine = PythonOcrEngine()
_db_manager = get_database_manager()
ensure_seed_users(_db_manager)


_REQ_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def _get_request_id() -> str:
    rid = getattr(g, "request_id", None)
    if rid:
        return str(rid)
    incoming = (request.headers.get("X-Request-Id") or "").strip()
    rid = incoming if incoming and _REQ_ID_RE.match(incoming) else f"REQ-{uuid.uuid4().hex[:12]}"
    g.request_id = rid
    return rid


def _internal_error_response(stage: str, *, scan_id: str = "") -> tuple[Response, int]:
    req_id = _get_request_id()
    error_id = f"ERR-{uuid.uuid4().hex[:8].upper()}"
    logger.exception(
        "INTERNAL_ERROR reqId=%s errorId=%s stage=%s method=%s path=%s scanId=%s",
        req_id,
        error_id,
        stage,
        request.method,
        request.path,
        scan_id or "-",
    )
    return (
        jsonify(
            {
                "success": False,
                "code": "INTERNAL_ERROR",
                "error": f"Internal server error (ref: {error_id}).",
                "errorId": error_id,
                "requestId": req_id,
            }
        ),
        500,
    )


@app.before_request
def _bind_request_correlation_id() -> None:
    _get_request_id()


@app.after_request
def _add_security_headers(response: Response) -> Response:
    response.headers.setdefault("X-Request-Id", _get_request_id())
    if request.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    return apply_security_headers(response)


@app.before_request
def prevent_cross_site_state_changes():
    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        origin = request.headers.get("Origin")
        allowed = set(get_allowed_origins()) | {request.host_url.rstrip("/")}
        if (origin is not None and origin.rstrip("/") not in allowed) or (
            origin is None and request.headers.get("Sec-Fetch-Site") == "cross-site"
        ):
            return jsonify({"success": False, "code": "FORBIDDEN", "error": "Untrusted request origin."}), 403
    return None


def _ephemeral_storage_enabled():
    return os.environ.get("NETQ_EPHEMERAL_STORAGE", "").strip().lower() in {"1", "true", "yes", "on"}


@app.get("/health")
def health():
    db_ok = False
    try:
        db_mgr = get_database_manager()
        db_ok = db_mgr.get_schema_version() >= 1
    except Exception as exc:
        logger.warning("Health DB probe failed: %s", exc)

    return jsonify(
        {
            "status": "ok" if db_ok else "degraded",
            "service": "netq-check-backend",
            "version": APP_VERSION,
            "pythonVersion": platform.python_version(),
            "flaskVersion": get_flask_version(),
            "opencvVersion": cv2.__version__,
            "numpyVersion": np.__version__,
            "databaseReady": db_ok,
            "demoAuthEnabled": is_demo_auth_enabled(),
            "ephemeralStorage": _ephemeral_storage_enabled(),
        }
    )


@app.get("/api/auth/me")
def auth_me():
    user = get_authenticated_user()
    if user is None:
        return (
            jsonify(
                {
                    "authenticated": False,
                    "user": None,
                    "demoAuthEnabled": is_demo_auth_enabled(),
                    "ephemeralStorage": _ephemeral_storage_enabled(),
                }
            ),
            200,
        )
    return (
        jsonify(
            {
                "authenticated": True,
                "user": {
                    "uid": user["uid"],
                    "email": user["email"],
                    "displayName": user["displayName"],
                    "role": user["role"],
                    "baseRole": user.get("baseRole") or user["role"],
                    "designation": user.get("designation"),
                    "organization": user.get("organization"),
                    "badgeNumber": user.get("badgeNumber"),
                },
                "demoAuthEnabled": is_demo_auth_enabled(),
                "ephemeralStorage": _ephemeral_storage_enabled(),
            }
        ),
        200,
    )


@app.post("/api/auth/login")
@rate_limit("auth", max_requests=25, window_seconds=60)
def auth_login():
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify({"success": False, "error": "Expected JSON object."}), 400
    email = str(data.get("email") or "").strip()
    password = str(data.get("password") or "")
    requested_role = str(data.get("role") or "").strip().upper()

    if not email or not password:
        return jsonify({"success": False, "error": "Please provide email and password."}), 400

    db_mgr = get_database_manager()
    ensure_seed_users(db_mgr)
    user = authenticate_with_password(db_mgr, email, password)
    if user is None:
        return jsonify({"success": False, "code": "INVALID_CREDENTIALS", "error": "Invalid email or password."}), 401

    if requested_role:
        allowed, reason = validate_role_transition(user["baseRole"], requested_role)
        if not allowed:
            return jsonify({"success": False, "code": "FORBIDDEN", "error": reason}), 403
        user["role"] = requested_role

    token = issue_session_token(user)
    record_server_audit(db_mgr, "LOGIN", "USER", user["uid"], user=user, metadata={"role": user["role"]})
    resp = jsonify({"success": True, "user": user, "token": token})
    return attach_session_cookie(resp, token), 200


@app.post("/api/auth/demo-login")
@rate_limit("auth", max_requests=25, window_seconds=60)
def auth_demo_login():
    if not is_demo_auth_enabled():
        return (
            jsonify(
                {
                    "success": False,
                    "code": "DEMO_AUTH_DISABLED",
                    "error": "Demo sign-in is disabled. Please sign in with valid credentials.",
                }
            ),
            403,
        )

    data = request.get_json(silent=True) or {}
    role = str(data.get("role") or "INSPECTOR").strip().upper()
    db_mgr = get_database_manager()
    user = authenticate_demo_persona(db_mgr, role)
    if user is None:
        return jsonify({"success": False, "error": f"Unknown demo role '{role}'."}), 400

    token = issue_session_token(user)
    record_server_audit(
        db_mgr,
        "LOGIN",
        "USER",
        user["uid"],
        user=user,
        metadata={"role": user["role"], "authMode": "academic_demo"},
    )
    resp = jsonify({"success": True, "user": user, "token": token})
    return attach_session_cookie(resp, token), 200


@app.post("/api/auth/register")
@rate_limit("auth", max_requests=20, window_seconds=60)
def auth_register():
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify({"success": False, "error": "Expected JSON object."}), 400
    email = str(data.get("email") or "").strip()
    password = str(data.get("password") or "")
    name = str(data.get("name") or data.get("displayName") or "").strip()

    db_mgr = get_database_manager()
    user, error_msg, status_code = register_inspector_account(
        db_mgr,
        email=email,
        password=password,
        display_name=name,
    )
    if error_msg or user is None:
        return jsonify({"success": False, "error": error_msg or "Registration failed."}), status_code

    token = issue_session_token(user)
    record_server_audit(db_mgr, "REGISTER", "USER", user["uid"], user=user, metadata={"role": user["role"]})
    resp = jsonify({"success": True, "user": user, "token": token})
    return attach_session_cookie(resp, token), 201


@app.post("/api/auth/switch-role")
@require_auth
@rate_limit("auth_switch_role", max_requests=20, window_seconds=60)
def auth_switch_role():
    data = request.get_json(silent=True) or {}
    target_role = str(data.get("role") or "").strip().upper()
    current = g.current_user
    base_role = str(current.get("baseRole") or current.get("role") or "INSPECTOR").upper()

    allowed, reason = validate_role_transition(base_role, target_role)
    if not allowed:
        return jsonify({"success": False, "code": "FORBIDDEN", "error": reason}), 403

    updated_user = {
        "uid": current["uid"],
        "email": current["email"],
        "displayName": current["displayName"],
        "role": target_role,
        "baseRole": base_role,
        "designation": (
            "System Administrator"
            if target_role == "ADMIN"
            else "Senior Enforcement Officer"
            if target_role == "SUPERVISOR"
            else "Legal Metrology Inspector"
        ),
        "organization": current.get("organization"),
        "badgeNumber": current.get("badgeNumber"),
    }
    revoke_session_token(extract_request_token())
    token = issue_session_token(updated_user)
    db_mgr = get_database_manager()
    record_server_audit(
        db_mgr,
        "ROLE_SWITCHED",
        "USER",
        updated_user["uid"],
        user=updated_user,
        metadata={"previousRole": current.get("role"), "newRole": target_role},
    )
    resp = jsonify({"success": True, "user": updated_user, "token": token})
    return attach_session_cookie(resp, token), 200


@app.post("/api/auth/logout")
def auth_logout():
    token = extract_request_token()
    user = get_authenticated_user()
    if user:
        try:
            db_mgr = get_database_manager()
            record_server_audit(db_mgr, "LOGOUT", "USER", user["uid"], user=user)
        except Exception:
            pass
    revoke_session_token(token)
    resp = jsonify({"success": True})
    return clear_session_cookie(resp), 200


@app.post("/preprocess")
@require_auth
@rate_limit("preprocess", max_requests=60, window_seconds=60)
def preprocess():
    if "image" not in request.files:
        return (
            jsonify(
                {
                    "error": "Missing 'image' file field in multipart/form-data request.",
                    "code": "MISSING_IMAGE",
                }
            ),
            400,
        )

    uploaded = request.files["image"]
    filename = uploaded.filename or ""
    image_bytes = uploaded.read()

    try:
        result = preprocess_label_image(image_bytes, filename=filename)
    except ImageValidationError as exc:
        return jsonify({"error": str(exc), "code": "INVALID_IMAGE"}), 400
    except Exception:
        return _internal_error_response("preprocess")

    meta = result.metadata
    resp = Response(result.png_bytes, status=200, mimetype="image/png")
    resp.headers["X-OpenCV-Version"] = str(meta["opencvVersion"])
    resp.headers["X-Original-Width"] = str(meta["originalWidth"])
    resp.headers["X-Original-Height"] = str(meta["originalHeight"])
    resp.headers["X-Preprocess-Width"] = str(meta["processedWidth"])
    resp.headers["X-Preprocess-Height"] = str(meta["processedHeight"])
    resp.headers["X-Preprocess-Resized"] = "true" if meta["resized"] else "false"
    resp.headers["X-Preprocess-Resize-Mode"] = str(meta["resizeMode"])
    resp.headers["X-Preprocess-Threshold-Applied"] = "true" if meta["thresholdApplied"] else "false"
    resp.headers["X-Preprocess-Pipeline"] = ",".join(meta["pipeline"])
    resp.headers["X-Preprocess-Time-Ms"] = str(meta["processingTimeMs"])
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.get("/ocr/health")
def ocr_health():
    health_payload = ocr_engine.get_health()
    status_code = 200 if health_payload.get("status") == "ok" else 503
    return jsonify(health_payload), status_code


@app.post("/ocr/extract")
@require_auth
@rate_limit("ocr_extract", max_requests=60, window_seconds=60)
def ocr_extract():
    language = (request.form.get("language") or "eng").strip()
    psm_raw = request.form.get("psm", "11")
    try:
        psm = int(psm_raw)
    except (TypeError, ValueError):
        return (
            jsonify(
                build_ocr_response(
                    success=False,
                    language=language,
                    errors=[f"Invalid psm value '{psm_raw}'. Expected integer 0-13."],
                )
            ),
            400,
        )

    if "image" not in request.files:
        return (
            jsonify(
                build_ocr_response(
                    success=False,
                    language=language,
                    errors=["Missing 'image' file field in multipart/form-data request."],
                )
            ),
            400,
        )

    scan_id = (request.headers.get("X-Scan-Id") or request.form.get("scanId") or "").strip()
    image_id = (request.headers.get("X-Image-Id") or request.form.get("imageId") or "").strip()
    image_type = (request.headers.get("X-Image-Type") or request.form.get("imageType") or "").strip()
    req_started = time.perf_counter()
    uploaded = request.files["image"]
    try:
        image_bytes = uploaded.read()
        upload_read_ms = round((time.perf_counter() - req_started) * 1000.0, 2)

        payload, status_code = ocr_engine.extract_from_bytes(
            image_bytes,
            filename=uploaded.filename or "",
            language=language,
            psm=psm,
            scan_id=scan_id,
            image_id=image_id,
            image_type=image_type,
        )
    except Exception:
        return _internal_error_response("ocr_extract", scan_id=scan_id)

    handler_total_ms = round((time.perf_counter() - req_started) * 1000.0, 2)
    meta = payload.get("image_metadata")
    if isinstance(meta, dict):
        timings = meta.setdefault("timings", {})
        timings["uploadReadMs"] = upload_read_ms
        timings["flaskExtractHandlerMs"] = handler_total_ms
    logger.info(
        "API_OCR_EXTRACT reqId=%s scanId=%s imageId=%s status=%s bytes=%s uploadReadMs=%.2f handlerMs=%.2f",
        _get_request_id(),
        scan_id or "-",
        image_id or "-",
        status_code,
        len(image_bytes),
        upload_read_ms,
        handler_total_ms,
    )
    return jsonify(payload), status_code


@app.post("/ocr/parse")
@require_auth
@rate_limit("ocr_parse", max_requests=60, window_seconds=60)
def ocr_parse():
    t0 = time.perf_counter()
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify({"success": False, "code": "INVALID_PAYLOAD", "error": "Expected JSON object body."}), 400
    scan_id = (request.headers.get("X-Scan-Id") or data.get("scanId") or "").strip()
    try:
        images = data.get("images")
        if isinstance(images, list) and len(images) > 0:
            parsed_per_image = []
            t_parse_start = time.perf_counter()
            for idx, item in enumerate(images, start=1):
                if not isinstance(item, dict):
                    return jsonify({"success": False, "code": "INVALID_PAYLOAD", "error": "Each item in 'images' must be a JSON object."}), 400
                raw_text = item.get("raw_text") or ""
                lines = item.get("lines") or []
                img_id = item.get("source_image_id") or item.get("imageId") or f"IMG-{idx:02d}"
                img_type = item.get("source_image_type") or item.get("imageType") or "Front Label"
                parsed = parse_ocr_declarations(
                    raw_text,
                    lines=lines,
                    source_image_id=img_id,
                    source_image_type=img_type,
                )
                parsed_per_image.append(
                    {
                        "sourceImageId": img_id,
                        "sourceImageType": img_type,
                        "extractedData": parsed,
                    }
                )
            parse_ms = round((time.perf_counter() - t_parse_start) * 1000.0, 2)
            t_fuse_start = time.perf_counter()
            fused = fuse_multi_image_declarations(parsed_per_image)
            fusion_ms = round((time.perf_counter() - t_fuse_start) * 1000.0, 2)
            total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            logger.info(
                "API_OCR_PARSE reqId=%s scanId=%s mode=multi_image images=%s parseMs=%.2f fusionMs=%.2f totalMs=%.2f",
                _get_request_id(),
                scan_id or "-",
                len(images),
                parse_ms,
                fusion_ms,
                total_ms,
            )
            return jsonify({
                "success": True,
                "mode": "multi_image",
                **fused,
                "perImage": parsed_per_image,
                "timings": {"parseMs": parse_ms, "fusionMs": fusion_ms, "totalMs": total_ms},
            }), 200

        raw_text = data.get("raw_text")
        if not isinstance(raw_text, str):
            return jsonify({"success": False, "error": "Missing 'raw_text' string or 'images' array in JSON body."}), 400

        img_id = data.get("source_image_id") or "IMG-01"
        parsed = parse_ocr_declarations(
            raw_text,
            lines=data.get("lines") or [],
            source_image_id=img_id,
            source_image_type=data.get("source_image_type") or "Front Label",
        )
        total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        logger.info("API_OCR_PARSE reqId=%s scanId=%s imageId=%s mode=single_image totalMs=%.2f", _get_request_id(), scan_id or "-", img_id, total_ms)
        return jsonify({"success": True, "mode": "single_image", "declarations": parsed, "timings": {"parseMs": total_ms, "totalMs": total_ms}}), 200
    except Exception:
        return _internal_error_response("ocr_parse", scan_id=scan_id)


@app.post("/ocr/normalize")
@require_auth
@rate_limit("ocr_normalize", max_requests=60, window_seconds=60)
def ocr_normalize():
    t0 = time.perf_counter()
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify({"success": False, "code": "INVALID_PAYLOAD", "error": "Expected JSON object body."}), 400
    scan_id = (request.headers.get("X-Scan-Id") or data.get("scanId") or "").strip()

    try:
        if isinstance(data.get("declarations"), dict):
            t_norm0 = time.perf_counter()
            normalized = normalize_extracted_data(data["declarations"])
            norm_ms = round((time.perf_counter() - t_norm0) * 1000.0, 2)
            total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            logger.info("API_OCR_NORMALIZE reqId=%s scanId=%s mode=declarations normMs=%.2f totalMs=%.2f", _get_request_id(), scan_id or "-", norm_ms, total_ms)
            return jsonify({"success": True, "mode": "declarations", "normalized": normalized, "timings": {"normalizeMs": norm_ms, "totalMs": total_ms}}), 200

        images = data.get("images")
        if isinstance(images, list) and len(images) > 0:
            parsed_per_image = []
            t_parse0 = time.perf_counter()
            for idx, item in enumerate(images, start=1):
                if not isinstance(item, dict):
                    return jsonify({"success": False, "code": "INVALID_PAYLOAD", "error": "Each item in 'images' must be a JSON object."}), 400
                raw_text = item.get("raw_text") or ""
                lines = item.get("lines") or []
                img_id = item.get("source_image_id") or item.get("imageId") or f"IMG-{idx:02d}"
                img_type = item.get("source_image_type") or item.get("imageType") or "Front Label"
                parsed = parse_ocr_declarations(
                    raw_text,
                    lines=lines,
                    source_image_id=img_id,
                    source_image_type=img_type,
                )
                parsed_per_image.append(
                    {
                        "sourceImageId": img_id,
                        "sourceImageType": img_type,
                        "extractedData": parsed,
                    }
                )
            parse_ms = round((time.perf_counter() - t_parse0) * 1000.0, 2)
            t_fuse0 = time.perf_counter()
            fused = fuse_multi_image_declarations(parsed_per_image)
            fusion_ms = round((time.perf_counter() - t_fuse0) * 1000.0, 2)
            t_norm0 = time.perf_counter()
            normalized = normalize_extracted_data(fused["unifiedData"])
            norm_ms = round((time.perf_counter() - t_norm0) * 1000.0, 2)
            total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            logger.info(
                "API_OCR_NORMALIZE reqId=%s scanId=%s mode=multi_image images=%s parseMs=%.2f fusionMs=%.2f normMs=%.2f totalMs=%.2f",
                _get_request_id(),
                scan_id or "-",
                len(images),
                parse_ms,
                fusion_ms,
                norm_ms,
                total_ms,
            )
            return (
                jsonify(
                    {
                        "success": True,
                        "mode": "multi_image",
                        "normalized": normalized,
                        "conflicts": fused["conflicts"],
                        "hasConflicts": fused["hasConflicts"],
                        "rejectedCandidates": fused["rejectedCandidates"],
                        "timings": {"parseMs": parse_ms, "fusionMs": fusion_ms, "normalizeMs": norm_ms, "totalMs": total_ms},
                    }
                ),
                200,
            )

        raw_text = data.get("raw_text")
        if isinstance(raw_text, str):
            parsed = parse_ocr_declarations(
                raw_text,
                lines=data.get("lines") or [],
                source_image_id=data.get("source_image_id") or "IMG-01",
                source_image_type=data.get("source_image_type") or "Front Label",
            )
            normalized = normalize_extracted_data(parsed)
            total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return jsonify({"success": True, "mode": "single_image", "declarations": parsed, "normalized": normalized, "timings": {"totalMs": total_ms}}), 200

        return (
            jsonify({"success": False, "error": "Expected 'declarations', 'images', or 'raw_text' in JSON body."}),
            400,
        )
    except Exception:
        return _internal_error_response("ocr_normalize", scan_id=scan_id)


@app.post("/compliance/evaluate")
@require_auth
@rate_limit("compliance_evaluate", max_requests=60, window_seconds=60)
def compliance_evaluate():
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify({"success": False, "code": "INVALID_PAYLOAD", "error": "Expected JSON object body."}), 400
    declarations = data.get("declarations") or data.get("normalized") or data.get("extractedData")
    if not isinstance(declarations, dict):
        return (
            jsonify(
                {
                    "success": False,
                    "error": "Missing 'declarations', 'normalized', or 'extractedData' object in JSON body.",
                }
            ),
            400,
        )

    category = data.get("productCategory") or data.get("category") or "GENERAL_PACKAGED"
    rule_set_version = data.get("ruleSetVersion") or RULE_SET_VERSION
    image_quality_context = data.get("imageQualityContext")

    try:
        result = evaluate_compliance(
            declarations,
            category,
            rule_set_version=rule_set_version,
            image_quality_context=image_quality_context,
        )
        return jsonify(result), 200
    except Exception:
        return _internal_error_response("compliance_evaluate")


@app.post("/api/inspections")
@require_auth
@rate_limit("create_inspection", max_requests=60, window_seconds=60)
def create_inspection():
    uploaded_files = {}
    if request.content_type and "multipart/form-data" in request.content_type.lower():
        raw_meta = request.form.get("metadata") or request.form.get("payload")
        if not raw_meta:
            return jsonify({"success": False, "error": "Missing 'metadata' JSON part in multipart request."}), 400
        try:
            payload = json.loads(raw_meta)
        except json.JSONDecodeError as exc:
            return jsonify({"success": False, "error": f"Invalid JSON in 'metadata': {exc}"}), 400

        for field_key, file_storage in request.files.items():
            if not file_storage:
                continue
            image_key = field_key[6:] if field_key.startswith("image_") else field_key
            uploaded_files[image_key] = (
                file_storage.filename or f"{image_key}.png",
                file_storage.read(),
                file_storage.mimetype,
            )
    else:
        payload = request.get_json(silent=True) or {}

    if not isinstance(payload, dict):
        return jsonify({"success": False, "error": "Inspection payload must be a JSON object."}), 400

    # Bind authoritative server-authenticated actor to prevent identity/role spoofing
    auth_user = g.current_user
    payload["actor"] = {
        "userId": auth_user["uid"],
        "userName": auth_user["displayName"],
        "userRole": auth_user["role"],
    }

    # Always compute authoritative compliance results from submitted declarations.
    # The client may supply stable identifiers but never the stored score or status.
    declarations = payload.get("declarations")
    supplied_assessment = payload.get("assessment")
    if not isinstance(declarations, dict):
        return jsonify({"success": False, "error": "Expected a declarations object."}), 400
    if supplied_assessment is not None and (
        not isinstance(supplied_assessment, dict) or not supplied_assessment.get("overallStatus")
    ):
        return jsonify({"success": False, "error": "Invalid supplied assessment metadata."}), 400
    try:
        scan_obj = payload.get("scan") if isinstance(payload.get("scan"), dict) else {}
        category = scan_obj.get("category") or payload.get("category") or "GENERAL_PACKAGED"
        # Re-parse values on the server instead of trusting client-supplied parsedDetails.
        for field in declarations.values():
            if isinstance(field, dict):
                field.pop("parsedDetails", None)
                if field.get("conflictDetected") and not (field.get("manualOverride") or field.get("isManualEdit")):
                    field["manualVerificationRequired"] = True
        computed = evaluate_compliance(declarations, category, rule_set_version=RULE_SET_VERSION,
            image_quality_context=payload.get("imageQualityContext"))
        requested_id = (supplied_assessment or {}).get("assessmentId")
        if requested_id:
            computed["assessmentId"] = requested_id
        payload["assessment"] = computed
        scan_obj["normalizedData"] = computed["normalizedData"]
        payload["scan"] = scan_obj
        saved = save_complete_inspection(
            payload,
            uploaded_files=uploaded_files,
            owner_scope_uid=_owner_scope_uid(),
        )
        return jsonify({"success": True, **saved}), 201
    except UnauthorizedRecordError:
        return _forbidden_record_response()
    except DuplicateInspectionError as exc:
        return (
            jsonify(
                {
                    "success": False,
                    "code": "DUPLICATE_INSPECTION",
                    "error": str(exc),
                    "existingScanId": exc.existing_scan_id,
                    "existingAssessmentId": exc.existing_assessment_id,
                }
            ),
            409,
        )
    except PersistenceValidationError as exc:
        return jsonify({"success": False, "code": "VALIDATION_ERROR", "error": str(exc)}), 400
    except Exception as exc:
        logger.exception("Inspection persistence failed")
        return jsonify({"success": False, "code": "PERSISTENCE_ERROR", "error": "Failed to persist inspection."}), 500


def _owner_scope_uid() -> str | None:
    user = g.current_user
    if user.get("role") in ("ADMIN", "SUPERVISOR"):
        return None
    return str(user.get("uid") or "")


def _is_forbidden_record(owner_uid: str | None) -> bool:
    scope_uid = _owner_scope_uid()
    if scope_uid is None:
        return False
    return str(owner_uid or "") != scope_uid


def _forbidden_record_response() -> tuple[Response, int]:
    return (
        jsonify(
            {
                "success": False,
                "code": "FORBIDDEN",
                "error": "You do not have permission to access this record.",
                "requestId": _get_request_id(),
            }
        ),
        403,
    )


def _db_unavailable_response(message: str) -> tuple[Response, int]:
    return (
        jsonify(
            {
                "success": False,
                "code": "DATABASE_UNAVAILABLE",
                "error": message,
                "requestId": _get_request_id(),
            }
        ),
        503,
    )


@app.get("/api/dashboard")
@require_auth
def get_dashboard_data():
    try:
        data = get_dashboard_summary(user_id=_owner_scope_uid())
        data["followupCounts"] = followup_counts(_owner_scope_uid())
    except Exception:
        logger.exception("Failed to load dashboard analytics from SQLite reqId=%s", _get_request_id())
        return _db_unavailable_response("Unable to load dashboard analytics from the database.")
    return jsonify({"success": True, **data}), 200


@app.get("/api/products")
@require_auth
def get_products_list():
    search = request.args.get("search", "")
    category = request.args.get("category", "ALL")
    status = request.args.get("status", "ALL")
    try:
        limit = int(request.args.get("limit", "200"))
    except ValueError:
        limit = 200
    try:
        items = list_products(
            search=search,
            category=category,
            status=status,
            user_id=_owner_scope_uid(),
            limit=limit,
        )
    except Exception:
        logger.exception("Failed to list products from SQLite reqId=%s", _get_request_id())
        return _db_unavailable_response("Unable to retrieve product catalog from the database.")
    return jsonify({"success": True, "products": items, "count": len(items)}), 200


@app.get("/api/products/<product_id>")
@require_auth
def get_product_details_endpoint(product_id: str):
    try:
        detail, denied = get_product_detail(product_id, user_id=_owner_scope_uid())
    except Exception:
        logger.exception("Failed to load product detail from SQLite reqId=%s", _get_request_id())
        return _db_unavailable_response("Unable to retrieve product details from the database.")
    if denied:
        return _forbidden_record_response()
    if detail is None:
        return jsonify({"success": False, "code": "NOT_FOUND", "error": f"Product '{product_id}' not found."}), 404
    return jsonify({"success": True, **detail}), 200


@app.get("/api/inspections")
@require_auth
def get_inspections_list():
    search = request.args.get("search", "")
    category = request.args.get("category", "ALL")
    status = request.args.get("status", "ALL")
    try:
        limit = int(request.args.get("limit", "200"))
    except ValueError:
        limit = 200
    try:
        items = list_inspections(
            search=search,
            category=category,
            status=status,
            user_id=_owner_scope_uid(),
            limit=limit,
        )
    except Exception:
        logger.exception("Failed to list inspections from SQLite reqId=%s", _get_request_id())
        return _db_unavailable_response("Unable to retrieve inspection history from the database.")
    return jsonify({"success": True, "inspections": items, "count": len(items)}), 200


@app.get("/api/inspections/<target_id>")
@require_auth
def get_inspection_detail(target_id: str):
    try:
        item = get_inspection(target_id)
    except Exception:
        logger.exception("Failed to load inspection detail from SQLite reqId=%s", _get_request_id())
        return _db_unavailable_response("Unable to retrieve inspection details from the database.")
    if item is None:
        return jsonify({"success": False, "code": "NOT_FOUND", "error": f"Inspection '{target_id}' not found."}), 404
    if _is_forbidden_record((item.get("scan") or {}).get("scannedById")):
        return _forbidden_record_response()
    return jsonify({"success": True, **item}), 200


@app.patch("/api/inspections/<target_id>/declarations")
@require_auth
@rate_limit("patch_declarations", max_requests=60, window_seconds=60)
def patch_inspection_declarations(target_id: str):
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict) or not isinstance(body.get("declarations"), dict):
        return jsonify({"success": False, "code": "INVALID_PAYLOAD", "error": "Expected 'declarations' object in JSON body."}), 400

    try:
        existing = get_inspection(target_id)
    except Exception:
        logger.exception("Failed to verify inspection ownership reqId=%s", _get_request_id())
        return _db_unavailable_response("Unable to update inspection declarations right now.")

    if existing is None:
        return jsonify({"success": False, "code": "NOT_FOUND", "error": f"Inspection '{target_id}' not found."}), 404
    if _is_forbidden_record((existing.get("scan") or {}).get("scannedById")):
        return _forbidden_record_response()

    auth_user = g.current_user
    actor = {
        "userId": auth_user["uid"],
        "userName": auth_user["displayName"],
        "userRole": auth_user["role"],
    }
    try:
        updated = update_inspection_declarations(
            target_id,
            body["declarations"],
            actor=actor,
            category=body.get("category"),
        )
    except Exception:
        return _internal_error_response("patch_inspection_declarations", scan_id=existing["scan"]["scanId"])

    if updated is None:
        return jsonify({"success": False, "code": "NOT_FOUND", "error": f"Inspection '{target_id}' not found."}), 404
    return jsonify({"success": True, **updated}), 200


@app.get("/api/images/<image_id>")
@require_auth
def serve_persisted_image(image_id: str):
    record = get_image_record(image_id)
    if record is None:
        return jsonify({"success": False, "code": "NOT_FOUND", "error": f"Image '{image_id}' not found."}), 404
    if _is_forbidden_record(record.get("ownerUserId")):
        return _forbidden_record_response()
    return send_file(record["filePath"], mimetype=record["mimeType"], download_name=record["fileName"])


def _authorized_inspection(target_id):
    detail = get_inspection(target_id)
    if detail is None:
        return None, (jsonify({"success": False, "code": "NOT_FOUND", "error": "Inspection not found."}), 404)
    if _is_forbidden_record(detail["scan"].get("scannedById")):
        return None, _forbidden_record_response()
    return detail, None


@app.get("/api/inspections/<target_id>/readability")
@require_auth
@rate_limit("readability", max_requests=20, window_seconds=60)
def inspection_readability(target_id):
    detail, error = _authorized_inspection(target_id)
    if error: return error
    return jsonify({"success": True, **analyze_readability(detail)})


@app.put("/api/inspections/<target_id>/calibration")
@require_auth
@rate_limit("calibration", max_requests=20, window_seconds=60)
def save_inspection_calibration(target_id):
    detail, error = _authorized_inspection(target_id)
    if error: return error
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({"success": False, "error": "Expected a JSON object."}), 400
    try:
        set_calibration(detail, g.current_user, body.get("imageId"), body.get("referencePixels"), body.get("referenceMm"))
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    return jsonify({"success": True, **analyze_readability(detail)})


@app.get("/api/inspections/<target_id>/followup")
@require_auth
def get_inspection_followup(target_id):
    detail, error = _authorized_inspection(target_id)
    if error: return error
    return jsonify({"success": True, "followup": followup_for(detail["scan"]["scanId"])})


@app.patch("/api/inspections/<target_id>/followup")
@require_auth
@rate_limit("followup", max_requests=30, window_seconds=60)
def patch_inspection_followup(target_id):
    detail, error = _authorized_inspection(target_id)
    if error: return error
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({"success": False, "error": "Expected a JSON object."}), 400
    try:
        result = update_followup(detail, g.current_user, body.get("status"), body.get("remarks"))
    except PermissionError as exc:
        return jsonify({"success": False, "code": "FORBIDDEN", "error": str(exc)}), 403
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    return jsonify({"success": True, "followup": result})


@app.post("/api/inspections/<target_id>/export/<fmt>")
@require_auth
@rate_limit("editable_report", max_requests=15, window_seconds=60)
def export_editable_inspection(target_id, fmt):
    if fmt not in {"docx", "xlsx"}:
        return jsonify({"success": False, "error": "Unsupported export format."}), 400
    detail, error = _authorized_inspection(target_id)
    if error: return error
    if not detail.get("assessment"):
        return jsonify({"success": False, "error": "Complete the assessment first."}), 400
    try:
        document = build_editable_report(detail, fmt)
        user = g.current_user
        sid = detail["scan"]["scanId"]
        create_report_record({"scanId": sid, "title": f"{fmt.upper()} screening report - {sid}", "format": fmt},
            actor={"userId": user["uid"], "userName": user["displayName"], "userRole": user["role"]})
        mime = ("application/vnd.openxmlformats-officedocument.wordprocessingml.document" if fmt == "docx"
                else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        safe_id = re.sub(r"[^A-Za-z0-9_-]", "_", sid)
        response = send_file(document, mimetype=mime, as_attachment=True,
                             download_name=f"NetQCheck_{safe_id}.{fmt}")
        response.headers["Cache-Control"] = "no-store"
        return response
    except Exception:
        return _internal_error_response("editable_export", scan_id=detail["scan"]["scanId"])


@app.get("/api/reports")
@require_auth
def get_reports_list():
    search = request.args.get("search", "")
    category = request.args.get("category", "ALL")
    status = request.args.get("status", "ALL")
    try:
        limit = int(request.args.get("limit", "200"))
    except ValueError:
        limit = 200
    try:
        data = list_reports(
            search=search,
            category=category,
            status=status,
            user_id=_owner_scope_uid(),
            limit=limit,
        )
    except Exception:
        logger.exception("Failed to list reports from SQLite reqId=%s", _get_request_id())
        return _db_unavailable_response("Unable to retrieve reports from the database.")
    return jsonify({"success": True, **data}), 200


@app.post("/api/reports")
@require_auth
@rate_limit("create_report", max_requests=60, window_seconds=60)
def create_report():
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        return jsonify({"success": False, "code": "INVALID_PAYLOAD", "error": "Expected JSON object body."}), 400
    auth_user = g.current_user
    actor = {
        "userId": auth_user["uid"],
        "userName": auth_user["displayName"],
        "userRole": auth_user["role"],
    }
    try:
        report, denied = create_report_record(body, actor=actor)
    except PersistenceValidationError as exc:
        return jsonify({"success": False, "code": "VALIDATION_ERROR", "error": str(exc)}), 400
    except Exception:
        return _internal_error_response("create_report")

    if denied:
        return _forbidden_record_response()
    if report is None:
        return jsonify({"success": False, "code": "NOT_FOUND", "error": "Target inspection or assessment not found."}), 404
    return jsonify({"success": True, "report": report}), 201


@app.get("/api/audit-logs")
@require_roles("SUPERVISOR", "ADMIN")
def get_audit_logs_list():
    action = request.args.get("action", "ALL")
    entity_type = request.args.get("entityType", "ALL")
    search = request.args.get("search", "")
    try:
        limit = int(request.args.get("limit", "200"))
    except ValueError:
        limit = 200
    try:
        logs = list_audit_logs(action=action, entity_type=entity_type, search=search, limit=limit)
    except Exception:
        logger.exception("Failed to list audit logs from SQLite reqId=%s", _get_request_id())
        return _db_unavailable_response("Unable to retrieve audit logs from the database.")
    return jsonify({"success": True, "logs": logs, "count": len(logs)}), 200


@app.post("/api/migration/localstorage")
@require_roles("SUPERVISOR", "ADMIN")
@rate_limit("migration_localstorage", max_requests=10, window_seconds=60)
def migrate_localstorage():
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return jsonify({"success": False, "error": "Expected JSON object payload."}), 400
    auth_user = g.current_user
    actor = {
        "userId": auth_user["uid"],
        "userName": auth_user["displayName"],
        "userRole": auth_user["role"],
    }
    try:
        summary = migrate_legacy_localstorage(payload, actor=actor)
        return jsonify({"success": True, **summary}), 200
    except Exception:
        logger.exception("Legacy localStorage migration failed")
        return jsonify({"success": False, "error": "Migration failed due to an internal error."}), 500


@app.errorhandler(413)
def handle_payload_too_large(_exc):
    return (
        jsonify(
            {
                "success": False,
                "code": "PAYLOAD_TOO_LARGE",
                "error": "Upload exceeds the 64 MB request limit.",
            }
        ),
        413,
    )


@app.errorhandler(500)
def handle_internal_error(_exc):
    return _internal_error_response("unhandled")


def _is_api_path(path: str) -> bool:
    clean = path.lstrip("/")
    return (
        clean.startswith("api/")
        or clean == "api"
        or clean.startswith("ocr/")
        or clean == "ocr"
        or clean.startswith("compliance/")
        or clean == "compliance"
        or clean in {"health", "preprocess"}
    )


@app.get("/", defaults={"asset_path": ""})
@app.get("/<path:asset_path>")
def serve_frontend(asset_path: str):
    if _is_api_path(asset_path):
        return jsonify({"success": False, "error": "Endpoint not found."}), 404

    if FRONTEND_DIST_DIR.is_dir():
        if asset_path:
            try:
                candidate = (FRONTEND_DIST_DIR / asset_path).resolve()
                candidate.relative_to(FRONTEND_DIST_DIR)
                if candidate.is_file():
                    return send_from_directory(FRONTEND_DIST_DIR, asset_path)
            except (ValueError, OSError):
                pass
        index_file = FRONTEND_DIST_DIR / "index.html"
        if index_file.is_file():
            return send_from_directory(FRONTEND_DIST_DIR, "index.html")

    return jsonify(
        {
            "service": "netq-check-backend",
            "status": "ok",
            "message": "Frontend build not found on disk. Build Vite bundle or run Vite dev server.",
        }
    ), 200


if __name__ == "__main__":
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "5001"))
    app.run(host=host, port=port, debug=False)
