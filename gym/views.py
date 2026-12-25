from core.pagination import OptionalPageNumberPagination
from math import radians, sin, cos, sqrt, atan2, isfinite

from django.shortcuts import get_object_or_404
from django.utils import timezone

from rest_framework import generics, status
from rest_framework.exceptions import NotAuthenticated, NotFound, ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema, extend_schema_view, OpenApiParameter

from .models import SportCategory, Sport, Gym, GymPrice, GymCoach
from .sport_units import explicit_unit_mode, public_units
from subscriptions.sport_access import admission_sports, plan_allows
from .serializers import (
    SportCategorySerializer,
    SportSerializer,
    GymSerializer,
    GymPriceSerializer,
    GymDetailSerializer,
    GymSummarySerializer,
    CoachSerializer,
)

from accounts.authentication import OptionalJWTAuthentication
from subscriptions.models import UserSubscription


# =========================================================
# SPORT CATEGORY
# =========================================================

class SportCategoryListView(generics.ListAPIView):
    authentication_classes = []
    queryset = SportCategory.objects.all()
    serializer_class = SportCategorySerializer


# =========================================================
# SPORT LIST
# =========================================================

class SportListView(generics.ListAPIView):
    authentication_classes = []
    queryset = Sport.objects.all()
    serializer_class = SportSerializer


# =========================================================
# GYM LIST
# =========================================================

@extend_schema_view(
    get=extend_schema(
        summary="لیست باشگاه‌ها (با فیلتر)",
        parameters=[
            OpenApiParameter("plan", OpenApiTypes.INT, description="فقط باشگاه‌های این پلن (پلن فعال؛ نیازمند احراز هویت). نامعتبر ⇒ ۴۰۰، ناموجود/غیرفعال ⇒ ۴۰۴"),
            OpenApiParameter("access", OpenApiTypes.STR, enum=["mine"], description="mine = باشگاه‌های اشتراک فعال کاربر"),
            OpenApiParameter("gender", OpenApiTypes.STR, enum=["women", "men", "both"]),
            OpenApiParameter("is_open", OpenApiTypes.BOOL),
            OpenApiParameter("page", OpenApiTypes.INT, description="فعال‌سازی صفحه‌بندی (اختیاری)"),
            OpenApiParameter("page_size", OpenApiTypes.INT, description="حداکثر ۱۰۰"),
        ],
    )
)
class GymListView(generics.ListAPIView):
    pagination_class = OptionalPageNumberPagination
    authentication_classes = [OptionalJWTAuthentication]
    serializer_class = GymSerializer

    def _plan_from_request(self):
        raw = self.request.query_params.get("plan")
        if raw is None:
            return None
        if not self.request.user or not self.request.user.is_authenticated:
            raise NotAuthenticated("برای فیلتر بر اساس پلن باید وارد شوید.")
        try:
            plan_id = int(str(raw).strip())
            if plan_id <= 0:
                raise ValueError
        except ValueError:
            raise ValidationError({"plan": "شناسهٔ پلن باید عدد صحیح مثبت باشد."})
        from subscriptions.models import Plan

        plan = Plan.objects.filter(pk=plan_id, is_active=True).first()
        if plan is None:
            raise NotFound("پلن یافت نشد یا غیرفعال است.")
        return plan

    def get_queryset(self):
        # prefetch: سریالایزر sports/facilities/peak_windows را می‌خواند (جلوگیری از N+1)
        qs = Gym.objects.public().prefetch_related("sports", "facilities", "peak_windows", "day_schedules", "sport_units__sport").order_by("id")
        plan = self._plan_from_request()
        if plan is not None:
            qs = qs.filter(plans=plan)
        if self.request.query_params.get("access") == "mine":
            user = self.request.user
            if not user or not user.is_authenticated:
                return Gym.objects.none()
            sub = (
                UserSubscription.objects
                .filter(user=user, status="active", end_date__gt=timezone.now())
                .select_related("plan")
                .order_by("-created_at")
                .first()
            )
            if not sub or not sub.plan_id:
                return Gym.objects.none()
            qs = qs.filter(plans=sub.plan_id)
        gender = self.request.query_params.get("gender")
        if gender in ("women", "men", "both"):
            qs = qs.filter(gender=gender)
        is_open = self.request.query_params.get("is_open")
        if is_open is not None:
            val = str(is_open).lower() in ("1", "true", "yes")
            qs = qs.filter(is_open=val)
        return qs.distinct()


