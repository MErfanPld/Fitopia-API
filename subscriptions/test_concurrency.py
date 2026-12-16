"""
هم‌زمانی واقعی فقط با PostgreSQL قابل اثبات است (select_for_update روی SQLite بی‌اثر است).
این تست‌ها روی SQLite به‌صراحت skip می‌شوند و باید روی پایگاه‌دادهٔ production-like اجرا شوند.
"""
import threading
from unittest import skipUnless

from django.db import connection, connections
from django.test import TransactionTestCase, override_settings
from rest_framework.test import APIClient

from subscriptions.models import Plan, UserSubscription
from users.models import User


@skipUnless(connection.vendor == "postgresql", "نیازمند PostgreSQL (قفل ردیف روی SQLite اثر ندارد)")
class ConcurrentPurchaseTests(TransactionTestCase):
    def test_parallel_free_plan_purchase_creates_one_subscription(self):
        user = User.objects.create_user(phone_number="09111111111", password="StrongPass123", gender="male")
        plan = Plan.objects.create(name="F", price=0, duration_days=7, token_count=2)
        results = []

        def go():
            try:
                c = APIClient(); c.force_authenticate(user)
                results.append(c.post("/api/subscriptions/purchase/", {"plan_id": plan.id}, format="json").status_code)
            finally:
                connections.close_all()

        threads = [threading.Thread(target=go) for _ in range(8)]
        [t.start() for t in threads]; [t.join() for t in threads]
        self.assertEqual(UserSubscription.objects.filter(user=user).count(), 1)
        self.assertEqual(sorted(results).count(201), 1)


@skipUnless(connection.vendor == "postgresql", "نیازمند PostgreSQL")
class ConcurrentTokenAndPaymentTests(TransactionTestCase):
    def _run_parallel(self, fn, n=8):
        out = []

        def wrap():
            try:
                out.append(fn())
            finally:
                connections.close_all()

        ts = [threading.Thread(target=wrap) for _ in range(n)]
        [t.start() for t in ts]; [t.join() for t in ts]
        return out

    def test_parallel_token_consumption_respects_quota(self):
        from gym.models import Gym, Sport, SportCategory
        from tokens.models import GymToken
        user = User.objects.create_user(phone_number="09112222222", password="StrongPass123", gender="male")
        plan = Plan.objects.create(name="P", price=0, duration_days=7, token_count=2)
        sub = UserSubscription(user=user, plan=plan, paid_amount=0); sub.save()
        gyms = [Gym.objects.create(name=f"G{i}", address="a", phone="1", latitude=1, longitude=1) for i in range(6)]
        plan.gyms.add(*gyms)
        sport = Sport.objects.create(name="یوگا", category=SportCategory.objects.create(title="عمومی", slug="all"))
        for gym in gyms:
            gym.sports.add(sport)
            plan.sport_access.create(gym=gym, sport=sport)
        toks = [GymToken.objects.create(subscription=sub, gym=g) for g in gyms]
        it = iter(toks)
        lock = threading.Lock()

        def go():
            with lock:
                t = next(it)
            return t.use(sport_id=sport.pk)

        res = self._run_parallel(go, n=6)
        sub.refresh_from_db()
        self.assertEqual(sorted(res).count(True), 2)
        self.assertEqual(sub.tokens_used, 2)

    @override_settings(PAYMENT_PROVIDER="fakepg")
    def test_parallel_callbacks_activate_once(self):
        from subscriptions import payments
        from subscriptions.models import PaymentTransaction

        class P(payments.PaymentProvider):
            name = "fakepg"
            def initiate(self, txn, cb): return payments.InitiateResult("A1", "x")
            def extract_authority(self, r): return "A1"
            def verify(self, txn): return payments.VerifyResult(True, txn.amount, "R")

        payments.PROVIDERS["fakepg"] = P()
        try:
            user = User.objects.create_user(phone_number="09113333333", password="StrongPass123", gender="male")
            plan = Plan.objects.create(name="P", price=1000, duration_days=7, token_count=2)
            txn = PaymentTransaction.objects.create(user=user, plan=plan, amount=1000, provider="fakepg", authority="A1")
            self._run_parallel(lambda: payments.verify_and_activate(txn.pk).status, n=6)
            self.assertEqual(UserSubscription.objects.filter(user=user).count(), 1)
        finally:
            payments.PROVIDERS.pop("fakepg", None)
