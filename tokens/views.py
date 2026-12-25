from core.pagination import OptionalPageNumberPagination
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from rest_framework import views, generics, status
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework.throttling import ScopedRateThrottle
from rest_framework import serializers as drf_serializers
from drf_spectacular.utils import extend_schema, inline_serializer

from gym_panel.permissions import user_has_perm
from subscriptions.services import union_gym_ids

from subscriptions.sport_access import plan_allows
from .models import TOKEN_COOLDOWN_HOURS, TOKEN_TTL_MINUTES, GymToken, admission_block_reason, default_valid_until
from .serializers import (
    GymTokenSerializer,
    RequestGymTokenSerializer,
    ValidateGymTokenSerializer,
)


def _flatten_errors(detail):
    """استخراج message/code از خطای DRF برای فرانت."""
    if isinstance(detail, list) and detail:
        return _flatten_errors(detail[0])
    if isinstance(detail, dict):
        if "message" in detail:
            return detail
        # non_field_errors یا فیلدها
        for key in ("non_field_errors", "gym_id", "detail"):
            if key in detail:
                return _flatten_errors(detail[key])
        # اولین مقدار
        for v in detail.values():
            return _flatten_errors(v)
    if isinstance(detail, str):
        return {"message": detail, "code": "validation_error"}
    return {"message": str(detail), "code": "validation_error"}


