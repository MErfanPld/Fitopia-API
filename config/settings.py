"""
Django settings for Fitopia API — production Docker ready.
"""
import os
import sys
from pathlib import Path
from datetime import timedelta

BASE_DIR = Path(__file__).resolve().parent.parent

# اگر فایل BASE_DIR/.env وجود داشته باشد خوانده می‌شود (متغیرهای واقعی محیط اولویت دارند).
from config.envfile import load_env_file  # noqa: E402

load_env_file(BASE_DIR / ".env")

DEBUG_FROM_DEFAULT = "DJANGO_DEBUG" not in os.environ
DEBUG = os.environ.get("DJANGO_DEBUG", "true").lower() in ("1", "true", "yes")

_secret = os.environ.get("DJANGO_SECRET_KEY", "").strip()
if not _secret:
    if DEBUG:
        _secret = "django-insecure-dev-only-change-me-in-production"
    else:
        raise RuntimeError(
            "DJANGO_SECRET_KEY must be set when DJANGO_DEBUG is false."
        )
SECRET_KEY = _secret

ALLOWED_HOSTS = [
    h.strip()
    for h in os.environ.get(
        "DJANGO_ALLOWED_HOSTS",
        "188.121.112.17,fitopia-app.com,www.fitopia-app.com,localhost,127.0.0.1",
    ).split(",")
    if h.strip()
]

CSRF_TRUSTED_ORIGINS = [
    o.strip()
    for o in os.environ.get(
        "CSRF_TRUSTED_ORIGINS",
        ",".join(
            [
                "http://188.121.112.17",
                "http://188.121.112.17:8081",
                "http://188.121.112.17:8082",
                "http://188.121.112.17:8083",
                "https://fitopia-app.com",
                "https://www.fitopia-app.com",
                "http://fitopia-app.com",
                "http://www.fitopia-app.com",
            ]
        ),
    ).split(",")
    if o.strip()
]

CORS_ALLOWED_ORIGINS = [
    o.strip()
    for o in os.environ.get(
        "CORS_ALLOWED_ORIGINS",
        ",".join(
            [
                "http://188.121.112.17:8081",
                "http://188.121.112.17:8082",
                "http://188.121.112.17:8083",
                "http://188.121.112.17",
                "https://fitopia-app.com",
                "https://www.fitopia-app.com",
                "http://fitopia-app.com",
                "http://www.fitopia-app.com",
            ]
        ),
    ).split(",")
    if o.strip()
]

DJANGO_HTTPS = os.environ.get("DJANGO_HTTPS", "false").lower() in (
    "1",
    "true",
    "yes",
)

INSTALLED_APPS = [
    "sms_center",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "channels",
    "rest_framework",
    "rest_framework_simplejwt",
    "drf_spectacular",
    "rest_framework_simplejwt.token_blacklist",
    "accounts",
    "users.apps.UsersConfig",
    "acl.apps.AclConfig",
    "gym.apps.GymConfig",
    "core.apps.CoreConfig",
    "tokens.apps.TokensConfig",
    "subscriptions.apps.SubscriptionsConfig",
    "gym_panel.apps.GymPanelConfig",
    "coach_panel.apps.CoachPanelConfig",
    "platform_admin.apps.PlatformAdminConfig",
    "realtime.apps.RealtimeConfig",
    "landing.apps.LandingConfig",
    "blog.apps.BlogConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
]

try:
    import whitenoise  # noqa: F401

    MIDDLEWARE.append("whitenoise.middleware.WhiteNoiseMiddleware")
    _HAS_WHITENOISE = True
except ImportError:
    _HAS_WHITENOISE = False

MIDDLEWARE += [
    "django.contrib.sessions.middleware.SessionMiddleware",
    "config.middleware.ForcePersianMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "config.middleware.APICorsMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "django.template.context_processors.i18n",
                "platform_admin.context_processors.panel_badges",
                "platform_admin.collection_tools.collection_context",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

_sqlite_name = os.environ.get("SQLITE_PATH") or str(BASE_DIR / "db.sqlite3")
if os.environ.get("DJANGO_DB_ENGINE", "sqlite").lower() in ("postgres", "postgresql"):
    # اختیاری (برای تست/آینده): فقط وقتی صراحتاً با env فعال شود. پیش‌فرض SQLite است.
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.environ.get("DB_NAME", "fitopia"),
            "USER": os.environ.get("DB_USER", "fitopia"),
            "PASSWORD": os.environ.get("DB_PASSWORD", ""),
            "HOST": os.environ.get("DB_HOST", "127.0.0.1"),
            "PORT": os.environ.get("DB_PORT", "5432"),
            "CONN_MAX_AGE": 60,
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": _sqlite_name,
            "OPTIONS": {"timeout": 30},
        }
    }

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "fa"
LANGUAGES = [("fa", "فارسی")]
LOCALE_PATHS = [BASE_DIR / "locale"]
TIME_ZONE = os.environ.get("DJANGO_TIME_ZONE", "Asia/Tehran")
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
_static_dir = BASE_DIR / "static"
STATICFILES_DIRS = [_static_dir] if _static_dir.is_dir() else []

