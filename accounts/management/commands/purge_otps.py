"""
پاک‌سازی شبانهٔ کدهای یک‌بارمصرف (هر شب ساعت ۰۰:۰۰ با cron/systemd timer):
  python manage.py purge_otps
- همهٔ کلیدهای OTP در Redis حذف می‌شوند (به‌طور عادی خودشان با TTL منقضی شده‌اند).
- ردیف‌های جدول PhoneOTP که منقضی یا مصرف شده‌اند حذف می‌شوند (کدهای هنوز معتبر دست نمی‌خورند).
ایدمپوتنت؛ کد خروج غیرصفر فقط در خطای دیتابیس.
"""
from django.core.management.base import BaseCommand
from django.db.models import Q
from django.utils import timezone

from accounts import otp_store
from accounts.models import PhoneOTP


class Command(BaseCommand):
    help = "Delete one-time codes from Redis and expired/consumed rows from the PhoneOTP table."

    def handle(self, *args, **opts):
        n_redis = otp_store.purge_all()
        n_db, _ = PhoneOTP.objects.filter(Q(expires_at__lte=timezone.now()) | Q(consumed_at__isnull=False)).delete()
        redis_txt = "unavailable/disabled" if n_redis is None else str(n_redis)
        self.stdout.write(f"purge_otps: redis keys deleted={redis_txt}, db rows deleted={n_db}")