class RequestGymTokenView(views.APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        request=inline_serializer(
            name="RequestTokenInput",
            fields={
                "gym_id": drf_serializers.IntegerField(
                    required=False,
                    allow_null=True,
                    help_text="آیدی باشگاه؛ اگر نباشد بلیت سراسری صادر می‌شود",
                ),
            },
        ),
        responses={200: GymTokenSerializer, 201: GymTokenSerializer},
        summary=f"دریافت/نمایش توکن ۵رقمی (اعتبار {TOKEN_TTL_MINUTES} دقیقه)",
    )
    def post(self, request):
        serializer = RequestGymTokenSerializer(
            data=request.data if request.data is not None else {},
            context={"request": request},
        )
        if not serializer.is_valid():
            flat = _flatten_errors(serializer.errors)
            body = {
                "message": flat.get("message", "درخواست نامعتبر است."),
                "code": flat.get("code", "validation_error"),
                "errors": serializer.errors,
            }
            for k in ("cooldown_hours", "unlock_at", "seconds_remaining", "allowed_gym_ids", "gym_id"):
                if k in flat:
                    body[k] = flat[k]
            return Response(body, status=status.HTTP_400_BAD_REQUEST)

        subscription = serializer.validated_data["subscription"]
        gym_id = serializer.validated_data.get("gym_id")

        with transaction.atomic():
            from subscriptions.models import UserSubscription

            # Match consumption lock order. Validation occurred before this
            # transaction, so the resulting cooldown must be checked again.
            locked_user = get_user_model().objects.select_for_update().get(pk=request.user.pk)
            locked_sub = UserSubscription.objects.select_for_update().get(pk=subscription.pk)
            if not locked_user.is_active or locked_sub.user_id != locked_user.pk:
                return Response({"message": "حساب کاربری فعال نیست.", "code": "inactive_user"}, status=400)
            now = timezone.now()
            used = GymToken.objects.filter(
                subscription__user_id=locked_user.pk, status="used",
                used_at__gt=now - timedelta(hours=TOKEN_COOLDOWN_HOURS),
            ).order_by("-used_at").first()
            if used:
                unlock_at = used.used_at + timedelta(hours=TOKEN_COOLDOWN_HOURS)
                return Response({
                    "message": "تا چهار ساعت پس از ورود، کد جدید صادر نمی‌شود.",
                    "code": "cooldown", "cooldown_hours": TOKEN_COOLDOWN_HOURS,
                    "unlock_at": unlock_at.isoformat(),
                    "seconds_remaining": max(0, int((unlock_at - now).total_seconds())),
                }, status=400)
            if gym_id is not None and not locked_sub.plan.gyms.filter(pk=gym_id).exists():
                return Response({"message": "این باشگاه در اشتراک جاری شما نیست.", "code": "gym_not_in_plan"}, status=400)
            if locked_sub.tokens_remaining <= 0:
                return Response(
                    {
                        "message": "توکن‌های اشتراک شما تمام شده است.",
                        "code": "no_tokens",
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if locked_sub.status != "active" or locked_sub.end_date <= timezone.now():
                return Response(
                    {
                        "message": "اشتراک فعالی ندارید.",
                        "code": "no_subscription",
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            qs = GymToken.objects.filter(
                subscription__user=request.user,
                status="active",
                valid_until__gt=timezone.now(),
            )
            if gym_id is not None:
                qs = qs.filter(gym_id=gym_id)
            else:
                qs = qs.filter(gym__isnull=True)
            existing = qs.order_by("-issued_at").first()
            if existing:
                return Response(
                    GymTokenSerializer(existing).data,
                    status=status.HTTP_200_OK,
                )

            token = GymToken.objects.create(
                subscription=locked_sub,
                gym_id=gym_id,
                valid_until=default_valid_until(),
            )
            from realtime.events import publish_token_created

            publish_token_created(token)

        return Response(
            GymTokenSerializer(token).data,
            status=status.HTTP_201_CREATED,
        )


class ValidateGymTokenView(views.APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "token_scan"

    @extend_schema(
        request=inline_serializer(
            name="ValidateTokenInput",
            fields={
                "sport_id": drf_serializers.IntegerField(min_value=1),
                "token_code": drf_serializers.CharField(help_text="کد ۵رقمی"),
                "gym_id": drf_serializers.IntegerField(
                    required=False,
                    allow_null=True,
                    help_text="باشگاه محل اسکن (برای بلیت سراسری الزامی)",
                ),
            },
        ),
        responses={200: GymTokenSerializer},
        summary="اعتبارسنجی و مصرف توکن ۵رقمی",
    )
    def post(self, request):
        # فقط کارکنان باشگاه اجازه کاوش کد توکن را دارند (جلوگیری از oracle)
        from gym_panel.models import GymStaffAccess

        if not GymStaffAccess.objects.filter(
            user=request.user, is_active=True
        ).exists():
            return Response(
                {
                    "message": "شما دسترسی باشگاه‌داری ندارید.",
                    "valid": False,
                    "code": "forbidden",
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = ValidateGymTokenSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        token_code = serializer.validated_data["token_code"]
        scan_gym_id = serializer.validated_data.get("gym_id")

        token = (
            GymToken.objects.select_related(
                "subscription__user", "subscription__plan", "gym"
            )
            .filter(token_code=token_code, status="active")
            .order_by("-issued_at")
            .first()
        )
        if token is None:
            return Response(
                {"message": "توکن یافت نشد.", "valid": False, "code": "not_found"},
                status=status.HTTP_404_NOT_FOUND,
            )

        if token.gym_id is not None:
            target_gym_id = token.gym_id
            if scan_gym_id is not None and int(scan_gym_id) != int(token.gym_id):
                return Response(
                    {
                        "message": "این توکن مخصوص باشگاه دیگری است.",
                        "valid": False,
                        "code": "wrong_gym",
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
        else:
            if scan_gym_id is None:
                return Response(
                    {
                        "message": "برای بلیت سراسری، gym_id محل اسکن الزامی است.",
                        "valid": False,
                        "code": "gym_id_required",
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            target_gym_id = int(scan_gym_id)
            owner = token.subscription.user
            if target_gym_id not in union_gym_ids(owner):
                return Response(
                    {
                        "message": "این باشگاه در پلن‌های اشتراک کاربر نیست.",
                        "valid": False,
                        "code": "gym_not_in_plan",
                    },
                    status=status.HTTP_403_FORBIDDEN,
                )

        if not user_has_perm(request.user, target_gym_id, "attendance.create", unit_scoped=True):
            return Response(
                {
                    "message": "شما به این باشگاه دسترسی ندارید.",
                    "valid": False,
                    "code": "forbidden",
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        if not token.is_valid:
            return Response(
                {
                    "message": "توکن منقضی یا قبلاً استفاده‌شده است.",
                    "valid": False,
                    "status": token.status,
                    "code": "invalid_token",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        sport_id = serializer.validated_data["sport_id"]
        from gym.sport_units import user_has_unit_access
        if not user_has_unit_access(request.user, target_gym_id, sport_id, token.subscription.user.gender):
            return Response({"valid": False, "code": "forbidden", "message": "به این بخش دسترسی ندارید."}, status=403)
        if not plan_allows(token.subscription.plan_id, target_gym_id, sport_id):
            return Response({
                "valid": False, "code": "sport_not_in_plan",
                "message": "اشتراک کاربر شامل این رشته در این باشگاه نیست.",
            }, status=403)
        from gym.models import Gym
        target_gym = Gym.objects.filter(pk=target_gym_id).first()
        block = admission_block_reason(token.subscription.user, target_gym, token.subscription, sport_id=sport_id)
        if block:
            return Response({
                "valid": False, "code": block,
                "message": "شرایط ورود به باشگاه برقرار نیست.",
            }, status=400)
        consumed = token.use(gym_id=target_gym_id, sport_id=sport_id, actor=request.user)
        if not consumed:
            from realtime.events import publish_token_rejected

            publish_token_rejected(token, reason="not_eligible")
            return Response(
                {
                    "message": "توکن منقضی یا قبلاً استفاده‌شده است.",
                    "valid": False,
                    "status": token.status,
                    "code": "invalid_token",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        token.refresh_from_db()
        return Response(
            {
                "message": "ورود تایید شد.",
                "valid": True,
                "token": GymTokenSerializer(token).data,
            }
        )


class MyGymTokensView(generics.ListAPIView):
    pagination_class = OptionalPageNumberPagination
    serializer_class = GymTokenSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return (
            GymToken.objects.filter(subscription__user=self.request.user)
            .select_related("gym", "subscription__user")
            .order_by("-issued_at")
        )


class MyActiveTokensView(generics.ListAPIView):
    serializer_class = GymTokenSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return GymToken.objects.filter(
            subscription__user=self.request.user,
            status="active",
            valid_until__gt=timezone.now(),
        ).select_related("gym", "subscription__user")
