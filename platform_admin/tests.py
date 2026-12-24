from django.test import TestCase


class GymCreateRegressionTests(TestCase):
    """فیلد popularity_score در قالب نیست؛ نباید مانع ساخت باشگاه شود."""

    def test_create_gym_without_popularity_score_and_error_summary(self):
        import io
        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image
        from gym.models import Gym, Sport, SportCategory
        from users.models import User

        admin = User.objects.create_superuser(phone_number="09990000009", password="StrongPass123")
        self.client.force_login(admin)
        sport = Sport.objects.create(name="بدنسازی", category=SportCategory.objects.create(title="c", slug="c"))
        buf = io.BytesIO(); Image.new("RGB", (800, 600), "red").save(buf, "PNG")
        data = {
            "name": "باشگاه تست", "address": "تهران", "phone": "02100000000", "primary_contact": "phone",
            "gender": "both", "agreed_visit_price": "100000", "men_visit_price": "100000", "women_visit_price": "100000", "men_off_peak_price": "70000", "women_off_peak_price": "70000", "men_off_peak_price_2": "60000", "women_off_peak_price_2": "60000", "men_open_time": "08:00", "men_close_time": "12:00", "women_open_time": "13:00", "women_close_time": "22:00", "men_off_peak_start_1": "09:00", "men_off_peak_end_1": "10:00", "women_off_peak_start_1": "14:00", "women_off_peak_end_1": "15:00",
            "location_input": "35.7, 51.4", "latitude": "35.7", "longitude": "51.4",
            "work_days": ["0", "1"], "work_open_time": "08:00", "work_close_time": "22:00",
            "sports": [str(sport.id)], "is_open": "on",
            "cover_image": SimpleUploadedFile("c.png", buf.getvalue(), content_type="image/png"),
        }
        data.update(men_off_peak_start_2="10:00", men_off_peak_end_2="11:00",
                    women_off_peak_start_2="16:00", women_off_peak_end_2="18:00")
        r = self.client.post("/panel/gyms/new/", data)
        if r.status_code != 302:
            self.fail(f"gym not created: {dict(r.context['form'].errors)}")
        g = Gym.objects.get(name="باشگاه تست")
        self.assertEqual(g.popularity_score, 0)
        self.assertEqual(g.peak_windows.count(), 4)
        self.assertEqual(self.client.get(f"/panel/gyms/{g.pk}/").status_code, 200)
        # نامعتبر ⇒ خلاصهٔ خطا با نام فیلد نمایش داده شود
        r = self.client.post("/panel/gyms/new/", {"name": ""})
        self.assertContains(r, "باشگاه ذخیره نشد.")


class LandingPanelTests(TestCase):
    def setUp(self):
        from users.models import User
        self.admin = User.objects.create_superuser(phone_number="09990000010", password="StrongPass123")
        self.user = User.objects.create_user(phone_number="09990000011", password="StrongPass123", gender="male", full_name="کاربر اپ")
        self.client.force_login(self.admin)

    def test_all_pages_render_and_anonymous_is_blocked(self):
        from django.test import Client
        urls = ["/panel/landing/settings/", "/panel/landing/testimonials/", "/panel/landing/testimonials/new/",
                "/panel/landing/partners/", "/panel/landing/partners/new/", "/panel/landing/requests/", "/panel/support/"]
        for u in urls:
            self.assertEqual(self.client.get(u).status_code, 200, u)
            self.assertIn(Client().get(u).status_code, (302, 403), u)

    def test_settings_testimonial_partner_crud(self):
        from landing.models import LandingSettings, Partner, Testimonial
        r = self.client.post("/panel/landing/settings/", {"contact_phone": "02112345678", "show_stats": "on", "stat_users": "1500", "show_partner_gyms_auto": "on"})
        self.assertEqual(r.status_code, 302)
        s = LandingSettings.load()
        self.assertEqual((s.contact_phone, s.show_stats, s.stat_users), ("02112345678", True, 1500))
        self.client.post("/panel/landing/testimonials/new/", {"name": "علی", "role": "عضو", "text": "عالی", "is_active": "on", "order": "1"})
        t = Testimonial.objects.get()
        self.client.post(f"/panel/landing/testimonials/{t.pk}/", {"name": "علی رضایی", "role": "عضو", "text": "عالی", "order": "1"})
        t.refresh_from_db(); self.assertEqual((t.name, t.is_active), ("علی رضایی", False))
        self.client.post("/panel/landing/partners/new/", {"name": "باشگاه الف", "is_active": "on", "order": "0"})
        p = Partner.objects.get()
        self.client.post(f"/panel/landing/partners/{p.pk}/delete/")
        self.assertEqual(Partner.objects.count(), 0)
        self.assertEqual(self.client.get("/api/landing/").json()["contact"]["phone"], "02112345678")

    def test_partnership_request_status_and_support_reply(self):
        from accounts.models import SupportTicket
        from landing.models import GymPartnershipRequest
        g = GymPartnershipRequest.objects.create(gym_name="آیرون", owner_name="رضا", phone="09121112222")
        self.assertContains(self.client.get("/panel/landing/requests/"), "آیرون")
        self.assertContains(self.client.get(f"/panel/landing/requests/{g.pk}/"), "09121112222")
        self.client.post(f"/panel/landing/requests/{g.pk}/", {"status": "contacted", "admin_note": "تماس گرفته شد"})
        g.refresh_from_db(); self.assertEqual((g.status, g.gym_name), ("contacted", "آیرون"))
        t = SupportTicket.objects.create(user=self.user, subject="مشکل", message="نمی‌شود")
        self.assertContains(self.client.get("/panel/support/"), "مشکل")
        self.client.post(f"/panel/support/{t.pk}/", {"admin_reply": "بررسی شد", "status": "open"})
        t.refresh_from_db()
        self.assertEqual((t.status, t.admin_reply), ("answered", "بررسی شد")); self.assertIsNotNone(t.replied_at)


