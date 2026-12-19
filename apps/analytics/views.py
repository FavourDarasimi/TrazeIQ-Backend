"""Phase 3C: dashboard aggregate endpoints.

Read-only, JWT auth, membership-scoped through ``apps.analytics.selectors``.
"""

from uuid import UUID

from drf_spectacular.utils import extend_schema
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView
from rest_framework.exceptions import NotFound, ValidationError

from apps.projects.selectors import list_projects_for_user
from trazeiq_backend.responses import api_success, envelope_schema

from .cache import cached_dashboard
from .selectors import (
    RANGE_BUCKETS,
    overview_for_user,
    services_health_for_user,
    stats_for_user,
)

VALID_RANGES = set(RANGE_BUCKETS)
PROJECT_NOT_FOUND = "This project does not exist."


def _project_id(request) -> UUID | None:
    raw = request.query_params.get("project_id")
    if not raw:
        return None
    try:
        return UUID(str(raw))
    except ValueError:
        raise ValidationError(
            {"project_id": ["A valid UUID is required."]}
        )


def _require_project_id(request) -> UUID:
    """Require project_id for dashboard/services endpoints.

    Returns the UUID or raises 400 with a guidance error instead of silently
    returning an empty aggregated 0 that looks like data loss (Issue #4).
    """
    pid = _project_id(request)
    if pid is None:
        raise ValidationError({"project_id": ["This field is required."]})
    return pid


def _request_project_scope(
    request, project_id: UUID | None
) -> tuple[list[UUID], list[UUID]]:
    """Resolve the requested project(s) against membership before any cache.

    Returns ``(project_ids, accessible_ids)``. A foreign/unknown ``project_id``
    raises 404 — the same contract as every other cross-tenant route — instead
    of caching an empty aggregate or serving another tenant's warm entry.
    ``accessible_ids`` is folded into the cache key so callers with different
    access never share an entry. Unscoped requests aggregate over the
    accessible set.
    """
    accessible_ids = list(
        list_projects_for_user(request.user).values_list("id", flat=True)
    )
    if project_id is not None:
        if project_id not in accessible_ids:
            raise NotFound(PROJECT_NOT_FOUND)
        return [project_id], accessible_ids
    return accessible_ids, accessible_ids


class DashboardOverviewView(APIView):
    """GET /api/dashboard/overview/ — current health snapshot for one project."""

    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["dashboard"],
        operation_id="dashboard_overview",
        summary="Dashboard overview",
        description=(
            "Open incident counts by severity, 24h event volume with trend, "
            "resolved-in-24h count, top recurring errors (last 7 days of "
            "activity) and a derived system-health level. ``project_id`` is "
            "required — without it the API returns 400 with guidance instead "
            "of a silent 0 that looks like data loss (Issue #4)."
        ),
        responses={
            200: envelope_schema(
                "DashboardOverviewOk",
                payload={
                    "overview": {
                        "open_incidents": {
                            "total": 0,
                            "by_severity": {
                                "critical": 0,
                                "high": 0,
                                "medium": 0,
                                "low": 0,
                            },
                        },
                        "events_24h": 0,
                        "event_trend": {"percent_change": 0, "trend": "flat"},
                        "resolved_24h": 0,
                        "top_errors": [
                            {
                                "fingerprint": "",
                                "title": "",
                                "count": 0,
                                "last_seen": "",
                                "incident_id": "",
                                "severity": "",
                            }
                        ],
                        "health": "healthy",
                    }
                },
            )
        },
    )
    def get(self, request):
        project_id = _require_project_id(request)
        project_ids, accessible_ids = _request_project_scope(request, project_id)
        overview = cached_dashboard(
            "overview",
            project_ids,
            None,
            lambda: overview_for_user(request.user, project_id=project_id),
            access_ids=accessible_ids,
        )
        return api_success({"overview": overview})


class DashboardStatsView(APIView):
    """GET /api/dashboard/stats/?range=24h|7d|30d — bucketed time-series for one project."""

    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["dashboard"],
        operation_id="dashboard_stats",
        summary="Dashboard time-series",
        description=(
            "Event and incident counts bucketed per hour (24h) or per day "
            "(7d/30d), zero-filled so the chart has no gaps. ``project_id`` "
            "is required."
        ),
        responses={
            200: envelope_schema(
                "DashboardStatsOk",
                payload={
                    "stats": {
                        "range": "7d",
                        "points": [
                            {"ts": "2026-01-01T00:00:00+00:00", "events": 0, "incidents": 0}
                        ],
                    }
                },
            )
        },
    )
    def get(self, request):
        range_ = request.query_params.get("range") or "24h"
        if range_ not in VALID_RANGES:
            raise ValidationError(
                {"range": [f"Must be one of: {', '.join(sorted(VALID_RANGES))}."]}
            )
        project_id = _require_project_id(request)
        project_ids, accessible_ids = _request_project_scope(request, project_id)
        points = cached_dashboard(
            "stats",
            project_ids,
            range_,
            lambda: stats_for_user(
                request.user, project_id=project_id, range_=range_
            ),
            access_ids=accessible_ids,
        )
        return api_success({"stats": {"range": range_, "points": points}})


class ServicesHealthView(APIView):
    """GET /api/services/health/ — per-service error catalog for one project, over a rolling window."""

    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["services"],
        operation_id="services_health",
        summary="Services health catalog",
        description=(
            "Per-service aggregates over the last 24h/7d/30d: event and "
            "error volume, error rate, uptime share of active hourly buckets "
            "without fatal events, distinct error groups, last-seen time and "
            "an environment breakdown. Status is derived per service: "
            "``critical`` when a fatal event landed in the window, "
            "``degraded`` when any error event did, else ``healthy``. "
            "Events without a service string are excluded. ``project_id`` is "
            "required."
        ),
        responses={
            200: envelope_schema(
                "ServicesHealthOk",
                payload={
                    "catalog": {
                        "range": "24h",
                        "summary": {
                            "total_services": 0,
                            "events": 0,
                            "critical_services": 0,
                            "avg_error_rate": 0.0,
                        },
                        "services": [
                            {
                                "name": "payment-api",
                                "status": "healthy",
                                "events": 0,
                                "error_events": 0,
                                "error_rate": 0.0,
                                "fatal_events": 0,
                                "error_groups": 0,
                                "uptime": 100,
                                "last_seen": "2026-01-01T00:00:00+00:00",
                                "environments": [
                                    {
                                        "name": "production",
                                        "events": 0,
                                        "error_events": 0,
                                    }
                                ],
                            }
                        ],
                    }
                },
            )
        },
    )
    def get(self, request):
        range_ = request.query_params.get("range") or "24h"
        if range_ not in VALID_RANGES:
            raise ValidationError(
                {"range": [f"Must be one of: {', '.join(sorted(VALID_RANGES))}."]}
            )
        project_id = _require_project_id(request)
        project_ids, accessible_ids = _request_project_scope(request, project_id)
        catalog = cached_dashboard(
            "services",
            project_ids,
            range_,
            lambda: services_health_for_user(
                request.user, project_id=project_id, range_=range_
            ),
            access_ids=accessible_ids,
        )
        return api_success({"catalog": catalog})