# TrazeIQ backend — production deploy guide

Generic, host-agnostic, no Docker: plain Python + gunicorn with
`DJANGO_ENV=prod` on any host (VPS, Render, Railway, Fly, …); only the
Postgres/Redis provisioning differs per platform.

## What you need

- Python 3.12, PostgreSQL 14+, optional Redis 7+
- All secrets as environment variables — never commit `.env`
  (`server/.env` is gitignored; `.env.example` documents every variable)

## 1. Environment

Generate a secret key (do this once, store it in your host's secret manager):

```bash
python -c "import secrets; print(secrets.token_urlsafe(50))"
```

Required in prod — the server **fails fast** at boot if any are missing:

| Variable | Example |
|---|---|
| `DJANGO_ENV` | `prod` |
| `DJANGO_SECRET_KEY` | output of the command above |
| `DJANGO_ALLOWED_HOSTS` | `api.yourdomain.com` |
| `POSTGRES_DB` / `POSTGRES_USER` / `POSTGRES_PASSWORD` | your database credentials |
| `POSTGRES_HOST` / `POSTGRES_PORT` | host, `5432` |
| `DJANGO_CORS_ALLOWED_ORIGINS` | `https://app.yourdomain.com` |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | `https://app.yourdomain.com,https://api.yourdomain.com` |
| `GOOGLE_CLIENT_ID` | your Google OAuth web client ID |

Production essentials (wrong values here are the usual day-one outage):

- `AUTH_DEV_OTP` — **must be blank**. Prod refuses to boot if it is set.
  In dev/test only, it is accepted for signup OTP verification (never for
  password reset).
- `GOOGLE_CLIENT_ID` — **required**; prod refuses to boot if it is empty.
  In dev/test only, an empty value enables the trust-any-email Google stub.
- `API_KEY_HASH_SECRET` — set a distinct value (falls back to
  `DJANGO_SECRET_KEY`, coupling API-key hashes to secret rotation).
- `APP_BASE_URL` — the real `https://` frontend URL (incident links in
  emails/Slack/webhooks).
- Email SMTP (`EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_USE_TLS`,
  `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `DEFAULT_FROM_EMAIL`) — REQUIRED:
  prod refuses to boot with a console/dummy backend or hostless SMTP, because
  without delivery signup OTP, password reset and email alerts silently die.
- `DJANGO_BEHIND_PROXY=True` when TLS terminates at a load balancer that
  sets `X-Forwarded-Proto: https`; keep `DJANGO_SECURE_SSL_REDIRECT=True`
  unless the proxy already forces HTTPS (otherwise redirect loops).
- `DJANGO_REDIS_URL` (e.g. `redis://host:6379/2`) — optional but
  recommended: without it, rate-limit counters are per-process and
  under-count across gunicorn workers.
- `DEBUG` defaults to `False` in prod; API docs default off
  (`DJANGO_ENABLE_API_SCHEMA`).

## 2. Release steps (every deploy)

```bash
pip install -r requirements.txt
python manage.py migrate --noinput
python manage.py collectstatic --noinput   # required by WhiteNoise manifest storage
gunicorn trazeiq_backend.wsgi:application \
  --bind 0.0.0.0:8000 --workers 3 --timeout 60
```

On PaaS native-Python runtimes, split the same sequence: build command
`pip install -r requirements.txt && python manage.py collectstatic
--noinput`, release/start command `python manage.py migrate --noinput`
then gunicorn as above. Point a load-balancer health probe at
`GET /api/health/`.

(`docker-compose.yml` at the repo root is **dev only**: `DJANGO_ENV=dev`,
`DEBUG=True`, SQLite, `runserver`. Do not point it at production data.)

## 3. Verify

- `GET /api/health/` → `{"status": "ok"}` with timed `checks`
  (database/cache) and `metrics`. Always HTTP 200; `status: "degraded"`
  means a check is failing.
- `manage.py check` passes; full suite green:
  `DJANGO_ENV=test venv/bin/python manage.py test`
- From a non-allowed origin, API requests are blocked by CORS; security
  headers (HSTS, secure cookies) present — covered by
  `trazeiq_backend/tests/test_prod_security.py`.

## 4. First boot

- Create the operator account for the staff-only `/api/v1/admin/*`
  monitoring API: `python manage.py createsuperuser` (grants `is_staff`).
- Confirm prod boots with `AUTH_DEV_OTP` empty and `GOOGLE_CLIENT_ID` set;
  `POST /api/v1/auth/google/` verifies real tokens (the dev stub and fixed
  signup OTP are refused at startup in prod).

## 5. Know your limits (single-process design)

- No external worker: Pusher publishing and alert evaluation/dispatch run on
  a bounded in-process thread pool so third-party latency stays off the
  request path. Tune with `SIDE_EFFECT_WORKERS` (default 4) and
  `SIDE_EFFECT_QUEUE_SIZE` (default 1000); `SIDE_EFFECTS_ASYNC=False` runs
  them inline. Work is best-effort: queued tasks are lost on process restart
  and a full queue drops new tasks with a warning. Outbound calls are still
  capped by `SLACK_API_TIMEOUT_SECONDS` / `DISPATCH_TIMEOUT_SECONDS`
  (default 5s), so gunicorn `--timeout 60` has ample headroom.
- Storage grows until retention runs: schedule `manage.py purge_retention`
  daily (see below). Defaults keep events 90 days, terminal incidents 180,
  notifications 90, alert logs 180 and audit logs 365; set any window to `0`
  to keep that category forever. Active incidents are never purged.
- `SECRET_KEY` rotation invalidates JWTs, Fernet-encrypted Slack tokens,
  and (if `API_KEY_HASH_SECRET` is unset) every project API key. Rotate
  `API_KEY_HASH_SECRET` independently instead where possible.

## 6. Scheduled maintenance

Run retention from cron/systemd timers on the host (no worker process is
needed):

```bash
# every day at 03:00
0 3 * * * cd /srv/trazeiq && DJANGO_ENV=prod python manage.py purge_retention >>/var/log/trazeiq-retention.log 2>&1
```

Preview a run with `python manage.py purge_retention --dry-run`; override a
window for one run with `--event-days`, `--incident-days`, etc. The command
deletes in batches (`RETENTION_BATCH_SIZE`, default 5000) and is safe to run
while the API is serving traffic.
