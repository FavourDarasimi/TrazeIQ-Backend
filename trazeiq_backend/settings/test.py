"""
Test settings — SQLite (dev database config) with third-party calls disabled.

Side effects run inline so assertions after an ingest/update are deterministic
and background threads never touch an uncommitted TestCase transaction.
An ambient OPENROUTER_API_KEY from ``.env`` would make every ingesting test
hit the real model API, so blank it here: tests that exercise the model set
their own key via ``override_settings`` plus a mocked ``call_openrouter``.

Run the suite with::

    DJANGO_ENV=test venv/bin/python manage.py test
"""

from .dev import *  # noqa: F401,F403

DJANGO_ENV = "test"

# Disable external third-party calls during test runs
PUSHER_APP_ID = ""
PUSHER_KEY = ""
PUSHER_SECRET = ""
OPENROUTER_API_KEY = ""

# Side effects execute inline in tests; async behavior is covered explicitly.
SIDE_EFFECTS_ASYNC = False
