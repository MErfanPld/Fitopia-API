"""
قراردادهای API احراز هویت/نشست و نشت داده‌های عمومی + باگ‌های منطقهٔ زمانی.
"""
from datetime import timedelta
from io import StringIO

from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

from gym.models import Gym, GymCoach
from subscriptions.models import Plan, UserDiscountProfile, UserSubscription
from users.models import User

PWD = "StrongPass123"


def mk(phone, **kw):
    return User.objects.create_user(phone_number=phone, password=PWD, gender="male", **kw)


class TokenLifecycleTests(TestCase):
    def setUp(self):
        cache.clear()
        self.c = APIClient()
        self.user = mk("09130001111", username="tl")

    def _login(self, **extra):
        r = self.c.post("/api/accounts/login/", {"username": "09130001111", "password": PWD, **extra}, format="json")
        self.assertEqual(r.status_code, 200)
        return r.data["tokens"]

    def test_login_response_schema(self):
        t = self._login()
        for k in ("access", "refresh", "remember_me", "access_lifetime_days", "refresh_lifetime_days"):
            self.assertIn(k, t)

    def test_protected_endpoint_requires_token(self):
        for method, url in (("get", "/api/accounts/profile/"), ("get", "/api/subscriptions/my/"),
                            ("post", "/api/tokens/request/"), ("get", "/api/tokens/my/")):
            self.assertEqual(getattr(self.c, method)(url).status_code, 401, url)

    def test_malformed_and_wrong_type_tokens(self):
        for h in ("Bearer garbage", "Bearer a.b.c", "Basic abc", "Bearer "):
            self.c.credentials(HTTP_AUTHORIZATION=h)
            self.assertEqual(self.c.get("/api/accounts/profile/").status_code, 401, h)
        # refresh به‌جای access پذیرفته نمی‌شود
        self.c.credentials(HTTP_AUTHORIZATION=f"Bearer {self._login()['refresh']}")
        self.assertEqual(self.c.get("/api/accounts/profile/").status_code, 401)

    def test_expired_access_token_rejected_with_code(self):
        tok = AccessToken.for_user(self.user)
        tok.set_exp(lifetime=-timedelta(seconds=5))
        self.c.credentials(HTTP_AUTHORIZATION=f"Bearer {tok}")
        r = self.c.get("/api/accounts/profile/")
        self.assertEqual(r.status_code, 401)
        self.assertEqual(r.data["code"], "token_not_valid")

    def test_refresh_issues_new_access(self):
        t = self._login()
        r = self.c.post("/api/accounts/token/refresh/", {"refresh": t["refresh"]}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.c.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['access']}")
        self.assertEqual(self.c.get("/api/accounts/profile/").status_code, 200)

    def test_refresh_invalid_inputs(self):
        for body in ({}, {"refresh": "xxx"}, {"refresh": ""}):
            r = self.c.post("/api/accounts/token/refresh/", body, format="json")
            self.assertIn(r.status_code, (400, 401), body)
        # access token نمی‌تواند refresh باشد
        r = self.c.post("/api/accounts/token/refresh/",
                        {"refresh": self._login()["access"]}, format="json")
        self.assertEqual(r.status_code, 401)

    def test_logout_blacklists_refresh(self):
        t = self._login()
        self.c.credentials(HTTP_AUTHORIZATION=f"Bearer {t['access']}")
        self.assertEqual(self.c.post("/api/accounts/logout/", {"refresh": t["refresh"]}, format="json").status_code, 200)
        self.c.credentials()
        r = self.c.post("/api/accounts/token/refresh/", {"refresh": t["refresh"]}, format="json")
        self.assertEqual(r.status_code, 401)
        # logout دوباره با همان توکن → ۴۰۰ (idempotent و بدون ۵۰۰)
        self.c.credentials(HTTP_AUTHORIZATION=f"Bearer {t['access']}")
        self.assertEqual(self.c.post("/api/accounts/logout/", {"refresh": t["refresh"]}, format="json").status_code, 400)

    def test_logout_cannot_blacklist_someone_elses_refresh(self):
        other = mk("09130002222")
        victim_refresh = str(RefreshToken.for_user(other))
        t = self._login()
        self.c.credentials(HTTP_AUTHORIZATION=f"Bearer {t['access']}")
        r = self.c.post("/api/accounts/logout/", {"refresh": victim_refresh}, format="json")
        self.assertEqual(r.status_code, 400)
        self.c.credentials()
        self.assertEqual(
            self.c.post("/api/accounts/token/refresh/", {"refresh": victim_refresh}, format="json").status_code, 200)

    def test_repeated_refresh_is_stable(self):
        t = self._login()
        codes = [self.c.post("/api/accounts/token/refresh/", {"refresh": t["refresh"]}, format="json").status_code
                 for _ in range(3)]
        self.assertEqual(codes, [200, 200, 200])  # ROTATE_REFRESH_TOKENS=False (سیاست فعلی)

    def test_deactivated_user_loses_access_and_refresh(self):
        t = self._login()
        User.objects.filter(pk=self.user.pk).update(is_active=False)
        self.c.credentials(HTTP_AUTHORIZATION=f"Bearer {t['access']}")
        self.assertEqual(self.c.get("/api/accounts/profile/").status_code, 401)
        self.c.credentials()
        self.assertEqual(
            self.c.post("/api/accounts/token/refresh/", {"refresh": t["refresh"]}, format="json").status_code, 401)
        r = self.c.post("/api/accounts/login/", {"username": "09130001111", "password": PWD}, format="json")
        self.assertEqual(r.status_code, 403)

    def test_cross_user_resources_are_isolated(self):
        a, b = mk("09130003333"), mk("09130004444")
        plan = Plan.objects.create(name="P", price=1, duration_days=30, token_count=3)
        sub_a = UserSubscription(user=a, plan=plan, paid_amount=1); sub_a.save()
        self.c.force_authenticate(b)
        self.assertEqual(self.c.get("/api/subscriptions/history/").data, [])
        self.assertEqual(self.c.get(f"/api/subscriptions/subscriptions/{sub_a.pk}/gyms/").status_code, 403)
        self.assertEqual(self.c.post(f"/api/subscriptions/expire/{sub_a.pk}/").status_code, 403)
        self.assertEqual(self.c.get("/api/subscriptions/my/").status_code, 404)


