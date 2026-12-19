from rest_framework.test import APIClient

from django.test import TestCase, override_settings

from apps.accounts.models import User
from apps.accounts.validators import validate_username


@override_settings(GOOGLE_CLIENT_ID="")
class GoogleAuthTests(TestCase):
    def setUp(self):
        self.client = APIClient()

    @override_settings(DJANGO_ENV="prod", GOOGLE_CLIENT_ID="")
    def test_stub_is_disabled_outside_dev_or_test(self):
        response = self.client.post(
            "/api/v1/auth/google/",
            {"email": "prod-stub@trazeiq.io"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(User.objects.filter(email="prod-stub@trazeiq.io").exists())

    def test_google_stub_signup_creates_verified_user(self):
        response = self.client.post(
            "/api/v1/auth/google/",
            {"email": "g@trazeiq.io", "name": "Goog"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        user = User.objects.get(email="g@trazeiq.io")
        self.assertEqual(user.auth_provider, "google")
        self.assertTrue(user.email_verified)
        self.assertTrue(user.is_active)
        self.assertIn("trazeiq_refresh", response.cookies)
        # Auto-derived handle is present, valid, and exposed.
        self.assertTrue(user.username)
        validate_username(user.username)
        self.assertEqual(
            response.data["data"]["user"]["username"], user.username
        )

    def test_google_stub_second_call_logs_in_same_user(self):
        self.client.post("/api/v1/auth/google/", {"email": "g@trazeiq.io"}, format="json")
        second = self.client.post(
            "/api/v1/auth/google/", {"email": "g@trazeiq.io"}, format="json"
        )
        self.assertEqual(second.status_code, 200)
        count = User.objects.filter(email="g@trazeiq.io").count()
        self.assertEqual(count, 1)

    def test_google_usernames_collide_with_suffix(self):
        self.client.post(
            "/api/v1/auth/google/",
            {"email": "sam@trazeiq.io", "name": "Sam"},
            format="json",
        )
        self.client.post(
            "/api/v1/auth/google/",
            {"email": "sam@example.io", "name": "Sam"},
            format="json",
        )
        usernames = set(
            User.objects.filter(
                email__in=["sam@trazeiq.io", "sam@example.io"]
            ).values_list("username", flat=True)
        )
        self.assertEqual(len(usernames), 2)
