from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from coach_panel.models import CoachPlan
from users.models import User


class CoachPlanManagementTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(phone_number="09330000991", password="TestStrong123", username="coach_plan_admin", gender="male")
        self.admin.is_staff = True
        self.admin.save(update_fields=["is_staff"])
        self.client.force_login(self.admin)

    def test_paid_plan_requires_price_and_features_before_activation(self):
        self.assertEqual(self.client.get(reverse("platform_admin:coach_plans_list")).status_code, 200)
        url = reverse("platform_admin:coach_plan_create")
        data = {"name": "ماهیانه", "code": "monthly-test", "description": "پلن مربی", "price": 0,
                "duration_days": 30, "student_limit": 10, "is_active": "on", "sort_order": 1}
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(CoachPlan.objects.filter(code="monthly-test").exists())
        data["price"] = 200000
        data["features"] = ["برنامهٔ تمرینی", "گفتگو با شاگردان"]
        self.assertEqual(self.client.post(url, data).status_code, 302)
        plan = CoachPlan.objects.get(code="monthly-test")
        self.assertEqual(plan.features, data["features"])
        public = self.client.get("/api/landing/").json()["coach_plans"]
        self.assertIn(plan.id, [p["id"] for p in public])

    def test_free_plan_stays_free_with_two_students(self):
        plan = CoachPlan.objects.get(code="free")
        url = reverse("platform_admin:coach_plan_edit", args=[plan.id])
        response = self.client.post(url, {"name": "رایگان", "code": "free", "price": 100000,
                                          "duration_days": 3650, "student_limit": 50, "sort_order": 0})
        self.assertEqual(response.status_code, 302)
        plan.refresh_from_db()
        self.assertEqual((plan.price, plan.student_limit, plan.is_active), (0, 2, True))
        self.assertIn("گفتگو با شاگردان", plan.features)
        self.assertIn("عکس پیشرفت و رکوردها", plan.features)

    def test_coach_cannot_open_platform_plan_management(self):
        coach = User.objects.create_user(phone_number="09330000993", password="TestStrong123", username="not_admin_coach", gender="male")
        self.client.force_login(coach)
        response = self.client.get(reverse("platform_admin:coach_plans_list"))
        self.assertRedirects(response, reverse("platform_admin:login"))

    @override_settings(PAYMENT_MODE="test")
    def test_admin_configured_plan_is_purchasable_and_visible_in_admin(self):
        plan = CoachPlan.objects.get(code="pro")
        edit = reverse("platform_admin:coach_plan_edit", args=[plan.id])
        response = self.client.post(edit, {"name": plan.name, "code": plan.code, "description": plan.description,
                                           "price": 300000, "duration_days": 30, "student_limit": 12,
                                           "features": ["برنامهٔ تمرینی", "مدیریت مالی"], "is_active": "on", "sort_order": 1})
        self.assertEqual(response.status_code, 302)
        coach = User.objects.create_user(phone_number="09330000992", password="TestStrong123", username="coach_buy", gender="male", full_name="مربی نمونه")
        api = APIClient()
        api.force_authenticate(coach)
        self.assertEqual(api.post("/api/coach-panel/onboard/", {"full_name": "مربی نمونه"}, format="json").status_code, 201)
        purchase = api.post("/api/coach-panel/billing/purchase/", {"plan_id": plan.id}, format="json")
        self.assertEqual(purchase.status_code, 202)
        payment_id = purchase.data["payment_id"]
        self.assertContains(self.client.get(reverse("platform_admin:coach_plans_list")), "300,000")
        self.assertEqual(api.post(f"/api/coach-panel/billing/payments/{payment_id}/test-complete/", {"action": "approve"}, format="json").data["status"], "paid")
        self.assertEqual(api.get("/api/coach-panel/billing/").data["student_limit"], 12)
