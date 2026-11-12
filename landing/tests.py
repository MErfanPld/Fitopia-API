from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from gym.models import Gym
from subscriptions.models import Plan
from .models import GymPartnershipRequest, LandingSettings, Partner, Testimonial


class LandingApiTests(TestCase):
    def setUp(self):
        cache.clear(); self.c = APIClient()

    def test_empty_state_has_no_fake_content(self):
        d = self.c.get("/api/landing/").data
        self.assertEqual((d["stats"], d["testimonials"], d["partners"], d["plans"]), ({}, [], [], []))

    def test_real_data_and_admin_overrides(self):
        Gym.objects.create(name="باشگاه واقعی", address="a", phone="1", latitude=35.7, longitude=51.4)
        Plan.objects.create(name="پایه", price=100, duration_days=30, token_count=5)
        Plan.objects.create(name="پنهان", price=1, duration_days=1, token_count=1, is_active=False)
        Testimonial.objects.create(name="کاربر", text="خوب بود"); Testimonial.objects.create(name="x", text="y", is_active=False)
        d = self.c.get("/api/landing/").data
        self.assertEqual(d["partners"], ["باشگاه واقعی"])           # auto from real gyms
        self.assertEqual([p["name"] for p in d["plans"]], ["پایه"])
        self.assertEqual([t["name"] for t in d["testimonials"]], ["کاربر"])
        self.assertEqual(d["stats"], {}, "stats hidden until enabled")
        s = LandingSettings.load(); s.show_stats = True; s.stat_users = 1200; s.contact_phone = "02112345678"; s.save()
        Partner.objects.create(name="همکار دستی")
        d = self.c.get("/api/landing/").data
        self.assertEqual(d["stats"], {"gyms": 1, "users": 1200})    # real gyms count, overridden users, zeros omitted
        self.assertEqual(d["partners"], ["همکار دستی"])
        self.assertEqual(d["contact"]["phone"], "02112345678")

    def test_partnership_request_saved_and_validated(self):
        r = self.c.post("/api/landing/partnership-requests/", {"gym_name": " آیرون ", "owner_name": "علی", "phone": "۰۹۱۲۳۴۵۶۷۸۹", "city": "تهران"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        o = GymPartnershipRequest.objects.get()
        self.assertEqual((o.gym_name, o.phone, o.status), ("آیرون", "09123456789", "new"))
        bad = self.c.post("/api/landing/partnership-requests/", {"gym_name": "", "owner_name": "", "phone": "123"}, format="json")
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(set(bad.data), {"gym_name", "owner_name", "phone"})
        self.assertIsInstance(bad.data["phone"][0], str)

    def test_client_cannot_set_status(self):
        self.c.post("/api/landing/partnership-requests/", {"gym_name": "g", "owner_name": "o", "phone": "09123456780", "status": "done", "admin_note": "x"}, format="json")
        o = GymPartnershipRequest.objects.get()
        self.assertEqual((o.status, o.admin_note), ("new", ""))
