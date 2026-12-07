import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import COOKIE, SESSION_AGE, create_app

ORIGIN = "http://localhost:5173"
CLIENT_ID = "storefront-test.apps.googleusercontent.com"
PROFILE = {
    "sub": "google-account",
    "name": "Shopper",
    "email": "shopper@example.com",
    "email_verified": True,
}


class StorefrontSignInTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        database = Path(folder) / "test.db"
        self.client = self.enterContext(TestClient(
            create_app(CLIENT_ID, ORIGIN, f"sqlite:///{database}")
        ))
        self.verify = self.enterContext(patch(
            "app.id_token.verify_oauth2_token", return_value=PROFILE
        ))

    def login(self):
        return self.client.post(
            "/api/auth/google", headers={"Origin": ORIGIN}, json={"credential": "test-token"}
        )

    def test_new_and_returning_customer_and_logout(self):
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)
        self.assertEqual(self.client.post("/api/auth/logout", headers={"Origin": ORIGIN}).status_code, 401)
        login = self.login()
        self.assertEqual(login.status_code, 204)
        self.assertIn("HttpOnly", login.headers["set-cookie"])
        self.assertEqual(self.verify.call_args.args[2], CLIENT_ID)
        self.assertEqual(self.client.get("/api/auth/me").json()["email"], PROFILE["email"])

        first_session = self.client.cookies[COOKIE]
        self.verify.return_value = {**PROFILE, "email": "new-address@example.com"}
        self.assertEqual(self.login().status_code, 204)
        self.assertEqual(self.client.get("/api/auth/me").json()["email"], "new-address@example.com")

        self.verify.return_value = {**PROFILE, "sub": "different-google-account", "email": "new-address@example.com"}
        self.assertEqual(self.login().status_code, 409)
        session = self.client.cookies[COOKIE]
        self.assertNotEqual(first_session, session)
        self.assertEqual(self.client.post("/api/auth/logout", headers={"Origin": ORIGIN}).status_code, 204)
        for old_session in (first_session, session):
            response = self.client.get("/api/auth/me", headers={"Cookie": f"{COOKIE}={old_session}"})
            self.assertEqual(response.status_code, 401)

    def test_invalid_credential_and_unverified_email(self):
        self.verify.side_effect = ValueError("invalid audience")
        self.assertEqual(self.login().status_code, 401)
        self.verify.side_effect = None
        self.verify.return_value = {**PROFILE, "email_verified": False}
        self.assertEqual(self.login().status_code, 401)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)

    def test_cross_site_requests_and_expiry(self):
        headers = {"Origin": "https://other.example"}
        rejected = self.client.post("/api/auth/google", headers=headers, json={"credential": "test-token"})
        self.assertEqual(rejected.status_code, 403)
        self.verify.assert_not_called()
        with patch("app.time", return_value=100):
            self.assertEqual(self.login().status_code, 204)
            self.assertEqual(self.client.post("/api/auth/logout", headers=headers).status_code, 403)
            self.assertEqual(self.client.get("/api/auth/me").status_code, 200)
        with patch("app.time", return_value=100 + SESSION_AGE):
            self.assertEqual(self.client.get("/api/auth/me").status_code, 401)

    def test_only_storefront_can_make_credentialed_cross_origin_requests(self):
        headers = {
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        }
        response = self.client.options("/api/auth/google", headers={**headers, "Origin": ORIGIN})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Access-Control-Allow-Origin"], ORIGIN)
        self.assertEqual(response.headers["Access-Control-Allow-Credentials"], "true")

        response = self.client.options(
            "/api/auth/google", headers={**headers, "Origin": "https://other.example"}
        )
        self.assertEqual(response.status_code, 400)
        self.assertNotIn("Access-Control-Allow-Origin", response.headers)
