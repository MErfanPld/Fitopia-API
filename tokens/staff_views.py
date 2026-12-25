"""
APIهای باشگاه‌دار برای بررسی و تایید ورود با توکن کاربر.

جریان پیشنهادی:
1) lookup  → فقط بررسی اعتبار و نمایش مشخصات کاربر (بدون مصرف توکن)
2) admit   → تایید ورود، مصرف توکن، ثبت حضور، انقضا (used)
"""
from django.utils import timezone
from rest_framework import status, views
from rest_framework.permissions import IsAuthenticated
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.response import Response
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers as drf_serializers

from gym_panel.permissions import has_gym_access, user_has_perm
from gym_panel.models import GymVisit

from subscriptions.sport_access import admission_sports, plan_allows
from .models import GymToken, admission_block_reason
from gym.models import Gym
from gym.sport_units import scoped_units, unit_visit_filter, user_has_unit_access
from gym.settlements import token_visits
from .serializers import AdmissionSportSerializer, GymTokenSerializer


def _token_user_payload(token):
    user = token.subscription.user if token.subscription_id else None
    if not user:
        return None
    return {
        "full_name": user.full_name or user.username or "",
        "phone_number": user.phone_number or "",
    }


def _expires_in_seconds(token):
    if not token.valid_until:
        return 0
    delta = token.valid_until - timezone.now()
    return max(int(delta.total_seconds()), 0)


def _find_active_token(token_code):
    code = str(token_code).strip()
    return (
        GymToken.objects.select_related(
            "subscription__user", "subscription__plan", "gym"
        )
        .filter(token_code=code, status="active")
        .order_by("-issued_at")
        .first()
    )


def _resolve_for_gym(token, gym_id, sport_id):
    """
    بررسی سازگاری توکن با باشگاه اسکن‌کننده.
    """
    gym_id = int(gym_id)

    if token.gym_id is not None and token.gym_id != gym_id:
        return Response({
            "valid": False, "can_admit": False, "message": "این توکن مخصوص باشگاه دیگری است.",
        }, status=400)
    if not plan_allows(token.subscription.plan_id, gym_id, sport_id):
        return Response({
            "valid": False, "can_admit": False, "code": "sport_not_in_plan",
            "message": "اشتراک کاربر شامل این رشته در این باشگاه نیست.",
        }, status=403)
    return None


def _staff_may_handle_tokens(user, gym_id):
    # فقط نقش‌هایی که مجوز ثبت حضور دارند (مثلاً حسابدار نه)
    return has_gym_access(user, gym_id) and user_has_perm(
        user, gym_id, "attendance.create", unit_scoped=True
    )


def _token_related_to_gym(token, gym_id, user, sport_id):
    """آیا این توکن (حتی مصرف/منقضی‌شده) به باشگاه مربوط است؟ برای جلوگیری از نشت PII."""
    # Only a successfully admitted visitor belongs in a club's history.
    if token.status != "used" or token.gym_id != int(gym_id):
        return False
    rows = GymVisit.objects.filter(gym_id=gym_id, token=token, source="token", sport_id=sport_id)
    scope = unit_visit_filter(user, gym_id)
    if scope is not None:
        rows = rows.filter(scope)
    return rows.exists()


