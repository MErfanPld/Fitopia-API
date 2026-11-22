"""
زیرساخت امن پرداخت اشتراک (provider قابل تنظیم؛ پیش‌فرض: غیرفعال).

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


class GatewayError(Exception):
    """خطای ارتباط/پاسخ نامعلوم درگاه (timeout، شبکه، پاسخ ناقص). نتیجهٔ پرداخت «نامعلوم» است، نه ناموفق."""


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


def _build_configured_provider(name: str):
    """providerهای داخلی؛ فقط با تنظیم کامل env ساخته می‌شوند (هیچ credential ای hardcode نیست)."""
    if name == "zarinpal":
        merchant = (getattr(settings, "ZARINPAL_MERCHANT_ID", "") or "").strip()
        if not merchant:
            return None
        from .gateways.zarinpal import ZarinPalProvider

        return ZarinPalProvider(
            merchant, sandbox=bool(getattr(settings, "ZARINPAL_SANDBOX", False)),
            timeout=float(getattr(settings, "PAYMENT_GATEWAY_TIMEOUT", 10)),
        )
    if name == "vandar":
        api_key = (getattr(settings, "VANDAR_API_KEY", "") or "").strip()
        if not api_key:
            return None
        from .gateways.vandar import VandarProvider

        return VandarProvider(api_key, timeout=float(getattr(settings, "PAYMENT_GATEWAY_TIMEOUT", 10)))
    return None


def payment_mode() -> str:
    return (getattr(settings, "PAYMENT_MODE", "") or "").lower()


def get_provider() -> PaymentProvider:
    mode = payment_mode()
    if mode == "test":
        from .gateways.test import TestProvider

        return TestProvider()
    # production (یا حالت قدیمی): فقط درگاه واقعی؛ هرگز بی‌صدا به test سوئیچ نمی‌شود
    name = getattr(settings, "PAYMENT_PROVIDER", "") or ""
    if name == "test":
        raise PaymentUnavailable("provider آزمایشی فقط با PAYMENT_MODE=test مجاز است.")
    provider = PROVIDERS.get(name) or (_build_configured_provider(name) if name else None)
    if not name or provider is None:
        raise PaymentUnavailable("درگاه پرداخت پیکربندی نشده است.")
    return provider


def cancel_transaction(txn: PaymentTransaction) -> bool:
    """لغو توسط کاربر (فقط pending) ⇒ cancelled + بازگرداندن تخفیف (داخل atomic با قفل txn)."""
    if txn.status != PaymentTransaction.STATUS_PENDING:
        return False
    txn.status = PaymentTransaction.STATUS_CANCELLED
    txn.verified_at = timezone.now()
    txn.save(update_fields=["status", "verified_at"])
    release_discount(txn.user, txn.discount_amount)
    return True


def new_expiry():
    return timezone.now() + timezone.timedelta(minutes=int(getattr(settings, "PAYMENT_PENDING_TTL_MINUTES", 30)))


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


def expire_transaction(txn: PaymentTransaction) -> bool:
    """pending منقضی ⇒ expired + بازگرداندن تخفیف رزروشده (باید داخل atomic با قفل txn باشد)."""
    if txn.status != PaymentTransaction.STATUS_PENDING:
        return False
    txn.status = PaymentTransaction.STATUS_EXPIRED
    txn.save(update_fields=["status"])
    release_discount(txn.user, txn.discount_amount)
    return True


def verify_and_activate(txn_id: int) -> PaymentTransaction:
    """
    ایدمپوتنت، هم‌زمان‌امن و مقاوم به خطای درگاه:
    - paid/failed/expired ⇒ همان را برمی‌گرداند (اشتراک تکراری نمی‌سازد).
    - pending منقضی ⇒ expired (بدون فراخوانی درگاه، بدون فعال‌سازی).
    - خطای ارتباط با درگاه ⇒ GatewayError (تراکنش pending می‌ماند؛ می‌توان دوباره تلاش کرد).
    - موفقیت فقط وقتی provider.verify موفق باشد و مبلغ دقیقاً برابر txn.amount باشد.
    """
    with transaction.atomic():
        txn = PaymentTransaction.objects.select_for_update(of=("self",)).select_related("plan", "user").get(pk=txn_id)
        if txn.status != PaymentTransaction.STATUS_PENDING:
            return txn
        if txn.is_expired:
            expire_transaction(txn)
            return txn
        provider = get_provider()
        result = provider.verify(txn)  # GatewayError ⇒ rollback، pending می‌ماند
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
