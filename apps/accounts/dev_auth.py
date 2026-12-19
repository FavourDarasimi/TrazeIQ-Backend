"""Development-only auth shortcuts.

Fixed dev OTPs and the Google email stub exist so the flows work before email
and OAuth are configured. They must never be active in production: prod.py
refuses to start when either would be enabled, and these helpers add a second
runtime gate in case settings are overridden or misconfigured.
"""

from django.conf import settings

_DEV_ENVS = {"dev", "test"}


def _in_dev_environment() -> bool:
    # Default to prod so an unknown/missing setting never enables a bypass.
    return getattr(settings, "DJANGO_ENV", "prod") in _DEV_ENVS


def dev_otp_active() -> bool:
    return _in_dev_environment() and bool(
        getattr(settings, "AUTH_DEV_OTP", "")
    )


def google_stub_active() -> bool:
    return _in_dev_environment() and not getattr(
        settings, "GOOGLE_CLIENT_ID", ""
    )
