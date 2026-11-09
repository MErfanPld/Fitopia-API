from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from users.models import User

PWD = "StrongPass123"


class FullNameRequiredTests(TestCase):
    def setUp(self):
        cache.clear()
        self.c = APIClient()

    def _register(self, phone, **extra):
        self.c.post("/api/accounts/otp/send/", {"phone_number": phone, "purpose": "register"}, format="json")
        body = {"phone_number": phone, "otp_code": "11111", "gender": "male", "birth_date": "1995-05-05", **extra}
        return self.c.post("/api/accounts/register/", body, format="json")

    def test_valid_full_name_is_saved_trimmed_and_normalised(self):
        r = self._register("09190000001", full_name="  علی   رضایی \n")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(User.objects.get(phone_number="09190000001").full_name, "علی رضایی")
        self.assertEqual(r.data["user"]["full_name"], "علی رضایی")

    def test_missing_full_name_rejected_with_clear_error(self):
        r = self._register("09190000002")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(list(r.data["full_name"]), ["نام و نام خانوادگی الزامی است."])
        self.assertFalse(User.objects.filter(phone_number="09190000002").exists())

    def test_empty_and_whitespace_only_rejected(self):
        for i, v in enumerate(("", "   ", "\n\t ")):
            r = self._register(f"0919000001{i}", full_name=v)
            self.assertEqual(r.status_code, 400, repr(v))
            self.assertIn("full_name", r.data, repr(v))
            self.assertFalse(User.objects.filter(phone_number=f"0919000001{i}").exists())

    def test_null_and_wrong_types_rejected(self):
        for i, v in enumerate((None, ["a"], {"a": 1}, True)):
            cache.clear()
            r = self._register(f"0919000002{i}", full_name=v)
            self.assertEqual(r.status_code, 400, repr(v))
            self.assertIn("full_name", r.data, repr(v))

    def test_too_long_rejected(self):
        r = self._register("09190000030", full_name="ا" * 256)
        self.assertEqual(r.status_code, 400)
        self.assertIn("full_name", r.data)

    def test_otp_is_not_consumed_by_invalid_full_name(self):
        r = self._register("09190000040", full_name="")
        self.assertEqual(r.status_code, 400)
        r2 = self.c.post("/api/accounts/register/", {"phone_number": "09190000040", "otp_code": "11111",
                                                     "gender": "male", "full_name": "نام", "birth_date": "1995-05-05"}, format="json")
        self.assertEqual(r2.status_code, 201, r2.data)  # کد هنوز معتبر است

    def test_other_register_validations_unchanged(self):
        r = self._register("09190000050", full_name="نام", gender="other")
        self.assertEqual(r.status_code, 400)
        self.assertIn("gender", r.data)


class ProfileFullNameRegressionTests(TestCase):
    def setUp(self):
        self.c = APIClient()
        self.legacy = User.objects.create_user(phone_number="09190001001", password=PWD, gender="male")  # بدون نام (قدیمی)
        self.c.force_authenticate(self.legacy)

    def test_legacy_user_without_name_can_still_login_and_patch_other_fields(self):
        r = APIClient().post("/api/accounts/login/", {"username": "09190001001", "password": PWD}, format="json")
        self.assertEqual(r.status_code, 200)
        r = self.c.patch("/api/accounts/profile/", {"gender": "male", "birth_date": "1990-01-02"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(self.c.get("/api/accounts/profile/").data["birth_date"], "1990-01-02")

    def test_profile_name_update_and_blank_rejected(self):
        r = self.c.patch("/api/accounts/profile/", {"gender": "male", "full_name": "  نام جدید "}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.legacy.refresh_from_db()
        self.assertEqual(self.legacy.full_name, "نام جدید")
        for bad in ("", "   "):
            r = self.c.patch("/api/accounts/profile/", {"gender": "male", "full_name": bad}, format="json")
            self.assertEqual(r.status_code, 400, repr(bad))
        self.legacy.refresh_from_db()
        self.assertEqual(self.legacy.full_name, "نام جدید")
