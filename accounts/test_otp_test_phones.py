"""
OTP_TEST_PHONES: fixed test code ONLY for explicitly listed phone numbers (usable before a real SMS backend).
Everything else must keep failing closed (503) so a known code can never unlock arbitrary accounts.
"""
from django.core.cache import cache
from django.core.checks import run_checks
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from accounts.models import PhoneOTP
from users.models import User

PWD = "StrongPass123"
LISTED = "09120002222"
# production-like: the DEBUG-only fixed code is OFF and no real SMS backend exists
PROD_LIKE = dict(
    OTP_DEV_CODE_ALLOWED=False,
    OTP_DEV_FIXED_CODE="",
    OTP_TEST_CODE="11111",
    OTP_TEST_PHONES=(LISTED, "09120003333"),
)


def send(client, phone, purpose):
    return client.post("/api/accounts/otp/send/", {"phone_number": phone, "purpose": purpose}, format="json")


@override_settings(**PROD_LIKE)
class OTPTestPhonesTests(TestCase):
    def setUp(self):
        cache.clear()
        self.c = APIClient()

    def test_listed_phone_can_register_with_test_code(self):
        self.assertEqual(send(self.c, LISTED, "register").status_code, 200)
        r = self.c.post("/api/accounts/register/", {
            "phone_number": LISTED, "otp_code": "11111", "gender": "male", "full_name": "کاربر تست", "birth_date": "1995-05-05"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)

    def test_listed_phone_formats_are_normalised(self):
        self.assertEqual(send(self.c, "+989120002222", "register").status_code, 200)
        r = self.c.post("/api/accounts/register/", {
            "phone_number": "۰۹۱۲۰۰۰۲۲۲۲", "otp_code": "11111", "gender": "male", "full_name": "کاربر تست", "birth_date": "1995-05-05"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)

    def test_wrong_code_still_rejected(self):
        send(self.c, LISTED, "register")
        r = self.c.post("/api/accounts/register/", {
            "phone_number": LISTED, "otp_code": "22222", "gender": "male", "full_name": "کاربر تست", "birth_date": "1995-05-05"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("otp_code", r.json())

    def test_unlisted_phone_fails_closed_without_sms(self):
        r = send(self.c, "09125550000", "register")
        self.assertEqual(r.status_code, 503)
        # no usable OTP may be left behind
        self.assertFalse(PhoneOTP.objects.filter(phone_number="09125550000", consumed_at__isnull=True).exists())
        r = self.c.post("/api/accounts/register/", {
            "phone_number": "09125550000", "otp_code": "11111", "gender": "male", "full_name": "کاربر تست", "birth_date": "1995-05-05"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertFalse(User.objects.filter(phone_number="09125550000").exists())

    def test_existing_real_user_not_listed_cannot_be_taken_over(self):
        User.objects.create_user(phone_number="09126660000", password=PWD, gender="male")
        self.assertEqual(send(self.c, "09126660000", "login").status_code, 503)
        r = self.c.post("/api/accounts/login/otp/", {"phone_number": "09126660000", "otp_code": "11111"}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_privileged_accounts_never_get_the_test_code(self):
        for i, flags in enumerate(({"is_staff": True}, {"is_superuser": True}, {"is_staff_user": True})):
            phone = f"0912000{4000 + i}"
            User.objects.create_user(phone_number=phone, password=PWD, gender="male", **flags)
            with self.settings(OTP_TEST_PHONES=(phone,)):
                self.assertEqual(send(self.c, phone, "login").status_code, 503, flags)
                r = self.c.post("/api/accounts/login/otp/", {"phone_number": phone, "otp_code": "11111"}, format="json")
                self.assertEqual(r.status_code, 400, flags)

    def test_password_reset_for_unlisted_account_is_not_possible(self):
        User.objects.create_user(phone_number="09127770000", password=PWD, gender="male")
        send(self.c, "09127770000", "reset_password")
        r = self.c.post("/api/accounts/password/reset/", {
            "phone_number": "09127770000", "otp_code": "11111",
            "new_password": "BrandNewPass456", "confirm_password": "BrandNewPass456"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertTrue(User.objects.get(phone_number="09127770000").check_password(PWD))

    def test_disabled_without_code_or_without_phones(self):
        with self.settings(OTP_TEST_CODE=""):
            self.assertEqual(send(self.c, LISTED, "register").status_code, 503)
        PhoneOTP.objects.all().delete()  # avoid the resend cooldown (429) masking the second case
        cache.clear()
        with self.settings(OTP_TEST_PHONES=()):
            self.assertEqual(send(self.c, LISTED, "register").status_code, 503)

    def test_invalid_entries_in_env_list_are_ignored(self):
        with self.settings(OTP_TEST_PHONES=("not-a-phone", LISTED)):
            self.assertEqual(send(self.c, LISTED, "register").status_code, 200)

    def test_system_check_warns_when_active(self):
        with self.settings(DEBUG=False):
            ids = {m.id for m in run_checks()}
        self.assertIn("accounts.W004", ids)
        with self.settings(DEBUG=False, OTP_TEST_PHONES=()):
            self.assertNotIn("accounts.W004", {m.id for m in run_checks()})