class EnamadSnippetTests(TestCase):
    def test_full_html_snippet_is_accepted_and_split(self):
        from users.models import User
        from landing.models import LandingSettings
        self.client.force_login(User.objects.create_superuser(phone_number="09990000020", password="StrongPass123"))
        code = "3f2RwFBJxnnn7P9crr6mAdKdOUg0dyPD"
        snippet = (f"<a referrerpolicy='origin' target='_blank' href='https://trustseal.enamad.ir/?id=8683258&Code={code}'>"
                   f"<img referrerpolicy='origin' src='https://trustseal.enamad.ir/logo.aspx?id=8683258&Code={code}' alt='' "
                   f"style='cursor:pointer' code='{code}'></a>")
        r = self.client.post("/panel/landing/settings/", {"enamad_url": snippet, "enamad_image_url": snippet, "show_partner_gyms_auto": "on"})
        self.assertEqual(r.status_code, 302, getattr(r, "context", None) and r.context["form"].errors)
        s = LandingSettings.load()
        self.assertEqual(s.enamad_url, f"https://trustseal.enamad.ir/?id=8683258&Code={code}")
        self.assertEqual(s.enamad_image_url, f"https://trustseal.enamad.ir/logo.aspx?id=8683258&Code={code}")


    def test_url_in_first_field_and_truncated_snippet_in_second(self):
        from users.models import User
        from landing.models import LandingSettings
        self.client.force_login(User.objects.create_superuser(phone_number="09990000021", password="StrongPass123"))
        code = "3f2RwFBJxnnn7P9crr6mAdKdOUg0dyPD"
        link = f"https://trustseal.enamad.ir/?id=8683258&Code={code}"
        truncated = f"<a referrerpolicy='origin' target='_blank' href='{link}'><img referrerpolicy='origin' src='https://trustseal.enamad.ir/logo.aspx?"
        r = self.client.post("/panel/landing/settings/", {"enamad_url": link, "enamad_image_url": truncated, "show_partner_gyms_auto": "on"})
        self.assertEqual(r.status_code, 302, r.context and r.context["form"].errors)
        s = LandingSettings.load()
        self.assertEqual((s.enamad_url, s.enamad_image_url), (link, f"https://trustseal.enamad.ir/logo.aspx?id=8683258&Code={code}"))

