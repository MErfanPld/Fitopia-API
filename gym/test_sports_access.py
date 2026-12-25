from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from gym.models import Gym, Sport
from subscriptions.models import Plan, UserSubscription
from users.models import User


def mkgym(name):
    return Gym.objects.create(name=name, address="a", phone="1", latitude=35.7, longitude=51.4)


class SportsAccessInfoTests(TestCase):
    def setUp(self):
        cache.clear()
        self.g1, self.g2 = mkgym("G1"), mkgym("G2")
        from gym.models import SportCategory
        self.sport = Sport.objects.create(name="یوگا", category=SportCategory.objects.create(title="c", slug="c"))
        self.g1.sports.add(self.sport)
        self.p1 = Plan.objects.create(name="P1", price=100, duration_days=30, token_count=5, order=1)
        self.p1.gyms.add(self.g1)
        self.p1.sport_access.create(gym=self.g1, sport=self.sport)
        self.p2 = Plan.objects.create(name="P2", price=200, duration_days=30, token_count=9, order=2)
        self.p2.gyms.add(self.g2)
        self.hidden = Plan.objects.create(name="H", price=1, duration_days=1, token_count=1, is_active=False)
        self.hidden.gyms.add(self.g1)
        self.u = User.objects.create_user(phone_number="09240000001", password="StrongPass123", gender="male")
        self.c = APIClient()

    def get(self, gym=None):
        return self.c.get(f"/api/gym/{(gym or self.g1).id}/sports-access/").data

    def test_anonymous_sees_only_plans_that_include_this_gym(self):
        d = self.get()
        self.assertEqual(d["access_reason"], "login_required")
        self.assertEqual([p["name"] for p in d["gym_plans"]], ["P1"])
        self.assertEqual(d["gym_plans"][0]["price"], 100)
        self.assertEqual(d["sports"][0]["credits_per_session"], 1)
        self.assertFalse(d["sports"][0]["has_access"])

    def test_authenticated_without_subscription(self):
        self.c.force_authenticate(self.u)
        self.assertEqual(self.get()["access_reason"], "no_subscription")

    def _sub(self, plan, **kw):
        return UserSubscription.objects.create(
            user=self.u, plan=plan, status="active",
            start_date=timezone.now(), end_date=timezone.now() + timezone.timedelta(days=10),
            tokens_total=plan.token_count, paid_amount=0, **kw)

    def test_active_subscription_includes_gym_exposes_credits(self):
        self._sub(self.p1, tokens_used=2)
        self.c.force_authenticate(self.u)
        d = self.get()
        self.assertEqual(d["access_reason"], "ok")
        self.assertTrue(d["sports"][0]["has_access"])
        self.assertEqual(d["credits"], {"total": 5, "used": 2, "remaining": 3})

    def test_gym_not_in_plan_reason(self):
        self._sub(self.p2)
        self.c.force_authenticate(self.u)
        self.assertEqual(self.get()["access_reason"], "gym_not_in_plan")

    def test_no_credits_reason(self):
        self._sub(self.p1, tokens_used=5)
        self.c.force_authenticate(self.u)
        self.assertEqual(self.get()["access_reason"], "no_credits")

    def test_expired_reason(self):
        UserSubscription.objects.create(
            user=self.u, plan=self.p1, status="expired",
            start_date=timezone.now() - timezone.timedelta(days=40), end_date=timezone.now() - timezone.timedelta(days=10),
            tokens_total=5, paid_amount=0)
        self.c.force_authenticate(self.u)
        self.assertEqual(self.get()["access_reason"], "expired_subscription")

    def test_plans_endpoint_gym_filter_validation(self):
        self.c.force_authenticate(self.u)
        r = self.c.get(f"/api/subscriptions/plans/?gym={self.g1.id}")
        self.assertEqual([p["name"] for p in r.data], ["P1"])
        self.assertEqual(self.c.get("/api/subscriptions/plans/?gym=abc").status_code, 400)
