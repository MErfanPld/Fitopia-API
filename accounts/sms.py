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


MELIPAYAMAK_URL = "https://console.melipayamak.com/api/send/simple/{key}"


def _mask(phone):
    return f"{phone[:4]}***{phone[-2:]}"


def melipayamak_backend(phone_number, message):
    """
    ارسال از طریق «کنسول REST» ملی پیامک (ارسال ساده):
      POST https://console.melipayamak.com/api/send/simple/<API_KEY>
      body JSON: {"from": <خط ارسال>, "to": <موبایل>, "text": <متن>}
    تنظیمات (env): MELIPAYAMAK_API_KEY (الزامی)، MELIPAYAMAK_FROM (شماره خط ارسال؛ الزامی).
    موفقیت فقط وقتی گزارش می‌شود که HTTP 2xx باشد و پاسخ JSON شناسهٔ ارسال (recId>0)
    یا وضعیت موفق داشته باشد؛ غیر از این استثنا می‌دهد (⇒ ۵۰۳ به کاربر).
    کلید API و متن پیام (حاوی کد) هرگز لاگ نمی‌شوند.
    """
    import json
    import urllib.error
    import urllib.request

    key = (getattr(settings, "MELIPAYAMAK_API_KEY", "") or "").strip()
    sender = (getattr(settings, "MELIPAYAMAK_FROM", "") or "").strip()
    if not key or not sender:
        raise SMSNotConfigured("MELIPAYAMAK_API_KEY / MELIPAYAMAK_FROM not set.")
    body = json.dumps({"from": sender, "to": phone_number, "text": message}).encode()
    req = urllib.request.Request(
        MELIPAYAMAK_URL.format(key=key), data=body, method="POST",
        headers={"Content-Type": "application/json", "Accept": "application/json"},
    )
    timeout = float(getattr(settings, "SMS_TIMEOUT_SECONDS", 8))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 — URL ثابت https
            raw = resp.read().decode("utf-8", "replace")
            http_status = resp.status
    except urllib.error.HTTPError as exc:
        logger.error("Melipayamak HTTP %s for %s", exc.code, _mask(phone_number))
        raise RuntimeError(f"melipayamak http {exc.code}") from None
    except Exception as exc:  # شبکه/timeout؛ متن خطا ممکن است URL (کلید) را شامل شود ⇒ فقط نوع
        logger.error("Melipayamak request failed (%s) for %s", type(exc).__name__, _mask(phone_number))
        raise RuntimeError("melipayamak network error") from None
    try:
        data = json.loads(raw)
    except ValueError:
        data = {}
    rec = data.get("recId", data.get("RecId", data.get("Value")))
    status_txt = str(data.get("status", data.get("Status", "")) or "")
    ok_id = False
    try:
        ok_id = int(str(rec).strip()) > 0
    except (TypeError, ValueError):
        ok_id = False
    if not (200 <= http_status < 300 and (ok_id or "موفق" in status_txt)):
        logger.error("Melipayamak rejected SMS for %s (status=%r)", _mask(phone_number), status_txt[:80])
        raise RuntimeError("melipayamak rejected")
    logger.info("Melipayamak SMS accepted for %s", _mask(phone_number))


def send_sms(phone_number, message):
    backend = import_string(getattr(settings, "SMS_BACKEND", "accounts.sms.console_backend"))
    backend(phone_number, message)
