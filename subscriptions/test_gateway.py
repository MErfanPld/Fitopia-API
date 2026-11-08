"""
چرخهٔ کامل پرداخت: انقضا، خطای درگاه، replay، مالکیت، دستکاری مبلغ، آداپتور ZarinPal (با mock HTTP).
⚠️ هیچ‌کدام با درگاه واقعی/sandbox اجرا نشده‌اند.
"""
import io
import json
import urllib.error
from datetime import timedelta
from io import StringIO
from unittest import mock

from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from subscriptions import payments
from subscriptions.gateways.zarinpal import ZarinPalProvider
from subscriptions.models import PaymentTransaction, Plan, UserDiscountProfile, UserSubscription
from users.models import User


class ScriptedProvider(payments.PaymentProvider):
    name = "scripted"
    initiate_error = False
    verify_error = False
    verify_ok = True
    verify_amount = None
    verify_calls = 0

    def initiate(self, txn, cb):
        if ScriptedProvider.initiate_error:
            raise payments.GatewayError("down")
        return payments.InitiateResult(f"AU{txn.pk}", "https://gw.example/pay")

    def extract_authority(self, request):
        return request.query_params.get("Authority") or request.data.get("Authority")

    def verify(self, txn):
        ScriptedProvider.verify_calls += 1
        if ScriptedProvider.verify_error:
            raise payments.GatewayError("timeout")
        amt = txn.amount if ScriptedProvider.verify_amount is None else ScriptedProvider.verify_amount
        return payments.VerifyResult(ScriptedProvider.verify_ok, amt, "REF-9")


def reset():
    ScriptedProvider.initiate_error = ScriptedProvider.verify_error = False
    ScriptedProvider.verify_ok, ScriptedProvider.verify_amount, ScriptedProvider.verify_calls = True, None, 0


