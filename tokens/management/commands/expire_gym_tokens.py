"""
توکن‌های ورود «active» که valid_until گذشته را «expired» می‌کند و از Redis حذف می‌کند.
توکن مصرف‌شده (used) یا هنوز معتبر هرگز تغییر نمی‌کند. ایدمپوتنت؛ خطای هر رکورد لاگ
می‌شود و کد خروج ≠ 0 برمی‌گردد.

cron پیشنهادی (هر ۱۰ دقیقه؛ اعتبار توکن ۱۵ دقیقه است):
  */10 * * * * cd /srv/fitopia && /srv/fitopia/venv/bin/python manage.py expire_gym_tokens >> /var/log/fitopia/expire_gym_tokens.log 2>&1
"""
import logging

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from tokens.models import GymToken
from tokens.redis_store import delete_token

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Expire active gym tokens past valid_until (idempotent)."

    def handle(self, *args, **options):
        now = timezone.now()
        ids = list(
            GymToken.objects.filter(status="active", valid_until__lte=now).values_list("pk", flat=True)
        )
        done = failed = 0
        for pk in ids:
            try:
                with transaction.atomic():
                    token = GymToken.objects.select_for_update().get(pk=pk)
                    if token.status != "active" or token.valid_until > now:
                        continue
                    token.status = "expired"
                    token.save(update_fields=["status"])
                    code = token.token_code
                    from realtime.events import publish_token_expired

                    publish_token_expired(token, reason="timeout")
                delete_token(code)  # خطای Redis نباید وضعیت DB را برگرداند
                done += 1
            except Exception:  # noqa: BLE001
                failed += 1
                logger.exception("expire_gym_tokens failed for token %s", pk)
        self.stdout.write(self.style.SUCCESS(f"Expired {done} token(s)."))
        if failed:
            raise CommandError(f"{failed} token(s) failed; see logs.")