class PublicDataExposureTests(TestCase):
    def setUp(self):
        self.gym = Gym.objects.create(
            name="G", address="a", phone="1", latitude=35.7, longitude=51.4,
            agreed_visit_price=123456, off_peak_percent=40)
        owner = mk("09131110000", username="coachuser", is_staff_user=True)
        GymCoach.objects.create(gym=self.gym, user=owner, full_name="C", specialty="x")

    def test_settlement_terms_not_public(self):
        for url in ("/api/gym/", f"/api/gym/{self.gym.id}/", "/api/gym/top/"):
            body = APIClient().get(url).content.decode()
            self.assertNotIn("agreed_visit_price", body, url)
            self.assertNotIn("off_peak_percent", body, url)
            self.assertNotIn("settlement_price_now", body, url)
            self.assertNotIn("123456", body, url)

    def test_coach_account_id_not_public(self):
        data = APIClient().get(f"/api/gym/{self.gym.id}/").json()
        self.assertTrue(data["coaches"])
        self.assertNotIn("user", data["coaches"][0])

    def test_detail_contract_fields_present(self):
        data = APIClient().get(f"/api/gym/{self.gym.id}/").json()
        for k in ("id", "name", "address", "latitude", "longitude", "sports", "prices", "reviews",
                  "average_rating", "google_map_url", "is_peak_now", "peak_windows"):
            self.assertIn(k, data)


class ReviewValidationTests(TestCase):
    def setUp(self):
        cache.clear()
        self.gym = Gym.objects.create(name="G", address="a", phone="1", latitude=1, longitude=1)
        self.c = APIClient(); self.c.force_authenticate(mk("09132220000"))
        self.url = f"/api/gym/{self.gym.id}/reviews/"

    def test_validation(self):
        for body in ({}, {"rating": 0, "comment": "x"}, {"rating": 6, "comment": "x"},
                     {"rating": "abc", "comment": "x"}, {"rating": 3, "comment": ""}):
            self.assertEqual(self.c.post(self.url, body, format="json").status_code, 400, body)
        self.assertEqual(self.c.post(self.url, {"rating": 5, "comment": "عالی"}, format="json").status_code, 201)

    def test_unknown_gym_404_and_anonymous_401(self):
        self.assertEqual(self.c.post("/api/gym/99999/reviews/", {"rating": 5, "comment": "x"}, format="json").status_code, 404)
        self.assertEqual(APIClient().post(self.url, {"rating": 5, "comment": "x"}, format="json").status_code, 401)

    def test_rate_limited(self):
        for _ in range(20):
            self.c.post(self.url, {"rating": 5, "comment": "x"}, format="json")
        self.assertEqual(self.c.post(self.url, {"rating": 5, "comment": "x"}, format="json").status_code, 429)


