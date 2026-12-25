"""Coach-as-a-customer logic: plans & student limits, plan payments, self-onboarding, public profile helpers."""
import re
from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .models import CoachPlan, CoachPlanPayment, CoachPlanSubscription, CoachProfile

HANDLE_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{2,39}$")
RESERVED_HANDLES = {"admin", "api", "fitopia", "support", "coach", "coaches", "app", "panel", "help", "about"}

# URL names are used at the API boundary, so direct calls cannot bypass plan features.
# Student CRUD and billing are always available; the student count is enforced separately.
FEATURE_ROUTES = {
    "پروفایل عمومی مربی": ("cp-public-profile", "cp-feed", "coach-post"),
    "مدیریت مالی": ("cp-bank-card", "cp-receipt", "cp-finance"),
    "درخواست‌های مربیگری": ("cp-request",),
    "گفتگو با شاگردان": ("cp-chat",),
    "کتابخانهٔ حرکات": ("cp-exercise",),
    "برنامهٔ تمرینی": ("cp-template", "cp-training", "cp-workout", "coach-training"),
    "برنامهٔ غذایی و مکمل": ("coach-diet", "coach-supplement"),
    "جلسات و برنامه زمانی": ("cp-appointment",),
    "عکس پیشرفت و رکوردها": ("cp-measurement", "cp-prs", "cp-pr-detail", "cp-progress-photo"),
    "گزارش عملکرد شاگرد": ("cp-student-report", "cp-progress", "cp-leaderboard", "cp-analytics", "coach-stat", "coach-analytics"),
}


def required_feature(route_name):
    for label, prefixes in FEATURE_ROUTES.items():
        if any(route_name.startswith(prefix) for prefix in prefixes):
            return label
    return None


def has_feature(user, route_name):
    needed = required_feature(route_name or "")
    if not needed:
        return True
    plan, _ = current_plan(user)
    if not plan or plan.is_free:
        return True
    labels = plan.features or []
    return needed in labels or any("همهٔ امکانات" in label for label in labels if isinstance(label, str))


# ── plans & limits ──────────────────────────────────────────────
def free_plan():
    return CoachPlan.objects.filter(is_free=True).order_by("sort_order").first()


def active_subscription(user):
    now = timezone.now()
    return (CoachPlanSubscription.objects.filter(user=user, starts_at__lte=now, ends_at__gt=now)
            .select_related("plan").order_by("-plan__student_limit", "-ends_at").first())


def current_plan(user):
    sub = active_subscription(user)
    if sub:
        unlimited = CoachPlanSubscription.objects.filter(user=user, starts_at__lte=timezone.now(), ends_at__gt=timezone.now(), plan__student_limit=0).select_related("plan").first()
        return (unlimited or sub).plan, (unlimited or sub)
    return free_plan(), None


def active_student_count(user, exclude_pk=None):
    from gym_panel.coach_models import CoachStudent
    qs = CoachStudent.objects.filter(coach__user=user, is_active=True)
    if exclude_pk:
        qs = qs.exclude(pk=exclude_pk)
    return qs.count()


def check_student_limit(user, exclude_pk=None):
    """Raise a Persian validation error when adding/activating one more student would exceed the plan."""
    plan, _ = current_plan(user)
    limit = plan.student_limit if plan else 2
    if limit and active_student_count(user, exclude_pk) >= limit:
        raise ValidationError({"detail": f"سقف پلن «{plan.name if plan else 'رایگان'}» {limit} شاگرد فعال است. "
                                         "برای ثبت شاگرد بیشتر، پلن خود را ارتقا دهید یا شاگردان قدیمی را غیرفعال کنید.",
                               "code": "student_limit"})


def activate_plan(user, plan, source="purchase"):
    """New subscription starts after the user's latest active one of the same plan (stacking renewals)."""
    from django.contrib.auth import get_user_model
    with transaction.atomic():
        get_user_model().objects.select_for_update().get(pk=user.pk)
        now = timezone.now()
        last = CoachPlanSubscription.objects.filter(user=user, plan=plan, ends_at__gt=now).order_by("-ends_at").first()
        start = last.ends_at if last else now
        return CoachPlanSubscription.objects.create(user=user, plan=plan, starts_at=start, ends_at=start + timedelta(days=plan.duration_days), source=source)


