"""
NetQ Check — Phase 11C Linux Docker CI Verification Script

Verifies a running Linux Docker container end-to-end without exposing secrets:
  1. /health and /ocr/health endpoints
  2. Image hygiene (/app free of .netq_auth_secret, .env*, *.sqlite3*)
  3. Linux Tesseract binary + libtesseract.so.5 discovery + C-API handle load
  4. Security enforcement (demo-login returns 403, unauthenticated returns 401)
  5. Real packaged commodity multi-image OCR + orientation recovery + capi_persistent mode
  6. Multi-image parse, normalize, compliance evaluation, and multipart SQLite/upload persistence
  7. Container restart persistence (SQLite scans, uploaded image bytes, auth secret, revoked JWTs)
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import mimetypes
from pathlib import Path
import secrets
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional, Tuple
import urllib.error
import urllib.parse
import urllib.request
import uuid


REPO_ROOT = Path(__file__).resolve().parent.parent


def _log(msg: str) -> None:
    print(f"[CI-DOCKER-VERIFY] {msg}", flush=True)


def _run_docker_exec(container: str, cmd: List[str]) -> str:
    full_cmd = ["docker", "exec", container] + cmd
    proc = subprocess.run(full_cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(
            f"docker exec failed ({' '.join(cmd)}): rc={proc.returncode} stderr={proc.stderr.strip()}"
        )
    return proc.stdout.strip()


def _http_request(
    method: str,
    url: str,
    *,
    headers: Optional[Dict[str, str]] = None,
    body: Optional[bytes] = None,
    timeout: float = 60.0,
) -> Tuple[int, Dict[str, str], bytes]:
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read()


def _http_json(
    method: str,
    url: str,
    *,
    payload: Optional[Dict[str, Any]] = None,
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 60.0,
) -> Tuple[int, Dict[str, Any]]:
    req_headers = dict(headers or {})
    body: Optional[bytes] = None
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        req_headers["Content-Type"] = "application/json"
    status, _, raw = _http_request(method, url, headers=req_headers, body=body, timeout=timeout)
    try:
        parsed = json.loads(raw.decode("utf-8")) if raw else {}
    except json.JSONDecodeError:
        parsed = {"raw_text": raw.decode("utf-8", errors="replace")}
    return status, parsed


def _encode_multipart(
    fields: Dict[str, str],
    files: List[Tuple[str, str, bytes, str]],
) -> Tuple[bytes, str]:
    boundary = f"----NetQVerify{uuid.uuid4().hex}"
    chunks: List[bytes] = []
    for name, value in fields.items():
        chunks.append(f"--{boundary}\r\n".encode("ascii"))
        chunks.append(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode("utf-8"))
        chunks.append(value.encode("utf-8"))
        chunks.append(b"\r\n")

    for field_name, filename, content, mime_type in files:
        guessed = mime_type or mimetypes.guess_type(filename)[0] or "application/octet-stream"
        chunks.append(f"--{boundary}\r\n".encode("ascii"))
        chunks.append(
            f'Content-Disposition: form-data; name="{field_name}"; filename="{filename}"\r\n'.encode("utf-8")
        )
        chunks.append(f"Content-Type: {guessed}\r\n\r\n".encode("ascii"))
        chunks.append(content)
        chunks.append(b"\r\n")

    chunks.append(f"--{boundary}--\r\n".encode("ascii"))
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def _wait_for_health(base_url: str, timeout_s: float = 60.0) -> Dict[str, Any]:
    deadline = time.monotonic() + timeout_s
    last_err = ""
    while time.monotonic() < deadline:
        try:
            status, data = _http_json("GET", f"{base_url}/health", timeout=5.0)
            if status == 200 and data.get("status") == "ok" and data.get("databaseReady") is True:
                return data
            last_err = f"status={status} body={data}"
        except (urllib.error.URLError, http.client.HTTPException, OSError) as exc:
            last_err = str(exc)
        time.sleep(1.5)
    raise RuntimeError(f"Timed out waiting for healthy /health endpoint: {last_err}")


def _verify_container_hygiene_and_tesseract(container: str) -> Dict[str, Any]:
    leaked_raw = _run_docker_exec(
        container,
        [
            "sh",
            "-c",
            "find /app -maxdepth 4 \\( -name '.netq_auth_secret' -o -name '.env' -o -name '.env.*' -o -name '*.sqlite3*' \\)",
        ],
    )
    leaked_files = [line.strip() for line in leaked_raw.splitlines() if line.strip()]
    if leaked_files:
        raise AssertionError(f"Sensitive or DB files leaked into /app inside image: {leaked_files}")

    tesseract_bin = _run_docker_exec(container, ["which", "tesseract"])
    tesseract_ver_line = _run_docker_exec(container, ["sh", "-c", "tesseract --version | head -n 1"])

    probe_py = """
