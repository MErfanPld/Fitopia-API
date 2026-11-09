from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from users.models import User


class BirthDateRequiredTests(TestCase):
    def setUp(self):
        cache.clear(); self.c = APIClient()

    def _reg(self, phone, **kw):
        self.c.post("/api/accounts/otp/send/", {"phone_number": phone, "purpose": "register"}, format="json")
        body = {"phone_number": phone, "otp_code": "11111", "gender": "male", "full_name": "علی رضایی", **kw}
        return self.c.post("/api/accounts/register/", body, format="json")

    def test_required(self):
        r = self._reg("09250000001")
        self.assertEqual(r.status_code, 400); self.assertIn("birth_date", r.data)

    def test_future_and_malformed_rejected(self):
        for i, v in enumerate(["2999-01-01", "1375/05/10", "abc", "1800-01-01", ""]):
            r = self._reg(f"0925000001{i}", birth_date=v)
            self.assertEqual(r.status_code, 400, v); self.assertIn("birth_date", r.data, v)

    def test_valid_saved_and_profile_complete(self):
        r = self._reg("09250000020", birth_date="1996-07-31")
        self.assertEqual(r.status_code, 201)
        u = User.objects.get(phone_number="09250000020")
        self.assertEqual(str(u.birth_date), "1996-07-31")
        self.c.force_authenticate(u)
        p = self.c.get("/api/accounts/profile/").data
        self.assertTrue(p["profile_complete"])

    def test_legacy_profile_without_birth_date_is_incomplete(self):
        u = User.objects.create_user(phone_number="09250000030", password="StrongPass123", gender="male", full_name="x")
        self.c.force_authenticate(u)
        self.assertFalse(self.c.get("/api/accounts/profile/").data["profile_complete"])
