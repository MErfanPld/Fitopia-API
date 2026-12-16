from io import BytesIO
from tempfile import TemporaryDirectory

from PIL import Image
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from .models import Article


class BlogTests(TestCase):
    def setUp(self):
        self.data = dict(title="تمرین", slug="ورزش", category="سلامت", author="تیم",
                         excerpt="خلاصه", body="## تمرین\nمتن", seo_title="عنوان کوتاه")
        self.staff = get_user_model().objects.create_superuser(phone_number="09120000000")

    def test_staff_only(self):
        self.assertEqual(self.client.get("/panel/blog/").status_code, 302)
        self.client.force_login(get_user_model().objects.create_user(phone_number="09120000001", gender="male"))
        self.assertEqual(self.client.post("/panel/blog/new/", self.data).status_code, 302)
        self.assertFalse(Article.objects.filter(slug="ورزش").exists())
        self.assertEqual(self.client.post("/api/blog/", self.data).status_code, 405)

    def test_publication(self):
        self.client.force_login(self.staff)
        self.assertContains(self.client.get("/panel/blog/new/"), "عنوان سئو")
        self.assertRedirects(self.client.post("/panel/blog/new/", self.data), "/panel/blog/")
        article = Article.objects.get(slug="ورزش")
        edit = f"/panel/blog/{article.pk}/"
        url = "/api/blog/ورزش/"
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertNotIn(article.slug, [a["slug"] for a in self.client.get("/api/blog/").json()])
        with TemporaryDirectory() as root, self.settings(MEDIA_ROOT=root):
            buf = BytesIO()
            Image.new("RGB", (10, 10)).save(buf, "PNG")
            cover = SimpleUploadedFile("cover.png", buf.getvalue(), "image/png")
            self.assertRedirects(self.client.post(edit, dict(self.data, published="on", cover=cover)), "/panel/blog/")
            detail = self.client.get(url).json()
            self.assertIn("/media/blog/", detail["cover"])
            self.assertEqual(detail["seo_title"], "عنوان کوتاه")
            self.assertEqual(self.client.get("/api/blog/").json()[0]["slug"], article.slug)
            self.assertRedirects(self.client.post(edit, dict(self.data, slug="changed")), "/panel/blog/")
            article.refresh_from_db()
            self.assertEqual(article.slug, "ورزش")
            self.assertEqual(self.client.get(url).status_code, 404)
