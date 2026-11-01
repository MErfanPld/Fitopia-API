import io
import os
import shutil
import tempfile

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from PIL import Image
from rest_framework.test import APIClient

from core.private_media import build_private_url, is_private_path, sign_path
from gym.models import Gym, GymCoach
from gym_panel.coach_models import CoachStudent
from gym_panel.models import GymStaffAccess
from users.models import User

TMP = tempfile.mkdtemp(prefix="fp_media_")


def png():
    b = io.BytesIO(); Image.new("RGB", (4, 4), "red").save(b, "PNG"); b.seek(0)
    return SimpleUploadedFile("p.png", b.read(), content_type="image/png")


@override_settings(MEDIA_ROOT=TMP)
class PrivateMediaTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass(); shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        cache.clear()
        self.gym = Gym.objects.create(name="G", address="a", phone="1", latitude=1, longitude=1)
        self.coach_user = User.objects.create_user(phone_number="09180000001", password="StrongPass123", gender="male", is_staff_user=True)
        GymStaffAccess.objects.create(user=self.coach_user, gym=self.gym, role="coach")
        self.coach = GymCoach.objects.create(gym=self.gym, user=self.coach_user, full_name="C", specialty="x")
        self.c = APIClient(); self.c.force_authenticate(self.coach_user)

    def _student_with_photo(self):
        r = self.c.post(f"/api/gym-panel/coach/gyms/{self.gym.id}/students/",
                        {"full_name": "S", "photo": png()}, format="multipart")
        self.assertEqual(r.status_code, 201, r.data)
        return r.data

    def test_api_returns_signed_private_url_and_file_is_served_with_signature_only(self):
        data = self._student_with_photo()
        url = data["photo"]
        self.assertIn("/api/media/private/uploads/coach/students/", url)
        self.assertIn("?s=", url)
        anon = APIClient()
        path = url.split("testserver", 1)[1]
        r = anon.get(path)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Content-Type"], "image/png")
        self.assertEqual(r["X-Content-Type-Options"], "nosniff")
        # بدون امضا / امضای جعلی / امضای مسیر دیگر
        base = path.split("?")[0]
        self.assertEqual(anon.get(base).status_code, 403)
        self.assertEqual(anon.get(base + "?s=forged").status_code, 403)
        other = sign_path("uploads/coach/students/other.png")
        self.assertEqual(anon.get(f"{base}?s={other}").status_code, 403)

    def test_list_endpoint_also_signs(self):
        self._student_with_photo()
        rows = self.c.get(f"/api/gym-panel/coach/gyms/{self.gym.id}/students/").json()
        self.assertIn("?s=", rows[0]["photo"])

    def test_other_coach_cannot_obtain_url(self):
        self._student_with_photo()
        u2 = User.objects.create_user(phone_number="09180000002", password="StrongPass123", gender="male", is_staff_user=True)
        GymStaffAccess.objects.create(user=u2, gym=self.gym, role="coach")
        c2 = APIClient(); c2.force_authenticate(u2)
        self.assertEqual(c2.get(f"/api/gym-panel/coach/gyms/{self.gym.id}/students/").json(), [])

    def test_path_traversal_and_non_private_paths_rejected(self):
        anon = APIClient()
        for p in ("uploads/user/avatar/../../../etc/passwd", "../settings.py", "gyms/gallery/a.png",
                  "uploads/sliders/a.png", "uploads/coach/students//x.png"):
            tok = sign_path(p)
            self.assertIn(anon.get(f"/api/media/private/{p}?s={tok}").status_code, (404, 403), p)
        self.assertFalse(is_private_path("gyms/gallery/a.png"))

    def test_expired_signature_rejected(self):
        os.makedirs(os.path.join(TMP, "uploads/user/avatar"), exist_ok=True)
        with open(os.path.join(TMP, "uploads/user/avatar/a.png"), "wb") as f:
            f.write(png().read())
        url = build_private_url("uploads/user/avatar/a.png")
        self.assertEqual(APIClient().get(url).status_code, 200)
        with override_settings(), self.settings():
            import core.private_media as pm
            old = pm.MAX_AGE; pm.MAX_AGE = -1
            try:
                self.assertEqual(APIClient().get(url).status_code, 403)
            finally:
                pm.MAX_AGE = old

    def test_only_image_extensions_served(self):
        os.makedirs(os.path.join(TMP, "uploads/user/avatar"), exist_ok=True)
        with open(os.path.join(TMP, "uploads/user/avatar/x.html"), "w") as f:
            f.write("<script>alert(1)</script>")
        self.assertEqual(APIClient().get(build_private_url("uploads/user/avatar/x.html")).status_code, 404)

    def test_profile_avatar_is_signed_and_filename_has_no_phone(self):
        u = User.objects.create_user(phone_number="09180000003", password="StrongPass123", gender="male")
        c = APIClient(); c.force_authenticate(u)
        r = c.patch("/api/accounts/profile/", {"gender": "male", "avatar": png()}, format="multipart")
        self.assertEqual(r.status_code, 200, r.data)
        u.refresh_from_db()
        self.assertNotIn("09180000003", u.avatar.name)
        got = c.get("/api/accounts/profile/").json()
        self.assertIn("/api/media/private/uploads/user/avatar/", got["avatar"])
        self.assertIn("?s=", got["avatar"])

    @override_settings(PRIVATE_MEDIA_USE_ACCEL=True, PRIVATE_MEDIA_ACCEL_PREFIX="/protected-media/")
    def test_accel_redirect_mode(self):
        os.makedirs(os.path.join(TMP, "uploads/user/avatar"), exist_ok=True)
        with open(os.path.join(TMP, "uploads/user/avatar/b.png"), "wb") as f:
            f.write(png().read())
        r = APIClient().get(build_private_url("uploads/user/avatar/b.png"))
        self.assertEqual(r["X-Accel-Redirect"], "/protected-media/uploads/user/avatar/b.png")
