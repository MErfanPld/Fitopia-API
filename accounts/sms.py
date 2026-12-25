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


def farazsms_backend(phone_number, message, code=None, purpose=None):
    """
    فراز اس‌ام‌اس / ایران‌پیامک — ارسال «پترن» (آنی، بدون صف تأیید):
      POST {FARAZSMS_BASE_URL}{FARAZSMS_PATTERN_PATH}   (پیش‌فرض https://api.iranpayamak.com/ws/v1/sms/pattern)
      headers: Api-Key: <key>, Accept/Content-Type: application/json
      body: {"code": <UID پترن>, "attributes": {<نام متغیر>: <کد>}, "recipient": <موبایل>,
             "line_number": <خط فرستنده>, "number_format": "english"}
    env: FARAZSMS_API_KEY، FARAZSMS_PATTERN_CODE، FARAZSMS_LINE_NUMBER (الزامی)،
         FARAZSMS_PATTERN_VAR (پیش‌فرض code).
    موفقیت فقط با HTTP 2xx و پاسخ JSON با status=success (یا data.id)؛ وگرنه استثنا (⇒ ۵۰۳).
    کلید و کد هرگز لاگ نمی‌شوند. متن آزاد (غیرپترن) عمداً پشتیبانی نمی‌شود چون وارد صف تأیید می‌شود.
    """
    import json
    import urllib.error
    import urllib.request

    key = (getattr(settings, "FARAZSMS_API_KEY", "") or "").strip()
    pattern = (getattr(settings, "FARAZSMS_PATTERN_CODE", "") or "").strip()
    # پترن جدا برای فراموشی رمز (اختیاری)؛ اگر ست نشده باشد همان پترن اصلی استفاده می‌شود
    if purpose in ("reset_password", "gym_reset_password"):
        pattern = (getattr(settings, "FARAZSMS_PATTERN_RESET", "") or "").strip() or pattern
    line = (getattr(settings, "FARAZSMS_LINE_NUMBER", "") or "").strip()
    if not key or not pattern or not line:
        raise SMSNotConfigured("FARAZSMS_API_KEY / FARAZSMS_PATTERN_CODE / FARAZSMS_LINE_NUMBER not set.")
    if not code:
        raise SMSNotConfigured("farazsms backend only sends pattern (OTP) messages; no code given.")
    var = (getattr(settings, "FARAZSMS_PATTERN_VAR", "") or "code").strip()
    url = getattr(settings, "FARAZSMS_BASE_URL", "https://api.iranpayamak.com").rstrip("/") + getattr(
        settings, "FARAZSMS_PATTERN_PATH", "/ws/v1/sms/pattern")
    if not url.startswith("https://"):
        raise SMSNotConfigured("FARAZSMS_BASE_URL must be https.")
    body = json.dumps({
        "code": pattern, "attributes": {var: str(code)}, "recipient": phone_number,
        "line_number": line, "number_format": "english",
    }).encode()
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Api-Key": key, "Content-Type": "application/json", "Accept": "application/json",
    })
    timeout = float(getattr(settings, "SMS_TIMEOUT_SECONDS", 8))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 — فقط https
            raw = resp.read().decode("utf-8", "replace")
            http_status = resp.status
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = str(json.loads(exc.read().decode("utf-8", "replace")).get("message", ""))[:120]
        except Exception:  # noqa: BLE001
            detail = ""
        logger.error("FarazSMS HTTP %s for %s (%s)", exc.code, _mask(phone_number), detail)
        raise RuntimeError(f"farazsms http {exc.code}: {detail}".strip(": ")) from None
    except Exception as exc:  # noqa: BLE001
        logger.error("FarazSMS request failed (%s) for %s", type(exc).__name__, _mask(phone_number))
        raise RuntimeError("farazsms network error") from None
    try:
        data = json.loads(raw)
    except ValueError:
        data = {}
    inner = data.get("data") if isinstance(data, dict) else None
    ok = isinstance(data, dict) and (
        str(data.get("status", "")).lower() == "success" or (isinstance(inner, dict) and inner.get("id"))
    )
    if not (200 <= http_status < 300 and ok):
        logger.error("FarazSMS rejected SMS for %s (status=%r)", _mask(phone_number), str(data.get("status", ""))[:40] if isinstance(data, dict) else "")
        raise RuntimeError("farazsms rejected")
    logger.info("FarazSMS pattern accepted for %s", _mask(phone_number))


def send_sms(phone_number, message, code=None, purpose=None):
    """`code` (کد OTP خام) و `purpose` فقط به backendهایی داده می‌شوند که آن پارامترها را دارند (ارسال پترن)."""
    import inspect

    backend = import_string(getattr(settings, "SMS_BACKEND", "accounts.sms.console_backend"))
    params = inspect.signature(backend).parameters
    extra = {}
    if code is not None and "code" in params:
        extra["code"] = code
    if purpose is not None and "purpose" in params:
        extra["purpose"] = purpose
    backend(phone_number, message, **extra)
