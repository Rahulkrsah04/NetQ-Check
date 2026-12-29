"""
NetQ Check — Server-Side Auth, RBAC, Rate-Limiting & Security Headers Test Suite
"""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("NETQ_DB_PATH", str(Path(tempfile.mkdtemp(prefix="netq_sec_db_")) / "sec.db"))
os.environ.setdefault("NETQ_UPLOADS_DIR", str(Path(tempfile.mkdtemp(prefix="netq_sec_up_"))))
os.environ["NETQ_DISABLE_RATE_LIMIT"] = "true"

import app as flask_app_module
from database.db import DatabaseManager


class SecurityAuthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        DatabaseManager(os.environ["NETQ_DB_PATH"]).initialize()
        cls.client = flask_app_module.app.test_client()

    def test_01_protected_endpoints_reject_unauthenticated(self) -> None:
        for method, path in (
            ("GET", "/api/inspections"),
            ("GET", "/api/audit-logs"),
            ("POST", "/compliance/evaluate"),
            ("POST", "/ocr/parse"),
            ("POST", "/preprocess"),
        ):
            resp = self.client.open(path, method=method)
            self.assertEqual(resp.status_code, 401, f"Expected 401 for {method} {path}, got {resp.status_code}")
            self.assertEqual(resp.get_json()["code"], "UNAUTHORIZED")

    def test_02_register_forces_inspector_role_and_prevents_escalation(self) -> None:
        resp = self.client.post(
            "/api/auth/register",
            json={
                "email": "field.officer@example.com",
                "password": "StrongPassword!1",
                "name": "Field Officer",
                "role": "ADMIN",  # Must be ignored by server
            },
        )
        self.assertEqual(resp.status_code, 201, resp.get_json())
        body = resp.get_json()
        self.assertEqual(body["user"]["role"], "INSPECTOR")
        self.assertEqual(body["user"]["baseRole"], "INSPECTOR")
        token = body["token"]

        # Duplicate email rejected
        dup = self.client.post(
            "/api/auth/register",
            json={"email": "field.officer@example.com", "password": "StrongPassword!1"},
        )
        self.assertEqual(dup.status_code, 409)

        # Inspector cannot access audit logs or elevate role
        audit_resp = self.client.get("/api/audit-logs", headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(audit_resp.status_code, 403)

        switch_resp = self.client.post(
            "/api/auth/switch-role",
            json={"role": "ADMIN"},
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(switch_resp.status_code, 403)

    def test_03_login_logout_and_token_revocation(self) -> None:
        bad = self.client.post(
            "/api/auth/login",
            json={"email": "field.officer@example.com", "password": "wrong-password"},
        )
        self.assertEqual(bad.status_code, 401)

        good = self.client.post(
            "/api/auth/login",
            json={"email": "field.officer@example.com", "password": "StrongPassword!1"},
        )
        self.assertEqual(good.status_code, 200)
        token = good.get_json()["token"]

        authed = self.client.get("/api/inspections", headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(authed.status_code, 200)

        # Logout revokes Bearer token immediately
        out = self.client.post("/api/auth/logout", headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(out.status_code, 200)

        after_out = self.client.get("/api/inspections", headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(after_out.status_code, 401)

    def test_04_demo_auth_gating_and_admin_delegation(self) -> None:
        prev = os.environ.get("NETQ_ENABLE_DEMO_AUTH")
        try:
            os.environ["NETQ_ENABLE_DEMO_AUTH"] = "false"
            denied = self.client.post("/api/auth/demo-login", json={"role": "ADMIN"})
            self.assertEqual(denied.status_code, 403)
            self.assertEqual(denied.get_json()["code"], "DEMO_AUTH_DISABLED")

            os.environ["NETQ_ENABLE_DEMO_AUTH"] = "true"
            adm = self.client.post("/api/auth/demo-login", json={"role": "ADMIN"})
            self.assertEqual(adm.status_code, 200)
            adm_token = adm.get_json()["token"]

            # Admin can view SQLite audit logs
            audit_resp = self.client.get("/api/audit-logs", headers={"Authorization": f"Bearer {adm_token}"})
            self.assertEqual(audit_resp.status_code, 200)
            self.assertGreaterEqual(audit_resp.get_json()["count"], 1)

            # Admin can delegate to INSPECTOR then recover ADMIN (via baseRole)
            deg = self.client.post(
                "/api/auth/switch-role",
                json={"role": "INSPECTOR"},
                headers={"Authorization": f"Bearer {adm_token}"},
            )
            self.assertEqual(deg.status_code, 200)
            self.assertEqual(deg.get_json()["user"]["role"], "INSPECTOR")
            deg_token = deg.get_json()["token"]

            back = self.client.post(
                "/api/auth/switch-role",
                json={"role": "ADMIN"},
                headers={"Authorization": f"Bearer {deg_token}"},
            )
            self.assertEqual(back.status_code, 200)
            self.assertEqual(back.get_json()["user"]["role"], "ADMIN")
        finally:
            if prev is None:
                os.environ.pop("NETQ_ENABLE_DEMO_AUTH", None)
            else:
                os.environ["NETQ_ENABLE_DEMO_AUTH"] = prev

    def test_05_security_headers_present(self) -> None:
        resp = self.client.get("/health")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")

    def test_06_persistent_secret_and_expired_token_classification(self) -> None:
        import auth_service

        prev_secret = os.environ.pop("NETQ_AUTH_SECRET", None)
        try:
            first_secret = auth_service.get_auth_secret()
            self.assertGreaterEqual(len(first_secret), 16)

            # Simulate worker/process restart clearing in-memory cache while preserving data volume
            with auth_service._SECRET_LOCK:
                auth_service._PERSISTED_SECRET_CACHE.clear()
            second_secret = auth_service.get_auth_secret()
            self.assertEqual(first_secret, second_secret, "Persisted fallback key must survive restarts")

            # Valid token issued before restart remains accepted after cache reload
            user_claims = {
                "uid": "USR-TEST-PERSIST",
                "email": "persist.inspector@example.com",
                "displayName": "Persist Test",
                "role": "INSPECTOR",
            }
            token = auth_service.issue_session_token(user_claims, ttl_seconds=60)
            with auth_service._SECRET_LOCK:
                auth_service._PERSISTED_SECRET_CACHE.clear()
            resp_ok = self.client.get("/api/inspections", headers={"Authorization": f"Bearer {token}"})
            self.assertEqual(resp_ok.status_code, 200)

            # Expired token must return 401 with SESSION_EXPIRED code
            expired_token = auth_service.issue_session_token(user_claims, ttl_seconds=-10)
            resp_exp = self.client.get("/api/inspections", headers={"Authorization": f"Bearer {expired_token}"})
            self.assertEqual(resp_exp.status_code, 401)
            self.assertEqual(resp_exp.get_json()["code"], "SESSION_EXPIRED")

            # Tampered/invalid token must return 401 UNAUTHORIZED
            resp_bad = self.client.get("/api/inspections", headers={"Authorization": f"Bearer {token}tampered"})
            self.assertEqual(resp_bad.status_code, 401)
            self.assertEqual(resp_bad.get_json()["code"], "UNAUTHORIZED")
        finally:
            if prev_secret is not None:
                os.environ["NETQ_AUTH_SECRET"] = prev_secret

    def test_07_all_authorized_roles_access_inspections_with_cookie_and_rbac(self) -> None:
        prev_demo = os.environ.get("NETQ_ENABLE_DEMO_AUTH")
        try:
            os.environ["NETQ_ENABLE_DEMO_AUTH"] = "true"
            for role in ("INSPECTOR", "SUPERVISOR", "ADMIN"):
                client = flask_app_module.app.test_client()
                login_resp = client.post("/api/auth/demo-login", json={"role": role})
                self.assertEqual(login_resp.status_code, 200)

                # Verify session via cookie on /api/auth/me and /api/inspections
                me_resp = client.get("/api/auth/me")
                self.assertEqual(me_resp.status_code, 200)
                self.assertTrue(me_resp.get_json()["authenticated"])
                self.assertEqual(me_resp.get_json()["user"]["role"], role)

                hist_resp = client.get("/api/inspections")
                self.assertEqual(hist_resp.status_code, 200)
                self.assertIn("inspections", hist_resp.get_json())

                # Verify migration/audit RBAC matches role hierarchy
                audit_resp = client.get("/api/audit-logs")
                expected_audit = 403 if role == "INSPECTOR" else 200
                self.assertEqual(audit_resp.status_code, expected_audit)
        finally:
            if prev_demo is None:
                os.environ.pop("NETQ_ENABLE_DEMO_AUTH", None)
            else:
                os.environ["NETQ_ENABLE_DEMO_AUTH"] = prev_demo

    def test_08_demo_auth_disabled_by_default_and_docker_configs_hardened(self) -> None:
        prev_demo = os.environ.pop("NETQ_ENABLE_DEMO_AUTH", None)
        try:
            denied = self.client.post("/api/auth/demo-login", json={"role": "INSPECTOR"})
            self.assertEqual(denied.status_code, 403)
            self.assertEqual(denied.get_json()["code"], "DEMO_AUTH_DISABLED")

            me_resp = self.client.get("/api/auth/me")
            self.assertEqual(me_resp.status_code, 200)
            self.assertFalse(me_resp.get_json()["demoAuthEnabled"])
        finally:
            if prev_demo is not None:
                os.environ["NETQ_ENABLE_DEMO_AUTH"] = prev_demo

        root = Path(__file__).resolve().parent.parent
        dockerfile_text = (root / "Dockerfile").read_text(encoding="utf-8")
        render_yaml_text = (root / "render.yaml").read_text(encoding="utf-8")
        dockerignore_text = (root / ".dockerignore").read_text(encoding="utf-8")

        self.assertIn("NETQ_ENABLE_DEMO_AUTH=false", dockerfile_text)
        self.assertNotIn("NETQ_ENABLE_DEMO_AUTH=true", dockerfile_text)
        self.assertIn('value: "false"', render_yaml_text)
        self.assertIn(".netq_auth_secret", dockerignore_text)
        self.assertIn("**/.netq_auth_secret", dockerignore_text)
        self.assertIn("benchmark_*.py", dockerignore_text)

    def test_09_persisted_revocation_across_worker_restart_and_expiry_cleanup(self) -> None:
        import time
        import auth_service

        prev_demo = os.environ.get("NETQ_ENABLE_DEMO_AUTH")
        try:
            # 1. Logout revocation survives Gunicorn worker restart (cleared in-memory _REVOKED_JTIS)
            reg_resp = self.client.post(
                "/api/auth/register",
                json={
                    "email": "revoke.worker@example.com",
                    "password": "StrongPassword!9",
                    "name": "Revoke Worker Test",
                },
            )
            self.assertEqual(reg_resp.status_code, 201)
            tok1 = reg_resp.get_json()["token"]

            out_resp = self.client.post("/api/auth/logout", headers={"Authorization": f"Bearer {tok1}"})
            self.assertEqual(out_resp.status_code, 200)

            with auth_service._REVOKED_LOCK:
                auth_service._REVOKED_JTIS.clear()
                auth_service._REVOKED_EXPIRIES.clear()

            after_restart = self.client.get("/api/inspections", headers={"Authorization": f"Bearer {tok1}"})
            self.assertEqual(after_restart.status_code, 401)
            self.assertEqual(after_restart.get_json()["code"], "UNAUTHORIZED")

            # 2. Switch-role old token revocation survives worker restart
            os.environ["NETQ_ENABLE_DEMO_AUTH"] = "true"
            adm_login = self.client.post("/api/auth/demo-login", json={"role": "ADMIN"})
            self.assertEqual(adm_login.status_code, 200)
            adm_tok = adm_login.get_json()["token"]

            sw_resp = self.client.post(
                "/api/auth/switch-role",
                json={"role": "SUPERVISOR"},
                headers={"Authorization": f"Bearer {adm_tok}"},
            )
            self.assertEqual(sw_resp.status_code, 200)
            new_tok = sw_resp.get_json()["token"]

            with auth_service._REVOKED_LOCK:
                auth_service._REVOKED_JTIS.clear()
                auth_service._REVOKED_EXPIRIES.clear()

            old_adm_check = self.client.get("/api/audit-logs", headers={"Authorization": f"Bearer {adm_tok}"})
            self.assertEqual(old_adm_check.status_code, 401)
            new_sup_check = self.client.get("/api/inspections", headers={"Authorization": f"Bearer {new_tok}"})
            self.assertEqual(new_sup_check.status_code, 200)

            # 3. Expired revocation records are safely cleaned while active ones remain
            db = DatabaseManager(os.environ["NETQ_DB_PATH"])
            now = int(time.time())
            with db.transaction() as conn:
                conn.execute(
                    "INSERT OR REPLACE INTO revoked_tokens (jti, expires_at, revoked_at) VALUES (?, ?, ?)",
                    ("JTI-EXPIRED-OLD", now - 60, "2026-01-01T00:00:00Z"),
                )
            removed = auth_service.cleanup_expired_revocations(db=db, now_ts=now)
            self.assertGreaterEqual(removed, 1)

            still_blocked = self.client.get("/api/inspections", headers={"Authorization": f"Bearer {adm_tok}"})
            self.assertEqual(still_blocked.status_code, 401)
        finally:
            if prev_demo is None:
                os.environ.pop("NETQ_ENABLE_DEMO_AUTH", None)
            else:
                os.environ["NETQ_ENABLE_DEMO_AUTH"] = prev_demo

    def test_10_phase4_unauthenticated_endpoints_and_hardening_headers(self) -> None:
        anon_client = flask_app_module.app.test_client()
        protected = (
            ("GET", "/api/dashboard"),
            ("GET", "/api/products"),
            ("GET", "/api/products/PRD-NONEXISTENT"),
            ("GET", "/api/inspections/SCN-NONEXISTENT"),
            ("PATCH", "/api/inspections/SCN-NONEXISTENT/declarations"),
            ("GET", "/api/images/IMG-NONEXISTENT"),
            ("GET", "/api/reports"),
            ("POST", "/api/reports"),
            ("POST", "/api/migration/localstorage"),
            ("POST", "/ocr/normalize"),
            ("POST", "/ocr/extract"),
        )
        for method, path in protected:
            resp = anon_client.open(path, method=method)
            self.assertEqual(resp.status_code, 401, f"Expected 401 for {method} {path}, got {resp.status_code}")

        health = anon_client.get("/health")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(health.headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(health.headers.get("X-Permitted-Cross-Domain-Policies"), "none")
        self.assertEqual(health.headers.get("Cross-Origin-Opener-Policy"), "same-origin")
        self.assertEqual(health.headers.get("Cross-Origin-Resource-Policy"), "same-origin")
        self.assertIn("object-src 'none'", health.headers.get("Content-Security-Policy", ""))

    def test_11_phase4_cross_inspector_isolation_and_product_ownership(self) -> None:
        png_bytes = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00"
            b"\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        reg_a = self.client.post(
            "/api/auth/register",
            json={"email": "phase4.a@example.test", "password": "StrongPassword!A", "name": "Inspector A"},
        )
        reg_b = self.client.post(
            "/api/auth/register",
            json={"email": "phase4.b@example.test", "password": "StrongPassword!B", "name": "Inspector B"},
        )
        self.assertEqual(reg_a.status_code, 201)
        self.assertEqual(reg_b.status_code, 201)
        hdr_a = {"Authorization": f"Bearer {reg_a.get_json()['token']}"}
        hdr_b = {"Authorization": f"Bearer {reg_b.get_json()['token']}"}

        # Inspector A persists an inspection + product + image
        meta_a = {
            "scan": {"scanId": "SCAN-P4-A1", "category": "FOOD_GROCERY"},
            "product": {"productId": "PRD-P4-A1", "productName": "Owner A Product", "categoryId": "FOOD_GROCERY"},
            "images": [{"imageId": "IMG-P4-1", "imageType": "Front Label", "fileName": "a.png"}],
            "declarations": {"productName": {"value": "Owner A Product", "confidence": 0.9}},
            "assessment": {"assessmentId": "ASM-P4-A1", "overallStatus": "COMPLIANT", "complianceScore": 90, "checks": []},
        }
        create_a = self.client.post(
            "/api/inspections",
            data={"metadata": json.dumps(meta_a), "image_IMG-P4-1": (io.BytesIO(png_bytes), "a.png")},
            content_type="multipart/form-data",
            headers=hdr_a,
        )
        self.assertEqual(create_a.status_code, 201)
        img_id_a = create_a.get_json()["images"][0]["imageId"]

        # Inspector B is blocked (403) from reading or modifying Inspector A's records or product
        self.assertEqual(self.client.get("/api/inspections/ASM-P4-A1", headers=hdr_b).status_code, 403)
        self.assertEqual(
            self.client.patch(
                "/api/inspections/ASM-P4-A1/declarations",
                json={"declarations": {"brand": {"value": "Hijack"}}},
                headers=hdr_b,
            ).status_code,
            403,
        )
        self.assertEqual(self.client.get(f"/api/images/{img_id_a}", headers=hdr_b).status_code, 403)
        self.assertEqual(self.client.get("/api/products/PRD-P4-A1", headers=hdr_b).status_code, 403)
        self.assertEqual(
            self.client.post("/api/reports", json={"scanId": "SCAN-P4-A1"}, headers=hdr_b).status_code,
            403,
        )
        # Inspector B cannot link a new scan onto Inspector A's existing productId
        hijack_prod = self.client.post(
            "/api/inspections",
            json={
                "scan": {"scanId": "SCAN-P4-B-HIJACK", "category": "FOOD_GROCERY"},
                "product": {"productId": "PRD-P4-A1", "productName": "Hijacked Name"},
                "declarations": {"productName": {"value": "Hijacked Name", "confidence": 0.9}},
                "assessment": {"assessmentId": "ASM-P4-B-HIJACK", "overallStatus": "COMPLIANT", "checks": []},
            },
            headers=hdr_b,
        )
        self.assertEqual(hijack_prod.status_code, 403)

    def test_12_phase4_invalid_oversized_uploads_and_path_traversal_blocked(self) -> None:
        reg = self.client.post(
            "/api/auth/register",
            json={"email": "phase4.upload@example.test", "password": "StrongPassword!U", "name": "Upload Tester"},
        )
        self.assertEqual(reg.status_code, 201)
        hdr = {"Authorization": f"Bearer {reg.get_json()['token']}"}

        # 1. Script/HTML disguised as PNG -> rejected by magic-byte inspection
        disguised_meta = {
            "scan": {"scanId": "SCAN-P4-BADBIN", "category": "GENERAL_PACKAGED"},
            "images": [{"imageId": "IMG-BAD", "imageType": "Front Label", "fileName": "evil.png"}],
            "declarations": {"productName": {"value": "Test", "confidence": 0.9}},
            "assessment": {"assessmentId": "ASM-P4-BADBIN", "overallStatus": "NEEDS_REVIEW", "checks": []},
        }
        bad_bin = self.client.post(
            "/api/inspections",
            data={"metadata": json.dumps(disguised_meta), "image_IMG-BAD": (io.BytesIO(b"<script>alert(1)</script>"), "evil.png")},
            content_type="multipart/form-data",
            headers=hdr,
        )
        self.assertEqual(bad_bin.status_code, 400)
        self.assertEqual(bad_bin.get_json()["code"], "VALIDATION_ERROR")

        # 2. Oversized image (> 12 MB per-file cap) -> rejected
        oversized = b"\x89PNG\r\n\x1a\n" + (b"\x00" * (12 * 1024 * 1024 + 128))
        over_meta = {
            "scan": {"scanId": "SCAN-P4-BIG", "category": "GENERAL_PACKAGED"},
            "images": [{"imageId": "IMG-BIG", "imageType": "Front Label", "fileName": "big.png"}],
            "declarations": {"productName": {"value": "Test", "confidence": 0.9}},
            "assessment": {"assessmentId": "ASM-P4-BIG", "overallStatus": "NEEDS_REVIEW", "checks": []},
        }
        over_resp = self.client.post(
            "/api/inspections",
            data={"metadata": json.dumps(over_meta), "image_IMG-BIG": (io.BytesIO(oversized), "big.png")},
            content_type="multipart/form-data",
            headers=hdr,
        )
        self.assertEqual(over_resp.status_code, 400)

        # 3. Path traversal / cross-scan filePath injection -> rejected
        trav_resp = self.client.post(
            "/api/inspections",
            json={
                "scan": {"scanId": "SCAN-P4-TRAV", "category": "GENERAL_PACKAGED"},
                "images": [{"imageId": "IMG-TRAV", "imageType": "Front Label", "filePath": "../../etc/passwd"}],
                "declarations": {"productName": {"value": "Test", "confidence": 0.9}},
                "assessment": {"assessmentId": "ASM-P4-TRAV", "overallStatus": "NEEDS_REVIEW", "checks": []},
            },
            headers=hdr,
        )
        self.assertEqual(trav_resp.status_code, 400)

    def test_13_phase4_demo_disabled_legitimate_login_restart_and_tampered_tokens(self) -> None:
        import auth_service

        prev_demo = os.environ.get("NETQ_ENABLE_DEMO_AUTH")
        try:
            os.environ["NETQ_ENABLE_DEMO_AUTH"] = "false"

            # Password bounds enforced on registration
            too_long = self.client.post(
                "/api/auth/register",
                json={"email": "phase4.long@example.test", "password": "A" * 200, "name": "Too Long"},
            )
            self.assertEqual(too_long.status_code, 400)

            # Register legitimate account & verify demo-login is 403 while normal login succeeds
            reg = self.client.post(
                "/api/auth/register",
                json={"email": "phase4.legit@example.test", "password": "ValidPassword!42", "name": "Legit User"},
            )
            self.assertEqual(reg.status_code, 201)

            demo_blocked = self.client.post("/api/auth/demo-login", json={"role": "ADMIN"})
            self.assertEqual(demo_blocked.status_code, 403)
            self.assertEqual(demo_blocked.get_json()["code"], "DEMO_AUTH_DISABLED")

            login_ok = self.client.post(
                "/api/auth/login",
                json={"email": "phase4.legit@example.test", "password": "ValidPassword!42"},
            )
            self.assertEqual(login_ok.status_code, 200)
            token = login_ok.get_json()["token"]

            # Simulated backend restart (clear in-memory secret cache) preserves legitimate token via .netq_auth_secret
            with auth_service._SECRET_LOCK:
                auth_service._PERSISTED_SECRET_CACHE.clear()
            me_after_restart = self.client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
            self.assertEqual(me_after_restart.status_code, 200)
            self.assertTrue(me_after_restart.get_json()["authenticated"])

            # Manipulated / tampered token payload rejected (401)
            payload_b64, sig_b64 = token.split(".", 1)
            tampered_b64 = ("A" if payload_b64[0] != "A" else "B") + payload_b64[1:]
            tampered_resp = self.client.get(
                "/api/dashboard",
                headers={"Authorization": f"Bearer {tampered_b64}.{sig_b64}"},
            )
            self.assertEqual(tampered_resp.status_code, 401)
        finally:
            if prev_demo is None:
                os.environ.pop("NETQ_ENABLE_DEMO_AUTH", None)
            else:
                os.environ["NETQ_ENABLE_DEMO_AUTH"] = prev_demo


if __name__ == "__main__":
    unittest.main(verbosity=2)
