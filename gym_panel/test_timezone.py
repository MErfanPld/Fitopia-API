"""مرز روز در Asia/Tehran (UTC+3:30، بدون DST از ۱۴۰۱) برای آمار حضور/مالی/مربی."""
from datetime import date, datetime, timezone as tz
from unittest import mock

from django.conf import settings
from django.test import TestCase
from rest_framework.test import APIClient

from coach_panel.models import WorkoutSession
from gym.models import Gym, GymCoach
from gym_panel.coach_models import CoachStudent
from gym_panel.models import FinanceTransaction, GymCustomer, GymStaffAccess, GymVisit
from users.models import User

# ۰۰:۳۰ ۱۱ دی ۱۴۰۴ تهران (۱ ژانویه ۲۰۲۶ ۰۰:۳۰ به وقت محلی = ۳۱ دسامبر ۲۱:۰۰ UTC)
LATE = datetime(2025, 12, 31, 21, 0, tzinfo=tz.utc)


class TehranBoundaryTests(TestCase):
    def setUp(self):
        self.assertEqual(settings.TIME_ZONE, "Asia/Tehran")
        self.assertTrue(settings.USE_TZ)
        self.gym = Gym.objects.create(name="G", address="a", phone="1", latitude=1, longitude=1)
        self.owner = User.objects.create_user(phone_number="09190000001", password="StrongPass123", gender="male", is_staff_user=True)
        GymStaffAccess.objects.create(user=self.owner, gym=self.gym, role="owner")
        self.c = APIClient(); self.c.force_authenticate(self.owner)

    def test_payment_transaction_dated_with_tehran_day(self):
        cust = GymCustomer.objects.create(gym=self.gym, full_name="A", phone="1", join_date=date(2026, 1, 1), source="manual")
        with mock.patch("django.utils.timezone.now", return_value=LATE):
            r = self.c.post(f"/api/gym-panel/gyms/{self.gym.id}/finance/payments/",
                            {"customer": cust.id, "total_price": 100, "amount_paid": 100}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(FinanceTransaction.objects.get().date, date(2026, 1, 1))  # نه ۳۱ دسامبر

    def test_finance_report_daily_uses_local_day(self):
        FinanceTransaction.objects.create(gym=self.gym, type="income", category="other_income", amount=500, date=date(2026, 1, 1))
        with mock.patch("django.utils.timezone.now", return_value=LATE):
            r = self.c.get(f"/api/gym-panel/gyms/{self.gym.id}/finance/reports/")
        self.assertEqual(r.data["daily"]["income"], 500)

    def test_attendance_today_and_stats_use_local_day(self):
        with mock.patch("django.utils.timezone.now", return_value=LATE):
            GymVisit.objects.create(gym=self.gym, price=0, source="manual")
            st = self.c.get(f"/api/gym-panel/gyms/{self.gym.id}/attendance/stats/").data
            lst = self.c.get(f"/api/gym-panel/gyms/{self.gym.id}/attendance/?today=1")
        self.assertEqual(st["today_visits"], 1)
        self.assertEqual(st["month_visits"], 1)
        self.assertEqual(len(lst.json()), 1)

    def test_coach_progress_chart_dates_are_local(self):
        u = User.objects.create_user(phone_number="09190000002", password="StrongPass123", gender="male", is_staff_user=True)
        GymStaffAccess.objects.create(user=u, gym=self.gym, role="coach")
        coach = GymCoach.objects.create(gym=self.gym, user=u, full_name="C", specialty="x")
        st = CoachStudent.objects.create(coach=coach, gym=self.gym, full_name="S")
        WorkoutSession.objects.create(coach=coach, student=st, gym=self.gym, title="w", performed_at=LATE)
        c = APIClient(); c.force_authenticate(u)
        with mock.patch("django.utils.timezone.now", return_value=LATE):
            d = c.get(f"/api/coach-panel/gyms/{self.gym.id}/progress/").json()
        self.assertEqual(d["workout_volume"][0]["date"], "2026-01-01")
