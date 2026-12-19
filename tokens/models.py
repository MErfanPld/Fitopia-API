import random
from datetime import timedelta

from django.db import models, transaction
from django.db.models import Q
from django.utils import timezone

from .redis_store import delete_token, store_token

TOKEN_TTL_MINUTES = 15
TOKEN_COOLDOWN_HOURS = 4


def default_valid_until():
    """توکن ۱۵ دقیقه اعتبار دارد."""
    return timezone.now() + timedelta(minutes=TOKEN_TTL_MINUTES)


def generate_five_digit_code() -> str:
    """کد ۵رقمی یکتا بین توکن‌های فعال (۱۰۰۰۰–۹۹۹۹۹)."""
    for _ in range(80):
        code = f"{random.randint(10000, 99999)}"
        if not GymToken.objects.filter(token_code=code, status="active").exists():
            return code
    return f"{random.randint(10000, 99999)}"


# هر ورودِ تأییدشده در باشگاه دقیقاً این تعداد اعتبار کم می‌کند (برای همهٔ رشته‌ها یکسان)
CREDITS_PER_ENTRY = 1


class GymToken(models.Model):
    STATUS_CHOICES = [
        ("active", "فعال"),
        ("used", "استفاده‌شده"),
        ("expired", "منقضی‌شده"),
    ]

    subscription = models.ForeignKey(
        "subscriptions.UserSubscription",
        on_delete=models.CASCADE,
        related_name="gym_tokens",
        verbose_name="اشتراک",
    )
    gym = models.ForeignKey(
        "gym.Gym",
        on_delete=models.CASCADE,
        related_name="tokens",
        verbose_name="باشگاه",
        null=True,
        blank=True,
        help_text="اگر خالی باشد، بلیت سراسری برای همه باشگاه‌های پلن است.",
    )
    token_code = models.CharField(
        max_length=5,
        editable=False,
        db_index=True,
        verbose_name="کد توکن",
        help_text="کد ۵رقمی؛ ۱۵ دقیقه اعتبار",
    )
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="active",
        verbose_name="وضعیت",
    )
    issued_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name="زمان صدور",
    )
    valid_until = models.DateTimeField(
        default=default_valid_until,
        verbose_name="اعتبار تا",
        help_text="پیش‌فرض ۱۵ دقیقه پس از صدور",
    )
    used_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="زمان استفاده",
    )

    class Meta:
        verbose_name = "توکن باشگاه"
        verbose_name_plural = "توکن‌های باشگاه"
        ordering = ["-issued_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["token_code"],
                condition=Q(status="active"),
                name="unique_active_gym_token_code",
            ),
        ]

    def __str__(self):
        gym_label = self.gym.name if self.gym_id else "سراسری"
        return f"{self.subscription.user} - {gym_label} - {self.token_code} - {self.status}"

    @property
    def is_valid(self):
        return self.status == "active" and self.valid_until > timezone.now()

    @property
    def seconds_remaining(self):
        if not self.is_valid:
            return 0
        return max(int((self.valid_until - timezone.now()).total_seconds()), 0)

    def save(self, *args, **kwargs):
        creating = self.pk is None
        if not self.token_code:
            self.token_code = generate_five_digit_code()
        if creating and not self.valid_until:
            self.valid_until = default_valid_until()
        super().save(*args, **kwargs)
        if creating and self.status == "active":
            self.sync_to_redis()

    def sync_to_redis(self):
        if self.status != "active":
            return
        ttl = max(int((self.valid_until - timezone.now()).total_seconds()), 1)
        store_token(
            self.token_code,
            {
                "token_id": self.pk,
                "subscription_id": self.subscription_id,
                "gym_id": self.gym_id,
                "status": self.status,
                "valid_until": self.valid_until.isoformat(),
            },
            ttl_seconds=ttl,
        )

    def use(self, *, sport_id, gym_id=None):
        """مصرف توکن + کسر اعتبار اشتراک فقط پس از تایید باشگاه."""
        with transaction.atomic():
            try:
                locked = (
                    # of=("self",): PostgreSQL نمی‌پذیرد FOR UPDATE روی سمت nullable join (gym)
                    GymToken.objects.select_for_update(of=("self",))
                    .select_related("subscription__user", "gym", "subscription")
                    .get(pk=self.pk)
                )
            except GymToken.DoesNotExist:
                return False

            if not (
                locked.status == "active"
                and locked.valid_until > timezone.now()
            ):
                return False

            if locked.gym_id and gym_id and locked.gym_id != gym_id:
                return False
            if not locked.gym_id:
                locked.gym_id = gym_id
            if not locked.gym_id:
                return False

            # اشتراک را قفل کن و اعتبار آن را دوباره بسنج؛ بدون این کار چند
            # توکن هم‌زمان (باشگاه‌های مختلف) می‌توانند سهمیه را رد کنند.
            from subscriptions.models import UserSubscription

            sub = UserSubscription.objects.select_for_update().get(
                pk=locked.subscription_id
            )
            if (
                sub.status != "active"
                or sub.end_date <= timezone.now()
                or sub.tokens_remaining <= 0
            ):
                return False

            from subscriptions.sport_access import plan_allows

            if not plan_allows(sub.plan_id, locked.gym_id, sport_id):
                return False

            locked.status = "used"
            locked.used_at = timezone.now()
            locked.save(update_fields=["status", "used_at", "gym"])

            # کسر اعتبار فقط بعد از تایید باشگاه‌دار
            sub.tokens_used = (sub.tokens_used or 0) + CREDITS_PER_ENTRY
            sub.save(update_fields=["tokens_used"])
            if sub.tokens_remaining <= 0:
                # اعتبار اشتراک جاری تمام شد ⇒ پس از commit، اشتراک رزرو بعدی (در صورت وجود) فعال شود
                from django.db import transaction as _tx
                from subscriptions.services import sync_user_subscriptions

                _uid = sub.user_id
                _tx.on_commit(lambda: sync_user_subscriptions(_uid))

            self.status = locked.status
            self.used_at = locked.used_at

            delete_token(locked.token_code)

            # اعلان بلادرنگ (بعد از commit): تایید، کسر اعتبار، شروع قفل ۴ ساعته
            from realtime.events import publish_token_approved

            publish_token_approved(
                locked, cooldown_until=locked.used_at + timedelta(hours=TOKEN_COOLDOWN_HOURS)
            )

            from gym_panel.models import GymVisit, GymCustomer

            GymVisit.objects.create(
                gym=locked.gym,
                sport_id=sport_id,
                price=locked.gym.settlement_price(at=locked.used_at, gender=locked.subscription.user.gender),
                pricing_window=locked.gym.settlement_category(locked.used_at, locked.subscription.user.gender),
                method="token",
                source="token",
                token=locked,
            )

            fitopia_user = locked.subscription.user
            GymCustomer.objects.get_or_create(
                gym=locked.gym,
                fitopia_user=fitopia_user,
                defaults={
                    "full_name": (
                        fitopia_user.full_name
                        or fitopia_user.username
                        or "بدون نام"
                    ),
                    "phone": fitopia_user.phone_number or "",
                    "sport_id": sport_id,
                    "join_date": timezone.localdate(),
                    "source": "token",
                },
            )
            return True

    def expire(self):
        if self.status == "active":
            self.status = "expired"
            self.save(update_fields=["status"])
            delete_token(self.token_code)
            from realtime.events import publish_token_expired

            publish_token_expired(self, reason="expired")

    def generate_qr_base64(self):
        import qrcode
        import base64
        from io import BytesIO

        qr = qrcode.QRCode(
            version=1,
            error_correction=qrcode.constants.ERROR_CORRECT_L,
            box_size=10,
            border=4,
        )
        qr.add_data(str(self.token_code))
        qr.make(fit=True)

        img = qr.make_image(fill_color="black", back_color="white")
        buffer = BytesIO()
        img.save(buffer, format="PNG")
        buffer.seek(0)

        encoded = base64.b64encode(buffer.getvalue()).decode("utf-8")
        return f"data:image/png;base64,{encoded}"
