"""
اشتراک‌های «active» که end_date گذشته را منقضی می‌کند و توکن‌های باقیمانده را به
تخفیف تبدیل می‌کند (UserSubscription.expire؛ ایدمپوتنت).

فقط ردیف‌هایی با status=active و end_date <= اکنون (UTC مطلق؛ منطقهٔ زمانی تهران
فقط برای نمایش است) پردازش می‌شوند؛ اشتراک معتبر هرگز دست نمی‌خورد.
در صورت خطا روی هر رکورد، خطا لاگ می‌شود، بقیه پردازش می‌شوند و کد خروج ≠ 0 است.

cron پیشنهادی (روزانه ۰۰:۰۵ به وقت تهران؛ سرور روی UTC ⇒ 20:35 UTC):
  35 20 * * * cd /srv/fitopia && /srv/fitopia/venv/bin/python manage.py expire_subscriptions >> /var/log/fitopia/expire_subscriptions.log 2>&1
"""
import logging

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from subscriptions.models import UserSubscription

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Expire active subscriptions past end_date (idempotent)."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="فقط شمارش، بدون تغییر")

    def handle(self, *args, **options):
        ids = list(
            UserSubscription.objects.filter(status="active", end_date__lte=timezone.now())
            .values_list("pk", flat=True)
        )
        if options["dry_run"]:
            self.stdout.write(f"{len(ids)} subscription(s) eligible.")
            return
        done = failed = 0
        for pk in ids:
            try:
                sub = UserSubscription.objects.get(pk=pk)
                if sub.expire():
                    done += 1
                    from subscriptions.services import sync_user_subscriptions

                    sync_user_subscriptions(sub.user_id)  # رزرو بعدی (در صورت وجود) فعال شود
            except Exception:  # noqa: BLE001 — هر رکورد جدا؛ شکست نباید بقیه را متوقف کند
                failed += 1
                logger.exception("expire_subscriptions failed for subscription %s", pk)
        self.stdout.write(self.style.SUCCESS(f"Expired {done} subscription(s)."))
        if failed:
            raise CommandError(f"{failed} subscription(s) failed; see logs.")