class GymEditAndScheduleTests(TestCase):
    def setUp(self):
        from gym.models import Gym
        from users.models import User
        self.admin = User.objects.create_superuser(phone_number="09990000018", password="StrongPass123")
        self.client.force_login(self.admin)
        self.gym = Gym.objects.create(name="پرندیس", gender="men", cover_image="legacy/photo.jpg", address="تهران", phone="021123", latitude=35.7, longitude=51.4, work_days="6,0,1,2,3,4", open_time="08:00", close_time="22:00")

    def test_edit_legacy_gym_requires_tariffs_without_reupload(self):
        from gym.models import GymDayHours
        url = f"/panel/gyms/{self.gym.pk}/"
        data = {"name": "پرندیس جدید", "address": "تهران", "phone": "021123", "primary_contact": "phone", "gender": "men", "location_input": "35.7, 51.4", "work_days": ["6", "0", "1", "2", "3", "4"], "work_open_time": "08:00", "work_close_time": "22:00", "special_day": "5", "special_gender": "male", "special_open_time": "10:00", "special_close_time": "16:00", "is_open": "on"}
        invalid = self.client.post(url, data)
        self.assertIn("men_visit_price", invalid.context["form"].errors)
        self.gym.refresh_from_db()
        self.assertEqual(self.gym.name, "پرندیس")
        data.update(men_visit_price=100000, men_off_peak_price=80000, men_off_peak_price_2=60000,
                    men_open_time="08:00", men_close_time="22:00",
                    men_off_peak_start_1="09:00", men_off_peak_end_1="11:00",
                    men_off_peak_start_2="12:00", men_off_peak_end_2="14:00")
        for field, value in [("men_off_peak_end_2", ""), ("men_off_peak_start_2", "10:00"),
                             ("men_off_peak_end_2", "23:00"), ("men_open_time", "")]:
            invalid = self.client.post(url, {**data, field: value})
            self.assertIn(field, invalid.context["form"].errors)
        self.assertFalse(self.gym.peak_windows.exists())
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 302, response.context["form"].errors if response.status_code == 200 else "")
        self.gym.refresh_from_db()
        self.assertEqual(self.gym.name, "پرندیس جدید")
        self.assertEqual(self.gym.cover_image.name, "legacy/photo.jpg")
        self.assertEqual(GymDayHours.objects.get(gym=self.gym, weekday=5).open_time.strftime("%H:%M"), "10:00")
        from datetime import datetime
        from django.utils import timezone
        friday = timezone.make_aware(datetime(2025, 2, 7, 11, 0), timezone.get_current_timezone())
        self.assertTrue(self.gym.is_open_now(friday, "male"))
        page = self.client.get(url)
        self.assertContains(page, "پرندیس جدید")
        self.assertContains(page, 'name="men_off_peak_start_2"', count=1)
        self.assertEqual(page.context["form"]["men_off_peak_start_2"].value().hour, 12)
        self.assertEqual(self.gym.men_off_peak_price_2, 60000)
        data = {k.replace("men_", "women_"): v for k, v in data.items()}
        data.update(gender="women", special_gender="female", women_visit_price=120000)
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.gym.refresh_from_db()
        self.assertEqual(self.gym.gender, "women")
        self.assertEqual(self.gym.women_visit_price, 120000)
        self.assertEqual(self.gym.peak_windows.filter(gender="female").count(), 2)

    def test_plan_access_round_trip(self):
        from gym.models import Sport, SportCategory
        from subscriptions.models import Plan
        from django.urls import reverse
        category = SportCategory.objects.create(title="تمرین", slug="exercise")
        sport = Sport.objects.create(category=category, name="یوگا")
        self.gym.sports.add(sport)
        plan = Plan.objects.create(name="ماهانه", price=100000, duration_days=30, token_count=4)
        url = reverse("platform_admin:plan_edit", args=[plan.pk])
        pair = f"{self.gym.pk}:{sport.pk}"
        result = self.client.post(url, dict(name=plan.name, price=plan.price, duration_days=30,
                                          token_count=4, access=[pair], order=1, is_active="on"))
        self.assertEqual(result.status_code, 302)
        page = self.client.get(url)
        self.assertContains(page, 'id="only-selected"')
        self.assertEqual(page.context["form"]["access"].value(), [pair])

    def test_staff_edit(self):
        from gym_panel.models import GymStaffAccess
        from users.models import User
        from django.urls import reverse
        user = User.objects.create_user(phone_number="09990000019", password="old-pass", gender="male")
        access = GymStaffAccess.objects.create(gym=self.gym, user=user, role="staff")
        url = reverse("platform_admin:gym_staff_edit", args=[access.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.post(url, {"full_name": "کارمند جدید", "role": "receptionist", "is_active": "on"}).status_code, 302)
        access.refresh_from_db(); user.refresh_from_db()
        self.assertEqual(access.role, "receptionist")
        self.assertEqual(user.full_name, "کارمند جدید")
