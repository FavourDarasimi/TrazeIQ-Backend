import logging

from django.apps import AppConfig
from django.conf import settings

logger = logging.getLogger(__name__)


class AccountsConfig(AppConfig):
    name = 'apps.accounts'

    def ready(self):
        # Register this app's drf-spectacular extensions (auth scheme docs).
        from apps.accounts.extensions import AccessCookieJWTAuthScheme  # noqa: F401

        self._warn_about_dev_auth()

    @staticmethod
    def _warn_about_dev_auth():
        """Make dev-only auth bypasses impossible to miss in the logs."""
        if getattr(settings, "DJANGO_ENV", "prod") != "dev":
            return
        if getattr(settings, "AUTH_DEV_OTP", ""):
            logger.warning(
                "SECURITY WARNING: AUTH_DEV_OTP is active. The fixed dev OTP "
                "is accepted for SIGNUP verification only, never password "
                "reset, and is refused at startup in production."
            )
        if not getattr(settings, "GOOGLE_CLIENT_ID", ""):
            logger.warning(
                "SECURITY WARNING: Google auth stub is active "
                "(GOOGLE_CLIENT_ID is empty). Email-only Google sign-in is a "
                "development shortcut and is refused at startup in production."
            )
