"""
جریان پرداخت با یک provider صرفاً آزمایشی که فقط داخل تست ثبت می‌شود
(در کد production هیچ درگاهی وجود ندارد).
"""
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from subscriptions import payments
from subscriptions.models import PaymentTransaction, Plan, UserDiscountProfile, UserSubscription
from users.models import User


class FakeProvider(payments.PaymentProvider):
    name = "fake"
    verify_ok = True
    verify_amount = None
    verify_calls = 0

    def initiate(self, txn, callback_url):
        return payments.InitiateResult(authority=f"AUTH{txn.pk}", redirect_url="https://gw.example/pay")

    def extract_authority(self, request):
        return request.query_params.get("authority") or request.data.get("authority")

    def verify(self, txn):
        FakeProvider.verify_calls += 1
        amt = txn.amount if FakeProvider.verify_amount is None else FakeProvider.verify_amount
        return payments.VerifyResult(ok=FakeProvider.verify_ok, amount=amt, ref_id="REF1")


@override_settings(PAYMENT_PROVIDER="fake")
class PaymentFlowTests(TestCase):
    def setUp(self):
        cache.clear()
        payments.PROVIDERS["fake"] = FakeProvider()
        FakeProvider.verify_ok, FakeProvider.verify_amount, FakeProvider.verify_calls = True, None, 0
        self.user = User.objects.create_user(phone_number="09140000001", password="StrongPass123", gender="male")
        self.other = User.objects.create_user(phone_number="09140000002", password="StrongPass123", gender="male")
        self.plan = Plan.objects.create(name="P", price=200000, duration_days=30, token_count=5)
        self.c = APIClient(); self.c.force_authenticate(self.user)

    def tearDown(self):
        payments.PROVIDERS.pop("fake", None)

    def _auth(self):
        return f"AUTH{PaymentTransaction.objects.order_by('-pk').first().pk}"

    def _start(self, **kw):
        return self.c.post("/api/subscriptions/purchase/", {"plan_id": self.plan.id, **kw}, format="json")

    def test_initiate_creates_pending_only_no_subscription(self):
        r = self._start()
        self.assertEqual(r.status_code, 202)
        self.assertTrue(r.data["payment_required"])
        self.assertFalse(UserSubscription.objects.exists())
        txn = PaymentTransaction.objects.get()
        self.assertEqual((txn.amount, txn.status), (200000, "pending"))

    def test_failed_gateway_verification_never_activates(self):
        self._start()
        FakeProvider.verify_ok = False
        r = APIClient().get("/api/subscriptions/payments/callback/fake/", {"authority": self._auth(), "status": "OK"})
        self.assertEqual(r.status_code, 402)
        self.assertFalse(UserSubscription.objects.exists())
        self.assertEqual(PaymentTransaction.objects.get().status, "failed")

    def test_amount_mismatch_rejected(self):
        self._start()
        FakeProvider.verify_amount = 1000
        r = APIClient().get("/api/subscriptions/payments/callback/fake/", {"authority": self._auth()})
        self.assertEqual(r.status_code, 402)
        self.assertFalse(UserSubscription.objects.exists())

    def test_callback_is_idempotent(self):
        self._start()
        for _ in range(3):
            r = APIClient().get("/api/subscriptions/payments/callback/fake/", {"authority": self._auth()})
            self.assertEqual(r.status_code, 200)
        self.assertEqual(UserSubscription.objects.count(), 1)
        self.assertEqual(FakeProvider.verify_calls, 1)
        sub = UserSubscription.objects.get()
        self.assertEqual((sub.paid_amount, sub.tokens_total), (200000, 5))

    def test_unknown_authority_and_wrong_provider(self):
        self._start()
        self.assertEqual(APIClient().get("/api/subscriptions/payments/callback/fake/", {"authority": "nope"}).status_code, 404)
        self.assertEqual(APIClient().get("/api/subscriptions/payments/callback/other/", {"authority": self._auth()}).status_code, 404)
        self.assertEqual(APIClient().get("/api/subscriptions/payments/callback/fake/").status_code, 404)
        self.assertFalse(UserSubscription.objects.exists())

    def test_double_tap_reuses_pending_and_idempotency_key(self):
        r1, r2 = self._start(), self._start()
        self.assertEqual(PaymentTransaction.objects.count(), 1)
        self.assertEqual(r1.data["payment_id"], r2.data["payment_id"])
        c2 = APIClient(); c2.force_authenticate(self.other)
        k = {"HTTP_IDEMPOTENCY_KEY": "abc-1"}
        a = c2.post("/api/subscriptions/purchase/", {"plan_id": self.plan.id}, format="json", **k)
        b = c2.post("/api/subscriptions/purchase/", {"plan_id": self.plan.id}, format="json", **k)
        self.assertEqual(a.data["payment_id"], b.data["payment_id"])
        self.assertEqual(PaymentTransaction.objects.filter(user=self.other).count(), 1)

    def test_payment_status_only_visible_to_owner(self):
        pid = self._start().data["payment_id"]
        self.assertEqual(self.c.get(f"/api/subscriptions/payments/{pid}/").status_code, 200)
        c2 = APIClient(); c2.force_authenticate(self.other)
        self.assertEqual(c2.get(f"/api/subscriptions/payments/{pid}/").status_code, 404)
        self.assertEqual(APIClient().get(f"/api/subscriptions/payments/{pid}/").status_code, 401)

    def test_discount_reserved_then_released_on_failure_and_consumed_on_success(self):
        UserDiscountProfile.objects.create(user=self.user, discount_amount=50000)
        r = self._start(use_discount=True)
        self.assertEqual(r.data["amount"], 150000)
        self.assertEqual(UserDiscountProfile.objects.get(user=self.user).discount_amount, 0)
        FakeProvider.verify_ok = False
        APIClient().get("/api/subscriptions/payments/callback/fake/", {"authority": self._auth()})
        self.assertEqual(UserDiscountProfile.objects.get(user=self.user).discount_amount, 50000)
        # تلاش دوم موفق
        FakeProvider.verify_ok = True
        r = self._start(use_discount=True)
        APIClient().get("/api/subscriptions/payments/callback/fake/", {"authority": f"AUTH{r.data['payment_id']}"})
        self.assertEqual(UserDiscountProfile.objects.get(user=self.user).discount_amount, 0)
        sub = UserSubscription.objects.get()
        self.assertEqual((sub.paid_amount, sub.discount_applied), (200000, 50000))


class PaymentDisabledTests(TestCase):
    def test_callback_503_when_no_gateway(self):
        r = APIClient().get("/api/subscriptions/payments/callback/anything/", {"authority": "x"})
        self.assertEqual(r.status_code, 503)

    def test_paid_purchase_creates_nothing(self):
        u = User.objects.create_user(phone_number="09140000009", password="StrongPass123", gender="male")
        plan = Plan.objects.create(name="P", price=1, duration_days=30, token_count=5)
        c = APIClient(); c.force_authenticate(u)
        r = c.post("/api/subscriptions/purchase/", {"plan_id": plan.id}, format="json")
        self.assertEqual(r.status_code, 503)
        self.assertEqual(r.data["code"], "payment_unavailable")
        self.assertFalse(PaymentTransaction.objects.exists() or UserSubscription.objects.exists())
