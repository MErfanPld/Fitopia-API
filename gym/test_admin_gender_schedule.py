"""Regression coverage for independent gender days, overrides and rate windows."""
from datetime import datetime, time
from unittest.mock import patch

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from gym.models import Gym, GymDayHours, GymPeakWindow
from gym.serializers import GymSerializer, GymDetailSerializer


def at(y, m, d, h, minute=0):
    return timezone.make_aware(datetime(y, m, d, h, minute), timezone.get_current_timezone())


class GenderScheduleTests(TestCase):
    def gym(self, **kw):
        return Gym.objects.create(name="Gender Gym", address="a", phone="1", latitude=35.7, longitude=51.4, **kw)

    def test_independent_days_times_and_aggregate(self):
        gym = self.gym(
            gender="both", work_days="6,0,1,2,3,4",
            open_time=time(8), close_time=time(22),
            men_work_days="6,0", men_open_time=time(8), men_close_time=time(12),
            women_work_days="1,2", women_open_time=time(14), women_close_time=time(20),
        )
        sat = at(2026, 11, 14, 10)
        mon = at(2026, 11, 16, 16)
        self.assertEqual(gym.working_schedule("men")[0], {"6", "0"})
        self.assertEqual(gym.working_schedule("women")[0], {"1", "2"})
        self.assertTrue(gym.is_open_now(sat, "male"))
        self.assertFalse(gym.is_open_now(sat, "female"))
        self.assertTrue(gym.is_open_now(sat))
        self.assertFalse(gym.is_open_now(mon, "men"))
        self.assertTrue(gym.is_open_now(mon, "women"))
        self.assertTrue(gym.is_open_now(mon))
        self.assertFalse(gym.is_open_now(at(2026, 11, 16, 20)))
        self.assertFalse(gym.is_open_now(at(2026, 11, 13, 10)))
        gym.is_open = False
        self.assertFalse(gym.is_open_now(mon, "female"))

    def test_legacy_and_explicit_empty_days(self):
        gym = self.gym(gender="women", work_days="6", open_time=time(8), close_time=time(18))
        self.assertIsNone(gym.women_work_days)
        self.assertEqual(gym.working_schedule("female"), ({"6"}, time(8), time(18)))
        self.assertTrue(gym.is_open_now(at(2026, 11, 14, 9), "female"))
        self.assertFalse(gym.is_open_now(at(2026, 11, 14, 9), "male"))
        gym.women_work_days = ""
        gym.save(update_fields=["women_work_days"])
        gym.refresh_from_db()
        self.assertEqual(gym.working_schedule("female")[0], set())
        self.assertFalse(gym.is_open_now(at(2026, 11, 14, 9), "female"))
        # Explicit empty days, no times: known closed, not unknown.
        blank = self.gym(gender="women", women_work_days="")
        self.assertFalse(blank.is_open_now(at(2026, 11, 14, 9), "female"))

    def test_specific_hours_without_legacy_hours_and_unknown(self):
        gym = self.gym(gender="both", men_work_days="6", men_open_time="08:00", men_close_time="11:00",
                       women_work_days="1", women_open_time="14:00", women_close_time="18:00")
        self.assertTrue(gym.is_open_now(at(2026, 11, 16, 15), "female"))
        self.assertFalse(gym.is_open_now(at(2026, 11, 16, 15), "male"))
        self.assertTrue(gym.is_open_now(at(2026, 11, 16, 15)))
        unknown = self.gym(gender="women")
        self.assertIsNone(unknown.is_open_now(at(2026, 11, 14, 10)))
        # Shared old Persian/Arabic textual hours still serve as fallback.
        legacy = self.gym(gender="women", working_hours="شنبه تا پنجشنبه از ۰۸:۰۰ تا ۲۲:۰۰")
        self.assertTrue(legacy.is_open_now(at(2026, 11, 14, 9)))
        self.assertFalse(legacy.is_open_now(at(2026, 11, 13, 9)))

    def test_previous_day_overnight_and_current_override(self):
        gym = self.gym(gender="both",
                       men_work_days="6", men_open_time=time(18), men_close_time=time(2),
                       women_work_days="6", women_open_time=time(16), women_close_time=time(23))
        # Saturday night continues into Sunday, but women's daytime shift does not.
        self.assertTrue(gym.is_open_now(at(2026, 11, 15, 1), "male"))
        self.assertFalse(gym.is_open_now(at(2026, 11, 15, 1), "female"))
        self.assertFalse(gym.is_open_now(at(2026, 11, 15, 2), "male"))
        # A special Saturday overnight shift can open an otherwise closed weekday.
        GymDayHours.objects.create(gym=gym, weekday=6, gender="female", open_time=time(20), close_time=time(3))
        self.assertTrue(gym.is_open_now(at(2026, 11, 15, 2), "female"))
        # A Sunday open exception doesn't erase Saturday's known overnight tail.
        GymDayHours.objects.create(gym=gym, weekday=0, gender="female", open_time=time(12), close_time=time(15))
        self.assertTrue(gym.is_open_now(at(2026, 11, 15, 2), "female"))
        self.assertFalse(gym.is_open_now(at(2026, 11, 15, 3), "female"))
        self.assertTrue(gym.is_open_now(at(2026, 11, 15, 12), "female"))
        # Explicit closed override blocks the entire calendar date, including previous tail.
        GymDayHours.objects.filter(gym=gym, weekday=0, gender="female").update(is_closed=True, open_time=None, close_time=None)
        self.assertFalse(gym.is_open_now(at(2026, 11, 15, 2), "female"))
        self.assertFalse(gym.is_open_now(at(2026, 11, 15, 12), "female"))

    def test_closed_day_override_replaces_regular_and_can_be_removed(self):
        gym = self.gym(gender="women", women_work_days="6", women_open_time=time(10), women_close_time=time(18))
        row = GymDayHours.objects.create(gym=gym, weekday=6, gender="female", is_closed=True)
        self.assertFalse(gym.is_open_now(at(2026, 11, 14, 12)))
        self.assertEqual(gym.day_hours(at(2026, 11, 14, 12), "women").pk, row.pk)
        self.assertIsNone(gym.day_hours(at(2026, 11, 14, 12), "male"))
        row.delete()
        self.assertTrue(gym.is_open_now(at(2026, 11, 14, 12)))
        with self.assertRaises(IntegrityError), transaction.atomic():
            GymDayHours.objects.create(gym=gym, weekday=6, gender="female", is_closed=True, open_time=time(10), close_time=time(18))
        with self.assertRaises(IntegrityError), transaction.atomic():
            GymDayHours.objects.create(gym=gym, weekday=6, gender="female", is_closed=False)

    def test_public_detail_and_list_use_effective_group_hours_without_prices(self):
        from django.core.cache import cache
        cache.clear()
        gym = self.gym(gender="both", work_days="6,0", open_time=time(8), close_time=time(18),
                       women_work_days="1", women_open_time=time(14), women_close_time=time(20),
                       men_visit_price=909090, women_visit_price=787878, men_off_peak_price=606060,
                       women_off_peak_price=505050, men_off_peak_price_2=404040, women_off_peak_price_2=303030,
                       agreed_visit_price=121212, off_peak_price=232323, off_peak_percent=47)
        GymDayHours.objects.create(gym=gym, weekday=6, gender="male", is_closed=True)
        GymDayHours.objects.create(gym=gym, weekday=0, gender="female", open_time=time(11), close_time=time(16))
        now = at(2026, 11, 16, 16)
        with patch("django.utils.timezone.now", return_value=now):
            summary = GymSerializer(gym).data
            detail = GymDetailSerializer(gym).data
        self.assertEqual(summary["men_work_days"], "6,0")
        self.assertEqual(detail["women_work_days"], "1")
        self.assertEqual(detail["women_open_time"], "14:00:00")
        self.assertEqual(detail["men_open_time"], "08:00:00")
        self.assertTrue(detail["women_is_open_now"])
        self.assertFalse(detail["men_is_open_now"])
        self.assertTrue(detail["is_open_now"])
        self.assertEqual(summary["is_open_now"], detail["is_open_now"])
        self.assertEqual(len(detail["day_schedules"]), 2)
        closed = next(row for row in detail["day_schedules"] if row["is_closed"])
        self.assertIsNone(closed["open_time"])
        response = APIClient().get(f"/api/gym/{gym.pk}/")
        self.assertEqual(response.status_code, 200, response.content)
        forbidden = {"men_visit_price", "women_visit_price", "men_off_peak_price", "women_off_peak_price",
                     "men_off_peak_price_2", "women_off_peak_price_2", "agreed_visit_price", "off_peak_price", "off_peak_percent"}
        for row in (summary, detail, response.json()):
            self.assertFalse(forbidden & row.keys())


