"""
زیرساخت امن پرداخت اشتراک (بدون درگاه واقعی).

هیچ درگاهی در این پروژه پیاده‌سازی نشده است. `PAYMENT_PROVIDER` به‌صورت پیش‌فرض
خالی است و تا زمانی که یک provider واقعی ثبت و تنظیم نشود، فعال‌سازی اشتراک
پولی غیرفعال می‌ماند (خرید پولی ⇒ 503). برای افزودن درگاه:

1. زیرکلاس PaymentProvider بنویسید (initiate / verify با فراخوانی سرور-به-سرور
   به API درگاه و بررسی merchant، مبلغ و authority).
2. آن را در PROVIDERS ثبت کنید و PAYMENT_PROVIDER=<name> را در env بگذارید.
"""
from dataclasses import dataclass
from typing import Optional

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import PaymentTransaction, UserDiscountProfile, UserSubscription
from .services import merge_purchase_into_active


class PaymentUnavailable(Exception):
    """درگاه پرداخت پیکربندی نشده است."""


@dataclass
class InitiateResult:
    authority: str
    redirect_url: str


@dataclass
class VerifyResult:
    ok: bool
    amount: int = 0
    ref_id: str = ""


class PaymentProvider:
    name = ""

    def initiate(self, txn: PaymentTransaction, callback_url: str) -> InitiateResult:
        raise NotImplementedError

    def extract_authority(self, request) -> Optional[str]:
        """authority را از درخواست callback بخوان (فقط برای پیدا کردن تراکنش)."""
        raise NotImplementedError

    def verify(self, txn: PaymentTransaction) -> VerifyResult:
        """تایید سرور-به-سرور با درگاه؛ هرگز از پارامترهای کلاینت برای موفقیت استفاده نشود."""
        raise NotImplementedError


PROVIDERS: dict = {}


def get_provider() -> PaymentProvider:
    name = getattr(settings, "PAYMENT_PROVIDER", "") or ""
    provider = PROVIDERS.get(name)
    if not name or provider is None:
        raise PaymentUnavailable("درگاه پرداخت پیکربندی نشده است.")
    return provider


# ── تخفیف (رزرو هنگام شروع پرداخت) ───────────────────────────────────────────
def reserve_discount(user, plan) -> int:
    """بخشی از تخفیف را که پوشش‌دهندهٔ قیمت پلن است کم و رزرو می‌کند (باید داخل atomic باشد)."""
    profile = UserDiscountProfile.objects.select_for_update().filter(user=user).first()
    if not profile or profile.discount_amount <= 0:
        return 0
    amount = min(profile.discount_amount, plan.price)
    profile.discount_amount -= amount
    profile.is_used = profile.discount_amount == 0
    profile.save(update_fields=["discount_amount", "is_used", "updated_at"])
    return amount


def release_discount(user, amount: int):
    if amount <= 0:
        return
    profile, _ = UserDiscountProfile.objects.select_for_update().get_or_create(user=user)
    profile.discount_amount += amount
    profile.is_used = False
    profile.save(update_fields=["discount_amount", "is_used", "updated_at"])


# ── فعال‌سازی ──────────────────────────────────────────────────────────────
def activate_subscription(txn: PaymentTransaction) -> UserSubscription:
    """پس از تایید معتبر: ساخت اشتراک (دقیقاً یک‌بار)."""
    sub, _ = merge_purchase_into_active(
        user=txn.user, plan=txn.plan,
        paid_amount=txn.amount + txn.discount_amount,
        discount_applied=txn.discount_amount,
    )
    return sub


def verify_and_activate(txn_id: int) -> PaymentTransaction:
    """
    idempotent: اگر قبلاً paid شده، همان را برمی‌گرداند و اشتراک تکراری نمی‌سازد.
    مبلغ تایید‌شدهٔ درگاه باید دقیقاً با txn.amount برابر باشد.
    """
    with transaction.atomic():
        txn = PaymentTransaction.objects.select_for_update(of=("self",)).select_related("plan", "user").get(pk=txn_id)
        if txn.status != PaymentTransaction.STATUS_PENDING:
            return txn
        provider = get_provider()
        result = provider.verify(txn)
        if result.ok and int(result.amount) == int(txn.amount):
            txn.subscription = activate_subscription(txn)
            txn.status = PaymentTransaction.STATUS_PAID
            txn.provider_ref = result.ref_id[:128]
            txn.verified_at = timezone.now()
            txn.save(update_fields=["subscription", "status", "provider_ref", "verified_at"])
        else:
            txn.status = PaymentTransaction.STATUS_FAILED
            txn.verified_at = timezone.now()
            txn.save(update_fields=["status", "verified_at"])
            release_discount(txn.user, txn.discount_amount)
        return txn
