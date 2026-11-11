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
            "gender": "both", "agreed_visit_price": "100000", "off_peak_percent": "0",
            "location_input": "35.7, 51.4", "latitude": "35.7", "longitude": "51.4",
            "work_days": ["0", "1"], "work_open_time": "08:00", "work_close_time": "22:00",
            "sports": [str(sport.id)], "is_open": "on",
            "cover_image": SimpleUploadedFile("c.png", buf.getvalue(), content_type="image/png"),
        }
        r = self.client.post("/panel/gyms/new/", data)
        if r.status_code != 302:
            self.fail(f"gym not created: {dict(r.context['form'].errors)}")
        g = Gym.objects.get(name="باشگاه تست")
        self.assertEqual(g.popularity_score, 0)
        # نامعتبر ⇒ خلاصهٔ خطا با نام فیلد نمایش داده شود
        r = self.client.post("/panel/gyms/new/", {"name": ""})
        self.assertContains(r, "باشگاه ذخیره نشد.")