class SubscriptionLifecycleTests(TestCase):
    def setUp(self):
        self.user = mk("09133330000")
        self.plan = Plan.objects.create(name="P", price=100000, duration_days=30, token_count=4)
        self.free = Plan.objects.create(name="F", price=0, duration_days=7, token_count=2)
        self.c = APIClient(); self.c.force_authenticate(self.user)

    def test_client_cannot_dictate_price_or_status(self):
        r = self.c.post("/api/subscriptions/purchase/",
                        {"plan_id": self.plan.id, "price": 0, "paid_amount": 0, "status": "paid",
                         "payment_status": "success"}, format="json")
        self.assertEqual(r.status_code, 503)
        self.assertFalse(UserSubscription.objects.exists())
        r = self.c.post("/api/subscriptions/purchase/",
                        {"plan_id": self.free.id, "paid_amount": 999, "tokens_total": 999}, format="json")
        self.assertEqual(r.status_code, 201)
        sub = UserSubscription.objects.get()
        self.assertEqual((sub.paid_amount, sub.tokens_total), (0, 2))

    def test_purchase_validation(self):
        for body in ({}, {"plan_id": "x"}, {"plan_id": 99999}):
            self.assertEqual(self.c.post("/api/subscriptions/purchase/", body, format="json").status_code, 400, body)
        self.plan.is_active = False; self.plan.save()
        self.assertEqual(self.c.post("/api/subscriptions/purchase/", {"plan_id": self.plan.id}, format="json").status_code, 400)

    def test_anonymous_cannot_purchase(self):
        self.assertEqual(APIClient().post("/api/subscriptions/purchase/", {"plan_id": self.free.id}, format="json").status_code, 401)

    def test_free_plan_only_once_per_user(self):
        r1 = self.c.post("/api/subscriptions/purchase/", {"plan_id": self.free.id}, format="json")
        r2 = self.c.post("/api/subscriptions/purchase/", {"plan_id": self.free.id}, format="json")
        self.assertEqual((r1.status_code, r2.status_code), (201, 409))
        self.assertEqual(UserSubscription.objects.count(), 1)

    def test_discount_covering_full_price_is_consumed_once(self):
        UserDiscountProfile.objects.create(user=self.user, discount_amount=100000, accumulated_leftover_tokens=20)
        r1 = self.c.post("/api/subscriptions/purchase/", {"plan_id": self.plan.id, "use_discount": True}, format="json")
        self.assertEqual((r1.status_code, r1.data["final_price"]), (201, 0))
        r2 = self.c.post("/api/subscriptions/purchase/", {"plan_id": self.plan.id, "use_discount": True}, format="json")
        self.assertEqual(r2.status_code, 503)  # تخفیف مصرف شده؛ پرداخت لازم است و درگاه نیست
        self.assertEqual(UserSubscription.objects.count(), 1)

    def test_partial_discount_is_not_lost_and_503_restores_it(self):
        UserDiscountProfile.objects.create(user=self.user, discount_amount=40000)
        r = self.c.post("/api/subscriptions/purchase/", {"plan_id": self.plan.id, "use_discount": True}, format="json")
        self.assertEqual(r.status_code, 503)
        self.assertEqual(UserDiscountProfile.objects.get(user=self.user).discount_amount, 40000)

    def test_expired_by_date_not_active_and_command_expires(self):
        sub = UserSubscription(user=self.user, plan=self.plan, paid_amount=1); sub.save()
        UserSubscription.objects.filter(pk=sub.pk).update(
            end_date=timezone.now() - timedelta(seconds=1), tokens_used=1)
        self.assertEqual(self.c.get("/api/subscriptions/my/").status_code, 404)
        out = StringIO()
        call_command("expire_subscriptions", stdout=out)
        call_command("expire_subscriptions", stdout=out)  # idempotent
        sub.refresh_from_db()
        self.assertEqual(sub.status, "expired")
        self.assertEqual(sub.leftover_tokens, 3)
        self.assertEqual(UserDiscountProfile.objects.get(user=self.user).discount_amount, 15000)


