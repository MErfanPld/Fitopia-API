from django.core.management.base import BaseCommand, CommandError
from sms_center.gateways import ready
from sms_center.services import process_queue


class Command(BaseCommand):
    help = "Process a bounded batch of explicitly confirmed SMS recipients."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=50)

    def handle(self, *args, **options):
        if not ready():
            raise CommandError("Free-text SMS sending is disabled or not configured.")
        limit = options["limit"]
        if not 1 <= limit <= 500:
            raise CommandError("--limit must be 1..500.")
        self.stdout.write(f"Processed recipients: {process_queue(limit)}")