import ctypes.util, json, subprocess
from ocr.tess_capi import _find_library_candidates, _load_tesseract_lib

ld_out = subprocess.check_output(["ldconfig", "-p"], text=True, stderr=subprocess.STDOUT)
ld_matches = [line.strip() for line in ld_out.splitlines() if "tesseract" in line.lower()]
lib_paths = []
for line in ld_matches:
    if "=>" in line:
        lib_paths.append(line.split("=>", 1)[1].strip())

capi_lib = _load_tesseract_lib("/usr/bin/tesseract")
capi_version = capi_lib.TessVersion().decode("utf-8", errors="replace") if capi_lib is not None else None
print(json.dumps({
    "findLibrary": ctypes.util.find_library("tesseract"),
    "ldconfigMatches": ld_matches,
    "resolvedLibraryPaths": lib_paths,
    "candidates": _find_library_candidates("/usr/bin/tesseract"),
    "capiLoaded": capi_lib is not None,
    "capiVersion": capi_version,
}))
""".strip()

    probe_raw = _run_docker_exec(container, ["python", "-c", probe_py])
    probe = json.loads(probe_raw)
    if not probe.get("capiLoaded"):
        raise AssertionError(f"Failed to load persistent libtesseract C-API in Linux container: {probe}")
    if not probe.get("resolvedLibraryPaths") and not probe.get("findLibrary"):
        raise AssertionError(f"libtesseract shared library was not discovered via ldconfig/ctypes: {probe}")

    return {
        "imageBuildLeakCount": 0,
        "tesseractBinary": tesseract_bin,
        "tesseractVersionLine": tesseract_ver_line,
        "linuxLibraryPaths": probe.get("resolvedLibraryPaths") or [probe.get("findLibrary")],
        "ctypesFindLibrary": probe.get("findLibrary"),
        "capiVersion": probe.get("capiVersion"),
    }


def _register_ephemeral_user(base_url: str, prefix: str) -> Tuple[str, str, str]:
    suffix = secrets.token_hex(4)
    email = f"{prefix}.{suffix}@example.test"
    password = secrets.token_urlsafe(24)
    status, data = _http_json(
        "POST",
        f"{base_url}/api/auth/register",
        payload={"email": email, "password": password, "name": f"CI Verifier {suffix}"},
    )
    if status != 201 or not data.get("token"):
        raise AssertionError(f"Failed to register synthetic test user: status={status} body={data}")
    return email, password, str(data["token"])


def _run_ocr_and_compliance_flow(base_url: str, token: str) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    auth_headers = {"Authorization": f"Bearer {token}"}
    corpus_dir = REPO_ROOT / "benchmarks" / "ocr-corpus" / "multi-image" / "PRD-BENCH-001"
    image_specs = [
        ("IMG-CI-01", "Front Label", corpus_dir / "1000346904.webp"),
        ("IMG-CI-02", "Back Label", corpus_dir / "1000346905.webp"),
    ]
    for _, _, p in image_specs:
        if not p.is_file():
            raise FileNotFoundError(f"Required benchmark commodity image missing: {p}")

    scan_id = f"SCAN-CI-{secrets.token_hex(4).upper()}"
    extract_summaries: List[Dict[str, Any]] = []
    parse_images_input: List[Dict[str, Any]] = []
    raw_file_entries: List[Tuple[str, str, bytes, str, str]] = []

    for img_id, img_type, img_path in image_specs:
        img_bytes = img_path.read_bytes()
        sha256 = hashlib.sha256(img_bytes).hexdigest()
        raw_file_entries.append((img_id, img_type, img_bytes, img_path.name, sha256))

        body, content_type = _encode_multipart(
            {
                "language": "eng",
                "psm": "11",
                "scanId": scan_id,
                "imageId": img_id,
                "imageType": img_type,
            },
            [("image", img_path.name, img_bytes, "image/webp")],
        )
        req_headers = {
            **auth_headers,
            "Content-Type": content_type,
            "X-Scan-Id": scan_id,
            "X-Image-Id": img_id,
            "X-Image-Type": img_type,
        }
        status, _, raw = _http_request("POST", f"{base_url}/ocr/extract", headers=req_headers, body=body, timeout=120.0)
        if status != 200:
            raise AssertionError(f"/ocr/extract failed for {img_path.name}: status={status} body={raw.decode('utf-8', 'replace')}")
        ocr_payload = json.loads(raw.decode("utf-8"))
        if not ocr_payload.get("success"):
            raise AssertionError(f"/ocr/extract returned success=false for {img_path.name}: {ocr_payload}")

        meta = ocr_payload.get("image_metadata") or {}
        timings = meta.get("timings") or {}
        orientation = meta.get("orientation") or {}
        worker_mode = timings.get("ocrWorkerMode")
        subprocess_calls = timings.get("tesseractCalls")
        if worker_mode != "capi_persistent":
            raise AssertionError(f"Expected ocrWorkerMode='capi_persistent', got {worker_mode!r} for {img_path.name}")
        if subprocess_calls != 0:
            raise AssertionError(f"Expected pure C-API (tesseractCalls=0), got {subprocess_calls!r} for {img_path.name}")
        if not (ocr_payload.get("raw_text") or "").strip():
            raise AssertionError(f"OCR extracted empty text for {img_path.name}")

        extract_summaries.append(
            {
                "imageId": img_id,
                "imageType": img_type,
                "fileName": img_path.name,
                "sha256": sha256,
                "ocrWorkerMode": worker_mode,
                "tesseractCalls": subprocess_calls,
                "appliedRotation": orientation.get("appliedRotation"),
                "orientationMethod": orientation.get("method"),
                "confidence": ocr_payload.get("confidence"),
                "lineCount": len(ocr_payload.get("lines") or []),
                "totalExtractMs": timings.get("totalExtractMs"),
                "rawBytes": img_bytes,
                "dims": f"{meta.get('originalWidth')}x{meta.get('originalHeight')}",
            }
        )
        parse_images_input.append(
            {
                "source_image_id": img_id,
                "source_image_type": img_type,
                "raw_text": ocr_payload.get("raw_text") or "",
                "lines": ocr_payload.get("lines") or [],
            }
        )

    if not any((item.get("appliedRotation") or 0) != 0 for item in extract_summaries):
        raise AssertionError(
            f"Expected at least one rotated commodity image to trigger orientation correction: {extract_summaries}"
        )

    p_status, parsed = _http_json(
        "POST",
        f"{base_url}/ocr/parse",
        payload={"scanId": scan_id, "images": parse_images_input},
        headers=auth_headers,
    )
    if p_status != 200 or not parsed.get("success"):
        raise AssertionError(f"/ocr/parse failed: status={p_status} body={parsed}")

    n_status, normalized = _http_json(
        "POST",
        f"{base_url}/ocr/normalize",
        payload={"extractedData": parsed.get("unifiedData") or {}},
        headers=auth_headers,
    )
    if n_status != 200 or not normalized.get("success"):
        raise AssertionError(f"/ocr/normalize failed: status={n_status} body={normalized}")

    norm_data = normalized.get("normalizedData") or {}
    c_status, assessment = _http_json(
        "POST",
        f"{base_url}/compliance/evaluate",
        payload={"declarations": norm_data, "productCategory": "FOOD_GROCERY"},
        headers=auth_headers,
    )
    if c_status != 200 or "overallStatus" not in assessment:
        raise AssertionError(f"/compliance/evaluate failed: status={c_status} body={assessment}")

    net_qty = (norm_data.get("netQuantity") or {}).get("normalizedValue") or (norm_data.get("netQuantity") or {}).get("value")
    if net_qty != "200 g":
        raise AssertionError(f"Expected extracted Net Quantity '200 g' from PRD-BENCH-001, got {net_qty!r}")

    extracted_fields = {
        key: {
            "value": (val or {}).get("value"),
            "normalizedValue": (val or {}).get("normalizedValue"),
            "status": (val or {}).get("status"),
            "sourceImageId": (val or {}).get("sourceImageId"),
        }
        for key, val in norm_data.items()
        if isinstance(val, dict)
    }

    metadata_payload = {
        "scan": {
            "scanId": scan_id,
            "category": "FOOD_GROCERY",
        },
        "product": {
            "productId": f"PRD-CI-{secrets.token_hex(4).upper()}",
            "name": (norm_data.get("productName") or {}).get("value") or "D-Mart Premia Jeera",
            "brand": (norm_data.get("brand") or {}).get("value") or "Premia",
            "category": "FOOD_GROCERY",
        },
        "images": [
            {
                "imageId": item["imageId"],
                "imageType": item["imageType"],
                "fileName": item["fileName"],
                "appliedRotation": item["appliedRotation"] or 0,
            }
            for item in extract_summaries
        ],
        "declarations": norm_data,
        "assessment": assessment,
    }
    multipart_files = [
        (f"image_{img_id}", fname, raw_bytes, "image/webp")
        for img_id, _itype, raw_bytes, fname, _sha in raw_file_entries
    ]
    save_body, save_ct = _encode_multipart({"metadata": json.dumps(metadata_payload)}, multipart_files)
    s_status, _, s_raw = _http_request(
        "POST",
        f"{base_url}/api/inspections",
        headers={**auth_headers, "Content-Type": save_ct},
        body=save_body,
    )
    if s_status != 201:
        raise AssertionError(f"/api/inspections failed: status={s_status} body={s_raw.decode('utf-8', 'replace')}")
    saved = json.loads(s_raw.decode("utf-8"))

    ocr_report = {
        "scanId": scan_id,
        "ocrWorkerMode": "capi_persistent",
        "images": [{k: v for k, v in item.items() if k != "rawBytes"} for item in extract_summaries],
        "extractedFields": extracted_fields,
        "overallStatus": assessment.get("overallStatus"),
        "complianceScore": assessment.get("complianceScore"),
    }
    persistence_context = {
        "scanId": scan_id,
        "savedImages": saved.get("images") or [],
        "expectedSha256": {img_id: sha for img_id, _it, _b, _fn, sha in raw_file_entries},
    }
    return ocr_report, persistence_context


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify NetQ Check Linux Docker container runtime.")
    parser.add_argument("--container", required=True, help="Running Docker container name.")
    parser.add_argument("--base-url", default="http://127.0.0.1:5001", help="Container HTTP base URL.")
    parser.add_argument("--report-out", default="ci-docker-verify-report.json", help="Path for JSON verification summary.")
    args = parser.parse_args()

    report: Dict[str, Any] = {"status": "FAILED"}
    try:
        _log("Waiting for /health...")
        health = _wait_for_health(args.base_url)
        if health.get("demoAuthEnabled") is not False:
            raise AssertionError(f"Expected demoAuthEnabled=False by default, got {health.get('demoAuthEnabled')!r}")

        _log("Checking /ocr/health...")
        ocr_h_status, ocr_health = _http_json("GET", f"{args.base_url}/ocr/health")
        if ocr_h_status != 200 or ocr_health.get("status") != "ok" or not ocr_health.get("tesseract_installed"):
            raise AssertionError(f"/ocr/health failed: status={ocr_h_status} body={ocr_health}")

        _log("Verifying container build hygiene & Linux libtesseract.so.5 C-API loading...")
        linux_ocr_env = _verify_container_hygiene_and_tesseract(args.container)

        _log("Verifying security controls (demo-login 403 & unauthenticated rejection 401)...")
        demo_status, demo_body = _http_json(
            "POST", f"{args.base_url}/api/auth/demo-login", payload={"role": "INSPECTOR"}
        )
        if demo_status != 403 or demo_body.get("code") != "DEMO_AUTH_DISABLED":
            raise AssertionError(f"Expected demo-login 403 DEMO_AUTH_DISABLED, got {demo_status} {demo_body}")

        unauth_status, _ = _http_json("GET", f"{args.base_url}/api/inspections")
        if unauth_status != 401:
            raise AssertionError(f"Expected unauthenticated /api/inspections to return 401, got {unauth_status}")

        active_email, active_pw, active_token = _register_ephemeral_user(args.base_url, "ci.active")
        _rev_email, _rev_pw, revoked_token = _register_ephemeral_user(args.base_url, "ci.revoke")

        out_status, _ = _http_json(
            "POST",
            f"{args.base_url}/api/auth/logout",
            headers={"Authorization": f"Bearer {revoked_token}"},
        )
        if out_status != 200:
            raise AssertionError(f"Logout failed before restart: status={out_status}")

        _log("Running real packaged commodity image OCR + orientation + compliance + SQLite persistence...")
        ocr_report, p_ctx = _run_ocr_and_compliance_flow(args.base_url, active_token)

        pre_list_status, pre_list = _http_json(
            "GET",
            f"{args.base_url}/api/inspections",
            headers={"Authorization": f"Bearer {active_token}"},
        )
        if pre_list_status != 200 or not any(it.get("scanId") == p_ctx["scanId"] for it in pre_list.get("inspections", [])):
            raise AssertionError("Saved inspection missing from /api/inspections before restart")

        _log(f"Restarting container '{args.container}' to verify SQLite & upload volume persistence...")
        subprocess.run(["docker", "restart", args.container], check=True)
        _wait_for_health(args.base_url)

        # 1. Revoked token must STILL be rejected after container restart
        revoked_after_status, _ = _http_json(
            "GET",
            f"{args.base_url}/api/inspections",
            headers={"Authorization": f"Bearer {revoked_token}"},
        )
        if revoked_after_status != 401:
            raise AssertionError(f"Revoked token was not rejected after container restart: status={revoked_after_status}")

        # 2. Active pre-restart token & login must still work (persisted /var/data/.netq_auth_secret + users)
        active_after_status, post_list = _http_json(
            "GET",
            f"{args.base_url}/api/inspections",
            headers={"Authorization": f"Bearer {active_token}"},
        )
        if active_after_status != 200:
            raise AssertionError(f"Active token rejected after container restart: status={active_after_status}")
        if not any(it.get("scanId") == p_ctx["scanId"] for it in post_list.get("inspections", [])):
            raise AssertionError("Saved inspection lost after container restart")

        relogin_status, relogin_data = _http_json(
            "POST",
            f"{args.base_url}/api/auth/login",
            payload={"email": active_email, "password": active_pw},
        )
        if relogin_status != 200 or not relogin_data.get("token"):
            raise AssertionError(f"Post-restart synthetic user login failed: status={relogin_status}")

        # 3. Detail & uploaded image bytes must survive restart intact
        detail_status, detail = _http_json(
            "GET",
            f"{args.base_url}/api/inspections/{urllib.parse.quote(p_ctx['scanId'])}",
            headers={"Authorization": f"Bearer {active_token}"},
        )
        if detail_status != 200:
            raise AssertionError(f"Post-restart inspection detail fetch failed: status={detail_status}")

        verified_images: List[Dict[str, Any]] = []
        for img_meta in p_ctx["savedImages"]:
            img_id = img_meta.get("imageId")
            img_url = img_meta.get("url")
            dl_status, _, dl_bytes = _http_request(
                "GET",
                f"{args.base_url}{img_url}",
                headers={"Authorization": f"Bearer {active_token}"},
            )
            if dl_status != 200:
                raise AssertionError(f"Post-restart image fetch failed ({img_url}): status={dl_status}")
            dl_sha = hashlib.sha256(dl_bytes).hexdigest()
            base_img_id = img_id.split("__", 1)[-1] if isinstance(img_id, str) else img_id
            expected_sha = p_ctx["expectedSha256"].get(img_id) or p_ctx["expectedSha256"].get(base_img_id)
            if not expected_sha:
                raise AssertionError(f"Missing expected SHA-256 baseline for persisted imageId={img_id!r}")
            if dl_sha != expected_sha:
                raise AssertionError(f"Uploaded image bytes mismatch after restart for {img_id}")
            verified_images.append({"imageId": img_id, "bytes": len(dl_bytes), "sha256Match": True})

        var_data_listing = _run_docker_exec(
            args.container,
            ["sh", "-c", "ls -la /var/data /var/data/uploads/images"],
        )

        report = {
            "status": "PASS",
            "health": {
                "status": health.get("status"),
                "databaseReady": health.get("databaseReady"),
                "demoAuthEnabled": health.get("demoAuthEnabled"),
                "pythonVersion": health.get("pythonVersion"),
                "opencvVersion": health.get("opencvVersion"),
            },
            "ocrHealth": ocr_health,
            "linuxTesseract": linux_ocr_env,
            "security": {
                "demoAuthDisabledStatus": demo_status,
                "demoAuthDisabledCode": demo_body.get("code"),
                "unauthenticatedStatus": unauth_status,
                "revokedTokenAfterRestartStatus": revoked_after_status,
                "reloginAfterRestartStatus": relogin_status,
            },
            "ocr": ocr_report,
            "persistence": {
                "scanId": p_ctx["scanId"],
                "inspectionsCountAfterRestart": len(post_list.get("inspections", [])),
                "netQuantityAfterRestart": ((detail.get("declarations") or {}).get("netQuantity") or {}).get("value"),
                "uploadedImagesAfterRestart": verified_images,
                "volumeListingLines": len(var_data_listing.splitlines()),
            },
        }
        _log("ALL LINUX DOCKER RUNTIME CHECKS PASSED.")
        return 0
    except Exception as exc:
        report["error"] = str(exc)
        _log(f"VERIFICATION FAILED: {exc}")
        return 1
    finally:
        out_path = Path(args.report_out)
        out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        _log(f"Wrote verification summary to {out_path}")


if __name__ == "__main__":
    sys.exit(main())
