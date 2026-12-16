from django.core.management.base import BaseCommand, CommandError

from apps.platform.retention import purge_old_data


class Command(BaseCommand):
    help = (
        "Delete data older than the configured retention windows "
        "(events, terminal incidents, orphan error groups, alert logs, "
        "notifications, audit logs). Safe to schedule daily."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report how many rows would be deleted without deleting them.",
        )
        parser.add_argument(
            "--event-days",
            type=int,
            help="Override EVENT_RETENTION_DAYS (0 keeps events forever).",
        )
        parser.add_argument(
            "--incident-days",
            type=int,
            help="Override INCIDENT_RETENTION_DAYS (0 keeps incidents forever).",
        )
        parser.add_argument(
            "--notification-days",
            type=int,
            help="Override NOTIFICATION_RETENTION_DAYS (0 keeps them forever).",
        )
        parser.add_argument(
            "--alert-log-days",
            type=int,
            help="Override ALERT_LOG_RETENTION_DAYS (0 keeps them forever).",
        )
        parser.add_argument(
            "--audit-log-days",
            type=int,
            help="Override AUDIT_LOG_RETENTION_DAYS (0 keeps them forever).",
        )
        parser.add_argument(
            "--batch-size",
            type=int,
            help="Override RETENTION_BATCH_SIZE.",
        )

    def handle(self, *args, **options):
        try:
            counts = purge_old_data(
                dry_run=options["dry_run"],
                event_days=options["event_days"],
                incident_days=options["incident_days"],
                notification_days=options["notification_days"],
                alert_log_days=options["alert_log_days"],
                audit_log_days=options["audit_log_days"],
                batch_size=options["batch_size"],
            )
        except ValueError as exc:
            raise CommandError(str(exc)) from exc

        verb = "Would delete" if options["dry_run"] else "Deleted"
        self.stdout.write(
            self.style.SUCCESS(
                f"{verb}: "
                + ", ".join(f"{key}={value}" for key, value in counts.items())
            )
        )
