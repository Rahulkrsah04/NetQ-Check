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


if __name__ == "__main__":
    unittest.main(verbosity=2)
