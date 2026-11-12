"""
انتشار رویدادهای بلادرنگ به کاربر (Django Channels).

اصول:
- REST منبع حقیقت است؛ رویداد فقط «اعلان تغییر» با داده‌ی کم و بدون اطلاعات حساس است
  (کد ۵رقمی توکن در رویداد **نیست**؛ کلاینت با REST می‌خواند).
- رویداد فقط **بعد از commit** تراکنش ارسال می‌شود (transaction.on_commit).
- خطای Redis/لایهٔ کانال هرگز درخواست اصلی را خراب نمی‌کند (فقط لاگ).
- هر کاربر فقط به گروه خودش (user.<id>) گوش می‌دهد.

قالب پیام: {"v": 1, "event": "<name>", "data": {...}, "ts": "<ISO-8601>"}
"""
import logging

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import transaction
from django.utils import timezone

logger = logging.getLogger(__name__)

PROTOCOL_VERSION = 1

TOKEN_CREATED = "token.created"
TOKEN_APPROVED = "token.approved"
TOKEN_REJECTED = "token.rejected"
TOKEN_EXPIRED = "token.expired"
CREDITS_UPDATED = "credits.updated"
ACCESS_CHANGED = "access.changed"
SUBSCRIPTION_UPDATED = "subscription.updated"

ALL_EVENTS = {
    TOKEN_CREATED, TOKEN_APPROVED, TOKEN_REJECTED, TOKEN_EXPIRED,
    CREDITS_UPDATED, ACCESS_CHANGED, SUBSCRIPTION_UPDATED,
}


def user_group(user_id) -> str:
    return f"user.{int(user_id)}"


def build_message(event: str, data: dict | None = None) -> dict:
    return {"v": PROTOCOL_VERSION, "event": event, "data": data or {}, "ts": timezone.now().isoformat()}


def publish(user_id, event: str, data: dict | None = None) -> None:
    """ارسال پس از commit؛ بدون استثنا."""
    if user_id is None:
        return
    message = {"type": "realtime.event", "payload": build_message(event, data)}
    group = user_group(user_id)

    def _send():
        try:
            layer = get_channel_layer()
            if layer is None:
                return
            async_to_sync(layer.group_send)(group, message)
        except Exception:  # noqa: BLE001 — Redis قطع/ناسازگار؛ REST همچنان درست است
            logger.warning("realtime publish failed for %s (%s)", event, group, exc_info=False)

    transaction.on_commit(_send)


# ── رویدادهای دامنه ───────────────────────────────────────────────
def token_payload(token) -> dict:
    return {
        "token_id": token.pk,
        "gym_id": token.gym_id,
        "status": token.status,
        "valid_until": token.valid_until.isoformat() if token.valid_until else None,
    }


def credits_snapshot(user_id) -> dict:
    from django.contrib.auth import get_user_model
    from subscriptions.services import aggregate_subscription_payload

    user = get_user_model().objects.filter(pk=user_id).first()
    agg = aggregate_subscription_payload(user, sync=False) if user else None
    if not agg:
        return {"tokens_total": 0, "tokens_used": 0, "tokens_remaining": 0, "days_remaining": 0, "has_active": False}
    return {
        "tokens_total": agg["tokens_total"], "tokens_used": agg["tokens_used"],
        "tokens_remaining": agg["tokens_remaining"], "days_remaining": agg["days_remaining"],
        "has_active": True,
    }


def publish_token_created(token):
    publish(token.subscription.user_id, TOKEN_CREATED, token_payload(token))


def publish_token_expired(token, reason="expired"):
    publish(token.subscription.user_id, TOKEN_EXPIRED, {**token_payload(token), "reason": reason})


def publish_token_rejected(token, reason="not_eligible"):
    publish(token.subscription.user_id, TOKEN_REJECTED, {**token_payload(token), "reason": reason})


def publish_token_approved(token, cooldown_until):
    """تایید باشگاه: وضعیت توکن + کسر اعتبار + شروع قفل ۴ ساعته."""
    uid = token.subscription.user_id
    publish(uid, TOKEN_APPROVED, {
        **token_payload(token),
        "used_at": token.used_at.isoformat() if token.used_at else None,
    })
    publish(uid, CREDITS_UPDATED, {**credits_snapshot(uid), "reason": "token_approved"})
    publish(uid, ACCESS_CHANGED, {
        "can_request_token": False, "reason": "cooldown",
        "cooldown_until": cooldown_until.isoformat() if cooldown_until else None,
    })


def publish_subscription_changed(user_id, reason: str):
    publish(user_id, SUBSCRIPTION_UPDATED, {"reason": reason})
    publish(user_id, CREDITS_UPDATED, {**credits_snapshot(user_id), "reason": reason})
    snap = credits_snapshot(user_id)
    publish(user_id, ACCESS_CHANGED, {
        "can_request_token": bool(snap["has_active"] and snap["tokens_remaining"] > 0),
        "reason": reason,
    })