class TimezoneBoundaryTests(TestCase):
    def test_local_date_used_for_today(self):
        """بین ۰۰:۰۰ تا ۰۳:۳۰ تهران، تاریخ UTC یک روز عقب است؛ نباید «امروز» اشتباه شود."""
        from datetime import datetime, timezone as dt_tz
        from django.test import override_settings
        from unittest import mock
        from gym_panel.models import GymVisit, GymStaffAccess

        gym = Gym.objects.create(name="G", address="a", phone="1", latitude=1, longitude=1)
        owner = mk("09134440000", is_staff_user=True)
        GymStaffAccess.objects.create(user=owner, gym=gym, role="owner")
        # ۰۱:۰۰ تهران = ۲۱:۳۰ UTC روز قبل
        fake_now = datetime(2026, 1, 10, 21, 30, tzinfo=dt_tz.utc)
        with mock.patch("django.utils.timezone.now", return_value=fake_now):
            GymVisit.objects.create(gym=gym, price=0, source="manual")
            c = APIClient(); c.force_authenticate(owner)
            r = c.get(f"/api/gym-panel/gyms/{gym.id}/attendance/stats/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["today_visits"], 1)


class StaleTokenOnPublicEndpointsTests(TestCase):
    """توکن کهنه/نامعتبر در هدر نباید endpointهای عمومی (از جمله login) را بشکند."""

    def setUp(self):
        cache.clear()
        self.gym = Gym.objects.create(name="G", address="a", phone="1", latitude=1, longitude=1)
        self.user = mk("09135550000", username="stale")
        self.c = APIClient()
        expired = AccessToken.for_user(self.user)
        expired.set_exp(lifetime=-timedelta(minutes=1))
        self.stale = f"Bearer {expired}"

    def test_login_and_otp_work_with_stale_header(self):
        self.c.credentials(HTTP_AUTHORIZATION=self.stale)
        r = self.c.post("/api/accounts/login/", {"username": "09135550000", "password": PWD}, format="json")
        self.assertEqual(r.status_code, 200)
        r = self.c.post("/api/accounts/otp/send/", {"phone_number": "09135550000", "purpose": "login"}, format="json")
        self.assertEqual(r.status_code, 200)
        r = self.c.post("/api/accounts/login/otp/", {"phone_number": "09135550000", "otp_code": "11111"}, format="json")
        self.assertEqual(r.status_code, 200)
        r = self.c.post("/api/gym-panel/auth/login/", {"username": "x", "password": "y"}, format="json")
        self.assertEqual(r.status_code, 401)  # اعتبارنامهٔ غلط، نه توکن کهنه

    def test_public_reads_work_with_stale_header(self):
        self.c.credentials(HTTP_AUTHORIZATION=self.stale)
        for url in ("/api/gym/", "/api/gym/categories/", "/api/gym/sports/", "/api/gym/prices/",
                    "/api/gym/top/", f"/api/gym/{self.gym.id}/", f"/api/gym/{self.gym.id}/sports-access/",
                    "/api/core/home-sliders/"):
            self.assertEqual(self.c.get(url).status_code, 200, url)

    def test_protected_endpoint_still_rejects_stale_header(self):
        self.c.credentials(HTTP_AUTHORIZATION=self.stale)
        self.assertEqual(self.c.get("/api/accounts/profile/").status_code, 401)

    def test_valid_token_still_personalises_optional_endpoint(self):
        plan = Plan.objects.create(name="P", price=1, duration_days=30, token_count=3)
        plan.gyms.add(self.gym)
        UserSubscription(user=self.user, plan=plan, paid_amount=1).save()
        self.c.credentials(HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(self.user)}")
        data = self.c.get(f"/api/gym/{self.gym.id}/sports-access/").json()
        self.assertTrue(data["subscription"]["gym_access"])
        self.assertEqual(self.c.get("/api/gym/?access=mine").status_code, 200)
