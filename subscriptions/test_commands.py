from datetime import timedelta
from io import StringIO
from unittest import mock

from django.core.management import CommandError, call_command
from django.test import TestCase
from django.utils import timezone

from gym.models import Gym
from subscriptions.models import Plan, UserDiscountProfile, UserSubscription
from tokens.models import GymToken
from users.models import User


class ExpireSubscriptionsCommandTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(phone_number="09160000001", password="StrongPass123", gender="male")
        self.plan = Plan.objects.create(name="P", price=1, duration_days=30, token_count=10)

    def _sub(self, end_delta, status="active", used=0):
        s = UserSubscription(user=self.user, plan=self.plan, paid_amount=1)
        s.save()
        UserSubscription.objects.filter(pk=s.pk).update(
            end_date=timezone.now() + end_delta, status=status, tokens_used=used)
        s.refresh_from_db()
        return s

    def test_only_eligible_processed_and_repeat_is_idempotent(self):
        expired = self._sub(-timedelta(seconds=1), used=4)      # گذشته
        valid = self._sub(timedelta(hours=1), used=0)           # معتبر
        cancelled = self._sub(-timedelta(days=2), status="cancelled")
        already = self._sub(-timedelta(days=2), status="expired")
        for _ in range(3):
            call_command("expire_subscriptions", stdout=StringIO())
        for o in (expired, valid, cancelled, already):
            o.refresh_from_db()
        self.assertEqual(expired.status, "expired")
        self.assertEqual(expired.leftover_tokens, 6)
        self.assertEqual((valid.status, cancelled.status, already.status), ("active", "cancelled", "expired"))
        prof = UserDiscountProfile.objects.get(user=self.user)
        self.assertEqual(prof.discount_amount, 6 * 5000)  # فقط یک‌بار
        self.assertEqual(prof.accumulated_leftover_tokens, 6)

    def test_expire_method_is_idempotent_even_on_stale_instance(self):
        s = self._sub(-timedelta(seconds=1), used=0)
        stale = UserSubscription.objects.get(pk=s.pk)
        self.assertTrue(s.expire())
        self.assertFalse(stale.expire())  # نمونهٔ قدیمی هم دوباره تخفیف نمی‌دهد
        self.assertEqual(UserDiscountProfile.objects.get(user=self.user).discount_amount, 50000)

    def test_dry_run_changes_nothing(self):
        s = self._sub(-timedelta(seconds=5))
        out = StringIO()
        call_command("expire_subscriptions", "--dry-run", stdout=out)
        s.refresh_from_db()
        self.assertEqual(s.status, "active")
        self.assertIn("1 subscription", out.getvalue())

    def test_failure_is_logged_and_exit_nonzero_but_others_processed(self):
        a = self._sub(-timedelta(seconds=5)); b = self._sub(-timedelta(seconds=5))
        real = UserSubscription.expire
        def flaky(self_):
            if self_.pk == a.pk:
                raise RuntimeError("boom")
            return real(self_)
        with mock.patch.object(UserSubscription, "expire", flaky):
            with self.assertLogs("subscriptions.management.commands.expire_subscriptions", "ERROR"):
                with self.assertRaises(CommandError):
                    call_command("expire_subscriptions", stdout=StringIO())
        a.refresh_from_db(); b.refresh_from_db()
        self.assertEqual((a.status, b.status), ("active", "expired"))

    def test_tehran_midnight_boundary_uses_absolute_time(self):
        # ۲۴:۰۰ تهران = ۲۰:۳۰ UTC؛ اشتراکی که ۲۰:۲۹ UTC تمام می‌شود در ۲۰:۳۰ UTC منقضی است
        from datetime import datetime, timezone as tz
        end = datetime(2026, 1, 10, 20, 29, tzinfo=tz.utc)
        s = self._sub(timedelta(0))
        UserSubscription.objects.filter(pk=s.pk).update(end_date=end)
        with mock.patch("django.utils.timezone.now", return_value=datetime(2026, 1, 10, 20, 28, tzinfo=tz.utc)):
            call_command("expire_subscriptions", stdout=StringIO())
        s.refresh_from_db(); self.assertEqual(s.status, "active")
        with mock.patch("django.utils.timezone.now", return_value=datetime(2026, 1, 10, 20, 30, tzinfo=tz.utc)):
            call_command("expire_subscriptions", stdout=StringIO())
        s.refresh_from_db(); self.assertEqual(s.status, "expired")


class ExpireGymTokensCommandTests(TestCase):
    def setUp(self):
        u = User.objects.create_user(phone_number="09160000002", password="StrongPass123", gender="male")
        plan = Plan.objects.create(name="P", price=1, duration_days=30, token_count=10)
        self.sub = UserSubscription(user=u, plan=plan, paid_amount=1); self.sub.save()
        self.gym = Gym.objects.create(name="G", address="a", phone="1", latitude=1, longitude=1)

    def _tok(self, delta, status="active"):
        t = GymToken.objects.create(subscription=self.sub, gym=self.gym)
        GymToken.objects.filter(pk=t.pk).update(valid_until=timezone.now() + delta, status=status)
        return t

    def test_only_overdue_active_tokens_expire(self):
        old = self._tok(-timedelta(minutes=1))
        fresh = self._tok(timedelta(minutes=10))
        used = self._tok(-timedelta(hours=1), status="used")
        for _ in range(2):
            call_command("expire_gym_tokens", stdout=StringIO())
        for t in (old, fresh, used):
            t.refresh_from_db()
        self.assertEqual((old.status, fresh.status, used.status), ("expired", "active", "used"))
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.tokens_used, 0)  # انقضای توکن اعتبار اشتراک را کم نمی‌کند

    def test_failure_nonzero_exit(self):
        self._tok(-timedelta(minutes=1)); self._tok(-timedelta(minutes=2))
        with mock.patch("tokens.management.commands.expire_gym_tokens.delete_token", side_effect=RuntimeError("redis")):
            with self.assertLogs("tokens.management.commands.expire_gym_tokens", "ERROR"):
                with self.assertRaises(CommandError):
                    call_command("expire_gym_tokens", stdout=StringIO())
        # وضعیت DB با وجود خطای Redis ثبت شده است
        self.assertEqual(GymToken.objects.filter(status="expired").count(), 2)
