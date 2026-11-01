"""ارسال پیامک. هیچ سرویس‌دهندهٔ واقعی پیاده‌سازی نشده است.

SMS_BACKEND باید به یک تابع `fn(phone_number, message)` اشاره کند که پیامک را
واقعاً ارسال می‌کند. backend پیش‌فرض (console) فقط در DEBUG/تست مجاز است و کد
را هرگز لاگ نمی‌کند؛ در production با خطا (⇒ 503) رد می‌شود تا تحویل ساختگی
گزارش نشود.
"""
import logging

from django.conf import settings
from django.utils.module_loading import import_string

logger = logging.getLogger(__name__)


class SMSNotConfigured(Exception):
    pass


def console_backend(phone_number, message):
    if not getattr(settings, "OTP_DEV_CODE_ALLOWED", False):
        raise SMSNotConfigured("No real SMS backend configured (SMS_BACKEND).")
    # متن پیام (حاوی کد) عمداً لاگ نمی‌شود
    logger.info("[dev] SMS suppressed for %s***", phone_number[:4])


def send_sms(phone_number, message):
    backend = import_string(getattr(settings, "SMS_BACKEND", "accounts.sms.console_backend"))
    backend(phone_number, message)