@override_settings(PAYMENT_PROVIDER="scripted")
class PaymentLifecycleTests(TestCase):
    def setUp(self):
        cache.clear(); reset()
        payments.PROVIDERS["scripted"] = ScriptedProvider()
        self.user = User.objects.create_user(phone_number="09220000001", password="StrongPass123", gender="male")
        self.other = User.objects.create_user(phone_number="09220000002", password="StrongPass123", gender="male")
        self.plan = Plan.objects.create(name="P", price=300000, duration_days=30, token_count=6)
        self.c = APIClient(); self.c.force_authenticate(self.user)

    def tearDown(self):
        payments.PROVIDERS.pop("scripted", None)

    def start(self, **kw):
        return self.c.post("/api/subscriptions/purchase/", {"plan_id": self.plan.id, **kw}, format="json")

    def cb(self, txn_id=None, **params):
        txn_id = txn_id or PaymentTransaction.objects.latest("pk").pk
        return APIClient().get("/api/subscriptions/payments/callback/scripted/", {"Authority": f"AU{txn_id}", **params})

    # ---- initiation
    def test_pending_created_with_server_price_and_expiry(self):
        r = self.start()
        self.assertEqual(r.status_code, 202)
        t = PaymentTransaction.objects.get()
        self.assertEqual((t.amount, t.status, t.provider, t.authority), (300000, "pending", "scripted", f"AU{t.pk}"))
        self.assertTrue(timezone.now() < t.expires_at <= timezone.now() + timedelta(minutes=31))
        self.assertFalse(UserSubscription.objects.exists())
        self.assertEqual(r.data["redirect_url"], "https://gw.example/pay")
        # credentials هرگز در پاسخ نیست
        self.assertNotIn("merchant", json.dumps(r.data, default=str).lower())

    def test_client_cannot_manipulate_amount(self):
        r = self.start(amount=1, price=1, paid_amount=1, status="paid")
        self.assertEqual(PaymentTransaction.objects.get().amount, 300000)
        self.assertEqual(r.data["amount"], 300000)

    def test_gateway_down_on_initiate_creates_nothing_and_restores_discount(self):
        UserDiscountProfile.objects.create(user=self.user, discount_amount=50000)
        ScriptedProvider.initiate_error = True
        r = self.start(use_discount=True)
        self.assertEqual(r.status_code, 502)
        self.assertEqual(r.data["code"], "gateway_error")
        self.assertFalse(PaymentTransaction.objects.exists())
        self.assertEqual(UserDiscountProfile.objects.get(user=self.user).discount_amount, 50000)

    # ---- verification
    def test_success_activates_once_and_stores_reference(self):
        self.start()
        r = self.cb(Status="NOK")  # Status مرورگر نادیده؛ تایید درگاه ok است
        self.assertEqual(r.status_code, 200)
        t = PaymentTransaction.objects.get()
        self.assertEqual((t.status, t.provider_ref), ("paid", "REF-9"))
        self.assertIsNotNone(t.verified_at)
        sub = UserSubscription.objects.get()
        self.assertEqual((sub.user_id, sub.paid_amount, sub.tokens_total), (self.user.id, 300000, 6))
        self.assertEqual(t.subscription_id, sub.id)

    def test_failed_payment_never_activates_even_if_browser_says_ok(self):
        self.start()
        ScriptedProvider.verify_ok = False
        r = self.cb(Status="OK")
        self.assertEqual(r.status_code, 402)
        self.assertEqual(PaymentTransaction.objects.get().status, "failed")
        self.assertFalse(UserSubscription.objects.exists())

    def test_amount_mismatch_fails(self):
        self.start()
        ScriptedProvider.verify_amount = 1
        self.assertEqual(self.cb().status_code, 402)
        self.assertFalse(UserSubscription.objects.exists())

    def test_invalid_reference_and_other_provider(self):
        self.start()
        self.assertEqual(APIClient().get("/api/subscriptions/payments/callback/scripted/", {"Authority": "bogus"}).status_code, 404)
        self.assertEqual(APIClient().get("/api/subscriptions/payments/callback/scripted/").status_code, 404)
        self.assertEqual(APIClient().get("/api/subscriptions/payments/callback/zarinpal/", {"Authority": "AU1"}).status_code, 404)
        self.assertFalse(UserSubscription.objects.exists())

    def test_replay_and_duplicate_callbacks_are_idempotent(self):
        self.start()
        codes = [self.cb().status_code for _ in range(4)]
        self.assertEqual(codes, [200, 200, 200, 200])
        self.assertEqual(UserSubscription.objects.count(), 1)
        self.assertEqual(ScriptedProvider.verify_calls, 1)

    def test_failed_transaction_is_final_even_if_gateway_later_says_ok(self):
        self.start()
        ScriptedProvider.verify_ok = False
        self.cb()
        ScriptedProvider.verify_ok = True
        self.assertEqual(self.cb().status_code, 402)
        self.assertFalse(UserSubscription.objects.exists())

    def test_gateway_timeout_keeps_pending_and_retry_succeeds(self):
        self.start()
        ScriptedProvider.verify_error = True
        r = self.cb()
        self.assertEqual(r.status_code, 503)
        self.assertEqual(r.data["status"], "pending")
        self.assertFalse(UserSubscription.objects.exists())
        ScriptedProvider.verify_error = False
        self.assertEqual(self.cb().status_code, 200)
        self.assertEqual(UserSubscription.objects.count(), 1)

    def test_expired_transaction_is_not_activated_and_discount_returns(self):
        UserDiscountProfile.objects.create(user=self.user, discount_amount=50000)
        self.start(use_discount=True)
        PaymentTransaction.objects.update(expires_at=timezone.now() - timedelta(minutes=1))
        r = self.cb()
        self.assertEqual(r.status_code, 410)
        self.assertEqual(r.data["status"], "expired")
        self.assertEqual(ScriptedProvider.verify_calls, 0)
        self.assertFalse(UserSubscription.objects.exists())
        self.assertEqual(UserDiscountProfile.objects.get(user=self.user).discount_amount, 50000)

    def test_new_purchase_closes_stale_pending_and_creates_fresh_one(self):
        self.start()
        PaymentTransaction.objects.update(expires_at=timezone.now() - timedelta(minutes=1))
        r = self.start()
        self.assertEqual(r.status_code, 202)
        self.assertEqual(sorted(PaymentTransaction.objects.values_list("status", flat=True)), ["expired", "pending"])

    def test_expire_payments_command_is_idempotent(self):
        UserDiscountProfile.objects.create(user=self.user, discount_amount=40000)
        self.start(use_discount=True)
        PaymentTransaction.objects.update(expires_at=timezone.now() - timedelta(minutes=1))
        for _ in range(2):
            call_command("expire_payments", stdout=StringIO())
        self.assertEqual(PaymentTransaction.objects.get().status, "expired")
        self.assertEqual(UserDiscountProfile.objects.get(user=self.user).discount_amount, 40000)  # یک‌بار برگشته

    # ---- ownership / exposure
    def test_payment_status_is_owner_only(self):
        pid = self.start().data["payment_id"]
        self.assertEqual(self.c.get(f"/api/subscriptions/payments/{pid}/").status_code, 200)
        c2 = APIClient(); c2.force_authenticate(self.other)
        self.assertEqual(c2.get(f"/api/subscriptions/payments/{pid}/").status_code, 404)

    def test_subscription_goes_to_transaction_owner_not_caller(self):
        self.start()
        # callback ناشناس است؛ اشتراک باید مال صاحب تراکنش باشد
        self.cb()
        self.assertEqual(UserSubscription.objects.get().user_id, self.user.id)
        self.assertFalse(UserSubscription.objects.filter(user=self.other).exists())

    @override_settings(PAYMENT_RESULT_REDIRECT_URL="https://app.example/payment-result")
    def test_browser_redirect_after_callback(self):
        self.start()
        r = self.cb()
        self.assertEqual(r.status_code, 302)
        self.assertIn("status=success", r["Location"])
        self.assertTrue(r["Location"].startswith("https://app.example/payment-result?"))

    @override_settings(PAYMENT_PROVIDER="")
    def test_disabled_gateway_never_activates(self):
        self.assertEqual(self.start().status_code, 503)
        self.assertFalse(UserSubscription.objects.exists())


