"""
تراکنش‌های pending که expires_at گذشته را «expired» می‌کند و تخفیف رزروشده را برمی‌گرداند. ایدمپوتنت.
cron پیشنهادی: */10 * * * * ... manage.py expire_payments
"""
import logging

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from subscriptions.models import PaymentTransaction
from subscriptions.payments import expire_transaction

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Expire pending payment transactions past expires_at (idempotent)."

    def handle(self, *args, **options):
        ids = list(PaymentTransaction.objects.filter(
            status=PaymentTransaction.STATUS_PENDING, expires_at__lte=timezone.now()
        ).values_list("pk", flat=True))
        done = failed = 0
        for pk in ids:
            try:
                with transaction.atomic():
                    txn = PaymentTransaction.objects.select_for_update(of=("self",)).select_related("user").get(pk=pk)
                    if txn.is_expired and expire_transaction(txn):
                        done += 1
            except Exception:  # noqa: BLE001
                failed += 1
                logger.exception("expire_payments failed for transaction %s", pk)
        self.stdout.write(self.style.SUCCESS(f"Expired {done} payment(s)."))
        if failed:
            raise CommandError(f"{failed} payment(s) failed; see logs.")