def _scan_input(request, gym_id):
    selection = AdmissionSportSerializer(data=request.data)
    if not selection.is_valid():
        return None, None, Response({"valid": False, "can_admit": False, "message": "رشته ورزشی را انتخاب کنید."}, status=400)
    sport_id = selection.validated_data["sport_id"]
    available = admission_sports(gym_id)
    scope = scoped_units(request.user, gym_id)
    if scope is not None:
        available = available.filter(pk__in=scope.values("sport_id"))
    if not available.filter(pk=sport_id).exists():
        return None, None, Response({"valid": False, "can_admit": False, "message": "این رشته در باشگاه فعال نیست."}, status=400)

    token_code = str(request.data.get("token_code", "")).strip()
    if not token_code.isdigit() or len(token_code) != 5:
        return None, None, Response(
            {
                "valid": False,
                "can_admit": False,
                "message": "کد توکن باید دقیقاً ۵ رقم باشد.",
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    return token_code, sport_id, None


class AdmissionSportsView(views.APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, gym_id):
        if not _staff_may_handle_tokens(request.user, gym_id):
            return Response({"message": "شما به این باشگاه دسترسی ندارید."}, status=403)
        sports = admission_sports(gym_id)
        scope = scoped_units(request.user, gym_id)
        if scope is not None:
            sports = sports.filter(pk__in=scope.values("sport_id"))
        return Response(list(sports.values("id", "name")), headers={"Cache-Control": "private, no-store"})


class GymTokenLookupView(views.APIView):
    """بررسی توکن بدون مصرف — فقط نمایش اعتبار و مشخصات کاربر."""

    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "token_scan"

    @extend_schema(
        request=inline_serializer(
            name="GymTokenLookupInput",
            fields={
                "sport_id": drf_serializers.IntegerField(min_value=1),
                "token_code": drf_serializers.CharField(help_text="کد ۵رقمی کاربر"),
            },
        ),
        summary="باشگاه‌دار: بررسی توکن کاربر (بدون ورود)",
    )
    def post(self, request, gym_id):
        if not _staff_may_handle_tokens(request.user, gym_id):
            return Response(
                {"message": "شما به این باشگاه دسترسی ندارید."},
                status=status.HTTP_403_FORBIDDEN,
            )

        token_code, sport_id, error = _scan_input(request, gym_id)
        if error is not None:
            return error

        token = _find_active_token(token_code)
        if token is None:
            # ممکن است used یا expired باشد — برای پیام بهتر
            any_tok = (
                GymToken.objects.filter(token_code=token_code)
                .order_by("-issued_at")
                .first()
            )
            if any_tok is None:
                return Response(
                    {
                        "valid": False,
                        "can_admit": False,
                        "message": "توکن یافت نشد.",
                    },
                    status=status.HTTP_404_NOT_FOUND,
                )
            related = _token_related_to_gym(any_tok, gym_id, request.user, sport_id)
            return Response(
                {
                    "valid": False,
                    "can_admit": False,
                    "message": "توکن منقضی یا قبلاً استفاده‌شده است.",
                    "status": any_tok.status if related else None,
                    "used_at": any_tok.used_at if related else None,
                    "valid_until": any_tok.valid_until if related else None,
                    # اطلاعات شخصی فقط برای باشگاهی که توکن به آن مربوط است
                    "user": _token_user_payload(any_tok) if related else None,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not user_has_unit_access(request.user, gym_id, sport_id, token.subscription.user.gender):
            return Response({"valid": False, "can_admit": False, "user": None,
                             "message": "این مراجعه در محدوده دسترسی شما نیست."}, status=403)
        error = _resolve_for_gym(token, gym_id, sport_id)
        if error is not None:
            return error

        gym = Gym.objects.get(pk=gym_id)
        reason = admission_block_reason(token.subscription.user, gym, token.subscription, sport_id=sport_id) if token.is_valid else "expired"
        if reason:
            messages = {
                "expired": "توکن منقضی شده است.",
                "inactive_user": "حساب کاربر فعال نیست.",
                "gym_unavailable": "باشگاه فعال نیست.",
                "gym_gender": "سانس باشگاه برای این کاربر مجاز نیست.",
                "gym_closed": "باشگاه در حال حاضر پذیرش ندارد.",
                "unit_unavailable": "این بخش ورزشی برای کاربر فعال نیست.",
                "unit_closed": "این بخش ورزشی در حال حاضر پذیرش ندارد.",
                "no_subscription": "اشتراک فعال نیست.",
                "no_tokens": "اعتبار اشتراک کافی نیست.",
                "cooldown": "از آخرین مراجعه هنوز چهار ساعت نگذشته است.",
            }
            return Response({"valid": False, "can_admit": False, "code": reason,
                             "message": messages.get(reason, "امکان پذیرش وجود ندارد."), "user": None}, status=400)
        is_still_valid = True
        return Response(
            {
                "sport_id": sport_id,
                "valid": is_still_valid,
                "can_admit": is_still_valid,
                "message": "توکن معتبر است." if is_still_valid else "توکن منقضی شده.",
                "token_code": token.token_code,
                "status": token.status,
                "is_universal": token.gym_id is None,
                "gym_id": token.gym_id,
                "issued_at": token.issued_at,
                "valid_until": token.valid_until,
                "expires_in_seconds": _expires_in_seconds(token),
                "user": _token_user_payload(token),
            }
        )


class GymTokenAdmitView(views.APIView):
    """تایید ورود: مصرف توکن + ثبت حضور + وضعیت used."""

    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "token_scan"

    @extend_schema(
        request=inline_serializer(
            name="GymTokenAdmitInput",
            fields={
                "sport_id": drf_serializers.IntegerField(min_value=1),
                "token_code": drf_serializers.CharField(help_text="کد ۵رقمی کاربر"),
            },
        ),
        summary="باشگاه‌دار: تایید ورود و مصرف توکن",
    )
    def post(self, request, gym_id):
        if not _staff_may_handle_tokens(request.user, gym_id):
            return Response(
                {"message": "شما به این باشگاه دسترسی ندارید."},
                status=status.HTTP_403_FORBIDDEN,
            )

        token_code, sport_id, error = _scan_input(request, gym_id)
        if error is not None:
            return error

        token = _find_active_token(token_code)
        if token is None:
            return Response(
                {
                    "valid": False,
                    "message": "توکن یافت نشد یا قبلاً مصرف شده است.",
                },
                status=status.HTTP_404_NOT_FOUND,
            )

        if not user_has_unit_access(request.user, gym_id, sport_id, token.subscription.user.gender):
            return Response({"valid": False, "can_admit": False, "user": None,
                             "message": "این مراجعه در محدوده دسترسی شما نیست."}, status=403)
        error = _resolve_for_gym(token, gym_id, sport_id)
        if error is not None:
            return error

        if not token.is_valid:
            return Response(
                {
                    "valid": False,
                    "message": "توکن منقضی یا غیرفعال است.",
                    "status": token.status,
                    "valid_until": token.valid_until,
                    "user": None,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        consumed = token.use(gym_id=gym_id, sport_id=sport_id, actor=request.user)
        if not consumed:
            from realtime.events import publish_token_rejected

            publish_token_rejected(token, reason="not_eligible")
            return Response(
                {
                    "valid": False,
                    "message": "توکن منقضی یا قبلاً استفاده‌شده است.",
                    "status": token.status,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        token.refresh_from_db()
        visit = (
            GymVisit.objects.filter(token=token)
            .order_by("-created_at")
            .first()
        )

        return Response(
            {
                "valid": True,
                "message": "ورود تایید شد. توکن مصرف و منقضی شد.",
                "token": GymTokenSerializer(token).data,
                "user": _token_user_payload(token),
                "sport_id": sport_id,
                "visit_id": visit.id if visit else None,
                "used_at": token.used_at,
            }
        )


class GymTokenTodayAdmissionsView(views.APIView):
    """لیست ورودهای امروز این باشگاه که با توکن ثبت شده‌اند."""

    permission_classes = [IsAuthenticated]

    @extend_schema(summary="باشگاه‌دار: ورودهای امروز با توکن")
    def get(self, request, gym_id):
        if not user_has_perm(request.user, gym_id, "attendance.view", unit_scoped=True):
            return Response(
                {"message": "شما به این باشگاه دسترسی ندارید."},
                status=status.HTTP_403_FORBIDDEN,
            )

        today = timezone.localdate()
        visits = (
            token_visits(GymVisit.objects.filter(gym_id=gym_id))
            .filter(settlement_at__date=today)
            .select_related("token__subscription__user")
        )
        scope = unit_visit_filter(request.user, gym_id)
        if scope is not None:
            visits = visits.filter(scope)
        visits = visits.order_by("-settlement_at", "-pk")[:100]

        results = []
        for v in visits:
            person = _token_user_payload(v.token) if v.token_id else None
            results.append({
                "id": v.pk,
                "full_name": person["full_name"] if person else (v.guest_name or "نامشخص"),
                "phone": person["phone_number"] if person else (v.guest_phone or ""),
                "visited_at": v.settlement_at,
            })

        return Response({"date": str(today), "count": len(results), "results": results},
                        headers={"Cache-Control": "private, no-store"})
