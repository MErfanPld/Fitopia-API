from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from users.models import User
from gym.models import Gym, GymPayout
from gym_panel.models import GymStaffAccess, GymVisit
from coach_panel.models import CoachProfile, CoachPlan, CoachPlanPayment
from accounts.models import SupportTicket
from .blog_views import ArticleForm


class OperationsOverviewTests(TestCase):
    def test_dashboard_balances_roles_and_actual_visits(self):
        admin = User.objects.create_superuser(username="overview_admin", password="LocalTest!321")
        owner = User.objects.create_user(username="overview_owner", gender="female", is_staff_user=True)
        staff = User.objects.create_user(username="overview_staff", gender="male", is_staff_user=True)
        expired = User.objects.create_user(username="overview_expired", gender="male", is_staff_user=True)
        gym_a = Gym.objects.create(name="A", latitude=1, longitude=1)
        gym_b = Gym.objects.create(name="B", latitude=1, longitude=1)
        GymStaffAccess.objects.create(user=owner, gym=gym_a, role="owner")
        GymStaffAccess.objects.create(user=owner, gym=gym_b, role="owner")
        GymStaffAccess.objects.create(user=staff, gym=gym_a, role="accountant")
        GymStaffAccess.objects.create(user=expired, gym=gym_b, role="manager",
                                      end_date=timezone.localdate()-timezone.timedelta(days=1))
        CoachProfile.objects.create(user=staff, handle="overview-coach", display_name="Coach")
        coach_plan = CoachPlan.objects.create(name="Overview", code="overview", price=120000)
        for status, is_test, amount in (("paid", False, 120000), ("paid", True, 900000), ("pending", False, 500000)):
            CoachPlanPayment.objects.create(user=staff, plan=coach_plan, amount=amount,
                                            status=status, provider="synthetic", is_test=is_test,
                                            verified_at=timezone.now())
        GymVisit.objects.create(gym=gym_a, price=350000, source="token")
        GymVisit.objects.create(gym=gym_b, price=100000, source="token")
        GymVisit.objects.create(gym=gym_a, price=900000, source="direct")
        for gym, amount, reference in ((gym_a, 100000, "QA-A"), (gym_b, 200000, "QA-B")):
            GymPayout.objects.create(gym=gym, amount=amount, paid_at=timezone.now(), reference=reference)
        SupportTicket.objects.create(user=owner, subject="QA", message="Testing")
        self.client.force_login(admin)
        response = self.client.get(reverse("platform_admin:dashboard"))
        self.assertEqual(response.status_code, 200)
        stats = response.context["stats"]
        expected = {"owners": 1, "gym_staff": 1, "coaches": 1, "admins": 1,
                    "visits_today": 2, "visits_7": 2, "gym_balance": 250000,
                    "gym_balance_count": 1, "support_open": 1, "rev_7": 120000, "coach_rev_7": 120000, "athlete_rev_7": 0}
        for key, value in expected.items():
            self.assertEqual(stats[key], value, key)

    def test_article_checkbox_group_is_not_styled_as_single_input(self):
        form = ArticleForm()
        self.assertEqual(form.fields["tags"].widget.attrs["class"], "article-tag-choices")
        self.assertEqual(form.fields["published"].widget.attrs["class"], "form-check-input")
