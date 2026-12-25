from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from .models import Gym, Sport, GymReview
from .serializers import GymReviewCreateSerializer, GymReviewSerializer


class SportScheduleView(APIView):
    """برنامه زمانی یک رشته در باشگاه (روز / ساعت / جنسیت)."""
    authentication_classes = []

    permission_classes = [AllowAny]

    def get(self, request, gym_id, sport_id):
        gym = get_object_or_404(Gym, pk=gym_id)
        sport = get_object_or_404(Sport, pk=sport_id)

        from .sport_units import explicit_unit_mode, public_units
        if explicit_unit_mode(gym):
            units = [u for u in public_units(gym) if u["sport_id"] == sport.pk]
            gender = request.query_params.get("gender")
            if gender:
                if gender not in ("male", "female"):
                    return Response({"detail": "گروه پذیرش نامعتبر است."}, status=400)
                units = [u for u in units if u["gender"] == gender]
            if not units:
                return Response({"detail": "بخش ورزشی فعال یافت نشد."}, status=404)
            day_names = {0:"شنبه",1:"یکشنبه",2:"دوشنبه",3:"سه‌شنبه",4:"چهارشنبه",5:"پنجشنبه",6:"جمعه"}
            schedules = []
            for u in units:
                exceptions = {r["weekday"]: r for r in u["day_overrides"]}
                for day in range(7):
                    exception = exceptions.get(day)
                    if exception:
                        if exception["is_closed"]:
                            continue
                        opening, closing = exception["open_time"], exception["close_time"]
                    elif str(day) in u["work_days"].split(","):
                        opening, closing = u["open_time"], u["close_time"]
                    else:
                        continue
                    # Legacy SportScheduleView uses Sat=0; unit work_days use Sun=0.
                    old_day = (day + 1) % 7
                    if opening is not None and closing is not None:
                        schedules.append({"unit_id": u["id"], "day_of_week": old_day, "day_name": day_names[old_day],
                                          "start_time": opening, "end_time": closing, "gender_restriction": u["gender"]})
            genders = {u["gender"] for u in units}
            return Response({"gym": {"id": gym.pk, "name": gym.name}, "sport": {"id": sport.pk, "name": sport.name},
                             "gender_restriction": "all" if len(genders) > 1 else next(iter(genders)),
                             "schedules": schedules, "sport_units": units, "explicit_unit_mode": True})

        if not gym.sports.filter(pk=sport.id).exists():
            return Response(
                {"detail": "این رشته ورزشی در این باشگاه وجود ندارد."},
                status=status.HTTP_404_NOT_FOUND,
            )

        day_names = {
            0: "شنبه",
            1: "یکشنبه",
            2: "دوشنبه",
            3: "سه‌شنبه",
            4: "چهارشنبه",
            5: "پنجشنبه",
            6: "جمعه",
        }

        schedules = []
        gender_restriction = "all"
        offering = None
        try:
            from gym_panel.expansion_models import GymOffering
            offering = (
                GymOffering.objects
                .filter(gym=gym, sport=sport, is_active=True)
                .prefetch_related("schedules")
                .first()
            )
        except Exception:
            offering = None

        if offering:
            gender_restriction = offering.gender_restriction
            for s in offering.schedules.all():
                schedules.append({
                    "day_of_week": s.day_of_week,
                    "day_name": day_names.get(s.day_of_week, str(s.day_of_week)),
                    "start_time": s.start_time,
                    "end_time": s.end_time,
                    "gender_restriction": gender_restriction,
                })

        return Response(
            {
                "gym": {"id": gym.id, "name": gym.name},
                "sport": {"id": sport.id, "name": sport.name},
                "gender_restriction": gender_restriction,
                "schedules": schedules,
            },
            status=status.HTTP_200_OK,
        )


class GymReviewCreateView(APIView):
    """
    ثبت نظر برای باشگاه: هر کاربر برای هر باشگاه فقط یک نظر (۴۰۹ در تکرار).
    (قانون «باید ورود/اشتراک داشته باشد» در کد وجود ندارد؛ تصمیم صاحب محصول.)
    """

    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "review_create"

    def post(self, request, gym_id):
        gym = get_object_or_404(Gym, pk=gym_id)
        serializer = GymReviewCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user = request.user
        existing = GymReview.objects.filter(gym=gym, user=user).first()
        if existing:
            return Response(
                {"detail": "قبلاً برای این باشگاه نظر ثبت کرده‌اید.", "code": "review_exists",
                 "review_id": existing.pk},
                status=status.HTTP_409_CONFLICT,
            )
        name = user.full_name or user.username or "کاربر"
        try:
            with transaction.atomic():
                review = GymReview.objects.create(
                    gym=gym, user=user, name=str(name)[:100],
                    rating=serializer.validated_data["rating"],
                    comment=serializer.validated_data["comment"],
                )
        except IntegrityError:  # درخواست هم‌زمان دوم
            return Response(
                {"detail": "قبلاً برای این باشگاه نظر ثبت کرده‌اید.", "code": "review_exists"},
                status=status.HTTP_409_CONFLICT,
            )
        return Response(GymReviewSerializer(review).data, status=status.HTTP_201_CREATED)


class GymReviewDetailView(APIView):
    """ویرایش/حذف نظر خود کاربر. نظر دیگران (و نظرهای قدیمی ناشناس) ⇒ ۴۰۴."""

    permission_classes = [IsAuthenticated]

    def _get(self, request, gym_id, pk):
        return get_object_or_404(GymReview, pk=pk, gym_id=gym_id, user=request.user)

    def patch(self, request, gym_id, pk):
        review = self._get(request, gym_id, pk)
        ser = GymReviewCreateSerializer(review, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        ser.save()
        return Response(GymReviewSerializer(review).data)

    def delete(self, request, gym_id, pk):
        self._get(request, gym_id, pk).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
