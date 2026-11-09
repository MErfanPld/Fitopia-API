import io
import json
import urllib.error
from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from accounts import sms
from accounts.models import PhoneOTP
from users.models import User

KEY = "SECRETKEY123"


class _Resp:
    def __init__(self, body, status=200):
        self._b, self.status = json.dumps(body).encode(), status
    def read(self): return self._b
    def __enter__(self): return self
    def __exit__(self, *a): return False


PROD = dict(OTP_DEV_CODE_ALLOWED=False, OTP_DEV_FIXED_CODE="", OTP_TEST_PHONES=(), OTP_TEST_CODE="",
            SMS_BACKEND="accounts.sms.melipayamak_backend",
            MELIPAYAMAK_API_KEY=KEY, MELIPAYAMAK_FROM="50001234")


@override_settings(**PROD)
class MelipayamakBackendTests(TestCase):
    def setUp(self):
        cache.clear(); self.c = APIClient()

    def _send(self):
        return self.c.post("/api/accounts/otp/send/", {"phone_number": "09121234567", "purpose": "register"}, format="json")

    def test_request_shape_and_success_flow(self):
        captured = {}
        def fake_open(req, timeout=None):
            captured.update(url=req.full_url, body=json.loads(req.data), method=req.get_method(), timeout=timeout)
            return _Resp({"recId": 987654, "status": "ارسال موفق بود"})
        with mock.patch("urllib.request.urlopen", fake_open):
            r = self._send()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(captured["url"], f"https://console.melipayamak.com/api/send/simple/{KEY}")
        self.assertEqual(captured["method"], "POST")
        b = captured["body"]
        self.assertEqual((b["from"], b["to"]), ("50001234", "09121234567"))
        code = "".join(ch for ch in b["text"] if ch.isdigit())
        self.assertEqual(len(code), 5)
        # کد ارسالی با ثبت‌نام تایید می‌شود و در پاسخ API نیامده
        self.assertNotIn(code, r.content.decode())
        r2 = self.c.post("/api/accounts/register/", {"phone_number": "09121234567", "otp_code": code, "gender": "male", "full_name": "کاربر تست", "birth_date": "1995-05-05"}, format="json")
        self.assertEqual(r2.status_code, 201, r2.data)

    def test_gateway_rejection_is_503_and_code_invalidated(self):
        with mock.patch("urllib.request.urlopen", lambda req, timeout=None: _Resp({"recId": 0, "status": "خطا"})):
            r = self._send()
        self.assertEqual(r.status_code, 503)
        self.assertFalse(PhoneOTP.objects.filter(consumed_at__isnull=True).exists())

    def test_http_error_and_network_error_are_503_without_leaking_key(self):
        def http_err(req, timeout=None):
            raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, io.BytesIO(b""))
        def net_err(req, timeout=None):
            raise urllib.error.URLError(f"connect failed {req.full_url}")
        for fn in (http_err, net_err):
            cache.clear()
            with mock.patch("urllib.request.urlopen", fn):
                with self.assertLogs("accounts.sms", "ERROR") as lg:
                    r = self._send()
            self.assertEqual(r.status_code, 503)
            self.assertNotIn(KEY, " ".join(lg.output))
            self.assertNotIn(KEY, r.content.decode())

    def test_logs_never_contain_code_or_full_phone(self):
        with mock.patch("urllib.request.urlopen", lambda req, timeout=None: _Resp({"recId": 5, "status": "ok"})):
            with self.assertLogs("accounts.sms", "INFO") as lg:
                self._send()
        joined = " ".join(lg.output)
        self.assertNotIn("09121234567", joined)
        self.assertNotIn(KEY, joined)

    @override_settings(MELIPAYAMAK_FROM="")
    def test_missing_sender_number_is_503_not_fake_success(self):
        with mock.patch("urllib.request.urlopen") as m:
            r = self._send()
        self.assertEqual(r.status_code, 503)
        m.assert_not_called()

    @override_settings(MELIPAYAMAK_API_KEY="")
    def test_missing_api_key_is_503(self):
        self.assertEqual(self._send().status_code, 503)

    def test_registered_phone_does_not_trigger_sms_for_register(self):
        User.objects.create_user(phone_number="09121234567", password="StrongPass123", gender="male")
        with mock.patch("urllib.request.urlopen") as m:
            r = self._send()
        self.assertEqual(r.status_code, 400)
        m.assert_not_called()


class BackendAutoSelectTests(TestCase):
    def test_settings_pick_melipayamak_when_key_present(self):
        import os, subprocess, sys
        from django.conf import settings
        env = {k: v for k, v in os.environ.items() if k != "SMS_BACKEND"}
        env.update({"MELIPAYAMAK_API_KEY": "abc", "DJANGO_DEBUG": "false", "DJANGO_SECRET_KEY": "x" * 50})
        r = subprocess.run([sys.executable, "-c",
            "import django,os;os.environ['DJANGO_SETTINGS_MODULE']='config.settings';django.setup();"
            "from django.conf import settings;print(settings.SMS_BACKEND)"],
            env=env, capture_output=True, text=True, cwd=str(settings.BASE_DIR))
        self.assertEqual(r.stdout.strip(), "accounts.sms.melipayamak_backend", r.stderr)


class SmsCheckCommandTests(TestCase):
    @override_settings(SMS_BACKEND="accounts.sms.console_backend", DEBUG=False, MELIPAYAMAK_API_KEY="")
    def test_reports_unconfigured_with_nonzero_exit(self):
        from django.core.management import call_command, CommandError
        from io import StringIO
        with self.assertRaises(CommandError):
            call_command("sms_check", stdout=StringIO())

    @override_settings(**PROD)
    def test_configured_status_never_prints_key(self):
        from django.core.management import call_command
        from io import StringIO
        out = StringIO()
        call_command("sms_check", stdout=out)
        self.assertIn("MELIPAYAMAK_API_KEY   = set", out.getvalue())
        self.assertNotIn(KEY, out.getvalue())
