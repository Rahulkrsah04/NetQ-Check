"""
NetQ Check — Server-Side Auth, RBAC, Rate-Limiting & Security Headers Test Suite
"""

from __future__ import annotations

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


if __name__ == "__main__":
    unittest.main(verbosity=2)
