"""Vandar IPG v4 adapter (mock HTTP) + end-to-end purchase through the real callback views.
⚠️ Not run against the real gateway; the first live payment must be a small one on the server."""
import io
import json
import urllib.error
from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from coach_panel.models import CoachPlan, CoachPlanPayment
from subscriptions.gateways.vandar import VandarProvider
from subscriptions.models import PaymentTransaction, Plan, UserSubscription
from subscriptions.payments import GatewayError
from users.models import User


class _Resp:
    def __init__(self, body, status=200):
        self._b = json.dumps(body).encode()
        self.status = status
    def read(self): return self._b
    def __enter__(self): return self
    def __exit__(self, *a): return False


def fake_http(routes, calls):
    """routes: path → body | (http_code, body) | Exception"""
    def fake(req, timeout=None):
        path = req.full_url.replace("https://ipg.vandar.io", "")
        calls.append((path, json.loads(req.data)))
        r = routes[path]
        if isinstance(r, Exception):
            raise r
        code, body = r if isinstance(r, tuple) else (200, r)
        if code >= 400:
            raise urllib.error.HTTPError(req.full_url, code, "err", {}, io.BytesIO(json.dumps(body).encode()))
        return _Resp(body, code)
    return mock.patch("urllib.request.urlopen", fake)


class VandarAdapterTests(TestCase):
    def setUp(self):
        self.p = VandarProvider("KEY-123", timeout=3)
        self.user = User.objects.create_user(phone_number="09240000001", password="StrongPass123", gender="male")
        plan = Plan.objects.create(name="ماهانه", price=150000, duration_days=30, token_count=3)
        self.txn = PaymentTransaction.objects.create(user=self.user, plan=plan, amount=150000, provider="vandar", authority="TOK1")

    def test_send_converts_toman_to_rial_and_redirects(self):
        calls = []
        with fake_http({"/api/v4/send": {"status": 1, "token": "TOK9"}}, calls):
            r = self.p.initiate(self.txn, "https://api.example/cb/vandar/")
        path, body = calls[0]
        self.assertEqual((path, body["amount"], body["api_key"], body["mobile_number"]), ("/api/v4/send", 1500000, "KEY-123", "09240000001"))
        self.assertEqual(body["factorNumber"], f"paymenttransaction-{self.txn.pk}")
        self.assertEqual((r.authority, r.redirect_url), ("TOK9", "https://ipg.vandar.io/v4/TOK9"))

    def test_send_rejections(self):
        with fake_http({"/api/v4/send": (422, {"status": 0, "errors": ["IPG_DAILY_TRANSACTION_AMOUNT_LIMIT_EXCEEDED"]})}, []):
            with self.assertRaises(GatewayError) as cm:
                self.p.initiate(self.txn, "https://x/cb")
        self.assertIn("سقف مبلغ", cm.exception.user_message)
        with fake_http({"/api/v4/send": TimeoutError()}, []):
            self.assertRaises(GatewayError, self.p.initiate, self.txn, "https://x/cb")
        with fake_http({"/api/v4/send": (500, {})}, []):
            self.assertRaises(GatewayError, self.p.initiate, self.txn, "https://x/cb")

    def test_verify_success_requires_exact_rial_amount_and_trans_id(self):
        with fake_http({"/api/v4/verify": {"status": 1, "amount": "1500000.00", "realAmount": 1495000, "transId": 777}}, []):
            r = self.p.verify(self.txn)
        self.assertEqual((r.ok, r.amount, r.ref_id), (True, 150000, "777"))
        # amount in toman / underpaid / missing transId ⇒ not ok
        for amount, tid in (("150000", 777), (1499990, 777), (1500000, None)):
            with fake_http({"/api/v4/verify": {"status": 1, "amount": amount, "transId": tid}}, []):
                self.assertFalse(self.p.verify(self.txn).ok)

    def test_verify_failure_and_already_verified_case(self):
        calls = []
        with fake_http({"/api/v4/verify": (422, {"status": 0, "errors": ["failed"]}),
                        "/api/v4/transaction": {"status": 0, "errors": ["not paid"]}}, calls):
            self.assertFalse(self.p.verify(self.txn).ok)
        self.assertEqual([c[0] for c in calls], ["/api/v4/verify", "/api/v4/transaction"])
        # verify refused but bank shows the payment (earlier verify answered, response lost) ⇒ stays pending
        with fake_http({"/api/v4/verify": (422, {"status": 0, "errors": ["already verified"]}),
                        "/api/v4/transaction": {"status": 1, "amount": 1500000, "transId": 777}}, []):
            self.assertRaises(GatewayError, self.p.verify, self.txn)
        with fake_http({"/api/v4/verify": ConnectionResetError()}, []):
            self.assertRaises(GatewayError, self.p.verify, self.txn)


