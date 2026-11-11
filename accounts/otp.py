"""منطق کد یک‌بارمصرف پیامکی ۵رقمی."""
import hashlib
import hmac
import re
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone
import logging

from rest_framework.exceptions import APIException, Throttled, ValidationError

from . import otp_store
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


def _test_phone_code(phone):
    """
    کد ثابت **فقط** برای شماره‌های آزمایشی که صریحاً در OTP_TEST_PHONES آمده‌اند (و OTP_TEST_CODE ست است).
    برای تست قبل از اتصال پیامک؛ برخلاف OTP_DEV_FIXED_CODE در production هم کار می‌کند ولی:
    - شماره‌های غیرفهرست هرگز کد ثابت نمی‌گیرند (بدون SMS ⇒ همان ۵۰۳)،
    - حساب‌های ادمین/کارمند/باشگاه‌دار هیچ‌وقت مشمول نمی‌شوند.
    ⚠️ فقط شماره‌های آزمایشی بگذارید؛ هر کس شمارهٔ فهرست‌شده را بداند با این کد وارد آن حساب می‌شود.
    """
    code = str(getattr(settings, "OTP_TEST_CODE", "") or "").strip()
    raw = getattr(settings, "OTP_TEST_PHONES", ()) or ()
    if not code or not raw:
        return ""
    listed = set()
    for item in raw:
        try:
            listed.add(normalize_phone(item))
        except ValidationError:
            continue  # ورودی نامعتبر در env نادیده گرفته می‌شود
    if phone not in listed:
        return ""
    from users.models import User

    privileged = User.objects.filter(phone_number=phone).filter(
        Q(is_staff=True) | Q(is_superuser=True) | Q(is_staff_user=True)
    )
    if privileged.exists():
        return ""
    return code


def _fixed_code(phone):
    return _dev_fixed_code() or _test_phone_code(phone)


def _new_code(phone):
    fixed = _fixed_code(phone)
    if fixed:
        return fixed
    return "".join(secrets.choice("0123456789") for _ in range(OTP_LENGTH))


def _send(phone, purpose, code, on_fail):
    if _fixed_code(phone):
        return
    try:
        send_sms(phone, f"کد تایید فیتوپیا: {code}", code=code, purpose=purpose)
    except SMSNotConfigured:
        logger.error("SMS backend not configured (set FARAZSMS_* or MELIPAYAMAK_* env)")
        on_fail()  # ارسال نشد: کد باطل و cooldown اعمال نشود
        raise ServiceUnavailable("سرویس پیامک پیکربندی نشده است.")
    except Exception:
        logger.exception("SMS delivery failed")
        on_fail()
        raise ServiceUnavailable("ارسال پیامک ناموفق بود؛ بعداً تلاش کنید.")


def issue_otp(phone, purpose):
    """صدور کد جدید و ارسال پیامک؛ کدهای قبلیِ مصرف‌نشده باطل می‌شوند.
    OTP_STORE=redis ⇒ فقط Redis (بدون نوشتن در دیتابیس)؛ اگر Redis در دسترس نباشد ⇒ جدول PhoneOTP."""
    wait = otp_store.cooldown_remaining(purpose, phone)
    if wait is not None:
        if wait > 0:
            raise Throttled(wait=wait, detail="لطفاً کمی بعد دوباره کد بگیرید.")
        code = _new_code(phone)
        if otp_store.put(purpose, phone, _hash(phone, purpose, code), _ttl(), _cooldown()):
            _send(phone, purpose, code, lambda: otp_store.discard(purpose, phone))
            return
        # Redis بین دو فراخوانی از دسترس خارج شد ⇒ مسیر دیتابیس
    now = timezone.now()
    last = PhoneOTP.objects.filter(phone_number=phone, purpose=purpose).first()
    if last and (now - last.created_at).total_seconds() < _cooldown():
        wait = _cooldown() - int((now - last.created_at).total_seconds())
        raise Throttled(wait=wait, detail="لطفاً کمی بعد دوباره کد بگیرید.")
    code = _new_code(phone)
    with transaction.atomic():
        PhoneOTP.objects.filter(
            phone_number=phone, purpose=purpose, consumed_at__isnull=True
        ).update(consumed_at=now)
        created = PhoneOTP.objects.create(
            phone_number=phone,
            purpose=purpose,
            code_hash=_hash(phone, purpose, code),
            expires_at=now + timedelta(seconds=_ttl()),
        )
    _send(phone, purpose, code, created.delete)


def verify_otp(phone, purpose, code):
    """کد را بررسی و در صورت صحت مصرف می‌کند؛ در غیر این صورت ValidationError."""
    code = str(code or "").strip().translate(_PERSIAN)
    if not (code.isdigit() and len(code) == OTP_LENGTH):
        raise ValidationError({"otp_code": INVALID_MSG})
    # اول Redis (اتمیک با Lua)؛ اگر آنجا تأیید نشد، مسیر دیتابیس هم بررسی می‌شود
    # (کدی که هنگام قطعی Redis در دیتابیس صادر شده باید قابل استفاده بماند).
    if otp_store.verify(purpose, phone, _hash(phone, purpose, code), _max_attempts()):
        return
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