def verify_plan_payment(pk):
    """Server-to-server verification (same gateway providers as member subscriptions). Idempotent."""
    from subscriptions.payments import get_provider
    with transaction.atomic():
        txn = CoachPlanPayment.objects.select_for_update().select_related("plan", "user").get(pk=pk)
        if txn.status != "pending":
            return txn
        if txn.expires_at and txn.expires_at <= timezone.now():
            txn.status = "expired"
            txn.save(update_fields=["status"])
            return txn
        provider = get_provider()
        if provider.name != txn.provider:
            return txn
        res = provider.verify(txn)
        if res.ok and int(res.amount) == int(txn.amount):
            txn.subscription = activate_plan(txn.user, txn.plan)
            txn.status, txn.provider_ref, txn.verified_at = "paid", res.ref_id or "", timezone.now()
        else:
            txn.status = "failed"
        txn.save()
        return txn


# ── public profile ──────────────────────────────────────────────
def normalize_handle(value):
    h = (value or "").strip().lower().lstrip("@")
    if not HANDLE_RE.match(h):
        raise ValidationError({"handle": "نام کاربری ۳ تا ۴۰ نویسه و فقط حروف انگلیسی کوچک، عدد، - و _ باشد."})
    if h in RESERVED_HANDLES:
        raise ValidationError({"handle": "این نام کاربری رزرو شده است."})
    return h


def handle_available(handle, user=None):
    qs = CoachProfile.objects.filter(handle=handle)
    if user is not None:
        qs = qs.exclude(user=user)
    return not qs.exists()


def ensure_public_profile(user, handle=None, display_name=None):
    prof = CoachProfile.objects.filter(user=user).first()
    if prof:
        return prof
    base = normalize_handle(handle) if handle else f"coach{user.pk}"
    h, n = base, 1
    while not handle_available(h):
        n += 1
        h = f"{base}{n}"[:40]
    return CoachProfile.objects.create(user=user, handle=h, display_name=display_name or user.full_name or "مربی")


# ── self-onboarding (independent coach) ──────────────────────────
@transaction.atomic
def onboard_independent_coach(user, full_name, specialty="", city="", handle=None):
    from gym.models import Gym, GymCoach
    from gym_panel.models import GymStaffAccess
    existing = GymCoach.objects.filter(user=user, is_active=True).select_related("gym").first()
    if existing:
        ensure_public_profile(user, handle, full_name)
        return existing, False
    if handle:
        handle = normalize_handle(handle)
        if not handle_available(handle):
            raise ValidationError({"handle": "این نام کاربری قبلاً گرفته شده است."})
    studio = Gym.objects.create(
        kind=Gym.KIND_COACH_STUDIO, name=f"فضای کاری {full_name}"[:150], address=city or "-",
        phone=getattr(user, "phone_number", "") or "-", latitude=0, longitude=0,
    )
    GymStaffAccess.objects.get_or_create(user=user, gym=studio, defaults={"role": "coach", "is_active": True})
    coach = GymCoach.objects.create(gym=studio, user=user, full_name=full_name, specialty=specialty, is_active=True)
    if not getattr(user, "is_staff_user", False):
        user.is_staff_user = True
        user.save(update_fields=["is_staff_user"])
    prof = ensure_public_profile(user, handle, full_name)
    if city and not prof.city:
        prof.city = city
        prof.save(update_fields=["city"])
    return coach, True


def coaches_public_qs():
    today = timezone.localdate()
    return (CoachProfile.objects.filter(is_public=True, user__coach_profiles__is_active=True).distinct()
            .select_related("user"))


def featured_coaches_qs():
    today = timezone.localdate()
    return coaches_public_qs().filter(is_featured=True).filter(Q(featured_until__isnull=True) | Q(featured_until__gte=today)).order_by("featured_rank", "-is_verified")
