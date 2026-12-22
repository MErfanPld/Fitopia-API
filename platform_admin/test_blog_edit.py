from django.test import TestCase
from django.urls import reverse

from blog.models import Article, Category, Tag
from users.models import User


class PublishedArticleEditTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            phone_number="09100000111", password="StrongPass123"
        )
        self.client.force_login(self.admin)
        self.category, _ = Category.objects.get_or_create(name="تمرین")
        self.tags = [Tag.objects.get_or_create(name=name)[0] for name in ("بدنسازی", "سلامت")]
        self.article = Article.objects.create(
            title="مقاله منتشرشده", slug="published-article", category=self.category,
            excerpt="خلاصه موجود", body="متن موجود", cover="blog/existing.webp",
            cover_alt="تصویر تمرین", seo_title="عنوان سئو", meta_description="متای موجود",
            published=True, created_by=self.admin, author="مدیر فیتوپیا",
        )
        self.article.tags.set(self.tags)
        self.url = reverse("platform_admin:article_edit", args=[self.article.pk])

    def test_get_prefills_published_article_and_selected_tags(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        form = response.context["form"]
        self.assertFalse(form.is_bound)
        for field, expected in {
            "title": self.article.title, "excerpt": self.article.excerpt,
            "body": self.article.body, "cover_alt": self.article.cover_alt,
            "seo_title": self.article.seo_title,
            "meta_description": self.article.meta_description,
        }.items():
            self.assertEqual(form[field].value(), expected)
        self.assertEqual(form["category"].value(), self.category.pk)
        self.assertEqual(set(form["tags"].value()), {tag.pk for tag in self.tags})
        self.assertTrue(form["published"].value())
        self.assertTrue(form.fields["slug"].disabled)
        self.assertEqual(form["slug"].value(), self.article.slug)
        self.assertEqual(form["cover"].value().name, self.article.cover.name)
        selected_tags = {
            int(str(option.data["value"]))
            for option in form["tags"].subwidgets if option.data["selected"]
        }
        self.assertEqual(selected_tags, {tag.pk for tag in self.tags})

    def test_post_keeps_slug_cover_publication_and_tags(self):
        response = self.client.post(self.url, {
            "title": "عنوان ویرایش‌شده", "category": str(self.category.pk),
            "tags": [str(tag.pk) for tag in self.tags],
            "excerpt": self.article.excerpt, "body": self.article.body,
            "cover_alt": self.article.cover_alt, "seo_title": self.article.seo_title,
            "meta_description": self.article.meta_description, "published": "on",
        })
        self.assertEqual(response.status_code, 302)
        self.article.refresh_from_db()
        self.assertEqual(self.article.title, "عنوان ویرایش‌شده")
        self.assertEqual(self.article.slug, "published-article")
        self.assertEqual(self.article.cover.name, "blog/existing.webp")
        self.assertTrue(self.article.published)
        self.assertEqual(set(self.article.tags.values_list("pk", flat=True)), {tag.pk for tag in self.tags})
