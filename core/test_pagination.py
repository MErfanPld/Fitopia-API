from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from gym.models import Gym
from users.models import User


class OptionalPaginationTests(TestCase):
    def setUp(self):
        cache.clear()
        for i in range(25):
            Gym.objects.create(name=f"G{i:02d}", address="a", phone="1", latitude=1, longitude=1)
        self.c = APIClient()

    def test_default_shape_unchanged(self):
        data = self.c.get("/api/gym/").json()
        self.assertIsInstance(data, list)
        self.assertEqual(len(data), 25)

    def test_opt_in_pagination(self):
        d = self.c.get("/api/gym/?page=1&page_size=10").json()
        self.assertEqual((d["count"], len(d["results"])), (25, 10))
        self.assertIsNotNone(d["next"])
        d3 = self.c.get("/api/gym/?page=3&page_size=10").json()
        self.assertEqual(len(d3["results"]), 5)
        ids = [g["id"] for p in (1, 2, 3) for g in self.c.get(f"/api/gym/?page={p}&page_size=10").json()["results"]]
        self.assertEqual(len(ids), len(set(ids)))  # ترتیب پایدار، بدون تکرار

    def test_validation_and_limits(self):
        self.assertEqual(self.c.get("/api/gym/?page=99").status_code, 404)
        self.assertEqual(self.c.get("/api/gym/?page=abc").status_code, 404)
        d = self.c.get("/api/gym/?page=1&page_size=100000").json()
        self.assertEqual(len(d["results"]), 25)  # سقف ۱۰۰
        self.assertEqual(len(self.c.get("/api/gym/?page=1&page_size=0").json()["results"]) <= 25, True)

    def test_filters_combine_with_pagination(self):
        Gym.objects.filter(name__lt="G10").update(is_open=False)
        d = self.c.get("/api/gym/?is_open=true&page=1&page_size=5").json()
        self.assertEqual(d["count"], 15)
        d = self.c.get("/api/gym/?is_open=false&page=1").json()
        self.assertEqual(d["count"], 10)
