"""منطق کد یک‌بارمصرف پیامکی ۵رقمی."""
import hashlib
import hmac
import re
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone
import logging

from rest_framework.exceptions import APIException, Throttled, ValidationError

from .models import PhoneOTP
from .sms import SMSNotConfigured, send_sms

logger = logging.getLogger(__name__)


class ServiceUnavailable(APIException):
    status_code = 503
    default_detail = "سرویس موقتاً در دسترس نیست."
    default_code = "service_unavailable"

OTP_LENGTH = 5
INVALID_MSG = "کد نامعتبر یا منقضی شده است."

_PERSIAN = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_PHONE_RE = re.compile(r"^09\d{9}$")


def normalize_phone(raw):
    """09xxxxxxxxx؛ ارقام فارسی، +98 و 98 و 9xxxxxxxxx پذیرفته می‌شود."""
    value = str(raw or "").strip().translate(_PERSIAN)
    value = re.sub(r"[\s\-()]", "", value)
    if value.startswith("+98"):
        value = "0" + value[3:]
    elif value.startswith("0098"):
        value = "0" + value[4:]
    elif value.startswith("98") and len(value) == 12:
        value = "0" + value[2:]
    elif re.fullmatch(r"9\d{9}", value):
        value = "0" + value
    if not _PHONE_RE.match(value):
        raise ValidationError({"phone_number": "شماره موبایل معتبر نیست (مثال: 09123456789)."})
    return value


def _ttl():
    return int(getattr(settings, "OTP_TTL_SECONDS", 120))


def _cooldown():
    return int(getattr(settings, "OTP_RESEND_SECONDS", 60))


def _max_attempts():
    return int(getattr(settings, "OTP_MAX_ATTEMPTS", 5))


def _hash(phone, purpose, code):
    msg = f"{phone}:{purpose}:{code}".encode()
    return hmac.new(settings.SECRET_KEY.encode(), msg, hashlib.sha256).hexdigest()


def _dev_fixed_code():
    """کد ثابت فقط در DEBUG/تست؛ در production همیشه خالی."""
    if not getattr(settings, "OTP_DEV_CODE_ALLOWED", False):
        return ""
    return str(getattr(settings, "OTP_DEV_FIXED_CODE", "") or "")


def _new_code():
    fixed = _dev_fixed_code()
    if fixed:
        return fixed
    return "".join(secrets.choice("0123456789") for _ in range(OTP_LENGTH))


def issue_otp(phone, purpose):
    """صدور کد جدید و ارسال پیامک؛ کدهای قبلیِ مصرف‌نشده باطل می‌شوند."""
    now = timezone.now()
    last = PhoneOTP.objects.filter(phone_number=phone, purpose=purpose).first()
    if last and (now - last.created_at).total_seconds() < _cooldown():
        wait = _cooldown() - int((now - last.created_at).total_seconds())
        raise Throttled(wait=wait, detail="لطفاً کمی بعد دوباره کد بگیرید.")
    code = _new_code()
    with transaction.atomic():
        PhoneOTP.objects.filter(
            phone_number=phone, purpose=purpose, consumed_at__isnull=True
        ).update(consumed_at=now)
        PhoneOTP.objects.create(
            phone_number=phone,
            purpose=purpose,
            code_hash=_hash(phone, purpose, code),
            expires_at=now + timedelta(seconds=_ttl()),
        )
    if not _dev_fixed_code():
        try:
            send_sms(phone, f"کد تایید فیتوپیا: {code}")
        except SMSNotConfigured:
            PhoneOTP.objects.filter(phone_number=phone, purpose=purpose, consumed_at__isnull=True).update(consumed_at=timezone.now())
            raise ServiceUnavailable("سرویس پیامک پیکربندی نشده است.")
        except Exception:
            logger.exception("SMS delivery failed")
            PhoneOTP.objects.filter(phone_number=phone, purpose=purpose, consumed_at__isnull=True).update(consumed_at=timezone.now())
            raise ServiceUnavailable("ارسال پیامک ناموفق بود؛ بعداً تلاش کنید.")


def verify_otp(phone, purpose, code):
    """کد را بررسی و در صورت صحت مصرف می‌کند؛ در غیر این صورت ValidationError."""
    code = str(code or "").strip().translate(_PERSIAN)
    if not (code.isdigit() and len(code) == OTP_LENGTH):
        raise ValidationError({"otp_code": INVALID_MSG})
    now = timezone.now()
    with transaction.atomic():
        otp = (
            PhoneOTP.objects.select_for_update()
            .filter(
                phone_number=phone, purpose=purpose,
                consumed_at__isnull=True, expires_at__gt=now,
            )
            .first()
        )
        if otp is None or otp.attempts >= _max_attempts():
            ok = False
        else:
            PhoneOTP.objects.filter(pk=otp.pk).update(attempts=F("attempts") + 1)
            ok = hmac.compare_digest(otp.code_hash, _hash(phone, purpose, code))
            if ok:
                ok = (
                    PhoneOTP.objects.filter(pk=otp.pk, consumed_at__isnull=True)
                    .update(consumed_at=now) == 1
                )
    if not ok:
        raise ValidationError({"otp_code": INVALID_MSG})
