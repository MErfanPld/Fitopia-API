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
    """اشتراک جاری با اعتبار باقیمانده (صف رزرو قبل از آن همگام می‌شود)."""
    sync_user_subscriptions(user)
    for sub in active_subscriptions_qs(user).order_by("end_date", "id"):
        if sub.tokens_remaining > 0:
            return sub
    return None


def union_gym_ids(user):
    ids = set()
    for sub in active_subscriptions_qs(user):
        ids.update(sub.plan.gyms.values_list("id", flat=True))
    return ids


def _is_usable(sub, now=None):
    now = now or timezone.now()
    return sub.status == "active" and sub.end_date > now and sub.tokens_remaining > 0


def sync_user_subscriptions(user_or_id):
    """
    قانون «یک اشتراک جاری + صف رزرو» را برقرار می‌کند (ایدمپوتنت، زیر قفل ردیف‌ها):
      1) اشتراک‌های active که تاریخشان گذشته ⇒ expire (تبدیل اعتبار مانده به تخفیف مثل قبل).
      2) اگر بیش از یک active معتبر مانده (دادهٔ قدیمیِ تجمیع‌شده) ⇒ قدیمی‌ترین جاری می‌ماند، بقیه «رزرو» می‌شوند.
      3) اگر اشتراک جاریِ قابل استفاده‌ای نیست (نبود/منقضی/اعتبار تمام) و رزروی هست ⇒ قدیمی‌ترین رزرو فعال می‌شود
         و مدتش از همان لحظه شروع می‌شود (روزهای هر اشتراک جدا حساب می‌شود، نه جمع).
    خروجی: اشتراک جاری یا None.
    """
    user_id = getattr(user_or_id, "pk", user_or_id)
    changed = False
    with transaction.atomic():
        now = timezone.now()
        rows = list(
            UserSubscription.objects.select_for_update()
            .filter(user_id=user_id, status__in=["active", "reserved"])
            .select_related("plan").order_by("id")
        )
        actives = [r for r in rows if r.status == "active"]
        reserved = [r for r in rows if r.status == "reserved"]
        for sub in list(actives):
            if sub.end_date <= now:
                sub.expire()
                actives.remove(sub)
                changed = True
        if len(actives) > 1:
            for extra in actives[1:]:
                extra.status = "reserved"
                extra.save(update_fields=["status"])
                reserved.append(extra)
                changed = True
            actives = actives[:1]
            reserved.sort(key=lambda r: r.id)
        current = actives[0] if actives else None
        if reserved and (current is None or current.tokens_remaining <= 0):
            if current is not None:
                current.expire()  # اعتبار تمام شده: جای خود را به رزرو بعدی می‌دهد
            nxt = reserved[0]
            nxt.status = "active"
            nxt.start_date = now
            nxt.end_date = now + timedelta(days=nxt.plan.duration_days)
            nxt.save(update_fields=["status", "start_date", "end_date"])
            current = nxt
            changed = True
    if changed:
        from realtime.events import publish_subscription_changed

        publish_subscription_changed(user_id, reason="queue")
    return current


def reserved_subscriptions(user):
    return list(
        UserSubscription.objects.filter(user=user, status="reserved").select_related("plan").order_by("id")
    )


def merge_purchase_into_active(user, plan, paid_amount, discount_applied):
    """
    خرید اشتراک (نام تابع برای سازگاری حفظ شده؛ دیگر چیزی «تجمیع» نمی‌شود):
      - اگر کاربر اشتراک جاریِ قابل استفاده دارد ⇒ اشتراک جدید «رزرو» می‌شود و بعد از پایان/اتمام اعتبار
        اشتراک جاری، خودکار فعال می‌شود (مدتش از لحظهٔ فعال‌شدن شمرده می‌شود).
      - وگرنه بلافاصله فعال می‌شود.
    خروجی: (subscription, [شناسهٔ اشتراک جاری در صورت رزرو]).
    """
    with transaction.atomic():
        current = sync_user_subscriptions(user)
        queue = current is not None and _is_usable(current)
        subscription = UserSubscription(
            user=user, plan=plan, paid_amount=paid_amount, discount_applied=discount_applied,
            status="reserved" if queue else "active",
        )
        subscription.save()  # save() مدل end_date/tokens_total را ست می‌کند (برای رزرو هنگام فعال‌سازی بازتنظیم می‌شود)
        if not queue and current is not None:
            # جاری غیرقابل‌استفاده (اعتبار تمام) بود و حالا جایگزین شد
            current.expire()
        from realtime.events import publish_subscription_changed

        publish_subscription_changed(user.id, reason="purchase")
        return subscription, ([current.id] if queue else [])


def _reserved_row(s):
    return {
        "id": s.id, "plan": s.plan_id, "plan_name": s.plan.name, "status": "reserved",
        "tokens_total": s.tokens_total, "duration_days": s.plan.duration_days,
        "paid_amount": s.paid_amount, "created_at": s.created_at,
    }


def aggregate_subscription_payload(user, sync=True):
    """اشتراک جاری کاربر (فقط یکی) + فهرست اشتراک‌های رزروشده. نام تابع برای سازگاری حفظ شده است.
    sync=False فقط می‌خواند (برای رویدادهای realtime؛ بدون اثر جانبی)."""
    if sync:
        primary = sync_user_subscriptions(user)
    else:
        primary = active_subscriptions_qs(user).order_by("id").first()
    reserved = reserved_subscriptions(user)
    if primary is None:
        return None
    now = timezone.now()
    remaining = max(primary.tokens_remaining, 0)
    return {
        "id": primary.id,
        "plan": primary.plan_id,
        "plan_name": primary.plan.name,
        "status": "active",
        "start_date": primary.start_date,
        "end_date": primary.end_date,
        "tokens_total": primary.tokens_total,
        "tokens_used": primary.tokens_used,
        "tokens_remaining": remaining,
        "is_active": remaining > 0 and primary.end_date > now,
        "days_remaining": max((primary.end_date - now).days, 0),
        "duration_days": primary.plan.duration_days,
        "paid_amount": primary.paid_amount,
        "discount_applied": primary.discount_applied,
        "created_at": primary.created_at,
        "active_subscription_ids": [primary.id],
        "stacked_count": 1,
        "reserved": [_reserved_row(r) for r in reserved],
        "reserved_count": len(reserved),
    }
