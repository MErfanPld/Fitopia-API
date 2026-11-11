"""OTP در Redis (با redis-server واقعی محلی؛ اگر نصب نباشد skip می‌شود)."""
import shutil
import subprocess
import time
import unittest
from unittest import mock

from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from rest_framework.exceptions import Throttled, ValidationError

from accounts import otp, otp_store
from accounts.models import PhoneOTP

PORT = 6397
URL = f"redis://127.0.0.1:{PORT}/3"
BASE = dict(OTP_STORE="redis", REDIS_URL=URL, OTP_DEV_CODE_ALLOWED=False, OTP_DEV_FIXED_CODE="",
            OTP_TEST_PHONES=(), OTP_TEST_CODE="", SMS_BACKEND="accounts.test_otp_redis.capture_backend")
SENT = []


def capture_backend(phone, message, code=None, purpose=None):
    SENT.append((phone, code, purpose))


def failing_backend(phone, message, code=None, purpose=None):
    raise RuntimeError("gateway down")


@unittest.skipUnless(shutil.which("redis-server"), "redis-server not installed")
@override_settings(**BASE)
class RedisOtpTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.proc = subprocess.Popen(["redis-server", "--port", str(PORT), "--save", "", "--appendonly", "no"],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        import redis
        cls.r = redis.Redis.from_url(URL, decode_responses=True)
        for _ in range(50):
            try:
                cls.r.ping(); break
            except Exception:
                time.sleep(0.1)

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate(); cls.proc.wait(timeout=5)
        super().tearDownClass()

    def setUp(self):
        cache.clear(); SENT.clear(); self.r.flushdb()
        otp_store._client = None; otp_store._down_until = 0.0

    def tearDown(self):
        otp_store._client = None; otp_store._down_until = 0.0

    def test_issue_stores_only_in_redis_with_ttl_and_hash(self):
        otp.issue_otp("09121110001", "login")
        phone, code, purpose = SENT[0]
        self.assertRegex(code, r"^\d{5}$")
        self.assertEqual(PhoneOTP.objects.count(), 0, "no DB write")
        key = "fitopia:otp:login:09121110001"
        self.assertNotIn(code, str(self.r.hgetall(key)), "raw code never stored")
        self.assertTrue(0 < self.r.ttl(key) <= 120)
        self.assertTrue(0 < self.r.ttl("fitopia:otp:cd:login:09121110001") <= 60)

    def test_verify_once_then_replay_fails(self):
        otp.issue_otp("09121110002", "login")
        code = SENT[0][1]
        otp.verify_otp("09121110002", "login", code)
        with self.assertRaises(ValidationError):
            otp.verify_otp("09121110002", "login", code)

    def test_wrong_purpose_or_phone_fails(self):
        otp.issue_otp("09121110003", "login")
        code = SENT[0][1]
        with self.assertRaises(ValidationError):
            otp.verify_otp("09121110003", "register", code)
        with self.assertRaises(ValidationError):
            otp.verify_otp("09121119999", "login", code)
        otp.verify_otp("09121110003", "login", code)

    def test_locked_after_max_attempts_even_with_right_code(self):
        otp.issue_otp("09121110004", "login")
        code = SENT[0][1]
        wrong = "00000" if code != "00000" else "11111"
        for _ in range(5):
            with self.assertRaises(ValidationError):
                otp.verify_otp("09121110004", "login", wrong)
        with self.assertRaises(ValidationError):
            otp.verify_otp("09121110004", "login", code)

    def test_resend_cooldown_and_new_code_invalidates_old(self):
        otp.issue_otp("09121110005", "login")
        with self.assertRaises(Throttled):
            otp.issue_otp("09121110005", "login")
        old = SENT[0][1]
        self.r.delete("fitopia:otp:cd:login:09121110005")
        with mock.patch("accounts.otp._new_code", return_value="99999" if old != "99999" else "88888"):
            otp.issue_otp("09121110005", "login")
        with self.assertRaises(ValidationError):
            otp.verify_otp("09121110005", "login", old)

    def test_expired_code_rejected(self):
        otp.issue_otp("09121110006", "login")
        self.r.delete("fitopia:otp:login:09121110006")  # TTL elapsed
        with self.assertRaises(ValidationError):
            otp.verify_otp("09121110006", "login", SENT[0][1])

    @override_settings(SMS_BACKEND="accounts.test_otp_redis.failing_backend")
    def test_sms_failure_discards_code_and_cooldown(self):
        with self.assertRaises(otp.ServiceUnavailable), self.assertLogs("accounts.otp", "ERROR"):
            otp.issue_otp("09121110007", "login")
        self.assertEqual(self.r.keys("fitopia:otp:*"), [])

    @override_settings(REDIS_URL="redis://127.0.0.1:1/0")
    def test_redis_down_falls_back_to_database(self):
        with self.assertLogs("accounts.otp_store", "WARNING"):
            otp.issue_otp("09121110008", "login")
        self.assertEqual(PhoneOTP.objects.filter(phone_number="09121110008").count(), 1)
        otp.verify_otp("09121110008", "login", SENT[0][1])

    def test_db_issued_code_still_verifies_when_redis_is_back(self):
        with override_settings(REDIS_URL="redis://127.0.0.1:1/0"), self.assertLogs("accounts.otp_store", "WARNING"):
            otp.issue_otp("09121110009", "login")
        otp_store._client = None; otp_store._down_until = 0.0
        otp.verify_otp("09121110009", "login", SENT[0][1])

    def test_purge_command(self):
        otp.issue_otp("09121110010", "login")
        from django.utils import timezone
        PhoneOTP.objects.create(phone_number="09120000000", purpose="login", code_hash="x", expires_at=timezone.now() - timezone.timedelta(minutes=5))
        live = PhoneOTP.objects.create(phone_number="09120000001", purpose="login", code_hash="y", expires_at=timezone.now() + timezone.timedelta(minutes=2))
        call_command("purge_otps", stdout=mock.MagicMock())
        self.assertEqual(self.r.keys("fitopia:otp:*"), [])
        self.assertEqual(list(PhoneOTP.objects.values_list("pk", flat=True)), [live.pk], "valid DB code kept")