@override_settings(PAYMENT_MODE="production", PAYMENT_PROVIDER="vandar", VANDAR_API_KEY="KEY-123")
class VandarPurchaseFlowTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(phone_number="09240000002", password="StrongPass123", gender="female")
        self.c = APIClient(); self.c.force_authenticate(self.user)
        self.plan = Plan.objects.create(name="ماهانه", price=1000, duration_days=30, token_count=3)

    def test_member_subscription_paid_only_after_verify(self):
        with fake_http({"/api/v4/send": {"status": 1, "token": "T-SUB"}}, []):
            r = self.c.post("/api/subscriptions/purchase/", {"plan_id": self.plan.id}, format="json")
        self.assertEqual(r.status_code, 202, r.data)
        self.assertEqual(r.data["redirect_url"], "https://ipg.vandar.io/v4/T-SUB")
        anon = APIClient()
        # browser says OK but Vandar verify fails ⇒ not activated
        with fake_http({"/api/v4/verify": (422, {"status": 0, "errors": ["x"]}), "/api/v4/transaction": {"status": 0}}, []):
            anon.get("/api/subscriptions/payments/callback/vandar/?token=T-SUB&payment_status=OK")
        self.assertEqual(PaymentTransaction.objects.get(authority="T-SUB").status, "failed")
        self.assertFalse(UserSubscription.objects.filter(user=self.user).exists())

    def test_member_subscription_success_and_replay(self):
        with fake_http({"/api/v4/send": {"status": 1, "token": "T-OK"}}, []):
            self.c.post("/api/subscriptions/purchase/", {"plan_id": self.plan.id}, format="json")
        calls = []
        with fake_http({"/api/v4/verify": {"status": 1, "amount": 10000, "transId": 55}}, calls):
            r = APIClient().get("/api/subscriptions/payments/callback/vandar/?token=T-OK&payment_status=OK")
            APIClient().get("/api/subscriptions/payments/callback/vandar/?token=T-OK&payment_status=OK")
        self.assertEqual(r.status_code, 200)
        txn = PaymentTransaction.objects.get(authority="T-OK")
        self.assertEqual((txn.status, txn.provider_ref), ("paid", "55"))
        self.assertEqual(UserSubscription.objects.filter(user=self.user).count(), 1)
        self.assertEqual(len(calls), 1)  # verify called once; replay is idempotent

    def test_coach_plan_purchase(self):
        self.c.post("/api/coach-panel/onboard/", {"full_name": "مربی وندار"}, format="json")
        pro = CoachPlan.objects.get(code="pro")
        pro.price, pro.is_active = 2000, True
        pro.save()
        sent = []
        with fake_http({"/api/v4/send": {"status": 1, "token": "T-COACH"}}, sent):
            r = self.c.post("/api/coach-panel/billing/purchase/", {"plan_id": pro.id}, format="json")
        self.assertEqual((r.status_code, r.data["redirect_url"]), (202, "https://ipg.vandar.io/v4/T-COACH"))
        self.assertEqual(sent[0][1]["amount"], 20000)
        with fake_http({"/api/v4/verify": {"status": 1, "amount": 20000, "transId": 91}}, []):
            APIClient().get("/api/coach-panel/billing/callback/vandar/?token=T-COACH&payment_status=OK")
        self.assertEqual(CoachPlanPayment.objects.get(authority="T-COACH").status, "paid")
        self.assertEqual(self.c.get("/api/coach-panel/billing/").data["plan"]["code"], "pro")

    @override_settings(VANDAR_API_KEY="")
    def test_missing_key_disables_gateway(self):
        r = self.c.post("/api/subscriptions/purchase/", {"plan_id": self.plan.id}, format="json")
        self.assertEqual(r.status_code, 503)
