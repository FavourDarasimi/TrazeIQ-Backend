"""Age-based data retention / purge service.

TrazeIQ stores every raw occurrence, so unbounded growth is the default. This
service trims old rows in bounded batches; it is intentionally conservative:
only terminal incidents are removed and active tickets keep their history.

A window of ``0`` disables that category (keep forever). Run it from the
``purge_retention`` management command on a schedule (see DEPLOY.md).
"""

from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Q, QuerySet
from django.utils import timezone

from apps.alerts.models import AlertLog
from apps.auditlog.models import AuditLog
from apps.events.models import ErrorGroup, Event
from apps.incidents.models import Incident
from apps.notifications.models import Notification


def _setting_days(value, name: str) -> int:
    days = int(getattr(settings, name, 0) if value is None else value)
    if days < 0:
        raise ValueError(f"{name} must be >= 0 (0 disables the purge).")
    return days


def _setting_batch_size(value) -> int:
    size = int(
        getattr(settings, "RETENTION_BATCH_SIZE", 5000)
        if value is None
        else value
    )
    if size < 1:
        raise ValueError("batch_size must be >= 1.")
    return size


def _delete_in_batches(queryset: QuerySet, batch_size: int, *, dry_run: bool) -> int:
    if dry_run:
        return queryset.count()
    model = queryset.model
    deleted = 0
    while True:
        ids = list(queryset.values_list("pk", flat=True)[:batch_size])
        if not ids:
            break
        with transaction.atomic():
            model.objects.filter(pk__in=ids).delete()
        deleted += len(ids)
    return deleted


def purge_old_data(
    *,
    now=None,
    event_days=None,
    incident_days=None,
    notification_days=None,
    alert_log_days=None,
    audit_log_days=None,
    batch_size=None,
    dry_run: bool = False,
) -> dict[str, int]:
    """Delete rows older than their retention windows.

    Returns a count per model of target rows (not cascade rows) removed, or
    that would be removed when ``dry_run=True``. Event/incident purges are
    independent; orphan error groups are removed only when their events were
    purged and no incident remains for them.
    """
    now = now or timezone.now()
    event_days = _setting_days(event_days, "EVENT_RETENTION_DAYS")
    incident_days = _setting_days(incident_days, "INCIDENT_RETENTION_DAYS")
    notification_days = _setting_days(
        notification_days, "NOTIFICATION_RETENTION_DAYS"
    )
    alert_log_days = _setting_days(alert_log_days, "ALERT_LOG_RETENTION_DAYS")
    audit_log_days = _setting_days(audit_log_days, "AUDIT_LOG_RETENTION_DAYS")
    batch_size = _setting_batch_size(batch_size)

    counts = {
        "events": 0,
        "incidents": 0,
        "error_groups": 0,
        "alert_logs": 0,
        "notifications": 0,
        "audit_logs": 0,
    }

    event_cutoff = now - timedelta(days=event_days) if event_days else None
    if event_cutoff is not None:
        counts["events"] = _delete_in_batches(
            Event.objects.filter(created_at__lt=event_cutoff).order_by(
                "created_at", "pk"
            ),
            batch_size,
            dry_run=dry_run,
        )

    expired_incident_q = None
    if incident_days:
        incident_cutoff = now - timedelta(days=incident_days)
        expired_incident_q = (
            Q(status=Incident.Status.RESOLVED, resolved_at__lt=incident_cutoff)
            | Q(
                status=Incident.Status.RESOLVED,
                resolved_at__isnull=True,
                created_at__lt=incident_cutoff,
            )
            | Q(
                status__in=[
                    Incident.Status.IGNORED,
                    Incident.Status.FIX_VERIFIED,
                ],
                created_at__lt=incident_cutoff,
            )
        )
        counts["incidents"] = _delete_in_batches(
            Incident.objects.filter(expired_incident_q).order_by(
                "created_at", "pk"
            ),
            batch_size,
            dry_run=dry_run,
        )

    if event_cutoff is not None:
        retained_incidents = Incident.objects.all()
        if expired_incident_q is not None:
            retained_incidents = Incident.objects.exclude(expired_incident_q)
        orphan_groups = (
            ErrorGroup.objects.filter(last_seen__lt=event_cutoff)
            .exclude(events__created_at__gte=event_cutoff)
            .exclude(incidents__in=retained_incidents)
            .order_by("last_seen", "pk")
        )
        counts["error_groups"] = _delete_in_batches(
            orphan_groups, batch_size, dry_run=dry_run
        )

    if alert_log_days:
        cutoff = now - timedelta(days=alert_log_days)
        counts["alert_logs"] = _delete_in_batches(
            AlertLog.objects.filter(dispatched_at__lt=cutoff).order_by(
                "dispatched_at", "pk"
            ),
            batch_size,
            dry_run=dry_run,
        )

    if notification_days:
        cutoff = now - timedelta(days=notification_days)
        counts["notifications"] = _delete_in_batches(
            Notification.objects.filter(created_at__lt=cutoff).order_by(
                "created_at", "pk"
            ),
            batch_size,
            dry_run=dry_run,
        )

    if audit_log_days:
        cutoff = now - timedelta(days=audit_log_days)
        counts["audit_logs"] = _delete_in_batches(
            AuditLog.objects.filter(created_at__lt=cutoff).order_by(
                "created_at", "pk"
            ),
            batch_size,
            dry_run=dry_run,
        )

    return counts
