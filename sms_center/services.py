import hashlib
import json
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError as DRFValidationError

from accounts.otp import normalize_phone
from gym.models import Gym
from gym_panel.models import GymStaffAccess
from subscriptions.models import UserSubscription

from .models import Campaign, ConfirmGuard, Preference, Recipient

AUDIENCES = (
    ("user", "کاربر مشخص"),
    ("gym", "باشگاه مشخص (شماره تماس اصلی و مالک)"),
    ("all", "همه حساب‌های فعال"),
    ("users", "ورزشکاران (حساب عادی یا دارای اشتراک)"),
    ("owners", "مالکان باشگاه‌ها"),
    ("staff", "کارمندان باشگاه‌ها"),
    ("coaches", "مربیان"),
    ("admins", "ادمین‌های فیتوپیا"),
    ("gyms", "همه باشگاه‌ها (شماره تماس اصلی و مالک)"),
)


def eligible_access():
    today = timezone.localdate()
    return GymStaffAccess.objects.filter(is_active=True, user__is_active=True, user__is_staff_user=True, gym__kind=Gym.KIND_GYM).filter(
        Q(start_date__isnull=True) | Q(start_date__lte=today),
        Q(end_date__isnull=True) | Q(end_date__gte=today),
    )


def gather(audience, target):
    users = get_user_model().objects.filter(is_active=True)
    access = eligible_access()
    owner_ids = access.filter(role="owner").values("user_id")
    staff_ids = access.exclude(role="owner").values("user_id")
    coaches = Q(coach_profiles__is_active=True) | Q(coach_public_profile__isnull=False) | Q(pk__in=access.filter(role="coach").values("user_id"))
    label = dict(AUDIENCES)[audience]
    if audience in ("gyms", "gym"):
        gyms = Gym.objects.public()
        if audience == "gym":
            try:
                gym = gyms.get(pk=target)
            except Gym.DoesNotExist:
                raise ValidationError("باشگاه یافت نشد.")
            label = f"{label}: {gym.name}"
            gyms = gyms.filter(pk=gym.pk)
        # One primary contact per gym, plus active owners. Never harvest personal athlete/guest numbers from gym records.
        numbers = [g.contact_phone for g in gyms.only("phone", "phone_secondary", "primary_contact")]
        numbers.extend(access.filter(role="owner", gym_id__in=gyms.values("pk")).values_list("user__phone_number", flat=True))
        return label[:255], numbers
    if audience == "user":
        try:
            user = users.get(pk=target)
        except get_user_model().DoesNotExist:
            raise ValidationError("کاربر فعال یافت نشد.")
        return f"{label}: {user}"[:255], [user.phone_number]
    if audience == "owners":
        users = users.filter(pk__in=owner_ids)
    elif audience == "staff":
        users = users.filter(pk__in=staff_ids)
    elif audience == "coaches":
        users = users.filter(coaches)
    elif audience == "admins":
        users = users.filter(Q(is_staff=True) | Q(is_superuser=True))
    elif audience == "users":
        operator = Q(is_staff=True) | Q(is_superuser=True) | Q(pk__in=owner_ids) | Q(pk__in=staff_ids) | coaches
        users = users.filter(~operator | Q(pk__in=UserSubscription.objects.values("user_id")))
    return label, list(users.values_list("phone_number", flat=True).distinct())


def normalized(raw):
    try:
        # Existing normalization accepts Unicode digits; force canonical ASCII.
        phone = normalize_phone(raw)
        return phone if phone.isascii() else ""
    except (DRFValidationError, TypeError, ValueError):
        return ""


def allowed(phone, promotional):
    state = Preference.objects.filter(phone=phone).values_list("state", flat=True).first()
    return state != Preference.State.BLOCKED and (not promotional or state == Preference.State.CONSENTED)


@transaction.atomic
def make_preview(actor, audience, target, message, promotional):
    label, raw_numbers = gather(audience, target)
    numbers = {p for raw in raw_numbers if (p := normalized(raw))}
    states = dict(Preference.objects.filter(phone__in=numbers).values_list("phone", "state"))
    chosen = sorted(p for p in numbers if states.get(p) != Preference.State.BLOCKED and (
        not promotional or states.get(p) == Preference.State.CONSENTED))
    if not chosen:
        raise ValidationError("هیچ موبایل معتبر و مجاز برای ارسال وجود ندارد.")
    if len(chosen) > int(getattr(settings, "SMS_CENTER_MAX_RECIPIENTS", 50000)):
        raise ValidationError("تعداد گیرنده‌ها بیش از سقف تنظیم‌شده است؛ مخاطب را محدود کنید.")
    fingerprint = hashlib.sha256(json.dumps([message, chosen], ensure_ascii=False).encode()).hexdigest()
    campaign = Campaign.objects.create(message=message, audience=label, promotional=promotional,
                                        fingerprint=fingerprint, created_by=actor, excluded_count=len(raw_numbers)-len(chosen))
    Recipient.objects.bulk_create([Recipient(campaign=campaign, phone=p) for p in chosen], batch_size=500)
    return campaign


