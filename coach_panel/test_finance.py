from django.test import TestCase
from rest_framework.test import APIClient

from gym.models import Gym, GymCoach
from gym_panel.coach_models import CoachStudent
from users.models import User


class CoachFinanceTests(TestCase):
    def setUp(self):
        self.gym = Gym.objects.create(name="الف", address="a", phone="1", latitude=35.7, longitude=51.4)
        self.u = User.objects.create_user(phone_number="09310000011", password="StrongPass123", gender="male", is_staff_user=True)
        self.coach = GymCoach.objects.create(gym=self.gym, user=self.u, full_name="مربی", specialty="", is_active=True)
        u2 = User.objects.create_user(phone_number="09310000012", password="StrongPass123", gender="male", is_staff_user=True)
        self.other_coach = GymCoach.objects.create(gym=self.gym, user=u2, full_name="دیگری", specialty="", is_active=True)
        self.st = CoachStudent.objects.create(coach=self.coach, gym=self.gym, full_name="علی")
        self.st2 = CoachStudent.objects.create(coach=self.coach, gym=self.gym, full_name="رضا")
        self.foreign = CoachStudent.objects.create(coach=self.other_coach, gym=self.gym, full_name="غریبه")
        self.c = APIClient(); self.c.force_authenticate(self.u)
        self.base = f"/api/coach-panel/gyms/{self.gym.id}/finance/"

    def test_fees_payments_and_summary(self):
        r = self.c.post(self.base + "fees/", {"student": self.st.id, "title": "شهریه آبان", "amount": 1500000}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        fee = r.data["id"]
        r = self.c.post(self.base + "payments/", {"student": self.st.id, "fee": fee, "amount": 1000000, "paid_at": "2026-11-01", "method": "card"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.c.post(self.base + "fees/", {"student": self.st2.id, "title": "برنامه", "amount": 500000}, format="json")
        s = self.c.get(self.base + "summary/").data
        self.assertEqual((s["total_due"], s["total_paid"], s["outstanding"], s["debtors"]), (2000000, 1000000, 1000000, 2))
        row = next(x for x in s["students"] if x["student"] == self.st.id)
        self.assertEqual(row["balance"], 500000)
        d = self.c.get(self.base + f"fees/?student_id={self.st.id}").data
        items = d["results"] if isinstance(d, dict) else d
        self.assertEqual([(f["title"], f["paid"]) for f in items], [("شهریه آبان", 1000000)])

    def test_rejects_foreign_student_and_bad_amount_and_mismatched_fee(self):
        self.assertEqual(self.c.post(self.base + "fees/", {"student": self.foreign.id, "title": "x", "amount": 10}, format="json").status_code, 403)
        self.assertEqual(self.c.post(self.base + "fees/", {"student": self.st.id, "title": "x", "amount": 0}, format="json").status_code, 400)
        fee = self.c.post(self.base + "fees/", {"student": self.st.id, "title": "x", "amount": 10}, format="json").data["id"]
        r = self.c.post(self.base + "payments/", {"student": self.st2.id, "fee": fee, "amount": 5, "paid_at": "2026-11-01"}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_other_coach_cannot_see_records(self):
        self.c.post(self.base + "fees/", {"student": self.st.id, "title": "x", "amount": 10}, format="json")
        o = APIClient(); o.force_authenticate(self.other_coach.user)
        d = o.get(self.base + "fees/").data
        items = d["results"] if isinstance(d, dict) else d
        self.assertEqual(items, [])


class CoachAppointmentTests(CoachFinanceTests.__base__):
    def setUp(self):
        CoachFinanceTests.setUp(self)
        self.url = f"/api/coach-panel/gyms/{self.gym.id}/appointments/"

    def test_create_filter_by_day_and_mark_done(self):
        r = self.c.post(self.url, {"student": self.st.id, "starts_at": "2026-11-16T16:00:00+03:30", "title": "پایین‌تنه"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.c.post(self.url, {"student": self.st2.id, "starts_at": "2026-11-17T10:00:00+03:30"}, format="json")
        day = self.c.get(self.url + "?date=2026-11-16").data
        self.assertEqual([a["student_name"] for a in day], ["علی"])
        r = self.c.patch(f"{self.url}{day[0]['id']}/", {"done": True}, format="json")
        self.assertTrue(r.data["done"])

    def test_foreign_student_rejected_and_isolated(self):
        self.assertEqual(self.c.post(self.url, {"student": self.foreign.id, "starts_at": "2026-11-16T16:00:00Z"}, format="json").status_code, 403)
        self.c.post(self.url, {"student": self.st.id, "starts_at": "2026-11-16T16:00:00Z"}, format="json")
        o = APIClient(); o.force_authenticate(self.other_coach.user)
        self.assertEqual(o.get(self.url).data, [])
