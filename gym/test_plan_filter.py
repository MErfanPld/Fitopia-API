from django.core.cache import cache
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from gym.models import Gym
from subscriptions.models import Plan, UserSubscription
from users.models import User


def mk_gym(name, **kw):
    return Gym.objects.create(name=name, address="a", phone="1", latitude=35.7, longitude=51.4, **kw)


class PlanFilterTests(TestCase):
    def setUp(self):
        cache.clear()
        self.g1, self.g2, self.g3 = mk_gym("A", gender="men"), mk_gym("B", gender="women"), mk_gym("C", gender="men", is_open=False)
        self.p1 = Plan.objects.create(name="P1", price=0, duration_days=30, token_count=5)
        self.p2 = Plan.objects.create(name="P2", price=1000, duration_days=30, token_count=5)
        self.empty = Plan.objects.create(name="Empty", price=0, duration_days=30, token_count=5)
        self.inactive = Plan.objects.create(name="Off", price=0, duration_days=30, token_count=5, is_active=False)
        self.p1.gyms.add(self.g1, self.g2)
        self.p2.gyms.add(self.g2, self.g3)
        self.inactive.gyms.add(self.g1)
        self.user = User.objects.create_user(phone_number="09210000001", password="StrongPass123", gender="male")
        self.c = APIClient(); self.c.force_authenticate(self.user)

    def ids(self, resp):
        data = resp.json()
        return sorted(g["id"] for g in (data["results"] if isinstance(data, dict) else data))

    def test_valid_plan_returns_only_its_gyms(self):
        r = self.c.get(f"/api/gym/?plan={self.p1.id}")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.ids(r), sorted([self.g1.id, self.g2.id]))
        self.assertEqual(self.ids(self.c.get(f"/api/gym/?plan={self.p2.id}")), sorted([self.g2.id, self.g3.id]))

    def test_gym_shared_by_plans_not_duplicated(self):
        self.p1.gyms.add(self.g3)
        ids = self.ids(self.c.get(f"/api/gym/?plan={self.p2.id}"))
        self.assertEqual(len(ids), len(set(ids)))

    def test_plan_without_gyms_is_empty_list(self):
        r = self.c.get(f"/api/gym/?plan={self.empty.id}")
        self.assertEqual((r.status_code, r.json()), (200, []))

    def test_invalid_plan_id_is_400(self):
        for bad in ("abc", "0", "-3", "1.5", " "):
            r = self.c.get("/api/gym/", {"plan": bad})
            self.assertEqual(r.status_code, 400, bad)
            self.assertIn("plan", r.json())

    def test_nonexistent_and_inactive_plan_is_404(self):
        self.assertEqual(self.c.get("/api/gym/?plan=99999").status_code, 404)
        self.assertEqual(self.c.get(f"/api/gym/?plan={self.inactive.id}").status_code, 404)

    def test_requires_authentication_but_plain_list_stays_public(self):
        anon = APIClient()
        self.assertEqual(anon.get(f"/api/gym/?plan={self.p1.id}").status_code, 401)
        self.assertEqual(anon.get("/api/gym/").status_code, 200)

    def test_combines_with_existing_filters(self):
        self.assertEqual(self.ids(self.c.get(f"/api/gym/?plan={self.p2.id}&gender=men")), [self.g3.id])
        self.assertEqual(self.ids(self.c.get(f"/api/gym/?plan={self.p2.id}&is_open=true")), [self.g2.id])
        self.assertEqual(self.ids(self.c.get(f"/api/gym/?plan={self.p1.id}&gender=both")), [])

    def test_combines_with_access_mine_as_intersection(self):
        UserSubscription(user=self.user, plan=self.p2, paid_amount=1).save()
        self.assertEqual(self.ids(self.c.get(f"/api/gym/?plan={self.p1.id}&access=mine")), [self.g2.id])
        self.assertEqual(self.ids(self.c.get("/api/gym/?access=mine")), sorted([self.g2.id, self.g3.id]))

    def test_pagination_with_plan(self):
        r = self.c.get(f"/api/gym/?plan={self.p1.id}&page=1&page_size=1").json()
        self.assertEqual((r["count"], len(r["results"])), (2, 1))

    def test_default_ordering_by_id(self):
        r = self.c.get(f"/api/gym/?plan={self.p1.id}").json()
        self.assertEqual([g["id"] for g in r], sorted(g["id"] for g in r))

    def test_no_n_plus_one(self):
        def count(n_extra):
            for i in range(n_extra):
                g = mk_gym(f"X{n_extra}{i}")
                self.p1.gyms.add(g)
            with CaptureQueriesContext(connection) as ctx:
                self.c.get(f"/api/gym/?plan={self.p1.id}")
            return len(ctx)
        small = count(1)
        big = count(10)
        self.assertEqual(small, big, "query count must not grow with the number of gyms")

    def test_schema_documents_plan_parameter(self):
        from drf_spectacular.generators import SchemaGenerator
        schema = SchemaGenerator().get_schema(request=None, public=True)
        params = [p["name"] for p in schema["paths"]["/api/gym/"]["get"]["parameters"]]
        self.assertIn("plan", params)
