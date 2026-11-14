"""محتوای داینامیک سایت لندینگ (fitopia-app.com) — همه از پنل ادمین جنگو قابل ویرایش است."""
from django.db import models


class LandingSettings(models.Model):
    """تنظیمات تک‌ردیفی لندینگ: راه‌های تماس، شبکه‌های اجتماعی، نماد اعتماد و آمار."""

    contact_phone = models.CharField(max_length=30, blank=True, verbose_name="شماره تماس")
    contact_email = models.EmailField(blank=True, verbose_name="ایمیل پشتیبانی")
    address = models.CharField(max_length=300, blank=True, verbose_name="نشانی")
    instagram_url = models.URLField(blank=True, verbose_name="اینستاگرام")
    telegram_url = models.URLField(blank=True, verbose_name="تلگرام")
    x_url = models.URLField(blank=True, verbose_name="X (توییتر)")
    linkedin_url = models.URLField(blank=True, verbose_name="لینکدین")
    enamad_url = models.URLField(max_length=500, blank=True, verbose_name="لینک تأیید نماد اعتماد (اینماد)")
    enamad_image_url = models.URLField(max_length=500, blank=True, verbose_name="آدرس تصویر نماد اعتماد")

    show_stats = models.BooleanField(default=False, verbose_name="نمایش بخش آمار")
    # خالی = عدد واقعی از دیتابیس؛ پر = همین عدد نمایش داده می‌شود
    stat_gyms = models.PositiveIntegerField(null=True, blank=True, verbose_name="تعداد باشگاه (خالی = واقعی)")
    stat_users = models.PositiveIntegerField(null=True, blank=True, verbose_name="تعداد کاربر (خالی = واقعی)")
    stat_active_subscriptions = models.PositiveIntegerField(null=True, blank=True, verbose_name="اشتراک فعال (خالی = واقعی)")
    stat_visits = models.PositiveIntegerField(null=True, blank=True, verbose_name="ورود ثبت‌شده (خالی = واقعی)")
    show_partner_gyms_auto = models.BooleanField(
        default=True, verbose_name="نمایش خودکار باشگاه‌های واقعی به‌عنوان همکار",
        help_text="اگر روشن باشد و فهرست «باشگاه‌های همکار» خالی باشد، نام باشگاه‌های ثبت‌شده نمایش داده می‌شود.",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "تنظیمات لندینگ"
        verbose_name_plural = "تنظیمات لندینگ"

    def __str__(self):
        return "تنظیمات لندینگ"

    def save(self, *args, **kwargs):
        self.pk = 1  # singleton
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class Testimonial(models.Model):
    name = models.CharField(max_length=80, verbose_name="نام")
    role = models.CharField(max_length=120, blank=True, verbose_name="سمت / توضیح")
    text = models.TextField(max_length=600, verbose_name="متن نظر")
    is_active = models.BooleanField(default=True, verbose_name="نمایش")
    order = models.PositiveSmallIntegerField(default=0, verbose_name="ترتیب")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["order", "id"]
        verbose_name = "نظر کاربر (لندینگ)"
        verbose_name_plural = "نظرات کاربران (لندینگ)"

    def __str__(self):
        return self.name


class Partner(models.Model):
    name = models.CharField(max_length=80, verbose_name="نام باشگاه / همکار")
    is_active = models.BooleanField(default=True, verbose_name="نمایش")
    order = models.PositiveSmallIntegerField(default=0, verbose_name="ترتیب")

    class Meta:
        ordering = ["order", "id"]
        verbose_name = "باشگاه همکار (لندینگ)"
        verbose_name_plural = "باشگاه‌های همکار (لندینگ)"

    def __str__(self):
        return self.name


class GymPartnershipRequest(models.Model):
    """درخواست «ثبت باشگاه» از فرم لندینگ."""

    STATUS_CHOICES = [("new", "جدید"), ("contacted", "تماس گرفته شد"), ("done", "انجام شد"), ("rejected", "رد شد")]

    gym_name = models.CharField(max_length=150, verbose_name="نام باشگاه")
    owner_name = models.CharField(max_length=120, verbose_name="نام مسئول")
    phone = models.CharField(max_length=20, verbose_name="شماره تماس")
    city = models.CharField(max_length=80, blank=True, verbose_name="شهر")
    address = models.CharField(max_length=300, blank=True, verbose_name="نشانی")
    message = models.TextField(max_length=1000, blank=True, verbose_name="توضیحات")
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="new", db_index=True, verbose_name="وضعیت")
    admin_note = models.TextField(blank=True, verbose_name="یادداشت ادمین")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="تاریخ ثبت")

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "درخواست ثبت باشگاه"
        verbose_name_plural = "درخواست‌های ثبت باشگاه"

    def __str__(self):
        return f"{self.gym_name} — {self.phone}"