if _HAS_WHITENOISE:
    STORAGES = {
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {
            "BACKEND": "whitenoise.storage.CompressedStaticFilesStorage",
        },
    }

# فایل‌های خصوصی با URL امضاشده تحویل می‌شوند (core/private_media.py).
# با Nginx: PRIVATE_MEDIA_USE_ACCEL=true و location internal برای /protected-media/.
PRIVATE_MEDIA_URL_TTL = int(os.environ.get("PRIVATE_MEDIA_URL_TTL", "3600"))
PRIVATE_MEDIA_USE_ACCEL = os.environ.get("PRIVATE_MEDIA_USE_ACCEL", "false").lower() in ("1", "true", "yes")
PRIVATE_MEDIA_ACCEL_PREFIX = os.environ.get("PRIVATE_MEDIA_ACCEL_PREFIX", "/protected-media/")

MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

DATA_UPLOAD_MAX_MEMORY_SIZE = 15 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 15 * 1024 * 1024

AUTH_USER_MODEL = "users.User"

# پنل ادمین فارسی پلتفرم
LOGIN_URL = "/panel/login/"
LOGIN_REDIRECT_URL = "/panel/"
LOGOUT_REDIRECT_URL = "/panel/login/"

SIMPLE_JWT = {
    # قابل تنظیم با env (پیش‌فرض‌ها بدون تغییر). با وجود endpoint refresh می‌توان access را
    # کوتاه کرد (مثلاً JWT_ACCESS_MINUTES=60) به‌شرط اینکه فرانت‌اند refresh را پیاده کرده باشد.
    # پیش‌فرض: access ده دقیقه، refresh سی‌وشش ساعت (JWT_ACCESS_MINUTES / JWT_REFRESH_HOURS در env قابل تغییر است)
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=int(os.environ.get("JWT_ACCESS_MINUTES", "10"))),
    "REFRESH_TOKEN_LIFETIME": timedelta(hours=int(os.environ.get("JWT_REFRESH_HOURS", "36"))),
    "ROTATE_REFRESH_TOKENS": False,
    "BLACKLIST_AFTER_ROTATION": True,
}

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "accounts.authentication.SessionJWTAuthentication",
    ),
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_THROTTLE_RATES": {
        "anon": "200/hour",
        "user": "2000/hour",
        # محافظت brute-force (ScopedRateThrottle)
        "auth_login": os.environ.get("THROTTLE_AUTH_LOGIN", "10/min"),
        "auth_register": os.environ.get("THROTTLE_AUTH_REGISTER", "20/hour"),
        "auth_password": os.environ.get("THROTTLE_AUTH_PASSWORD", "10/hour"),
        "auth_refresh": os.environ.get("THROTTLE_AUTH_REFRESH", "120/hour"),
        "review_create": os.environ.get("THROTTLE_REVIEW_CREATE", "20/day"),
        "payment_callback": os.environ.get("THROTTLE_PAYMENT_CALLBACK", "60/min"),
        "realtime_ticket": os.environ.get("THROTTLE_REALTIME_TICKET", "30/min"),
        "landing_request": os.environ.get("THROTTLE_LANDING_REQUEST", "10/hour"),
        "support_ticket": os.environ.get("THROTTLE_SUPPORT_TICKET", "10/day"),
        "otp_send": os.environ.get("THROTTLE_OTP_SEND", "20/hour"),
        "token_scan": os.environ.get("THROTTLE_TOKEN_SCAN", "120/min"),
    },
}

SPECTACULAR_SETTINGS = {
    "TITLE": "Fitopia API",
    "DESCRIPTION": "Fitness App Backend",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
}

