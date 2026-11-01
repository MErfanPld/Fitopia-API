from django.db import models


class PhoneOTP(models.Model):
    """کد یک‌بارمصرف ۵رقمی پیامکی (ثبت‌نام / ورود / فراموشی رمز)."""

    PURPOSE_REGISTER = "register"
    PURPOSE_LOGIN = "login"
    PURPOSE_RESET = "reset_password"
    PURPOSE_CHOICES = [
        (PURPOSE_REGISTER, "ثبت‌نام"),
        (PURPOSE_LOGIN, "ورود"),
        (PURPOSE_RESET, "فراموشی رمز"),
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