# =========================================================
# GYM PRICE LIST
# =========================================================

class GymPriceListView(generics.ListAPIView):
    pagination_class = OptionalPageNumberPagination
    authentication_classes = []
    queryset = GymPrice.objects.filter(gym__sport_units_enabled=False)
    serializer_class = GymPriceSerializer


# =========================================================
# TOP POPULAR GYMS
# =========================================================

class TopPopularGymsAPIView(APIView):
    authentication_classes = []

    def get(self, request):

        gyms = (
            Gym.objects.public()
            .filter(is_popular=True)
            .prefetch_related("sports", "facilities", "peak_windows", "day_schedules", "sport_units__sport")
            .order_by("-popularity_score")[:5]
        )

        serializer = GymSerializer(
            gyms,
            many=True
        )

        return Response(serializer.data)


# =========================================================
# GET ACTIVE SUBSCRIPTION
# =========================================================

def _get_active_subscription_for_user(user):
    from subscriptions.services import sync_user_subscriptions

    sync_user_subscriptions(user)  # صف رزرو: اگر جاری تمام شده، رزرو بعدی فعال شود
    return (
        UserSubscription.objects
        .filter(
            user=user,
            status="active",
            end_date__gt=timezone.now(),
        )
        .select_related("plan")
        .prefetch_related(
            "plan__gyms",
        )
        .order_by("-created_at")
        .first()
    )


# =========================================================
# NEARBY GYMS
# =========================================================

from math import radians, sin, cos, sqrt, atan2

from django.utils import timezone

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework import status

from subscriptions.models import UserSubscription

from .models import Gym
from .serializers import GymSerializer


def calculate_distance(lat1, lon1, lat2, lon2):

    R = 6371.0

    lat1 = radians(float(lat1))
    lon1 = radians(float(lon1))

    lat2 = radians(float(lat2))
    lon2 = radians(float(lon2))

    dlat = lat2 - lat1
    dlon = lon2 - lon1

    a = (
        sin(dlat / 2) ** 2
        +
        cos(lat1)
        * cos(lat2)
        * sin(dlon / 2) ** 2
    )

    c = 2 * atan2(
        sqrt(a),
        sqrt(1 - a)
    )

    return R * c