# ── کد پیامکی (OTP) ──────────────────────────────────────
# کد ثابت فقط برای توسعه/تست: با DEBUG=true یا اجرای تست و فقط وقتی
# OTP_DEV_FIXED_CODE صراحتاً در env ست شده باشد. در production (DEBUG=false)
# وجود این متغیر باعث خطای راه‌اندازی می‌شود؛ هیچ پیش‌فرض ثابتی در کد نیست.
TESTING = "test" in sys.argv[:2]
# OTP_STORE: redis = کدها فقط در Redis با TTL (پیش‌فرض production)؛ db = جدول PhoneOTP (پیش‌فرض DEBUG/تست).
# اگر Redis در دسترس نباشد خودکار به db برمی‌گردد.
OTP_STORE = (os.environ.get("OTP_STORE") or ("db" if (DEBUG or TESTING) else "redis")).strip().lower()
OTP_DEV_CODE_ALLOWED = DEBUG or TESTING
OTP_DEV_FIXED_CODE = os.environ.get("OTP_DEV_FIXED_CODE", "").strip() or ("11111" if TESTING else "")
if OTP_DEV_FIXED_CODE and not OTP_DEV_CODE_ALLOWED:
    from django.core.exceptions import ImproperlyConfigured

    raise ImproperlyConfigured(
        "OTP_DEV_FIXED_CODE must not be set when DJANGO_DEBUG is false."
    )
# شماره‌های آزمایشی با کد ثابت (برای تست قبل از اتصال پیامک؛ حتی در production، فقط برای همین شماره‌ها).
# مثال: OTP_TEST_PHONES=09120000001,09120000002  و  OTP_TEST_CODE=11111
# حساب‌های ادمین/کارمند/باشگاه‌دار هرگز مشمول نمی‌شوند. فقط شماره‌های آزمایشی بگذارید.
OTP_TEST_CODE = os.environ.get("OTP_TEST_CODE", "").strip()
OTP_TEST_PHONES = tuple(p.strip() for p in os.environ.get("OTP_TEST_PHONES", "").split(",") if p.strip())
OTP_TTL_SECONDS = int(os.environ.get("OTP_TTL_SECONDS", "120"))
OTP_RESEND_SECONDS = int(os.environ.get("OTP_RESEND_SECONDS", "60"))
OTP_MAX_ATTEMPTS = int(os.environ.get("OTP_MAX_ATTEMPTS", "5"))
# ملی‌پیامک: فقط کافی است MELIPAYAMAK_API_KEY و MELIPAYAMAK_FROM (خط ارسال) در env ست شود؛
# در این حالت اگر SMS_BACKEND صریحاً ست نشده باشد، ملی‌پیامک انتخاب می‌شود.
MELIPAYAMAK_API_KEY = os.environ.get("MELIPAYAMAK_API_KEY", "").strip()
MELIPAYAMAK_FROM = os.environ.get("MELIPAYAMAK_FROM", "").strip()
SMS_TIMEOUT_SECONDS = float(os.environ.get("SMS_TIMEOUT_SECONDS", "8"))
# فراز اس‌ام‌اس / ایران‌پیامک (ارسال پترن OTP): با ست‌شدن FARAZSMS_API_KEY خودکار انتخاب می‌شود (اولویت بر ملی‌پیامک)
FARAZSMS_API_KEY = os.environ.get("FARAZSMS_API_KEY", "").strip()
FARAZSMS_PATTERN_CODE = os.environ.get("FARAZSMS_PATTERN_CODE", "").strip()
FARAZSMS_PATTERN_RESET = os.environ.get("FARAZSMS_PATTERN_RESET", "").strip()  # پترن فراموشی رمز (اختیاری)
FARAZSMS_PATTERN_VAR = os.environ.get("FARAZSMS_PATTERN_VAR", "code").strip() or "code"
FARAZSMS_LINE_NUMBER = os.environ.get("FARAZSMS_LINE_NUMBER", "").strip()
FARAZSMS_BASE_URL = os.environ.get("FARAZSMS_BASE_URL", "https://api.iranpayamak.com").strip()
FARAZSMS_PATTERN_PATH = os.environ.get("FARAZSMS_PATTERN_PATH", "/ws/v1/sms/pattern").strip()

SMS_BACKEND = os.environ.get("SMS_BACKEND") or (
    "accounts.sms.farazsms_backend" if FARAZSMS_API_KEY
    else "accounts.sms.melipayamak_backend" if MELIPAYAMAK_API_KEY else "accounts.sms.console_backend"
)

# درگاه پرداخت: خالی = غیرفعال (خرید پولی ⇒ 503). فقط نام providerِ ثبت‌شده در
# subscriptions/payments.py::PROVIDERS. هیچ درگاهی پیش‌فرض پیاده‌سازی نشده است.
PAYMENT_PROVIDER = os.environ.get("PAYMENT_PROVIDER", "").strip()
# PAYMENT_MODE: "test" = پرداخت آزمایشی کنترل‌شده توسط بک‌اند (بدون کسر وجه واقعی، تراکنش‌ها is_test=True)؛
# "production" = فقط درگاه واقعی (PAYMENT_PROVIDER)، هرگز به test برنمی‌گردد؛ خالی = رفتار قدیمی (فقط PAYMENT_PROVIDER).
# بازگشت از درگاه برای خرید پلن پنل مربی، مثلاً https://coach.fitopia-app.com/app/billing
COACH_PAYMENT_RESULT_URL = os.environ.get("COACH_PAYMENT_RESULT_URL", "https://coach.fitopia-app.com/app/billing").strip()
PAYMENT_MODE = os.environ.get("PAYMENT_MODE", "").strip().lower()
if PAYMENT_MODE not in ("", "test", "production"):
    raise RuntimeError("PAYMENT_MODE must be '', 'test' or 'production'")
