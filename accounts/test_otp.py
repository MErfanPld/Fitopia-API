from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from accounts.models import PhoneOTP
from accounts.otp import normalize_phone
from users.models import User

PWD = "StrongPass123"


class OTPFlowTests(TestCase):
    def setUp(self):
        cache.clear()
        self.c = APIClient()

    # ---------- phone normalisation ----------
    def test_normalize_phone(self):
        for raw in ("09123456789", "+989123456789", "9123456789", "۰۹۱۲۳۴۵۶۷۸۹", " 0912 345 6789"):
            self.assertEqual(normalize_phone(raw), "09123456789")

    def test_invalid_phone_rejected(self):
        r = self.c.post("/api/accounts/otp/send/",
                        {"phone_number": "123", "purpose": "register"}, format="json")
        self.assertEqual(r.status_code, 400)

    # ---------- register ----------
    def _send(self, phone, purpose):
        return self.c.post("/api/accounts/otp/send/",
                           {"phone_number": phone, "purpose": purpose}, format="json")

    def test_register_with_fixed_code_and_no_password(self):
        r = self._send("09120001111", "register")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["code_length"], 5)
        r = self.c.post("/api/accounts/register/", {
            "phone_number": "+989120001111", "otp_code": "11111",
            "gender": "female", "full_name": "N", "birth_date": "1995-05-05"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        u = User.objects.get(phone_number="09120001111")
        self.assertFalse(u.has_usable_password())
        # کد یک‌بارمصرف است
        r2 = self.c.post("/api/accounts/register/", {
            "phone_number": "09120001111", "otp_code": "11111", "gender": "male", "full_name": "کاربر تست", "birth_date": "1995-05-05"},
            format="json")
        self.assertEqual(r2.status_code, 400)

    def test_register_wrong_code_and_missing_send(self):
        r = self.c.post("/api/accounts/register/", {
            "phone_number": "09120002222", "otp_code": "11111", "gender": "male", "full_name": "کاربر تست", "birth_date": "1995-05-05"},
            format="json")
        self.assertEqual(r.status_code, 400)  # بدون ارسال کد
        self._send("09120002222", "register")
        r = self.c.post("/api/accounts/register/", {
            "phone_number": "09120002222", "otp_code": "22222", "gender": "male", "full_name": "کاربر تست", "birth_date": "1995-05-05"},
            format="json")
        self.assertEqual(r.status_code, 400)
        self.assertFalse(User.objects.filter(phone_number="09120002222").exists())

    def test_register_requires_valid_otp_format(self):
        self._send("09120003333", "register")
        r = self.c.post("/api/accounts/register/", {
            "phone_number": "09120003333", "otp_code": "1111", "gender": "male", "full_name": "کاربر تست", "birth_date": "1995-05-05"},
            format="json")
        self.assertEqual(r.status_code, 400)

    def test_register_send_existing_phone_rejected(self):
        User.objects.create_user(phone_number="09120004444", password=PWD, gender="male")
        self.assertEqual(self._send("09120004444", "register").status_code, 400)

    def test_resend_cooldown(self):
        self.assertEqual(self._send("09120005555", "register").status_code, 200)
        self.assertEqual(self._send("09120005555", "register").status_code, 429)

    @override_settings(OTP_DEV_FIXED_CODE="")
    def test_random_code_mode_and_attempt_lockout(self):
        self._send("09120006666", "register")
        self.assertEqual(PhoneOTP.objects.filter(phone_number="09120006666").count(), 1)
        for _ in range(5):
            r = self.c.post("/api/accounts/register/", {
                "phone_number": "09120006666", "otp_code": "00000", "gender": "male", "full_name": "کاربر تست", "birth_date": "1995-05-05"},
                format="json")
            self.assertEqual(r.status_code, 400)
        # پس از ۵ تلاش اشتباه حتی کد درست هم پذیرفته نمی‌شود
        from accounts import otp as o
        otp = PhoneOTP.objects.get(phone_number="09120006666")
        self.assertEqual(otp.attempts, 5)
        real = "12345"
        otp.code_hash = o._hash("09120006666", "register", real)
        otp.save()
        r = self.c.post("/api/accounts/register/", {
            "phone_number": "09120006666", "otp_code": real, "gender": "male", "full_name": "کاربر تست", "birth_date": "1995-05-05"},
            format="json")
        self.assertEqual(r.status_code, 400)

    def test_expired_code_rejected(self):
        self._send("09120007777", "register")
        PhoneOTP.objects.update(expires_at=timezone.now() - timezone.timedelta(seconds=1))
        r = self.c.post("/api/accounts/register/", {
            "phone_number": "09120007777", "otp_code": "11111", "gender": "male", "full_name": "کاربر تست", "birth_date": "1995-05-05"},
            format="json")
        self.assertEqual(r.status_code, 400)

    def test_otp_purposes_are_isolated(self):
        User.objects.create_user(phone_number="09120008888", password=PWD, gender="male")
        self._send("09120008888", "login")
        r = self.c.post("/api/accounts/password/reset/", {
            "phone_number": "09120008888", "otp_code": "11111",
            "new_password": "NewStrong#12345", "confirm_password": "NewStrong#12345"},
            format="json")
        self.assertEqual(r.status_code, 400)

    # ---------- login ----------
    def test_login_with_otp(self):
        User.objects.create_user(phone_number="09120009999", password=PWD, gender="male")
        self.assertEqual(self._send("09120009999", "login").status_code, 200)
        r = self.c.post("/api/accounts/login/otp/", {
            "phone_number": "09120009999", "otp_code": "11111", "remember_me": True},
            format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertIn("access", r.data["tokens"])
        # قرارداد جدید: access ده دقیقه و refresh سی‌وشش ساعت، حتی با remember_me
        self.assertEqual(r.data["tokens"]["access_expires_in"], 600)
        self.assertEqual(r.data["tokens"]["refresh_expires_in"], 36 * 3600)

    def test_login_otp_unknown_phone_is_generic(self):
        r = self._send("09121110000", "login")
        self.assertEqual(r.status_code, 200)  # بدون افشای وجود حساب
        self.assertFalse(PhoneOTP.objects.filter(phone_number="09121110000").exists())
        r = self.c.post("/api/accounts/login/otp/", {
            "phone_number": "09121110000", "otp_code": "11111"}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_inactive_user_gets_no_code_and_cannot_login(self):
        User.objects.create_user(phone_number="09121110001", password=PWD,
                                 gender="male", is_active=False)
        self._send("09121110001", "login")
        self.assertFalse(PhoneOTP.objects.filter(phone_number="09121110001").exists())

    def test_password_login_still_works(self):
        User.objects.create_user(phone_number="09121110002", password=PWD, gender="male")
        r = self.c.post("/api/accounts/login/",
                        {"username": "09121110002", "password": PWD}, format="json")
        self.assertEqual(r.status_code, 200)

    def test_otp_send_is_rate_limited(self):
        for i in range(20):
            self._send(f"0912222{i:04d}", "login")
        self.assertEqual(self._send("09122229999", "login").status_code, 429)

    # ---------- forgot / reset password ----------
    def test_forgot_and_reset_password(self):
        user = User.objects.create_user(
            phone_number="09123330000", password=PWD, gender="male")
        old = self.c.post("/api/accounts/login/",
                          {"username": "09123330000", "password": PWD}, format="json")
        old_refresh = old.data["tokens"]["refresh"]
        r = self.c.post("/api/accounts/password/forgot/",
                        {"phone_number": "09123330000"}, format="json")
        self.assertEqual(r.status_code, 200)
        r = self.c.post("/api/accounts/password/reset/", {
            "phone_number": "09123330000", "otp_code": "11111",
            "new_password": "NewStrong#12345", "confirm_password": "NewStrong#12345"},
            format="json")
        self.assertEqual(r.status_code, 200, r.data)
        user.refresh_from_db()
        self.assertTrue(user.check_password("NewStrong#12345"))
        # refresh قبلی باطل شده
        r = self.c.post("/api/accounts/logout/", {"refresh": old_refresh}, format="json")
        self.assertIn(r.status_code, (400, 401))
        # کد دوباره قابل استفاده نیست
        r = self.c.post("/api/accounts/password/reset/", {
            "phone_number": "09123330000", "otp_code": "11111",
            "new_password": "Another#12345", "confirm_password": "Another#12345"},
            format="json")
        self.assertEqual(r.status_code, 400)

    def test_reset_rejects_weak_or_mismatched_password(self):
        User.objects.create_user(phone_number="09123330001", password=PWD, gender="male")
        self.c.post("/api/accounts/password/forgot/",
                    {"phone_number": "09123330001"}, format="json")
        r = self.c.post("/api/accounts/password/reset/", {
            "phone_number": "09123330001", "otp_code": "11111",
            "new_password": "12345678", "confirm_password": "12345678"}, format="json")
        self.assertEqual(r.status_code, 400)
        r = self.c.post("/api/accounts/password/reset/", {
            "phone_number": "09123330001", "otp_code": "11111",
            "new_password": "NewStrong#12345", "confirm_password": "x"}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_forgot_unknown_phone_is_generic(self):
        r = self.c.post("/api/accounts/password/forgot/",
                        {"phone_number": "09124440000"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(PhoneOTP.objects.count(), 0)

    def test_user_without_password_can_set_one_via_reset(self):
        self._send("09125550000", "register")
        self.c.post("/api/accounts/register/", {
            "phone_number": "09125550000", "otp_code": "11111", "gender": "male", "full_name": "کاربر تست", "birth_date": "1995-05-05"},
            format="json")
        cache.clear()
        PhoneOTP.objects.all().delete()
        self.c.post("/api/accounts/password/forgot/",
                    {"phone_number": "09125550000"}, format="json")
        r = self.c.post("/api/accounts/password/reset/", {
            "phone_number": "09125550000", "otp_code": "11111",
            "new_password": "NewStrong#12345", "confirm_password": "NewStrong#12345"},
            format="json")
        self.assertEqual(r.status_code, 200, r.data)
        r = self.c.post("/api/accounts/login/", {
            "username": "09125550000", "password": "NewStrong#12345"}, format="json")
        self.assertEqual(r.status_code, 200)


class OTPProductionSafetyTests(TestCase):
    def setUp(self):
        cache.clear()
        self.c = APIClient()

    def test_fixed_code_ignored_when_dev_codes_not_allowed(self):
        from unittest import mock
        with override_settings(OTP_DEV_CODE_ALLOWED=False, OTP_DEV_FIXED_CODE="11111",
                               SMS_BACKEND="accounts.sms.console_backend"):
            r = self.c.post("/api/accounts/otp/send/", {"phone_number": "09150000001", "purpose": "register"}, format="json")
            self.assertEqual(r.status_code, 503)  # پیامک واقعی نیست؛ تحویل ساختگی گزارش نمی‌شود
            self.assertFalse(PhoneOTP.objects.filter(phone_number="09150000001", consumed_at__isnull=True).exists())
            r = self.c.post("/api/accounts/register/", {
                "phone_number": "09150000001", "otp_code": "11111", "gender": "male", "full_name": "کاربر تست", "birth_date": "1995-05-05"}, format="json")
            self.assertEqual(r.status_code, 400)
            self.assertFalse(User.objects.filter(phone_number="09150000001").exists())

    def test_real_sender_receives_random_code_that_verifies(self):
        sent = {}
        def fake_sender(phone, message):
            sent["msg"] = message
        import accounts.sms as sms
        sms.test_sender = fake_sender
        with override_settings(OTP_DEV_CODE_ALLOWED=False, OTP_DEV_FIXED_CODE="11111",
                               SMS_BACKEND="accounts.sms.test_sender"):
            try:
                r = self.c.post("/api/accounts/otp/send/", {"phone_number": "09150000002", "purpose": "register"}, format="json")
                self.assertEqual(r.status_code, 200)
                self.assertNotIn("code", r.content.decode().lower().replace("code_length", ""))
                code = "".join(ch for ch in sent["msg"] if ch.isdigit())
                self.assertEqual(len(code), 5)
                self.assertNotEqual(code, "11111")
                r = self.c.post("/api/accounts/register/", {
                    "phone_number": "09150000002", "otp_code": code, "gender": "male", "full_name": "کاربر تست", "birth_date": "1995-05-05"}, format="json")
                self.assertEqual(r.status_code, 201, r.data)
            finally:
                del sms.test_sender

    def test_send_response_and_db_do_not_expose_code(self):
        r = self.c.post("/api/accounts/otp/send/", {"phone_number": "09150000003", "purpose": "register"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("11111", r.content.decode())
        otp = PhoneOTP.objects.get(phone_number="09150000003")
        self.assertNotIn("11111", otp.code_hash)
        self.assertEqual(len(otp.code_hash), 64)

    def test_startup_fails_if_fixed_code_set_in_production(self):
        import os, subprocess, sys
        env = {**os.environ, "DJANGO_DEBUG": "false", "DJANGO_SECRET_KEY": "x" * 50, "OTP_DEV_FIXED_CODE": "11111"}
        r = subprocess.run([sys.executable, "-c", "import django,os;os.environ['DJANGO_SETTINGS_MODULE']='config.settings';django.setup()"],
                           env=env, capture_output=True, text=True, cwd=str(__import__("django.conf").conf.settings.BASE_DIR))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("OTP_DEV_FIXED_CODE", r.stderr)

    def test_dev_fixed_code_requires_explicit_env_in_debug(self):
        import os, subprocess, sys
        env = {k: v for k, v in os.environ.items() if k != "OTP_DEV_FIXED_CODE"}
        env.update({"DJANGO_DEBUG": "true"})
        r = subprocess.run([sys.executable, "-c",
            "import django,os;os.environ['DJANGO_SETTINGS_MODULE']='config.settings';django.setup();"
            "from django.conf import settings;print(repr(settings.OTP_DEV_FIXED_CODE))"],
            env=env, capture_output=True, text=True, cwd=str(__import__("django.conf").conf.settings.BASE_DIR))
        self.assertEqual(r.stdout.strip(), "''")
