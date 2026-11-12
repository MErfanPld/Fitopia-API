from datetime import timedelta

from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from subscriptions import services
from subscriptions.models import Plan, UserSubscription
from users.models import User


class ReservedQueueTests(TestCase):
    def setUp(self):
        cache.clear()
        self.u = User.objects.create_user(phone_number="09270000001", password="StrongPass123", gender="male")
        self.a = Plan.objects.create(name="A", price=0, duration_days=30, token_count=3)
        self.b = Plan.objects.create(name="B", price=0, duration_days=90, token_count=10)
        self.c = Plan.objects.create(name="C", price=0, duration_days=7, token_count=1)
        self.api = APIClient(); self.api.force_authenticate(self.u)

    def buy(self, plan):
        return services.merge_purchase_into_active(self.u, plan, 0, 0)[0]

    def test_first_active_then_reserved_in_order(self):
        s1, s2, s3 = self.buy(self.a), self.buy(self.b), self.buy(self.c)
        self.assertEqual([s1.status, s2.status, s3.status], ["active", "reserved", "reserved"])
        d = self.api.get("/api/subscriptions/my/").data
        self.assertEqual((d["plan_name"], d["tokens_remaining"], d["days_remaining"]), ("A", 3, 29))
        self.assertEqual([r["plan_name"] for r in d["reserved"]], ["B", "C"])
        self.assertEqual(d["reserved"][0]["duration_days"], 90)

    def test_reserved_activates_with_full_duration_when_current_expires(self):
        s1, s2 = self.buy(self.a), self.buy(self.b)
        UserSubscription.objects.filter(pk=s1.pk).update(end_date=timezone.now() - timedelta(minutes=1))
        d = self.api.get("/api/subscriptions/my/").data
        s1.refresh_from_db(); s2.refresh_from_db()
        self.assertEqual((s1.status, s2.status), ("expired", "active"))
        self.assertEqual((d["plan_name"], d["days_remaining"], d["tokens_remaining"]), ("B", 89, 10))
        self.assertEqual(d["reserved"], [])

    def test_reserved_activates_when_credits_run_out(self):
        s1, s2 = self.buy(self.a), self.buy(self.b)
        UserSubscription.objects.filter(pk=s1.pk).update(tokens_used=3)
        cur = services.sync_user_subscriptions(self.u)
        self.assertEqual(cur.pk, s2.pk)
        s1.refresh_from_db(); self.assertEqual(s1.status, "expired")

    def test_exhausted_without_reserve_stays_and_new_purchase_replaces_it(self):
        s1 = self.buy(self.a)
        UserSubscription.objects.filter(pk=s1.pk).update(tokens_used=3)
        self.assertEqual(services.sync_user_subscriptions(self.u).pk, s1.pk)
        s2 = self.buy(self.b)
        s1.refresh_from_db()
        self.assertEqual((s1.status, s2.status), ("expired", "active"))

    def test_legacy_stacked_actives_are_normalised(self):
        rows = [UserSubscription.objects.create(user=self.u, plan=p, paid_amount=0) for p in (self.a, self.b, self.c)]
        services.sync_user_subscriptions(self.u)
        self.assertEqual([UserSubscription.objects.get(pk=r.pk).status for r in rows], ["active", "reserved", "reserved"])
        services.sync_user_subscriptions(self.u)  # idempotent
        self.assertEqual(UserSubscription.objects.filter(user=self.u, status="active").count(), 1)

    def test_cron_expire_promotes_reserved(self):
        s1, s2 = self.buy(self.a), self.buy(self.b)
        UserSubscription.objects.filter(pk=s1.pk).update(end_date=timezone.now() - timedelta(minutes=1))
        from io import StringIO
        call_command("expire_subscriptions", stdout=StringIO())
        s2.refresh_from_db(); self.assertEqual(s2.status, "active")

    def test_history_lists_all_with_status(self):
        self.buy(self.a); self.buy(self.b)
        h = self.api.get("/api/subscriptions/history/").data
        self.assertEqual(sorted(x["status"] for x in h), ["active", "reserved"])

    def test_reserved_plan_gyms_are_not_accessible_until_active(self):
        from gym.models import Gym
        g = Gym.objects.create(name="G", address="a", phone="1", latitude=35.7, longitude=51.4)
        self.b.gyms.add(g)
        self.buy(self.a); self.buy(self.b)
        self.assertEqual(self.api.get(f"/api/gym/{g.id}/sports-access/").data["access_reason"], "gym_not_in_plan")
