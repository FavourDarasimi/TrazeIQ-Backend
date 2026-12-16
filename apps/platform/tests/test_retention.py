from datetime import timedelta
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from django.utils import timezone

from apps.alerts.models import AlertLog, AlertRule
from apps.auditlog.models import AuditAction, AuditLog
from apps.events.models import ErrorGroup, Event
from apps.incidents.models import Incident
from apps.notifications.models import Notification
from apps.organizations.models import Organization
from apps.platform.retention import purge_old_data
from apps.projects.models import Project


class RetentionTests(TestCase):
    def setUp(self):
        self.now = timezone.now()
        self.user = get_user_model().objects.create_user(
            email="owner@example.io",
            username="owner",
            password="test-pass-123",
        )
        self.org = Organization.objects.create(name="Acme", owner=self.user)
        self.project = Project.objects.create(
            organization=self.org,
            name="Web",
            api_key_hash="a" * 64,
            api_key_prefix="test",
        )

    def make_group(self, fingerprint="fp-1", *, last_seen=None):
        seen = last_seen or self.now
        return ErrorGroup.objects.create(
            project=self.project,
            fingerprint=fingerprint,
            title="KeyError: boom",
            count=1,
            first_seen=seen,
            last_seen=seen,
        )

    def make_event(self, group, *, created_at):
        event = Event.objects.create(
            project=self.project,
            error_group=group,
            message="KeyError: boom",
            fingerprint=group.fingerprint,
        )
        Event.objects.filter(pk=event.pk).update(created_at=created_at)
        return event

    def make_incident(self, group, *, status, created_at, resolved_at=None):
        incident = Incident.objects.create(
            error_group=group,
            project=self.project,
            status=status,
            resolved_at=resolved_at,
        )
        Incident.objects.filter(pk=incident.pk).update(created_at=created_at)
        incident.refresh_from_db()
        return incident

    def test_purges_only_old_events(self):
        group = self.make_group()
        old = self.make_event(
            group, created_at=self.now - timedelta(days=31)
        )
        recent = self.make_event(group, created_at=self.now - timedelta(days=1))

        counts = purge_old_data(
            now=self.now,
            event_days=30,
            incident_days=0,
            notification_days=0,
            alert_log_days=0,
            audit_log_days=0,
        )

        self.assertEqual(counts["events"], 1)
        self.assertFalse(Event.objects.filter(pk=old.pk).exists())
        self.assertTrue(Event.objects.filter(pk=recent.pk).exists())
        self.assertTrue(ErrorGroup.objects.filter(pk=group.pk).exists())

    def test_purges_orphan_group_but_keeps_group_with_incident(self):
        orphan = self.make_group("orphan", last_seen=self.now - timedelta(days=40))
        self.make_event(orphan, created_at=self.now - timedelta(days=40))

        active = self.make_group("active", last_seen=self.now - timedelta(days=40))
        self.make_event(active, created_at=self.now - timedelta(days=40))
        incident = self.make_incident(
            active,
            status=Incident.Status.OPEN,
            created_at=self.now - timedelta(days=90),
        )

        counts = purge_old_data(
            now=self.now,
            event_days=30,
            incident_days=30,
            notification_days=0,
            alert_log_days=0,
            audit_log_days=0,
        )

        self.assertEqual(counts["events"], 2)
        self.assertEqual(counts["error_groups"], 1)
        self.assertFalse(ErrorGroup.objects.filter(pk=orphan.pk).exists())
        self.assertTrue(ErrorGroup.objects.filter(pk=active.pk).exists())
        self.assertTrue(Incident.objects.filter(pk=incident.pk).exists())

    def test_purges_terminal_incidents_only(self):
        statuses = [
            (Incident.Status.RESOLVED, self.now - timedelta(days=40)),
            (Incident.Status.IGNORED, None),
            (Incident.Status.FIX_VERIFIED, None),
        ]
        for index, (status, resolved_at) in enumerate(statuses):
            group = self.make_group(f"old-{index}")
            self.make_incident(
                group,
                status=status,
                created_at=self.now - timedelta(days=40),
                resolved_at=resolved_at,
            )

        active_group = self.make_group("active")
        active = self.make_incident(
            active_group,
            status=Incident.Status.OPEN,
            created_at=self.now - timedelta(days=400),
        )
        recent_group = self.make_group("recent")
        recent = self.make_incident(
            recent_group,
            status=Incident.Status.RESOLVED,
            created_at=self.now - timedelta(days=5),
            resolved_at=self.now - timedelta(days=5),
        )

        counts = purge_old_data(
            now=self.now,
            event_days=0,
            incident_days=30,
            notification_days=0,
            alert_log_days=0,
            audit_log_days=0,
        )

        self.assertEqual(counts["incidents"], 3)
        self.assertEqual(Incident.objects.count(), 2)
        self.assertTrue(Incident.objects.filter(pk=active.pk).exists())
        self.assertTrue(Incident.objects.filter(pk=recent.pk).exists())

    def test_dry_run_reports_without_deleting(self):
        group = self.make_group(last_seen=self.now - timedelta(days=40))
        event = self.make_event(group, created_at=self.now - timedelta(days=40))
        incident = self.make_incident(
            group,
            status=Incident.Status.RESOLVED,
            created_at=self.now - timedelta(days=40),
            resolved_at=self.now - timedelta(days=40),
        )

        counts = purge_old_data(
            now=self.now,
            event_days=30,
            incident_days=30,
            notification_days=0,
            alert_log_days=0,
            audit_log_days=0,
            dry_run=True,
        )

        self.assertEqual(counts["events"], 1)
        self.assertEqual(counts["incidents"], 1)
        self.assertTrue(Event.objects.filter(pk=event.pk).exists())
        self.assertTrue(Incident.objects.filter(pk=incident.pk).exists())
        self.assertTrue(ErrorGroup.objects.filter(pk=group.pk).exists())

    def test_purges_logs_notifications_and_audit_entries(self):
        group = self.make_group()
        incident = self.make_incident(
            group, status=Incident.Status.OPEN, created_at=self.now
        )
        rule = AlertRule.objects.create(
            project=self.project,
            name="Pager",
            condition={"severity": "critical"},
            channel=AlertRule.Channel.EMAIL,
            target="oncall@example.io",
        )
        old_log = AlertLog.objects.create(rule=rule, incident=incident)
        new_log = AlertLog.objects.create(rule=rule, incident=incident)
        AlertLog.objects.filter(pk=old_log.pk).update(
            dispatched_at=self.now - timedelta(days=40)
        )

        old_note = Notification.objects.create(
            recipient=self.user,
            kind=Notification.Kind.SYSTEM,
            title="old",
        )
        new_note = Notification.objects.create(
            recipient=self.user,
            kind=Notification.Kind.SYSTEM,
            title="new",
        )
        Notification.objects.filter(pk=old_note.pk).update(
            created_at=self.now - timedelta(days=40)
        )

        old_audit = AuditLog.objects.create(
            organization=self.org,
            actor=self.user,
            action=AuditAction.KEY_CREATED,
            target="old",
        )
        new_audit = AuditLog.objects.create(
            organization=self.org,
            actor=self.user,
            action=AuditAction.KEY_CREATED,
            target="new",
        )
        AuditLog.objects.filter(pk=old_audit.pk).update(
            created_at=self.now - timedelta(days=400)
        )

        counts = purge_old_data(
            now=self.now,
            event_days=0,
            incident_days=0,
            notification_days=30,
            alert_log_days=30,
            audit_log_days=365,
        )

        self.assertEqual(counts["alert_logs"], 1)
        self.assertEqual(counts["notifications"], 1)
        self.assertEqual(counts["audit_logs"], 1)
        self.assertFalse(AlertLog.objects.filter(pk=old_log.pk).exists())
        self.assertTrue(AlertLog.objects.filter(pk=new_log.pk).exists())
        self.assertFalse(Notification.objects.filter(pk=old_note.pk).exists())
        self.assertTrue(Notification.objects.filter(pk=new_note.pk).exists())
        self.assertFalse(AuditLog.objects.filter(pk=old_audit.pk).exists())
        self.assertTrue(AuditLog.objects.filter(pk=new_audit.pk).exists())

    def test_zero_windows_disable_purges(self):
        group = self.make_group(last_seen=self.now - timedelta(days=400))
        event = self.make_event(group, created_at=self.now - timedelta(days=400))
        incident = self.make_incident(
            group,
            status=Incident.Status.RESOLVED,
            created_at=self.now - timedelta(days=400),
            resolved_at=self.now - timedelta(days=400),
        )

        counts = purge_old_data(
            now=self.now,
            event_days=0,
            incident_days=0,
            notification_days=0,
            alert_log_days=0,
            audit_log_days=0,
        )

        self.assertTrue(all(value == 0 for value in counts.values()))
        self.assertTrue(Event.objects.filter(pk=event.pk).exists())
        self.assertTrue(Incident.objects.filter(pk=incident.pk).exists())
        self.assertTrue(ErrorGroup.objects.filter(pk=group.pk).exists())

    def test_command_dry_run_and_negative_override(self):
        out = StringIO()
        call_command(
            "purge_retention",
            "--dry-run",
            "--event-days",
            "30",
            stdout=out,
        )
        self.assertIn("Would delete", out.getvalue())
        with self.assertRaises(CommandError):
            call_command("purge_retention", "--event-days", "-1")
