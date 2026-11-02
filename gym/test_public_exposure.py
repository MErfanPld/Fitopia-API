"""
Regression: no internal/settlement data in ANY gym response, for anonymous and authenticated callers.

Covers every gym endpoint the customer apps read: list, `?access=mine`, top, detail, nearby, sport coaches,
sports-access, plus the review creation response. Checks KEYS recursively (not only a few URLs) and the
sensitive VALUES (settlement price / percent) so a renamed field cannot leak them either.
"""
from datetime import timedelta

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from gym.models import Gym, GymCoach, Sport, SportCategory
from subscriptions.models import Plan, UserSubscription
from users.models import User

FORBIDDEN_KEYS = {"agreed_visit_price", "off_peak_percent", "settlement_price_now", "user", "user_id", "owner"}
SECRET_VALUES = (987654, 37)  # agreed_visit_price / off_peak_percent used below


def _keys(node):
    """All dict keys anywhere in a JSON-like structure."""
    out = set()
    if isinstance(node, dict):
        for k, v in node.items():
            out.add(k)
            out |= _keys(v)
    elif isinstance(node, (list, tuple)):
        for v in node:
            out |= _keys(v)
    return out


def _numbers(node):
    """همهٔ مقادیر عددی (نه رشته‌ها) در ساختار JSON؛ تا زمان‌های مثل «10:37» مثبت کاذب ندهند."""
    out = []
    if isinstance(node, dict):
        for v in node.values():
            out += _numbers(v)
    elif isinstance(node, (list, tuple)):
        for v in node:
            out += _numbers(v)
    elif isinstance(node, (int, float)) and not isinstance(node, bool):
        out.append(node)
    return out


class PublicGymExposureTests(TestCase):
    def setUp(self):
        cache.clear()
        cat = SportCategory.objects.create(title="c", slug="c")
        self.sport = Sport.objects.create(name="s", category=cat)
        self.gym = Gym.objects.create(
            name="G", address="a", phone="1", latitude=35.7, longitude=51.4,
            agreed_visit_price=987654, off_peak_percent=37,
        )
        self.gym.sports.add(self.sport)
        staff = User.objects.create_user(phone_number="09130009999", password="StrongPass123", gender="male", is_staff_user=True)
        coach = GymCoach.objects.create(gym=self.gym, user=staff, full_name="C", specialty="x")
        coach.sports.add(self.sport)

        self.user = User.objects.create_user(phone_number="09130008888", password="StrongPass123", gender="male")
        plan = Plan.objects.create(name="p", price=0, duration_days=30, token_count=3)
        plan.gyms.add(self.gym)
        UserSubscription.objects.create(
            user=self.user, plan=plan, status="active",
            start_date=timezone.now(), end_date=timezone.now() + timedelta(days=30),
            tokens_total=3, paid_amount=0,
        )

    def _assert_clean(self, resp, label):
        self.assertEqual(resp.status_code, 200, f"{label}: {resp.status_code}")
        body = resp.content.decode()
        leaked = _keys(resp.json()) & FORBIDDEN_KEYS
        self.assertFalse(leaked, f"{label} exposes {leaked}")
        nums = _numbers(resp.json())
        for v in SECRET_VALUES:
            self.assertNotIn(v, nums, f"{label} leaks settlement value {v}")

    def test_anonymous_public_endpoints(self):
        c = APIClient()
        for url in ("/api/gym/", "/api/gym/top/", f"/api/gym/{self.gym.id}/", "/api/gym/prices/"):
            self._assert_clean(c.get(url), f"anon {url}")

    def test_authenticated_endpoints(self):
        c = APIClient()
        c.force_authenticate(self.user)
        urls = (
            "/api/gym/", "/api/gym/?access=mine", "/api/gym/top/", f"/api/gym/{self.gym.id}/",
            "/api/gym/nearby/?lat=35.7&lon=51.4&radius=50",
            f"/api/gym/{self.gym.id}/sport/{self.sport.id}/coaches/",
            f"/api/gym/{self.gym.id}/sports-access/",
        )
        for url in urls:
            self._assert_clean(c.get(url), f"auth {url}")

    def test_paginated_list_is_clean_too(self):
        self._assert_clean(APIClient().get("/api/gym/?page=1&page_size=10"), "anon paginated list")

    def test_review_creation_response_hides_account_id(self):
        c = APIClient()
        c.force_authenticate(self.user)
        r = c.post(f"/api/gym/{self.gym.id}/reviews/", {"rating": 5, "comment": "ok"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertFalse(_keys(r.json()) & {"user", "user_id"})

    def test_stale_bearer_does_not_break_public_gym_reads(self):
        c = APIClient()
        c.credentials(HTTP_AUTHORIZATION="Bearer not.a.valid.jwt")
        for url in ("/api/gym/", "/api/gym/top/", f"/api/gym/{self.gym.id}/"):
            self._assert_clean(c.get(url), f"stale-bearer {url}")
