from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.test import TestCase
from rest_framework.test import APIClient

from gym.models import Gym, GymReview
from users.models import User


def mk(phone, **kw):
    return User.objects.create_user(phone_number=phone, password="StrongPass123", gender="male", **kw)


class ReviewOwnershipTests(TestCase):
    def setUp(self):
        cache.clear()
        self.gym = Gym.objects.create(name="G", address="a", phone="1", latitude=1, longitude=1)
        self.gym2 = Gym.objects.create(name="G2", address="a", phone="1", latitude=1, longitude=1)
        self.a, self.b = mk("09170000001", full_name="Ali"), mk("09170000002")
        self.ca, self.cb = APIClient(), APIClient()
        self.ca.force_authenticate(self.a); self.cb.force_authenticate(self.b)
        self.url = f"/api/gym/{self.gym.id}/reviews/"

    def test_one_review_per_user_per_gym(self):
        r1 = self.ca.post(self.url, {"rating": 5, "comment": "عالی"}, format="json")
        r2 = self.ca.post(self.url, {"rating": 1, "comment": "تکراری"}, format="json")
        self.assertEqual((r1.status_code, r2.status_code), (201, 409))
        self.assertEqual(r2.data["code"], "review_exists")
        self.assertEqual(GymReview.objects.filter(gym=self.gym, user=self.a).count(), 1)
        # باشگاه دیگر و کاربر دیگر آزادند
        self.assertEqual(self.ca.post(f"/api/gym/{self.gym2.id}/reviews/", {"rating": 4, "comment": "x"}, format="json").status_code, 201)
        self.assertEqual(self.cb.post(self.url, {"rating": 3, "comment": "y"}, format="json").status_code, 201)

    def test_db_constraint_blocks_duplicates(self):
        GymReview.objects.create(gym=self.gym, user=self.a, name="n", rating=5, comment="c")
        with self.assertRaises(IntegrityError), transaction.atomic():
            GymReview.objects.create(gym=self.gym, user=self.a, name="n", rating=4, comment="d")

    def test_legacy_anonymous_reviews_survive_and_are_not_limited(self):
        GymReview.objects.create(gym=self.gym, name="قدیمی ۱", rating=5, comment="c")
        GymReview.objects.create(gym=self.gym, name="قدیمی ۲", rating=4, comment="d")  # چند null مجاز است
        data = APIClient().get(f"/api/gym/{self.gym.id}/").json()
        self.assertEqual(len(data["reviews"]), 2)
        self.assertNotIn("user", data["reviews"][0])

    def test_only_owner_can_edit_or_delete(self):
        rid = self.ca.post(self.url, {"rating": 5, "comment": "عالی"}, format="json").data["id"]
        url = f"{self.url}{rid}/"
        self.assertEqual(self.cb.patch(url, {"rating": 1}, format="json").status_code, 404)
        self.assertEqual(self.cb.delete(url).status_code, 404)
        self.assertEqual(APIClient().delete(url).status_code, 401)
        self.assertEqual(self.ca.patch(url, {"rating": 2}, format="json").status_code, 200)
        self.assertEqual(GymReview.objects.get(pk=rid).rating, 2)
        # از مسیر باشگاه دیگر هم قابل دسترسی نیست
        self.assertEqual(self.ca.delete(f"/api/gym/{self.gym2.id}/reviews/{rid}/").status_code, 404)
        self.assertEqual(self.ca.delete(url).status_code, 204)
        self.assertFalse(GymReview.objects.filter(pk=rid).exists())

    def test_legacy_anonymous_review_cannot_be_claimed(self):
        legacy = GymReview.objects.create(gym=self.gym, name="قدیمی", rating=5, comment="c")
        self.assertEqual(self.ca.delete(f"{self.url}{legacy.pk}/").status_code, 404)
        self.assertEqual(self.ca.patch(f"{self.url}{legacy.pk}/", {"rating": 1}, format="json").status_code, 404)

    def test_input_validation(self):
        for body in ({"rating": 5, "comment": "x" * 1001}, {"rating": 5, "comment": "   "},
                     {"rating": 5.5, "comment": "x"}, {"rating": None, "comment": "x"}):
            self.assertEqual(self.ca.post(self.url, body, format="json").status_code, 400, body)

    def test_user_id_not_exposed_in_response(self):
        r = self.ca.post(self.url, {"rating": 5, "comment": "عالی"}, format="json")
        self.assertNotIn("user", r.data)
        self.assertEqual(r.data["name"], "Ali")
