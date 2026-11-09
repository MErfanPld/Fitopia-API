"""
پرداخت آزمایشی (PAYMENT_MODE=test): کاملاً بک‌اند-محور، علامت‌دار با is_test، بدون سوئیچ بی‌صدا در production.
"""
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from gym.models import Gym, Sport
from subscriptions.models import PaymentTransaction, Plan, UserSubscription
from users.models import User

PWD = "StrongPass123"


def mk_gym(name="G", lat=35.7, lon=51.4):
    return Gym.objects.create(name=name, address="a", latitude=lat, longitude=lon)


@override_settings(PAYMENT_MODE="test", PAYMENT_PROVIDER="")
class TestModePurchaseTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(phone_number="09230000001", password=PWD, gender="male")
        self.other = User.objects.create_user(phone_number="09230000002", password=PWD, gender="male")
        self.gym = mk_gym()
        self.plan = Plan.objects.create(name="P", price=300000, duration_days=30, token_count=6)
        self.plan.gyms.add(self.gym)
        self.c = APIClient(); self.c.force_authenticate(self.user)

    def _buy(self, key=None, plan=None, client=None):
        h = {"HTTP_IDEMPOTENCY_KEY": key} if key else {}
        return (client or self.c).post("/api/subscriptions/purchase/", {"plan_id": (plan or self.plan).id}, format="json", **h)

    def _complete(self, pid, action, client=None):
        return (client or self.c).post(f"/api/subscriptions/payments/{pid}/test-complete/", {"action": action}, format="json")

    def test_purchase_creates_pending_test_transaction_without_activating(self):
        r = self._buy("k1")
        self.assertEqual(r.status_code, 202)
        self.assertTrue(r.data["is_test"])
        self.assertTrue(r.data["redirect_url"].startswith("/subscriptions/payment/test?payment_id="))
        t = PaymentTransaction.objects.get(pk=r.data["payment_id"])
        self.assertEqual((t.status, t.provider, t.is_test, t.amount, t.user_id, t.plan_id), ("pending", "test", True, 300000, self.user.id, self.plan.id))
        self.assertEqual(UserSubscription.objects.count(), 0)

    def test_approve_activates_exactly_once_and_persists(self):
        pid = self._buy("k2").data["payment_id"]
        r = self._complete(pid, "approve")
        self.assertEqual((r.status_code, r.data["status"], r.data["is_test"]), (200, "paid", True))
        sub = UserSubscription.objects.get()
        self.assertEqual((sub.user_id, sub.tokens_total), (self.user.id, 6))
        self.assertEqual(PaymentTransaction.objects.get(pk=pid).subscription_id, sub.id)
        # replay approve + replay purchase: no second subscription
        self._complete(pid, "approve"); self._buy("k2")
        self.assertEqual(UserSubscription.objects.count(), 1)
        # visible after "re-login" (fresh client)
        c2 = APIClient(); c2.force_authenticate(self.user)
        self.assertEqual(c2.get("/api/subscriptions/my/").data["tokens_remaining"], 6)
        hist = c2.get("/api/subscriptions/payments/").data
        self.assertEqual([h["status"] for h in hist], ["paid"]); self.assertTrue(hist[0]["is_test"])

    def test_fail_and_cancel_do_not_activate_and_are_final(self):
        a = self._buy("a").data["payment_id"]
        self.assertEqual(self._complete(a, "fail").data["status"], "failed")
        self.assertEqual(self._complete(a, "approve").data["status"], "failed", "failed is final")
        b = self._buy("b").data["payment_id"]
        self.assertEqual(self._complete(b, "cancel").data["status"], "cancelled")
        self.assertEqual(self._complete(b, "approve").data["status"], "cancelled")
        self.assertEqual(UserSubscription.objects.count(), 0)

    def test_other_user_cannot_complete_and_anonymous_rejected(self):
        pid = self._buy("o").data["payment_id"]
        c2 = APIClient(); c2.force_authenticate(self.other)
        self.assertEqual(self._complete(pid, "approve", c2).status_code, 404)
        self.assertEqual(self._complete(pid, "approve", APIClient()).status_code, 401)
        self.assertEqual(UserSubscription.objects.count(), 0)

    def test_invalid_action_and_invalid_plan(self):
        pid = self._buy("i").data["payment_id"]
        self.assertEqual(self._complete(pid, "hack").status_code, 400)
        self.assertEqual(self.c.post("/api/subscriptions/purchase/", {"plan_id": 99999}, format="json").status_code, 400)
        inactive = Plan.objects.create(name="X", price=1000, duration_days=1, token_count=1, is_active=False)
        self.assertEqual(self._buy(plan=inactive).status_code, 400)

    def test_client_cannot_supply_amount_or_status(self):
        r = self.c.post("/api/subscriptions/purchase/", {"plan_id": self.plan.id, "amount": 1, "status": "paid", "price": 1}, format="json")
        t = PaymentTransaction.objects.get(pk=r.data["payment_id"])
        self.assertEqual((t.amount, t.status), (300000, "pending"))

    def test_expired_test_transaction_cannot_be_approved(self):
        from django.utils import timezone
        pid = self._buy("e").data["payment_id"]
        PaymentTransaction.objects.filter(pk=pid).update(expires_at=timezone.now() - timezone.timedelta(minutes=1))
        r = self._complete(pid, "approve")
        self.assertEqual(r.data["status"], "expired")
        self.assertEqual(UserSubscription.objects.count(), 0)

    def test_free_plan_still_activates_directly(self):
        free = Plan.objects.create(name="F", price=0, duration_days=7, token_count=1)
        self.assertEqual(self._buy(plan=free).status_code, 201)


class ProductionModeTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(phone_number="09230000009", password=PWD, gender="male")
        self.plan = Plan.objects.create(name="P", price=300000, duration_days=30, token_count=6)
        self.c = APIClient(); self.c.force_authenticate(self.user)

    @override_settings(PAYMENT_MODE="production", PAYMENT_PROVIDER="")
    def test_production_without_gateway_does_not_fall_back_to_test(self):
        r = self.c.post("/api/subscriptions/purchase/", {"plan_id": self.plan.id}, format="json")
        self.assertEqual(r.status_code, 503)
        self.assertEqual((PaymentTransaction.objects.count(), UserSubscription.objects.count()), (0, 0))

    @override_settings(PAYMENT_MODE="production", PAYMENT_PROVIDER="test")
    def test_production_never_accepts_test_provider_name(self):
        r = self.c.post("/api/subscriptions/purchase/", {"plan_id": self.plan.id}, format="json")
        self.assertEqual(r.status_code, 503)

    @override_settings(PAYMENT_MODE="", PAYMENT_PROVIDER="")
    def test_test_complete_endpoint_is_404_outside_test_mode(self):
        t = PaymentTransaction.objects.create(user=self.user, plan=self.plan, amount=1, provider="test", is_test=True)
        r = self.c.post(f"/api/subscriptions/payments/{t.pk}/test-complete/", {"action": "approve"}, format="json")
        self.assertEqual(r.status_code, 404)
        t.refresh_from_db(); self.assertEqual(t.status, "pending")

    def test_invalid_payment_mode_fails_fast(self):
        import subprocess, sys, os
        env = {**os.environ, "PAYMENT_MODE": "yolo"}
        p = subprocess.run([sys.executable, "-c", "import django,os;os.environ['DJANGO_SETTINGS_MODULE']='config.settings';django.setup()"], env=env, capture_output=True, text=True)
        self.assertNotEqual(p.returncode, 0)
