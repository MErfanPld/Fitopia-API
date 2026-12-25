from datetime import date

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.models import HomeSlider
from gym.models import Gym, GymReview
from gym_panel.models import GymVisit
from subscriptions.models import Plan, UserSubscription, UserDiscountProfile
from users.models import User

PWD = "StrongPass123"


class OwnerPanelTests(TestCase):
    def setUp(self):
        cache.clear()
        self.admin = User.objects.create_user(
            phone_number="09100000001", username="adm", password=PWD,
            gender="male", is_staff=True)
        self.user = User.objects.create_user(
            phone_number="09100000002", username="u2", password=PWD, gender="male")
        self.gym = Gym.objects.create(
            name="=EVIL", address="a", phone="1", latitude=1, longitude=1,
            agreed_visit_price=100000, off_peak_percent=100)
        self.plan = Plan.objects.create(
            name="P", price=500000, duration_days=30, token_count=4)
        self.client.force_login(self.admin)

    def test_pages_require_staff(self):
        self.client.logout()
        self.client.force_login(self.user)
        for name in ("reports", "sliders_list", "reviews_list", "subscription_grant"):
            r = self.client.get(reverse(f"platform_admin:{name}"))
            self.assertEqual(r.status_code, 302, name)
            self.assertIn("login", r["Location"])

    def test_pages_render(self):
        for name in ("reports", "sliders_list", "slider_create", "reviews_list",
                     "subscription_grant", "dashboard", "subscriptions_list"):
            self.assertEqual(
                self.client.get(reverse(f"platform_admin:{name}")).status_code, 200, name)

    def test_grant_subscription_and_expire_creates_discount(self):
        r = self.client.post(reverse("platform_admin:subscription_grant"), {
            "user_identifier": "09100000002", "plan": self.plan.pk, "paid_amount": 0})
        self.assertEqual(r.status_code, 302)
        sub = UserSubscription.objects.get(user=self.user)
        self.assertEqual(sub.tokens_total, 4)
        self.assertEqual(sub.paid_amount, 0)
        self.client.post(reverse("platform_admin:subscription_expire", args=[sub.pk]))
        sub.refresh_from_db()
        self.assertEqual(sub.status, "expired")
        self.assertEqual(UserDiscountProfile.objects.get(user=self.user).discount_amount, 20000)
        # انقضای دوباره بی‌اثر است
        self.client.post(reverse("platform_admin:subscription_expire", args=[sub.pk]))
        self.assertEqual(UserDiscountProfile.objects.get(user=self.user).discount_amount, 20000)

    def test_grant_unknown_user_rejected(self):
        r = self.client.post(reverse("platform_admin:subscription_grant"), {
            "user_identifier": "nobody", "plan": self.plan.pk, "paid_amount": 0})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(UserSubscription.objects.exists())

    def test_set_password_and_weak_rejected(self):
        url = reverse("platform_admin:user_set_password", args=[self.user.pk])
        self.client.post(url, {"new_password": "12345678"})
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(PWD))
        self.client.post(url, {"new_password": "Brand#New12345"})
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("Brand#New12345"))

    def test_staff_cannot_set_superuser_password(self):
        su = User.objects.create_user(
            phone_number="09100000003", username="su", password=PWD,
            gender="male", is_staff=True, is_superuser=True)
        self.client.post(reverse("platform_admin:user_set_password", args=[su.pk]),
                         {"new_password": "Brand#New12345"})
        su.refresh_from_db()
        self.assertTrue(su.check_password(PWD))

    def test_reports_numbers_and_csv_injection_guard(self):
        sub = UserSubscription(user=self.user, plan=self.plan, paid_amount=500000)
        sub.save()
        from subscriptions.models import PaymentTransaction
        PaymentTransaction.objects.create(user=self.user, plan=self.plan, amount=500000,
                                          status="paid", provider="synthetic", verified_at=timezone.now(), subscription=sub)
        GymVisit.objects.create(gym=self.gym, price=100000, source="token")
        r = self.client.get(reverse("platform_admin:reports"))
        self.assertEqual(r.context["revenue"], 500000)
        self.assertEqual(r.context["payable_total"], 100000)
        self.assertEqual(r.context["margin"], 400000)
        r = self.client.get(reverse("platform_admin:reports") + "?format=csv")
        body = r.content.decode()
        self.assertIn("'=EVIL", body)
        self.assertNotIn(",=EVIL", body)

    def test_reports_bad_dates_fallback(self):
        r = self.client.get(reverse("platform_admin:reports") + "?from=zzz&to=2025-13-99")
        self.assertEqual(r.status_code, 200)

    def test_review_and_slider_delete(self):
        rv = GymReview.objects.create(gym=self.gym, name="n", rating=5, comment="x")
        self.client.post(reverse("platform_admin:review_delete", args=[rv.pk]))
        self.assertFalse(GymReview.objects.exists())
        sl = HomeSlider.objects.create(title="t", image="x.png")
        self.assertEqual(self.client.get(reverse("platform_admin:slider_edit", args=[sl.pk])).status_code, 200)
        self.client.post(reverse("platform_admin:slider_delete", args=[sl.pk]))
        self.assertFalse(HomeSlider.objects.exists())

    def test_delete_requires_post(self):
        rv = GymReview.objects.create(gym=self.gym, name="n", rating=5, comment="x")
        self.assertEqual(
            self.client.get(reverse("platform_admin:review_delete", args=[rv.pk])).status_code, 405)


class PanelUiSmokeTests(TestCase):
    """رندر همهٔ صفحات اصلی پنل بدون خطا (داشبورد جدید، ورود، لیست‌ها)."""

    def setUp(self):
        cache.clear()
        self.admin = User.objects.create_user(
            phone_number="09100000077", username="adm2", password=PWD,
            gender="male", is_staff=True)

    def test_login_page_renders(self):
        r = self.client.get(reverse("platform_admin:login"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "login-split")

    def test_dashboard_with_data(self):
        gym = Gym.objects.create(name="G", address="a", phone="1", latitude=1, longitude=1)
        plan = Plan.objects.create(name="P", price=100, duration_days=30, token_count=2)
        sub = UserSubscription.objects.create(user=self.admin, plan=plan, paid_amount=100)
        from subscriptions.models import PaymentTransaction
        PaymentTransaction.objects.create(user=self.admin, plan=plan, amount=100,
                                          status="paid", provider="synthetic", verified_at=timezone.now(), subscription=sub)
        GymVisit.objects.create(gym=gym, price=10, source="token")
        self.client.force_login(self.admin)
        r = self.client.get(reverse("platform_admin:dashboard"))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.context["chart"]["labels"]), 14)
        self.assertEqual(sum(r.context["chart"]["revenue"]), 100)
        self.assertEqual(r.context["top_gyms"][0]["n"], 1)
        self.assertContains(r, "trendChart")

    def test_list_pages_render(self):
        self.client.force_login(self.admin)
        for name in ("users_list", "gyms_list", "plans_list", "subscriptions_list",
                     "tokens_list", "tickets_list", "coaches_list", "sports_list",
                     "categories_list", "facilities_list"):
            self.assertEqual(
                self.client.get(reverse(f"platform_admin:{name}")).status_code, 200, name)
