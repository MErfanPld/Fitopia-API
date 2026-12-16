from django.conf import settings
from django.db import models
from django.utils import timezone


class BlogLabel(models.Model):
    name = models.CharField("نام", max_length=80, unique=True)

    class Meta:
        abstract = True
        ordering = ["name"]

    def __str__(self):
        return self.name


class Category(BlogLabel):
    pass


class Tag(BlogLabel):
    pass


class Article(models.Model):
    title = models.CharField("عنوان", max_length=200)
    slug = models.SlugField("نشانی مقاله", max_length=180, unique=True, allow_unicode=True,
                            help_text="حروف فارسی یا انگلیسی، عدد و خط تیره؛ پس از انتشار ثابت است.")
    category = models.ForeignKey(Category, verbose_name="دسته‌بندی", on_delete=models.PROTECT)
    tags = models.ManyToManyField(Tag, verbose_name="برچسب‌ها", blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                   null=True, editable=False, related_name="blog_articles")
    author = models.CharField("نویسنده", max_length=100, default="تیم فیتوپیا")
    excerpt = models.CharField("خلاصه", max_length=400)
    body = models.TextField("متن مقاله", help_text="هر بند در یک خط؛ برای زیرعنوان از ## و یک فاصله استفاده کنید.")
    cover = models.ImageField("تصویر شاخص", upload_to="blog/%Y/%m/", blank=True)
    cover_alt = models.CharField("توضیح تصویر", max_length=180, blank=True)
    seo_title = models.CharField("عنوان سئو", max_length=70, blank=True)
    meta_description = models.CharField("توضیحات متا", max_length=180, blank=True)
    published = models.BooleanField("انتشار عمومی", default=False)
    published_at = models.DateTimeField(null=True, editable=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-published_at", "-pk"]
        indexes = [models.Index(fields=["published", "-published_at"])]

    def save(self, *args, **kwargs):
        if self.published and not self.published_at:
            self.published_at = timezone.now()
            if kwargs.get("update_fields") is not None:
                kwargs["update_fields"] = set(kwargs["update_fields"]) | {"published_at"}
        super().save(*args, **kwargs)

    def __str__(self):
        return self.title
