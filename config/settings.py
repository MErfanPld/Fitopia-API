"""
Django settings for Fitopia API — production Docker ready.
"""
import os
from pathlib import Path
from datetime import timedelta

BASE_DIR = Path(__file__).resolve().parent.parent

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
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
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
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

_sqlite_name = os.environ.get("SQLITE_PATH") or str(BASE_DIR / "db.sqlite3")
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
    "ACCESS_TOKEN_LIFETIME": timedelta(days=1),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
    "ROTATE_REFRESH_TOKENS": False,
    "BLACKLIST_AFTER_ROTATION": True,
}

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ),
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_THROTTLE_RATES": {
        "anon": "200/hour",
        "user": "2000/hour",
        # محافظت brute-force (ScopedRateThrottle)
        "auth_login": os.environ.get("THROTTLE_AUTH_LOGIN", "10/min"),
        "auth_register": os.environ.get("THROTTLE_AUTH_REGISTER", "20/hour"),
        "auth_password": os.environ.get("THROTTLE_AUTH_PASSWORD", "10/hour"),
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
# هشدار: تا اتصال به سرویس پیامک، کد ثابت ۵رقمی است (OTP_FIXED_CODE).
# با کد ثابت هر کس شماره را بداند می‌تواند وارد شود/رمز را ریست کند؛
# در production واقعی حتماً OTP_FIXED_CODE="" و SMS_BACKEND واقعی ست شود.
OTP_FIXED_CODE = os.environ.get("OTP_FIXED_CODE", "11111").strip()
OTP_TTL_SECONDS = int(os.environ.get("OTP_TTL_SECONDS", "120"))
OTP_RESEND_SECONDS = int(os.environ.get("OTP_RESEND_SECONDS", "60"))
OTP_MAX_ATTEMPTS = int(os.environ.get("OTP_MAX_ATTEMPTS", "5"))
SMS_BACKEND = os.environ.get("SMS_BACKEND", "accounts.sms.console_backend")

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