# ───────────────────────── ZarinPal adapter (mock HTTP) ─────────────────────────
class _Resp:
    def __init__(self, body):
        self._b = json.dumps(body).encode()
    def read(self): return self._b
    def __enter__(self): return self
    def __exit__(self, *a): return False


class ZarinPalAdapterTests(TestCase):
    MERCHANT = "00000000-0000-0000-0000-000000000000"

    def setUp(self):
        self.p = ZarinPalProvider(self.MERCHANT, sandbox=True, timeout=3)
        user = User.objects.create_user(phone_number="09230000001", password="StrongPass123", gender="male")
        plan = Plan.objects.create(name="P", price=250000, duration_days=30, token_count=3)
        self.txn = PaymentTransaction.objects.create(user=user, plan=plan, amount=250000, provider="zarinpal", authority="A000123")

    def _patch(self, body=None, exc=None):
        calls = []
        def fake(req, timeout=None):
            calls.append((req.full_url, json.loads(req.data)))
            if exc:
                raise exc
            return _Resp(body)
        return mock.patch("urllib.request.urlopen", fake), calls

    def test_initiate_request_shape_and_redirect(self):
        patch, calls = self._patch({"data": {"code": 100, "authority": "A000999"}, "errors": []})
        with patch:
            r = self.p.initiate(self.txn, "https://api.example/cb")
        url, body = calls[0]
        self.assertEqual(url, "https://sandbox.zarinpal.com/pg/v4/payment/request.json")
        self.assertEqual((body["amount"], body["currency"], body["callback_url"]), (250000, "IRT", "https://api.example/cb"))
        self.assertEqual(body["merchant_id"], self.MERCHANT)
        self.assertEqual((r.authority, r.redirect_url), ("A000999", "https://sandbox.zarinpal.com/pg/StartPay/A000999"))

    def test_initiate_rejection_and_network_error_raise_gateway_error(self):
        patch, _ = self._patch({"data": [], "errors": {"code": -9, "message": "validation"}})
        with patch, self.assertRaises(payments.GatewayError):
            self.p.initiate(self.txn, "x")
        patch, _ = self._patch(exc=urllib.error.URLError("timeout"))
        with patch, self.assertRaises(payments.GatewayError):
            self.p.initiate(self.txn, "x")

    def test_verify_success_codes_100_and_101(self):
        for code in (100, 101):
            patch, calls = self._patch({"data": {"code": code, "ref_id": 777}, "errors": []})
            with patch:
                v = self.p.verify(self.txn)
            self.assertEqual((v.ok, v.amount, v.ref_id), (True, 250000, "777"))
            self.assertEqual(calls[0][1], {"merchant_id": self.MERCHANT, "amount": 250000, "authority": "A000123"})

    def test_verify_failure_code_is_not_ok(self):
        patch, _ = self._patch({"data": [], "errors": {"code": -50, "message": "amount mismatch"}})
        with patch:
            v = self.p.verify(self.txn)
        self.assertFalse(v.ok)

    def test_verify_network_or_malformed_is_unknown_not_failed(self):
        patch, _ = self._patch(exc=TimeoutError())
        with patch, self.assertRaises(payments.GatewayError):
            self.p.verify(self.txn)
        patch, _ = self._patch({"unexpected": True})
        with patch, self.assertRaises(payments.GatewayError):
            self.p.verify(self.txn)

    def test_http_error_with_json_body_is_a_logical_failure(self):
        body = json.dumps({"data": [], "errors": {"code": -51, "message": "failed"}}).encode()
        exc = urllib.error.HTTPError("u", 400, "bad", {}, io.BytesIO(body))
        patch, _ = self._patch(exc=exc)
        with patch:
            self.assertFalse(self.p.verify(self.txn).ok)

    def test_authority_extracted_and_status_param_ignored(self):
        from rest_framework.test import APIRequestFactory
        from rest_framework.request import Request
        req = Request(APIRequestFactory().get("/cb", {"Authority": "A1", "Status": "NOK"}))
        self.assertEqual(self.p.extract_authority(req), "A1")

    @override_settings(PAYMENT_PROVIDER="zarinpal", ZARINPAL_MERCHANT_ID="", )
    def test_not_enabled_without_merchant_id(self):
        with self.assertRaises(payments.PaymentUnavailable):
            payments.get_provider()

    @override_settings(PAYMENT_PROVIDER="zarinpal", ZARINPAL_MERCHANT_ID="m", ZARINPAL_SANDBOX=True)
    def test_enabled_from_env_settings_and_end_to_end_with_mock_gateway(self):
        prov = payments.get_provider()
        self.assertIsInstance(prov, ZarinPalProvider)
        user = self.txn.user
        plan = Plan.objects.create(name="E2E", price=120000, duration_days=10, token_count=2)

        def fake(req, timeout=None):
            if "request.json" in req.full_url:
                return _Resp({"data": {"code": 100, "authority": "AE2E"}, "errors": []})
            return _Resp({"data": {"code": 100, "ref_id": 4242}, "errors": []})

        c = APIClient(); c.force_authenticate(user)
        with mock.patch("urllib.request.urlopen", fake):
            r = c.post("/api/subscriptions/purchase/", {"plan_id": plan.id}, format="json")
            self.assertEqual(r.status_code, 202, r.data)
            self.assertIn("sandbox.zarinpal.com/pg/StartPay/AE2E", r.data["redirect_url"])
            cb = APIClient().get("/api/subscriptions/payments/callback/zarinpal/", {"Authority": "AE2E", "Status": "OK"})
        self.assertEqual(cb.status_code, 200)
        self.assertEqual(UserSubscription.objects.get(user=user, plan=plan).paid_amount, 120000)
        self.assertEqual(PaymentTransaction.objects.get(authority="AE2E").provider_ref, "4242")
