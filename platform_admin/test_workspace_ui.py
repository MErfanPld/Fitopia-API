from django.test import TestCase
from django.urls import reverse
from users.models import User


class WorkspaceUiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(
            phone_number="09990000771", password="LocalWorkspaceTest!123"
        )

    def setUp(self):
        self.client.force_login(self.admin)

    def test_sidebar_retains_all_destinations_and_post_logout(self):
        response = self.client.get(reverse("platform_admin:dashboard"))
        self.assertContains(response, "platform_admin/panel-workspace.css")
        self.assertContains(response, "platform_admin/panel-workspace.js")
        self.assertContains(response, 'class="nav-group" open', count=6)
        for route in (
            "dashboard", "users_list", "gyms_list", "facilities_list", "categories_list",
            "sports_list", "coaches_list", "gym_owner_terms", "plans_list",
            "coach_plans_list", "subscriptions_list", "tokens_list", "sliders_list",
            "reviews_list", "article_list", "landing_settings", "partnership_requests",
            "testimonial_list", "partner_list", "support_tickets", "tickets_list", "reports",
        ):
            self.assertContains(response, 'href="%s"' % reverse("platform_admin:" + route))
        self.assertContains(response, 'method="post" action="%s"' % reverse("platform_admin:logout"))

    def test_dashboard_activity_tabs_and_original_series_are_rendered(self):
        response = self.client.get(reverse("platform_admin:dashboard"))
        for key in ("tickets", "users", "subs"):
            self.assertContains(response, 'aria-controls="recent-%s"' % key)
            self.assertContains(response, 'id="recent-%s"' % key)
        for series in ("revenue", "users", "tokens"):
            self.assertContains(response, 'data-series="%s"' % series)
        self.assertContains(response, 'id="chart-data"')

    def test_gym_sections_keep_inputs_available_without_javascript(self):
        response = self.client.get(reverse("platform_admin:gym_create"))
        for name in ("identity", "contact", "schedule", "sports", "media", "staff", "rules"):
            self.assertContains(response, 'id="gym-%s"' % name)
        for name in ("men_open_time", "women_open_time", "women_visit_price",
                     "day_hours-TOTAL_FORMS", "day_rates-TOTAL_FORMS",
                     "sport_prices-TOTAL_FORMS", "videos-TOTAL_FORMS", "banners-TOTAL_FORMS"):
            self.assertContains(response, 'name="%s"' % name)
        self.assertContains(response, 'data-show-all')
        self.assertContains(response, 'data-step-next')
        self.assertContains(response, 'gym-save-button')

    def test_native_admin_uses_local_font_and_links_workspace(self):
        response = self.client.get(reverse("admin:index"))
        self.assertContains(response, "panel/vendor/vazirmatn/vazirmatn.css")
        self.assertContains(response, 'href="%s"' % reverse("platform_admin:dashboard"))
        self.assertNotContains(response, 'cdn.jsdelivr.net')
