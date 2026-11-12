from datetime import timedelta
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework import status

from users.models import User
from gym.models import Gym
from subscriptions.models import Plan, UserSubscription


class SubscriptionTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user(
            phone_number="09123330001",
            password="StrongPass123",
            gender="male",
        )
        self.gym = Gym.objects.create(
            name="Sub Gym",
            address="Addr",
            phone="02110000001",
            latitude=35.7,
            longitude=51.4,
        )
        self.plan = Plan.objects.create(
            name="Monthly",
            price=200000,
            duration_days=30,
            token_count=10,
        )
        self.plan.gyms.add(self.gym)
        self.plan2 = Plan.objects.create(
            name="Plus",
            price=300000,
            duration_days=30,
            token_count=5,
        )
        self.plan2.gyms.add(self.gym)
        self.client.force_authenticate(user=self.user)

    def test_list_plans(self):
        response = self.client.get("/api/subscriptions/plans/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertGreaterEqual(len(response.data), 1)

    def test_paid_purchase_disabled_without_gateway(self):
        response = self.client.post(
            "/api/subscriptions/purchase/",
            {"plan_id": self.plan.id, "use_discount": False},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertFalse(UserSubscription.objects.filter(user=self.user).exists())

    def test_purchase_subscription(self):
        free = Plan.objects.create(name="Free", price=0, duration_days=7, token_count=2)
        response = self.client.post(
            "/api/subscriptions/purchase/",
            {"plan_id": free.id, "use_discount": False},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(
            UserSubscription.objects.filter(
                user=self.user, status="active"
            ).count(),
            1,
        )

    def test_purchase_stacks_previous_active(self):
        free2 = Plan.objects.create(name="Free5", price=0, duration_days=30, token_count=5)
        old = UserSubscription.objects.create(
            user=self.user,
            plan=self.plan,
            paid_amount=200000,
            tokens_total=10,
            end_date=timezone.now() + timedelta(days=30),
        )
        response = self.client.post(
            "/api/subscriptions/purchase/",
            {"plan_id": free2.id},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        old.refresh_from_db()
        self.assertEqual(old.status, "active")
        # خرید دوم «رزرو» می‌شود، نه فعالِ هم‌زمان
        self.assertEqual(UserSubscription.objects.filter(user=self.user, status="active").count(), 1)
        self.assertEqual(UserSubscription.objects.filter(user=self.user, status="reserved").count(), 1)
        self.assertIn("stacked_with", response.data)
        self.assertEqual(response.data["aggregated"]["tokens_remaining"], 10)  # فقط اشتراک جاری
        self.assertEqual(response.data["aggregated"]["reserved_count"], 1)

    def test_my_subscription_aggregated(self):
        UserSubscription.objects.create(
            user=self.user,
            plan=self.plan,
            paid_amount=200000,
            tokens_total=10,
            end_date=timezone.now() + timedelta(days=30),
        )
        UserSubscription.objects.create(
            user=self.user,
            plan=self.plan2,
            paid_amount=300000,
            tokens_total=5,
            end_date=timezone.now() + timedelta(days=20),
        )
        response = self.client.get("/api/subscriptions/my/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        # دیگر تجمیع نمی‌شود: فقط اشتراک جاری (قدیمی‌ترین) + یکی رزرو
        self.assertEqual(response.data["tokens_remaining"], 10)
        self.assertEqual(response.data["stacked_count"], 1)
        self.assertEqual(response.data["plan_name"], self.plan.name)
        self.assertEqual([r["plan_name"] for r in response.data["reserved"]], [self.plan2.name])

    def test_my_subscription_none(self):
        response = self.client.get("/api/subscriptions/my/")
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
