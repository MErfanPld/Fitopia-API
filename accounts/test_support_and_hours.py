from datetime import datetime, time, timezone as tz

from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import SupportTicket
from gym.models import Gym
from users.models import User


class SupportTicketTests(TestCase):
    def setUp(self):
        cache.clear()
        self.u = User.objects.create_user(phone_number="09280000001", password="StrongPass123", gender="male")
        self.o = User.objects.create_user(phone_number="09280000002", password="StrongPass123", gender="male")
        self.c = APIClient(); self.c.force_authenticate(self.u)

    def test_create_list_own_only_and_validation(self):
        r = self.c.post("/api/accounts/support-tickets/", {"subject": " مشکل ورود ", "message": "نمی‌توانم وارد شوم"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual((r.data["subject"], r.data["status"]), ("مشکل ورود", "open"))
        SupportTicket.objects.create(user=self.o, subject="x", message="yyyyy")
        self.assertEqual(len(self.c.get("/api/accounts/support-tickets/").data), 1)
        self.assertEqual(self.c.post("/api/accounts/support-tickets/", {"subject": "", "message": ""}, format="json").status_code, 400)
        self.assertEqual(APIClient().post("/api/accounts/support-tickets/", {"subject": "a", "message": "bbbbb"}, format="json").status_code, 401)

    def test_client_cannot_set_status_or_reply(self):
        r = self.c.post("/api/accounts/support-tickets/", {"subject": "s", "message": "mmmmm", "status": "closed", "admin_reply": "hack"}, format="json")
        t = SupportTicket.objects.get(pk=r.data["id"])
        self.assertEqual((t.status, t.admin_reply), ("open", ""))


def at(h, m, weekday_date):  # Tehran local → aware UTC (Tehran = UTC+3:30)
    y, mo, d = weekday_date
    return datetime(y, mo, d, h, m, tzinfo=tz.utc).replace(tzinfo=None) and datetime(y, mo, d, h, m, tzinfo=tz.utc)


class OpenNowTests(TestCase):
    def mk(self, **kw):
        return Gym.objects.create(name="G", address="a", phone="1", latitude=35.7, longitude=51.4, **kw)

    def local(self, y, mo, d, h, m):
        from django.utils import timezone
        return timezone.make_aware(datetime(y, mo, d, h, m), timezone.get_current_timezone())

    def test_structured_hours(self):
        # 2026-11-14 is Saturday (code 6); 2026-11-13 is Friday (code 5)
        g = self.mk(work_days="6,0,1,2,3,4", open_time=time(8, 0), close_time=time(22, 0))
        self.assertTrue(g.is_open_now(self.local(2026, 11, 14, 10, 0)))
        self.assertFalse(g.is_open_now(self.local(2026, 11, 14, 23, 0)))
        self.assertFalse(g.is_open_now(self.local(2026, 11, 14, 7, 59)))
        self.assertFalse(g.is_open_now(self.local(2026, 11, 13, 10, 0)), "Friday is not a working day")

    def test_manual_switch_overrides_and_unknown_hours(self):
        self.assertFalse(self.mk(is_open=False, open_time=time(0, 0), close_time=time(23, 59)).is_open_now())
        self.assertIsNone(self.mk(working_hours="").is_open_now())

    def test_overnight_shift(self):
        g = self.mk(work_days="6", open_time=time(18, 0), close_time=time(2, 0))
        self.assertTrue(g.is_open_now(self.local(2026, 11, 14, 23, 0)))
        self.assertTrue(g.is_open_now(self.local(2026, 11, 15, 1, 0)), "after midnight belongs to Saturday's shift")
        self.assertFalse(g.is_open_now(self.local(2026, 11, 15, 19, 0)), "Sunday evening is not a working day")

    def test_legacy_text_is_parsed(self):
        g = self.mk(working_hours="شنبه تا پنجشنبه از 08:00 تا 22:00")
        self.assertTrue(g.is_open_now(self.local(2026, 11, 14, 9, 0)))
        self.assertFalse(g.is_open_now(self.local(2026, 11, 13, 9, 0)))
        g2 = self.mk(working_hours="یکشنبه، سه‌شنبه از ۰۹:۰۰ تا ۱۲:۰۰")
        self.assertEqual(g2.working_schedule()[0], {"0", "2"})

    def test_api_exposes_is_open_now(self):
        g = self.mk(work_days="6", open_time=time(0, 0), close_time=time(0, 1))
        r = APIClient().get(f"/api/gym/{g.id}/")
        self.assertIn("is_open_now", r.data)
