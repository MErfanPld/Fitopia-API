"""ارسال پیامک. تا زمان اتصال به سرویس‌دهنده، backend پیش‌فرض فقط لاگ می‌کند."""
import logging

from django.conf import settings
from django.utils.module_loading import import_string

logger = logging.getLogger(__name__)


def console_backend(phone_number, message):
    # کد را در لاگ نمی‌نویسیم مگر در DEBUG
    if settings.DEBUG:
        logger.info("SMS to %s: %s", phone_number, message)
    else:
        logger.warning(
            "SMS backend 'console' is active; message to %s was NOT delivered.",
            phone_number[:4] + "***",
        )


def send_sms(phone_number, message):
    backend = import_string(
        getattr(settings, "SMS_BACKEND", "accounts.sms.console_backend")
    )
    backend(phone_number, message)
