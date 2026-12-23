from django.core.management.base import BaseCommand, CommandError

from audit.repository import AuditStoreError
from audit.service import deliver_pending


class Command(BaseCommand):
    help = "Send queued audit events to MongoDB. Safe to run at any time, for example from cron."

    def handle(self, *args, **options):
        total = 0
        try:
            while sent := deliver_pending():
                total += sent
        except AuditStoreError as error:
            raise CommandError(f"Delivered {total}, then MongoDB failed: {error}") from error
        self.stdout.write(f"Delivered {total} events.")