class GenderSettlementTests(TestCase):
    def setUp(self):
        self.gym = Gym.objects.create(name="G", address="a", phone="1", latitude=1, longitude=2,
                                      gender="both", men_visit_price=100, women_visit_price=200,
                                      men_off_peak_price=70, women_off_peak_price=150,
                                      men_off_peak_price_2=60, women_off_peak_price_2=120)

    def window(self, gender, slot, start, end, weekday=None):
        return GymPeakWindow.objects.create(gym=self.gym, gender=gender, slot=slot,
                                            start_time=start, end_time=end, weekday=weekday)

    def test_gender_slot_boundaries_and_preferred_generic_union(self):
        self.window("male", 1, time(8), time(10))
        self.window("male", 1, time(11), time(12), weekday=0)
        self.window("male", 2, time(12), time(14))
        self.window("female", 2, time(8), time(10))
        self.assertEqual(self.gym.settlement_category(at(2026, 11, 16, 9), "male"), 1)
        self.assertEqual(self.gym.settlement_price(at(2026, 11, 16, 9), "male"), 70)
        self.assertEqual(self.gym.settlement_category(at(2026, 11, 16, 11), "male"), 1)
        self.assertEqual(self.gym.settlement_category(at(2026, 11, 17, 11), "male"), 0)
        self.assertEqual(self.gym.settlement_price(at(2026, 11, 16, 9), "female"), 120)
        self.assertEqual(self.gym.settlement_price(at(2026, 11, 16, 10), "female"), 200)
        self.assertEqual(self.gym.settlement_price(at(2026, 11, 16, 12), "male"), 60)
        self.assertTrue(self.gym.is_peak_now(at(2026, 11, 16, 9), "female"))
        self.assertFalse(self.gym.is_peak_now(at(2026, 11, 16, 10), "female"))
        self.gym.gender = "men"
        self.assertFalse(self.gym.is_peak_now(at(2026, 11, 16, 9), "female"))
        self.assertEqual(self.gym.settlement_category(at(2026, 11, 16, 9), "female"), 0)

    def test_overnight_window_uses_calendar_start_weekday(self):
        self.window("female", 2, time(22), time(2), weekday=5)  # Saturday Python weekday
        self.assertEqual(self.gym.settlement_price(at(2026, 11, 14, 23), "female"), 120)
        self.assertEqual(self.gym.settlement_price(at(2026, 11, 15, 1), "female"), 120)
        self.assertEqual(self.gym.settlement_price(at(2026, 11, 15, 2), "female"), 200)
        self.assertEqual(self.gym.settlement_price(at(2026, 11, 15, 23), "female"), 200)
        self.assertEqual(self.gym.settlement_price(at(2026, 11, 14, 1), "female"), 200)
        self.assertEqual(self.gym.settlement_price(at(2026, 11, 15, 1), "male"), 100)

    def test_legacy_price_fallback_chain(self):
        self.window("female", 2, time(22), time(2))
        now = at(2026, 11, 15, 1)
        self.gym.women_off_peak_price_2 = None
        self.assertEqual(self.gym.settlement_price(now, "female"), 150)
        self.gym.women_off_peak_price = None
        self.gym.off_peak_price = 90
        self.assertEqual(self.gym.settlement_price(now, "female"), 90)
        self.gym.off_peak_price = None
        self.gym.off_peak_percent = 30
        self.assertEqual(self.gym.settlement_price(now, "female"), 60)
        # Ordinary price continues to use separate configured amount, or negotiated base.
        self.gym.women_visit_price = None
        self.gym.agreed_visit_price = 500
        self.assertEqual(self.gym.settlement_price(now, "female"), 150)
        self.assertEqual(self.gym.settlement_price(at(2026, 11, 15, 3), "female"), 500)
