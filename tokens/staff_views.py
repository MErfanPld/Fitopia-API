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
from .models import GymToken
from .serializers import AdmissionSportSerializer, GymTokenSerializer


def _token_user_payload(token):
    user = token.subscription.user if token.subscription_id else None
    if not user:
        return None
    return {
        "id": user.id,
        "full_name": user.full_name or user.username or "",
        "phone_number": user.phone_number or "",
        "username": user.username or "",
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
            "token_gym_id": token.gym_id,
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
        user, gym_id, "attendance.create"
    )


def _token_related_to_gym(token, gym_id):
    """آیا این توکن (حتی مصرف/منقضی‌شده) به باشگاه مربوط است؟ برای جلوگیری از نشت PII."""
    if token.gym_id is not None:
        return int(token.gym_id) == int(gym_id)
    plan = token.subscription.plan if token.subscription_id else None
    return bool(plan and plan.gyms.filter(id=gym_id).exists())


def _scan_input(request, gym_id):
    selection = AdmissionSportSerializer(data=request.data)
    if not selection.is_valid():
        return None, None, Response({"valid": False, "can_admit": False, "message": "رشته ورزشی را انتخاب کنید."}, status=400)
    sport_id = selection.validated_data["sport_id"]
    if not admission_sports(gym_id).filter(pk=sport_id).exists():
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
        return Response(list(admission_sports(gym_id).values("id", "name")))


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
            related = _token_related_to_gym(any_tok, gym_id)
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

        error = _resolve_for_gym(token, gym_id, sport_id)
        if error is not None:
            return error

        is_still_valid = token.is_valid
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
                    "user": _token_user_payload(token),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        consumed = token.use(gym_id=gym_id, sport_id=sport_id)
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
        if not user_has_perm(request.user, gym_id, "attendance.view"):
            return Response(
                {"message": "شما به این باشگاه دسترسی ندارید."},
                status=status.HTTP_403_FORBIDDEN,
            )

        today = timezone.localdate()
        visits = (
            GymVisit.objects.filter(
                gym_id=gym_id,
                source="token",
                created_at__date=today,
            )
            .select_related("token__subscription__user", "customer", "sport")
            .order_by("-created_at")[:100]
        )

        results = []
        for v in visits:
            user_data = None
            if v.token_id and v.token.subscription_id:
                user_data = _token_user_payload(v.token)
            results.append(
                {
                    "visit_id": v.id,
                    "sport_name": v.sport.name if v.sport_id else None,
                    "token_code": v.token.token_code if v.token_id else None,
                    "used_at": v.token.used_at if v.token_id else v.created_at,
                    "check_in_at": v.check_in_at or v.created_at,
                    "user": user_data,
                    "guest_name": v.guest_name or "",
                }
            )

        return Response({"date": str(today), "count": len(results), "results": results})
