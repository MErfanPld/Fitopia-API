from django.db import models


class PhoneOTP(models.Model):
    """کد یک‌بارمصرف ۵رقمی پیامکی (ثبت‌نام / ورود / فراموشی رمز)."""

    PURPOSE_REGISTER = "register"
    PURPOSE_LOGIN = "login"
    PURPOSE_RESET = "reset_password"
    PURPOSE_GYM_RESET = "gym_reset_password"
    PURPOSE_CHOICES = [
        (PURPOSE_REGISTER, "ثبت‌نام"),
        (PURPOSE_LOGIN, "ورود"),
        (PURPOSE_RESET, "فراموشی رمز"),
        (PURPOSE_GYM_RESET, "فراموشی رمز پنل باشگاه"),
    ]

    phone_number = models.CharField(max_length=15, db_index=True)
    purpose = models.CharField(max_length=20, choices=PURPOSE_CHOICES)
    code_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    consumed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["phone_number", "purpose", "-created_at"])]
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.phone_number} {self.purpose}"


class SupportTicket(models.Model):
    """تیکت پشتیبانیِ کاربر اپ به تیم فیتوپیا (پاسخ از پنل ادمین جنگو)."""

    STATUS_CHOICES = [("open", "باز"), ("answered", "پاسخ داده‌شده"), ("closed", "بسته")]

    user = models.ForeignKey("users.User", on_delete=models.CASCADE, related_name="support_tickets", verbose_name="کاربر")
    subject = models.CharField(max_length=120, verbose_name="موضوع")
    message = models.TextField(max_length=2000, verbose_name="متن پیام")
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="open", db_index=True, verbose_name="وضعیت")
    admin_reply = models.TextField(blank=True, verbose_name="پاسخ پشتیبانی")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="تاریخ ثبت")
    replied_at = models.DateTimeField(null=True, blank=True, verbose_name="تاریخ پاسخ")

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "تیکت پشتیبانی کاربر"
        verbose_name_plural = "تیکت‌های پشتیبانی کاربران"

    def __str__(self):
        return f"#{self.pk} {self.subject}"
