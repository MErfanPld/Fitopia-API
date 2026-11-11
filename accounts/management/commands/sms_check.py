"""
عیب‌یابی ارسال پیامک روی سرور (بدون چاپ کلید/کد):
  python manage.py sms_check            # فقط وضعیت پیکربندی
  python manage.py sms_check 09123456789  # یک پیامک تست واقعی هم می‌فرستد
"""
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from accounts.otp import normalize_phone
from accounts.sms import SMSNotConfigured, send_sms


class Command(BaseCommand):
    help = "Check SMS configuration and optionally send a test message."

    def add_arguments(self, parser):
        parser.add_argument("phone", nargs="?")
        parser.add_argument("--reset", action="store_true", help="send with the password-reset pattern")

    def handle(self, *args, **opts):
        w = self.stdout.write
        w(f".env file             = {'found' if (settings.BASE_DIR / '.env').is_file() else 'not found'} ({settings.BASE_DIR})")
        w(f"DEBUG                 = {settings.DEBUG}" + ("   <-- INSECURE, set DJANGO_DEBUG=false" if settings.DEBUG else ""))
        w(f"SMS_BACKEND           = {settings.SMS_BACKEND}")
        w(f"MELIPAYAMAK_API_KEY   = {'set' if settings.MELIPAYAMAK_API_KEY else 'NOT SET'}")
        w(f"MELIPAYAMAK_FROM      = {'set' if settings.MELIPAYAMAK_FROM else 'NOT SET'}")
        w(f"FARAZSMS_API_KEY      = {'set' if settings.FARAZSMS_API_KEY else 'NOT SET'}")
        w(f"FARAZSMS_PATTERN_CODE = {'set' if settings.FARAZSMS_PATTERN_CODE else 'NOT SET'}")
        w(f"FARAZSMS_PATTERN_RESET= {'set' if settings.FARAZSMS_PATTERN_RESET else 'not set (uses FARAZSMS_PATTERN_CODE)'}")
        w(f"FARAZSMS_LINE_NUMBER  = {'set' if settings.FARAZSMS_LINE_NUMBER else 'NOT SET'}")
        w(f"FARAZSMS_PATTERN_VAR  = {settings.FARAZSMS_PATTERN_VAR}")
        w(f"OTP_TEST_PHONES       = {len(settings.OTP_TEST_PHONES)} number(s)")
        if settings.SMS_BACKEND.endswith("console_backend") and not settings.DEBUG:
            raise CommandError("Console backend is active: MELIPAYAMAK_API_KEY is not visible to this process "
                               "(env not loaded / service not restarted?).")
        if not opts["phone"]:
            return
        phone = normalize_phone(opts["phone"])
        try:
            send_sms(phone, "تست پیامک فیتوپیا", code="12345", purpose="reset_password" if opts.get("reset") else None)
        except SMSNotConfigured as exc:
            raise CommandError(f"Not configured: {exc}")
        except Exception as exc:  # noqa: BLE001
            raise CommandError(f"Send FAILED ({type(exc).__name__}: {exc}) — see log lines starting with 'Melipayamak' / 'FarazSMS'.")
        if settings.SMS_BACKEND.endswith("console_backend"):
            self.stdout.write(self.style.WARNING(
                "NOTHING WAS SENT: console backend only suppresses messages (dev). "
                "Set MELIPAYAMAK_API_KEY and MELIPAYAMAK_FROM in the service environment or .env."))
            return
        self.stdout.write(self.style.SUCCESS("Gateway accepted the message."))