@transaction.atomic
def confirm(campaign, actor):
    now = timezone.now()
    # Do not let another administrator confirm a draft, or allow stale preview re-use.
    if campaign.created_by_id != actor.pk or campaign.state != Campaign.State.DRAFT or campaign.created_at < now-timedelta(minutes=30):
        raise ValidationError("پیش‌نمایش نامعتبر، منقضی یا قبلاً تأیید شده است.")
    guard, created = ConfirmGuard.objects.get_or_create(fingerprint=campaign.fingerprint, defaults={"confirmed_at": now})
    if not created and not ConfirmGuard.objects.filter(pk=guard.pk, confirmed_at__lt=now-timedelta(minutes=10)).update(confirmed_at=now):
        raise ValidationError("ارسال یکسان در ده دقیقه اخیر ثبت شده است.")
    if not Campaign.objects.filter(pk=campaign.pk, state=Campaign.State.DRAFT).update(
        state=Campaign.State.QUEUED, confirmed_at=now, confirmed_by=actor
    ):
        raise ValidationError("این پیش‌نمایش قبلاً تأیید شده است.")


def process_queue(limit=50):
    from . import gateways
    if not gateways.ready():
        return 0
    now = timezone.now()
    # A worker killed after dispatch may not know whether the provider accepted.
    # Do not retry; report uncertainty. Only entries untouched by a worker stay pending.
    Recipient.objects.filter(state=Recipient.State.SENDING, attempted_at__lt=now-timedelta(hours=1)).update(
        state=Recipient.State.UNKNOWN, finished_at=now, failure_code="interrupted"
    )
    ids = list(Recipient.objects.filter(campaign__state=Campaign.State.QUEUED, state=Recipient.State.PENDING)
               .order_by("pk").values_list("pk", flat=True)[:limit])
    processed = 0
    for pk in ids:
        if not Recipient.objects.filter(pk=pk, state=Recipient.State.PENDING, campaign__state=Campaign.State.QUEUED).update(
            state=Recipient.State.SENDING, attempted_at=timezone.now()
        ):
            continue
        recipient = Recipient.objects.select_related("campaign").get(pk=pk)
        extra = {}
        if not allowed(recipient.phone, recipient.campaign.promotional):
            state = Recipient.State.SUPPRESSED
        else:
            try:
                ref = gateways.send(recipient.phone, recipient.campaign.message)
                state, extra = Recipient.State.ACCEPTED, {"provider_ref": ref}
            except gateways.Rejected:
                state, extra = Recipient.State.FAILED, {"failure_code": "provider-rejected-or-config"}
            except Exception:
                state, extra = Recipient.State.UNKNOWN, {"failure_code": "provider-response-uncertain"}
        Recipient.objects.filter(pk=pk, state=Recipient.State.SENDING).update(
            state=state, finished_at=timezone.now(), **extra
        )
        processed += 1
    Campaign.objects.filter(state=Campaign.State.QUEUED).exclude(
        recipients__state__in=[Recipient.State.PENDING, Recipient.State.SENDING]
    ).update(state=Campaign.State.DONE)
    return processed

@transaction.atomic
def cancel_pending(campaign, actor):
    """Stop only unclaimed recipients. A dispatched/ambiguous one retains true status."""
    if campaign.state != Campaign.State.QUEUED:
        raise ValidationError("فقط صف ارسال فعال قابل توقف است.")
    now = timezone.now()
    count = Recipient.objects.filter(campaign=campaign, state=Recipient.State.PENDING).update(
        state=Recipient.State.CANCELLED, finished_at=now
    )
    if count:
        Campaign.objects.filter(pk=campaign.pk, state=Campaign.State.QUEUED).update(
            cancelled_at=now, cancelled_by=actor
        )
        Campaign.objects.filter(pk=campaign.pk, state=Campaign.State.QUEUED).exclude(
            recipients__state__in=[Recipient.State.PENDING, Recipient.State.SENDING]
        ).update(state=Campaign.State.DONE)
    return count
