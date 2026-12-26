from django.conf import settings
from django.db import models


class Campaign(models.Model):
    class State(models.TextChoices):
        DRAFT = "draft", "پیش‌نمایش"
        QUEUED = "queued", "در صف"
        DONE = "done", "پردازش شده"
        CANCELLED = "cancelled", "لغو شده"

    message = models.CharField(max_length=1000)
    audience = models.CharField(max_length=255)
    promotional = models.BooleanField(default=False)
    fingerprint = models.CharField(max_length=64, db_index=True)
    state = models.CharField(max_length=15, choices=State.choices, default=State.DRAFT, db_index=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    confirmed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    excluded_count = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-pk"]


class Recipient(models.Model):
    class State(models.TextChoices):
        PENDING = "pending", "در انتظار"
        SENDING = "sending", "در حال ارسال"
        ACCEPTED = "accepted", "پذیرش توسط درگاه"
        FAILED = "failed", "رد شده / تنظیمات نامعتبر"
        UNKNOWN = "unknown", "نامشخص؛ نیازمند بررسی"
        SUPPRESSED = "suppressed", "عدم مجوز ارسال"
        CANCELLED = "cancelled", "لغوشده پیش از تلاش ارسال"

    campaign = models.ForeignKey(Campaign, on_delete=models.CASCADE, related_name="recipients")
    # Only eligible recipients from the preview are persisted. UI masks numbers in history.
    phone = models.CharField(max_length=11)
    state = models.CharField(max_length=15, choices=State.choices, default=State.PENDING)
    attempted_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    provider_ref = models.CharField(max_length=100, blank=True)
    failure_code = models.CharField(max_length=80, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["campaign", "phone"], name="sms_unique_campaign_phone")]
        indexes = [models.Index(fields=["state", "campaign"], name="sms_recipient_queue_idx")]


class ConfirmGuard(models.Model):
    fingerprint = models.CharField(primary_key=True, max_length=64)
    confirmed_at = models.DateTimeField()


class Preference(models.Model):
    class State(models.TextChoices):
        BLOCKED = "blocked", "عدم دریافت پیامک مرکز"
        CONSENTED = "consented", "رضایت ثبت‌شده برای تبلیغات"
        DEFAULT = "default", "فقط اطلاع‌رسانی"

    phone = models.CharField(max_length=11, primary_key=True)
    state = models.CharField(max_length=15, choices=State.choices)


class PreferenceEvent(models.Model):
    phone = models.CharField(max_length=11)
    state = models.CharField(max_length=15, choices=Preference.State.choices)
    reason = models.CharField(max_length=300)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
