from unittest.mock import patch

from rest_framework.test import APIClient

from django.core.cache import cache
from django.test import TestCase, override_settings

EMAIL = "dev@trazeiq.io"
USERNAME = "dev_trazeiq"
PASSWORD = "fdsK9Qop21z!"


class PasswordResetTests(TestCase):
    def setUp(self):
        cache.clear()  # reset the per-email signup cap between test cases
        self.client = APIClient()
        self.client.post(
            "/api/v1/auth/register/request-otp/",
            {"email": EMAIL},
            format="json",
        )
        verified = self.client.post(
            "/api/v1/auth/register/verify-otp/",
            {"email": EMAIL, "otp": "000000"},
            format="json",
        )
        self.client.post(
            "/api/v1/auth/register/complete/",
            {
                "registration_token": verified.data["data"]["registration_token"],
                "username": USERNAME,
                "password": PASSWORD,
                "confirm_password": PASSWORD,
            },
            format="json",
        )

    def _request_reset_code(self, payload=None):
        """Request a reset code and capture the raw value from _notify.

        Real codes are hashed before storage, so tests that intend to use the
        actual emailed code must intercept delivery rather than guessing it.
        """
        captured = {}

        def capture(otp, code):
            captured["code"] = code

        with patch("apps.accounts.services._notify", side_effect=capture):
            response = self.client.post(
                "/api/v1/auth/forgot-password/",
                payload or {"email": EMAIL},
                format="json",
            )
        self.assertEqual(response.status_code, 200)
        self.assertIn("code", captured)
        return captured["code"]

    def test_forgot_password_unknown_email_is_silent(self):
        response = self.client.post(
            "/api/v1/auth/forgot-password/", {"email": "nobody@nowhere.io"}, format="json"
        )
        self.assertEqual(response.status_code, 200)

    @override_settings(AUTH_DEV_OTP="000000")
    def test_forgot_and_reset_password_flow(self):
        code = self._request_reset_code()

        reset = self.client.post(
            "/api/v1/auth/reset-password/",
            {"email": EMAIL, "otp": code, "new_password": "fresh9T!kz2"},
            format="json",
        )
        self.assertEqual(reset.status_code, 200)

        old_login = self.client.post(
            "/api/v1/auth/login/",
            {"identifier": EMAIL, "password": PASSWORD},
            format="json",
        )
        self.assertEqual(old_login.status_code, 401)

        new_login = self.client.post(
            "/api/v1/auth/login/",
            {"identifier": EMAIL, "password": "fresh9T!kz2"},
            format="json",
        )
        self.assertEqual(new_login.status_code, 200)

    @override_settings(AUTH_DEV_OTP="000000")
    def test_symmetric_password_reset_flow(self):
        code = self._request_reset_code({"identifier": USERNAME})

        verify = self.client.post(
            "/api/v1/auth/password-reset/verify-otp/",
            {"identifier": USERNAME, "otp": code},
            format="json",
        )
        self.assertEqual(verify.status_code, 200)
        self.assertEqual(verify.json()["data"]["reset_token"], code)

        complete = self.client.post(
            "/api/v1/auth/password-reset/complete/",
            {
                "identifier": USERNAME,
                "reset_token": code,
                "new_password": "newSecurePass2026!",
                "confirm_password": "newSecurePass2026!",
            },
            format="json",
        )
        self.assertEqual(complete.status_code, 200)

        login = self.client.post(
            "/api/v1/auth/login/",
            {"identifier": EMAIL, "password": "newSecurePass2026!"},
            format="json",
        )
        self.assertEqual(login.status_code, 200)
    @override_settings(AUTH_DEV_OTP="000000")
    def test_dev_otp_is_rejected_for_password_reset(self):
        # A real reset code exists, so this is not an "unknown email" path.
        self._request_reset_code()

        verify = self.client.post(
            "/api/v1/auth/password-reset/verify-otp/",
            {"email": EMAIL, "otp": "000000"},
            format="json",
        )
        self.assertEqual(verify.status_code, 400)
        self.assertEqual(verify.data["error"]["code"], "OTP_INVALID")

        reset = self.client.post(
            "/api/v1/auth/reset-password/",
            {"email": EMAIL, "otp": "000000", "new_password": "fresh9T!kz2"},
            format="json",
        )
        self.assertEqual(reset.status_code, 400)
        self.assertEqual(reset.data["error"]["code"], "OTP_INVALID")