PAYMENT_PENDING_TTL_MINUTES = int(os.environ.get("PAYMENT_PENDING_TTL_MINUTES", "30"))
PAYMENT_GATEWAY_TIMEOUT = float(os.environ.get("PAYMENT_GATEWAY_TIMEOUT", "10"))
# پس از بازگشت از درگاه، مرورگر به این آدرس (فرانت) با ?status=success|failed|pending|expired&payment_id= هدایت می‌شود (اختیاری)
PAYMENT_RESULT_REDIRECT_URL = os.environ.get("PAYMENT_RESULT_REDIRECT_URL", "").strip()
# ZarinPal (فقط اگر PAYMENT_PROVIDER=zarinpal): merchant id را فقط در env بگذارید
ZARINPAL_MERCHANT_ID = os.environ.get("ZARINPAL_MERCHANT_ID", "").strip()
# Vandar (فقط اگر PAYMENT_PROVIDER=vandar): کلید درگاه IPG را فقط در env بگذارید
VANDAR_API_KEY = os.environ.get("VANDAR_API_KEY", "").strip()
ZARINPAL_SANDBOX = os.environ.get("ZARINPAL_SANDBOX", "false").lower() in ("1", "true", "yes")

REDIS_URL = os.environ.get("REDIS_URL", "redis://127.0.0.1:6379/0")
REDIS_OPTIONAL = os.environ.get("REDIS_OPTIONAL", "true").lower() in (
    "1",
    "true",
    "yes",
)

USE_X_FORWARDED_HOST = True
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

if not DEBUG:
    SECURE_CONTENT_TYPE_NOSNIFF = True
    X_FRAME_OPTIONS = "DENY"
    SECURE_REFERRER_POLICY = "same-origin"
    if DJANGO_HTTPS:
        # HSTS فقط با مقدار صریح env فعال می‌شود (اشتباه در آن برگشت‌پذیر نیست)
        SECURE_HSTS_SECONDS = int(os.environ.get("SECURE_HSTS_SECONDS", "0") or 0)
        SECURE_HSTS_INCLUDE_SUBDOMAINS = SECURE_HSTS_SECONDS > 0
        SESSION_COOKIE_HTTPONLY = True
        SESSION_COOKIE_SECURE = True
        CSRF_COOKIE_SECURE = True
        SECURE_SSL_REDIRECT = os.environ.get("SECURE_SSL_REDIRECT", "false").lower() in (
            "1",
            "true",
            "yes",
        )

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "simple": {
            "format": "[{levelname}] {asctime} {name}: {message}",
            "style": "{",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "simple",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": os.environ.get("LOG_LEVEL", "INFO"),
    },
    "loggers": {
        "django.request": {
            "handlers": ["console"],
            "level": "WARNING",
            "propagate": False,
        },
    },
}


# ── Realtime (Django Channels) ────────────────────────────────
# redis: پیش‌فرض production (پردازهٔ gunicorn و daphne رویداد را از طریق Redis رد و بدل می‌کنند)
# memory: پیش‌فرض توسعه/تست (فقط درون یک پردازه)
# REALTIME_ENABLED: فقط وقتی daphne + Nginx /ws/ روی سرور آماده است true کنید. تا آن موقع ticket صادر نمی‌شود
# و کلاینت اصلاً به WebSocket وصل نمی‌شود (بدون خطای کنسول؛ polling جایگزین است).
REALTIME_ENABLED = os.environ.get("REALTIME_ENABLED", "true" if (DEBUG or TESTING) else "false").lower() in ("1", "true", "yes")
REALTIME_BACKEND = os.environ.get("REALTIME_BACKEND") or ("memory" if (DEBUG or TESTING) else "redis")
CHANNEL_REDIS_URL = os.environ.get("CHANNEL_REDIS_URL") or REDIS_URL
if REALTIME_BACKEND == "redis":
    CHANNEL_LAYERS = {
        "default": {
            "BACKEND": "channels_redis.core.RedisChannelLayer",
            "CONFIG": {"hosts": [CHANNEL_REDIS_URL], "capacity": 500, "expiry": 30},
        }
    }
else:
    CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
