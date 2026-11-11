"""
نگهداری کدهای یک‌بارمصرف در Redis (سریع، بدون نوشتن در دیتابیس).

کلیدها:
  fitopia:otp:{purpose}:{phone}      hash {h: HMAC کد, a: تعداد تلاش}   TTL = OTP_TTL_SECONDS
  fitopia:otp:cd:{purpose}:{phone}   "1"                                TTL = OTP_RESEND_SECONDS
هیچ کدی به‌صورت خام ذخیره نمی‌شود (فقط HMAC). کلیدها خودکار با TTL حذف می‌شوند.
اگر Redis در دسترس نباشد، None برمی‌گردد و otp.py به جدول PhoneOTP برمی‌گردد (ورود هیچ‌وقت قطع نمی‌شود).
"""
import logging
import time

from django.conf import settings

logger = logging.getLogger(__name__)

PREFIX = "fitopia:otp:"
_client = None
_down_until = 0.0

# تأیید اتمیک: شمارش تلاش + مقایسه + مصرف در یک عملیات (بدون race)
_VERIFY_LUA = """
local h = redis.call('HGET', KEYS[1], 'h')
if not h then return 0 end
local a = tonumber(redis.call('HGET', KEYS[1], 'a') or '0')
if a >= tonumber(ARGV[2]) then return 0 end
redis.call('HINCRBY', KEYS[1], 'a', 1)
if h == ARGV[1] then
  redis.call('DEL', KEYS[1])
  return 1
end
return 0
"""


def enabled():
    return str(getattr(settings, "OTP_STORE", "db")).lower() == "redis"


def client():
    """Redis client یا None (غیرفعال/در دسترس نیست). پس از خطا ۳۰ ثانیه دوباره تلاش نمی‌کند."""
    global _client, _down_until
    if not enabled():
        return None
    if _client is not None:
        return _client
    if time.monotonic() < _down_until:
        return None
    try:
        import redis

        c = redis.Redis.from_url(
            getattr(settings, "REDIS_URL", "redis://127.0.0.1:6379/0"),
            decode_responses=True, socket_connect_timeout=1.0, socket_timeout=1.0,
        )
        c.ping()
        _client = c
        return c
    except Exception as exc:  # noqa: BLE001
        logger.warning("Redis unavailable for OTP store (falling back to DB): %s", type(exc).__name__)
        _down_until = time.monotonic() + 30
        return None


def _mark_down(exc):
    global _client, _down_until
    logger.warning("Redis OTP operation failed (falling back to DB): %s", type(exc).__name__)
    _client = None
    _down_until = time.monotonic() + 30


def _k(purpose, phone):
    return f"{PREFIX}{purpose}:{phone}"


def _cd(purpose, phone):
    return f"{PREFIX}cd:{purpose}:{phone}"


def cooldown_remaining(purpose, phone):
    """ثانیهٔ باقی‌مانده تا ارسال مجدد؛ ۰ یعنی آزاد؛ None یعنی Redis در دسترس نیست."""
    c = client()
    if c is None:
        return None
    try:
        ttl = c.ttl(_cd(purpose, phone))
        return max(int(ttl), 0) if ttl and ttl > 0 else 0
    except Exception as exc:  # noqa: BLE001
        _mark_down(exc)
        return None


def put(purpose, phone, code_hash, ttl, cooldown):
    """کد جدید (کد قبلی همین شماره/هدف بازنویسی و باطل می‌شود). False یعنی Redis در دسترس نیست."""
    c = client()
    if c is None:
        return False
    try:
        p = c.pipeline(transaction=True)
        p.delete(_k(purpose, phone))
        p.hset(_k(purpose, phone), mapping={"h": code_hash, "a": 0})
        p.expire(_k(purpose, phone), int(ttl))
        p.set(_cd(purpose, phone), "1", ex=max(int(cooldown), 1))
        p.execute()
        return True
    except Exception as exc:  # noqa: BLE001
        _mark_down(exc)
        return False


def discard(purpose, phone):
    """پیامک نرفت: کد و cooldown حذف شوند."""
    c = client()
    if c is None:
        return
    try:
        c.delete(_k(purpose, phone), _cd(purpose, phone))
    except Exception as exc:  # noqa: BLE001
        _mark_down(exc)


def verify(purpose, phone, code_hash, max_attempts):
    """True = درست و مصرف شد؛ False = نادرست/منقضی/قفل؛ None = Redis در دسترس نیست."""
    c = client()
    if c is None:
        return None
    try:
        return c.eval(_VERIFY_LUA, 1, _k(purpose, phone), code_hash, int(max_attempts)) == 1
    except Exception as exc:  # noqa: BLE001
        _mark_down(exc)
        return None


def purge_all():
    """حذف همهٔ کلیدهای OTP (پاک‌سازی شبانه). تعداد حذف‌شده یا None."""
    c = client()
    if c is None:
        return None
    n = 0
    try:
        for key in c.scan_iter(match=f"{PREFIX}*", count=500):
            n += c.delete(key)
        return n
    except Exception as exc:  # noqa: BLE001
        _mark_down(exc)
        return None
