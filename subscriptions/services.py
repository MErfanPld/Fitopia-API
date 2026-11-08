"""منطق تجمیع اشتراک‌های فعال کاربر."""
from datetime import timedelta

from django.db import transaction
from django.db.models import Sum, F
from django.utils import timezone

from .models import UserSubscription


def active_subscriptions_qs(user):
    return UserSubscription.objects.filter(
        user=user,
        status="active",
        end_date__gt=timezone.now(),
    ).select_related("plan").prefetch_related("plan__gyms")


def total_tokens_remaining(user) -> int:
    total = 0
    for sub in active_subscriptions_qs(user):
        total += max(sub.tokens_remaining, 0)
    return total


def pick_subscription_for_token(user):
    """اولین اشتراک فعال با توکن باقیمانده (قدیمی‌تر اول — مصرف عادلانه)."""
    for sub in active_subscriptions_qs(user).order_by("end_date", "id"):
        if sub.tokens_remaining > 0:
            return sub
    return None


def union_gym_ids(user):
    ids = set()
    for sub in active_subscriptions_qs(user):
        ids.update(sub.plan.gyms.values_list("id", flat=True))
    return ids


def merge_purchase_into_active(user, plan, paid_amount, discount_applied):
    """
    اگر اشتراک فعال وجود داشته باشد:
      - توکن‌های پلن جدید به tokens_total اضافه می‌شود
      - مدت از تاریخ پایان فعلی (یا الان) به‌اندازه duration_days تمدید می‌شود
      - مبلغ پرداختی جمع می‌شود
      - plan به پلن جدید تغییر می‌کند و باشگاه‌های پلن قبلی به پلن جدید اضافه می‌شوند
        (فقط روی همان instance پلن خریداری‌شده؛ برای پلن‌های مشترک با احتیاط)
    در غیر این صورت اشتراک جدید ساخته می‌شود.

    برای جلوگیری از آلوده شدن پلن مشترک دیگران، باشگاه‌های قدیمی
    فقط روی اشتراک نگه داشته نمی‌شوند مگر از طریق چند اشتراک فعال.

    استراتژی نهایی (امن):
      - اشتراک قبلی را فعال نگه دار
      - اشتراک جدید بساز
      - هر دو همزمان active باشند (stack)
    """
    with transaction.atomic():
        actives = list(
            UserSubscription.objects.select_for_update()
            .filter(user=user, status="active", end_date__gt=timezone.now())
            .order_by("id")
        )

        # همیشه اشتراک جدید ایجاد می‌شود و قبلی‌ها cancel نمی‌شوند
        subscription = UserSubscription(
            user=user,
            plan=plan,
            paid_amount=paid_amount,
            discount_applied=discount_applied,
            status="active",
        )
        # save() مدل start/end/tokens_total را ست می‌کند
        subscription.save()

        stacked_from = [s.id for s in actives]
        from realtime.events import publish_subscription_changed

        publish_subscription_changed(user.id, reason="purchase")
        return subscription, stacked_from


def aggregate_subscription_payload(user):
    """داده تجمیعی برای نمایش اشتراک فعلی کاربر."""
    actives = list(active_subscriptions_qs(user).order_by("-end_date"))
    if not actives:
        return None

    primary = actives[0]
    tokens_total = sum(s.tokens_total for s in actives)
    tokens_used = sum(s.tokens_used for s in actives)
    tokens_remaining = sum(max(s.tokens_remaining, 0) for s in actives)
    end_date = max(s.end_date for s in actives)
    start_date = min(s.start_date for s in actives)
    paid = sum(s.paid_amount for s in actives)
    discount = sum(s.discount_applied for s in actives)

    return {
        "id": primary.id,
        "plan": primary.plan_id,
        "plan_name": primary.plan.name if len(actives) == 1 else "چند پلن (تجمیع‌شده)",
        "status": "active",
        "start_date": start_date,
        "end_date": end_date,
        "tokens_total": tokens_total,
        "tokens_used": tokens_used,
        "tokens_remaining": tokens_remaining,
        "is_active": tokens_remaining > 0 and end_date > timezone.now(),
        "days_remaining": max((end_date - timezone.now()).days, 0),
        "paid_amount": paid,
        "discount_applied": discount,
        "created_at": primary.created_at,
        "active_subscription_ids": [s.id for s in actives],
        "stacked_count": len(actives),
    }