class NearbyGymsAPIView(APIView):

    permission_classes = [IsAuthenticated]

    def get(self, request):

        try:

            user_lat = float(
                request.query_params.get("lat")
            )

            user_lon = float(
                request.query_params.get("lon")
            )

        except (TypeError, ValueError):

            return Response(
                {
                    "detail": "lat و lon الزامی و باید عدد باشند."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        if not (
            isfinite(user_lat) and isfinite(user_lon)
            and -90 <= user_lat <= 90 and -180 <= user_lon <= 180
        ):
            return Response(
                {"detail": "lat یا lon خارج از محدوده معتبر است."},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:

            radius = float(
                request.query_params.get(
                    "radius",
                    10
                )
            )

        except (TypeError, ValueError):

            radius = 10

        if not isfinite(radius) or radius <= 0:
            radius = 10
        radius = min(radius, 500)

        gyms = Gym.objects.public()

        subscription = (
            UserSubscription.objects
            .filter(
                user=request.user,
                status="active",
                end_date__gt=timezone.now()
            )
            .select_related("plan")
            .prefetch_related("plan__gyms")
            .order_by("-created_at")
            .first()
        )

        allowed_gym_ids = set()

        if subscription and subscription.plan:

            allowed_gym_ids = set(
                subscription.plan.gyms.values_list(
                    "id",
                    flat=True
                )
            )

        nearby_gyms = []

        for gym in gyms:

            if (
                gym.latitude is None
                or gym.longitude is None
            ):
                continue

            try:

                gym_lat = float(
                    gym.latitude
                )

                gym_lon = float(
                    gym.longitude
                )

            except (TypeError, ValueError):

                continue

            distance = calculate_distance(
                user_lat,
                user_lon,
                gym_lat,
                gym_lon
            )

            if distance <= radius:

                nearby_gyms.append(
                    {
                        "gym": gym,
                        "distance": round(
                            distance,
                            3
                        ),
                        "has_access": (
                            gym.id
                            in allowed_gym_ids
                        )
                    }
                )

        nearby_gyms.sort(
            key=lambda item: item["distance"]
        )
        from django.db.models import prefetch_related_objects
        prefetch_related_objects([item["gym"] for item in nearby_gyms], "sports", "facilities", "peak_windows", "day_schedules", "sport_units__sport")

        results = []

        for item in nearby_gyms:

            gym = item["gym"]

            serializer = GymSerializer(
                gym,
                context={
                    "request": request
                }
            )

            gym_data = serializer.data

            gym_data["distance_km"] = (
                item["distance"]
            )

            if explicit_unit_mode(gym):
                gym_data["has_access"] = bool(subscription and gym.pk in allowed_gym_ids and
                    any(u["has_access"] for u in public_units(gym, user=request.user,
                        plan_id=subscription.plan_id, credits=subscription.tokens_remaining > 0)))
            else:
                gym_data["has_access"] = item["has_access"]

            results.append(
                gym_data
            )

        return Response(
            results,
            status=status.HTTP_200_OK
        )


# =========================================================
# GYM DETAIL
# =========================================================

class GymDetailAPIView(
    generics.RetrieveAPIView
):
    authentication_classes = []

    queryset = (
        Gym.objects.public()
        .prefetch_related(
            "sports",
            "facilities",
            "prices",
            "images",
            "videos",
            "banners",
            "coaches",
            "reviews",
            "peak_windows",
            "day_schedules",
            "sport_units__sport",
        )
    )

    serializer_class = GymDetailSerializer


# =========================================================
# GYM SPORTS ACCESS
# =========================================================

class GymSportsAccessView(APIView):

    """
    نمایش رشته‌های ورزشی یک باشگاه
    و مشخص کردن دسترسی کاربر به هر رشته.

    Public endpoint:
    کاربر بدون لاگین هم می‌تواند لیست ورزش‌ها را ببیند.

    اگر کاربر اشتراک فعال داشته باشد:
    has_access = true / false
    """
    authentication_classes = [OptionalJWTAuthentication]

    permission_classes = [
        AllowAny
    ]

    def get(
        self,
        request,
        gym_id
    ):

        gym = get_object_or_404(
            Gym,
            pk=gym_id
        )

        active_sub = None

        belongs_to_gym = False

        if (
            request.user
            and request.user.is_authenticated
        ):

            active_sub = (
                _get_active_subscription_for_user(
                    request.user
                )
            )

        if (
            active_sub
            and active_sub.plan
        ):

            belongs_to_gym = (
                active_sub.plan.gyms
                .filter(
                    id=gym.id
                )
                .exists()
            )

        from tokens.models import CREDITS_PER_ENTRY
        from subscriptions.models import Plan, UserSubscription

        authed = bool(request.user and request.user.is_authenticated)
        credits = None
        if active_sub:
            credits = {
                "total": active_sub.tokens_total,
                "used": active_sub.tokens_used,
                "remaining": active_sub.tokens_remaining,
            }

        # دلیل نبود دسترسی (منبع حقیقت سمت سرور)
        if not authed:
            access_reason = "login_required"
        elif active_sub and belongs_to_gym and active_sub.tokens_remaining > 0:
            access_reason = "ok"
        elif active_sub and not belongs_to_gym:
            access_reason = "gym_not_in_plan"
        elif active_sub:
            access_reason = "no_credits"
        elif UserSubscription.objects.filter(user=request.user).exists():
            access_reason = "expired_subscription"
        else:
            access_reason = "no_subscription"

        unit_mode = explicit_unit_mode(gym)
        units = public_units(gym, user=request.user,
                             plan_id=active_sub.plan_id if active_sub else None,
                             credits=bool(belongs_to_gym and active_sub.tokens_remaining > 0) if active_sub else False)
        from gym_panel.models import GymOffering
        legacy_restrictions = dict(GymOffering.objects.filter(gym=gym, is_active=True).values_list("sport_id", "gender_restriction"))
        sports_list = []
        for sport in admission_sports(gym.pk):
            eligible = bool(active_sub and belongs_to_gym and active_sub.tokens_remaining > 0 and
                            gym.accepts_schedule_gender(getattr(request.user, "gender", None)) and
                            plan_allows(active_sub.plan_id, gym.pk, sport.pk))
            if unit_mode:
                eligible = any(u["sport_id"] == sport.pk and u["has_access"] for u in units)
            elif sport.pk in legacy_restrictions:
                eligible = eligible and legacy_restrictions[sport.pk] in ("all", getattr(request.user, "gender", None))
            sports_list.append({"id": sport.pk, "name": sport.name, "has_access": eligible,
                                "credits_per_session": CREDITS_PER_ENTRY})

        # اشتراک‌هایی که این باشگاه را پوشش می‌دهند (قیمت و اعتبار از مدل Plan؛ پلن‌های غیرفعال/بی‌ربط نمایش داده نمی‌شوند)
        gym_plans = [
            {
                "id": p.id,
                "name": p.name,
                "price": p.price,
                "token_count": p.token_count,
                "duration_days": p.duration_days,
                "gyms_count": p.gyms.count(),
            }
            for p in Plan.objects.filter(is_active=True, gyms=gym).prefetch_related("gyms").order_by("order", "price").distinct()
        ]

        subscription_info = None

        if active_sub:

            subscription_info = {
                "id": active_sub.id,

                "status": active_sub.status,

                "start_date": (
                    active_sub.start_date
                ),

                "end_date": (
                    active_sub.end_date
                ),

                "gym_access": (
                    belongs_to_gym
                ),

                "plan": (
                    active_sub.plan.id
                    if active_sub.plan
                    else None
                ),
            }

        return Response(
            {
                "gym": (
                    GymSummarySerializer(
                        gym
                    ).data
                ),

                "sports": sports_list,
                "sport_units": units,
                "explicit_unit_mode": unit_mode,

                "subscription": (
                    subscription_info
                ),
                "credits": credits,
                "access_reason": access_reason,
                "gym_plans": gym_plans,
            },
            status=status.HTTP_200_OK
        )


# =========================================================
# SPORT COACHES
# =========================================================

class SportCoachesView(APIView):

    """
    دریافت مربیان یک رشته ورزشی
    در یک باشگاه.

    فقط کاربران دارای اشتراک فعال
    و دسترسی به باشگاه و رشته می‌توانند
    مربیان را ببینند.
    """

    permission_classes = [
        IsAuthenticated
    ]

    def get(
        self,
        request,
        gym_id,
        sport_id
    ):

        gym = get_object_or_404(
            Gym,
            pk=gym_id
        )

        sport = get_object_or_404(
            Sport,
            pk=sport_id
        )

        if not gym.sports.filter(
            pk=sport.id
        ).exists():

            return Response(
                {
                    "detail": (
                        "این رشته ورزشی "
                        "در این باشگاه وجود ندارد."
                    )
                },
                status=status.HTTP_404_NOT_FOUND
            )

        active_sub = (
            _get_active_subscription_for_user(
                request.user
            )
        )

        if not active_sub:

            return Response(
                {
                    "detail": (
                        "اشتراک فعالی ندارید."
                    )
                },
                status=status.HTTP_403_FORBIDDEN
            )

        if not active_sub.plan:

            return Response(
                {
                    "detail": (
                        "اشتراک شما "
                        "فاقد پلن معتبر است."
                    )
                },
                status=status.HTTP_403_FORBIDDEN
            )

        belongs_to_gym = (
            active_sub.plan.gyms
            .filter(
                id=gym.id
            )
            .exists()
        )

        if not belongs_to_gym:

            return Response(
                {
                    "detail": (
                        "شما به این باشگاه "
                        "دسترسی ندارید."
                    )
                },
                status=status.HTTP_403_FORBIDDEN
            )

        coaches = (
            GymCoach.objects
            .filter(
                gym=gym,
                sports=sport
            )
            .distinct()
        )

        serializer = CoachSerializer(
            coaches,
            many=True
        )

        return Response(
            {
                "sport": {
                    "id": sport.id,
                    "name": sport.name,
                },

                "coaches": serializer.data,
            },
            status=status.HTTP_200_OK
        )
