"""پنل مربی — ثبت تمرین، PR، بانک حرکات، پیشرفت، لیدربورد، شبکه اجتماعی"""
from datetime import timedelta

from django.db.models import Case, Count, F, Max, Q, Sum, When
from django.utils import timezone
from django.utils.dateparse import parse_date

from rest_framework import generics, views
from rest_framework.pagination import PageNumberPagination
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.exceptions import PermissionDenied, ValidationError

from gym_panel.permissions import IsGymStaff
from gym_panel.coach_models import CoachStudent, CoachPost, StudentMonthlyStat
from gym_panel.coach_serializers import (
    CoachProfileSerializer,
    CoachProfileUpdateSerializer,
    CoachPostSerializer,
    CoachPostCreateSerializer,
)

from gym_panel.coach_views import _int_param
from .permissions import IsCoachOnly, ensure_coach
from .models import (
    CoachFee, CoachPayment, CoachAppointment,
    Exercise,
    WorkoutSession,
    PersonalRecord,
    ProgressPhoto,
    FeedLike,
    FeedComment,
    ExerciseFavorite, BodyMeasurement, WorkoutTemplate, CoachAppointment as _Appt,
)
from .serializers import (
    CoachFeeSerializer, CoachPaymentSerializer, CoachAppointmentSerializer,
    ExerciseSerializer,
    WorkoutSessionSerializer,
    WorkoutSessionWriteSerializer,
    PersonalRecordSerializer,
    ProgressPhotoSerializer,
    FeedCommentSerializer,
    BodyMeasurementSerializer, WorkoutTemplateSerializer, abs_media,
)


def _exercise_visible(coach, exercise):
    """تمرین باید عمومی یا متعلق به باشگاه همین مربی باشد."""
    if exercise is None:
        return True
    if exercise.gym_id == coach.gym_id:
        return True
    return exercise.gym_id is None and exercise.is_public


def _check_student_and_exercises(coach, validated):
    student = validated.get("student")
    if student is not None and student.coach_id != coach.id:
        raise PermissionDenied("شاگرد متعلق به شما نیست.")
    exercise = validated.get("exercise")
    if not _exercise_visible(coach, exercise):
        raise ValidationError({"exercise": "این تمرین در دسترس شما نیست."})
    for st in validated.get("sets", []) or []:
        if not _exercise_visible(coach, st.get("exercise")):
            raise ValidationError({"sets": "تمرین یکی از ست‌ها در دسترس شما نیست."})


class CoachMeView(views.APIView):
    permission_classes = [IsAuthenticated, IsGymStaff, IsCoachOnly]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get(self, request):
        coach = ensure_coach(request.user, request.query_params.get("gym_id"))
        return Response(CoachProfileSerializer(coach).data)

    def patch(self, request):
        gym_id = request.query_params.get("gym_id") or request.data.get("gym_id")
        coach = ensure_coach(request.user, gym_id)
        ser = CoachProfileUpdateSerializer(coach, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        ser.save()
        return Response(CoachProfileSerializer(coach).data)


class ExercisePagination(PageNumberPagination):
    page_size = 30
    page_size_query_param = "page_size"
    max_page_size = 100


def _exercise_queryset(coach):
    return Exercise.objects.filter(Q(gym_id=coach.gym_id) | Q(gym__isnull=True, is_public=True))


def _favorite_ids(coach):
    return set(ExerciseFavorite.objects.filter(coach=coach).values_list("exercise_id", flat=True))


class ExerciseListCreateView(generics.ListCreateAPIView):
    """Library + gym exercises. Filters: q (fa/en), primary_muscle, equipment, category, training_type, level,
    favorites=1, mine=1, muscle_group (legacy). Paginated (?page, ?page_size)."""
    permission_classes = [IsAuthenticated, IsGymStaff, IsCoachOnly]
    serializer_class = ExerciseSerializer
    pagination_class = ExercisePagination

    def get_coach(self):
        if not hasattr(self, "_coach"):
            self._coach = ensure_coach(self.request.user, self.kwargs["gym_id"])
        return self._coach

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        ctx["favorite_ids"] = _favorite_ids(self.get_coach())
        return ctx

    def get_queryset(self):
        coach = self.get_coach()
        qs = _exercise_queryset(coach)
        p = self.request.query_params
        if p.get("muscle_group"):
            qs = qs.filter(muscle_group=p["muscle_group"])
        if p.get("primary_muscle"):
            qs = qs.filter(primary_muscle=p["primary_muscle"])
        if p.get("equipment"):
            qs = qs.filter(equipment_key=p["equipment"])
        if p.get("category"):
            qs = qs.filter(category=p["category"])
        if p.get("level"):
            qs = qs.filter(level=p["level"])
        if p.get("training_type"):
            qs = qs.filter(training_types__icontains=f'"{p["training_type"]}"')
        if p.get("favorites") == "1":
            qs = qs.filter(favorited_by__coach=coach)
        if p.get("mine") == "1":
            qs = qs.filter(gym_id=coach.gym_id)
        q = (p.get("q") or "").strip()
        if q:
            qs = qs.filter(Q(name__icontains=q) | Q(name_fa__icontains=q) | Q(name_en__icontains=q) | Q(tags__icontains=q))
        # coach's own exercises first, then Persian-named library entries
        return qs.order_by(F("gym_id").desc(nulls_last=True), Case(When(name_fa="", then=1), default=0), "name_fa", "name")

    def perform_create(self, serializer):
        coach = self.get_coach()
        name = serializer.validated_data["name"]
        serializer.save(coach=coach, gym=coach.gym, name_fa=serializer.validated_data.get("name_fa") or name, source="coach")


class ExerciseDetailView(generics.RetrieveUpdateDestroyAPIView):
    """Read: library or own gym. Write/delete: own gym only. Retrieve adds `alternatives`."""
    permission_classes = [IsAuthenticated, IsGymStaff, IsCoachOnly]
    serializer_class = ExerciseSerializer

    def get_coach(self):
        if not hasattr(self, "_coach"):
            self._coach = ensure_coach(self.request.user, self.kwargs["gym_id"])
        return self._coach

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        ctx["favorite_ids"] = _favorite_ids(self.get_coach())
        return ctx

    def get_queryset(self):
        coach = self.get_coach()
        if self.request.method in ("GET", "HEAD", "OPTIONS"):
            return _exercise_queryset(coach)
        return Exercise.objects.filter(gym_id=coach.gym_id)

    def retrieve(self, request, *args, **kwargs):
        obj = self.get_object()
        data = self.get_serializer(obj).data
        alts = _exercise_queryset(self.get_coach()).exclude(pk=obj.pk)
        if obj.primary_muscle:
            alts = alts.filter(primary_muscle=obj.primary_muscle)
            if obj.mechanic:
                alts = alts.filter(mechanic=obj.mechanic)
            alts = alts.order_by(Case(When(equipment_key=obj.equipment_key, then=1), default=0), Case(When(name_fa="", then=1), default=0), "name")[:8]
        else:
            alts = alts.filter(muscle_group=obj.muscle_group)[:8]
        fav = self.get_serializer_context()["favorite_ids"]
        data["alternatives"] = [
            {"id": a.id, "name": a.name, "name_fa": a.name_fa, "equipment": a.equipment, "level": a.level,
             "image": abs_media(request, (a.images or [None])[0]), "is_favorite": a.id in fav}
            for a in alts
        ]
        return Response(data)

    def perform_destroy(self, instance):
        if instance.sets.exists():
            raise ValidationError({"detail": "این حرکت در جلسات ثبت‌شده استفاده شده و قابل حذف نیست."})
        instance.delete()


class ExerciseFavoriteView(views.APIView):
    permission_classes = [IsAuthenticated, IsGymStaff, IsCoachOnly]

    def post(self, request, gym_id, pk):
        coach = ensure_coach(request.user, gym_id)
        ex = _exercise_queryset(coach).filter(pk=pk).first()
        if not ex:
            return Response({"detail": "حرکت یافت نشد."}, status=404)
        ExerciseFavorite.objects.get_or_create(coach=coach, exercise=ex)
        return Response({"is_favorite": True})

    def delete(self, request, gym_id, pk):
        coach = ensure_coach(request.user, gym_id)
        ExerciseFavorite.objects.filter(coach=coach, exercise_id=pk).delete()
        return Response({"is_favorite": False})


class ExerciseMetaView(views.APIView):
    """Persian labels for the library filters, with counts."""
    permission_classes = [IsAuthenticated, IsGymStaff, IsCoachOnly]

    def get(self, request, gym_id):
        from .exercise_library import EQUIPMENT_FA, TRAINING_TYPE_FA
        coach = ensure_coach(request.user, gym_id)
        qs = _exercise_queryset(coach)
        def counts(field):
            return dict(qs.values_list(field).annotate(n=Count("id")).values_list(field, "n"))
        mc, ec, cc, lc = counts("primary_muscle"), counts("equipment_key"), counts("category"), counts("level")
        return Response({
            "muscles": [{"value": k, "label": v, "count": mc.get(k, 0)} for k, v in Exercise.PRIMARY_CHOICES],
            "equipment": [{"value": k, "label": v, "count": ec.get(k, 0)} for k, v in EQUIPMENT_FA.items() if ec.get(k)],
            "categories": [{"value": k, "label": v, "count": cc.get(k, 0)} for k, v in Exercise.CATEGORY_CHOICES if cc.get(k)],
            "training_types": [{"value": k, "label": v} for k, v in TRAINING_TYPE_FA.items()],
            "levels": [{"value": k, "label": v, "count": lc.get(k, 0)} for k, v in Exercise.LEVEL_CHOICES],
            "total": qs.count(),
            "attribution": "کتابخانهٔ حرکات بر پایهٔ free-exercise-db (مالکیت عمومی / Unlicense)",
        })

class WorkoutListCreateView(generics.ListCreateAPIView):
    permission_classes = [IsAuthenticated, IsGymStaff, IsCoachOnly]

    def get_coach(self):
        return ensure_coach(self.request.user, self.kwargs["gym_id"])

    def get_queryset(self):
        coach = self.get_coach()
        qs = WorkoutSession.objects.filter(coach=coach).prefetch_related("sets", "sets__exercise")
        student_id = _int_param(self.request, "student_id")
        if student_id is not None:
            qs = qs.filter(student_id=student_id)
        for param, lookup in (("from", "performed_at__date__gte"), ("to", "performed_at__date__lte")):
            raw = self.request.query_params.get(param)
            if raw:
                parsed = parse_date(raw)
                if parsed is None:
                    raise ValidationError({param: "تاریخ نامعتبر است (YYYY-MM-DD)."})
                qs = qs.filter(**{lookup: parsed})
        return qs

    def get_serializer_class(self):
        return WorkoutSessionWriteSerializer if self.request.method == "POST" else WorkoutSessionSerializer

    def perform_create(self, serializer):
        coach = self.get_coach()
        _check_student_and_exercises(coach, serializer.validated_data)
        serializer.save(coach=coach, gym=coach.gym)


class WorkoutDetailView(generics.RetrieveUpdateDestroyAPIView):
    permission_classes = [IsAuthenticated, IsGymStaff, IsCoachOnly]

    def perform_update(self, serializer):
        coach = ensure_coach(self.request.user, self.kwargs["gym_id"])
        _check_student_and_exercises(coach, serializer.validated_data)
        serializer.save()

    def get_queryset(self):
        coach = ensure_coach(self.request.user, self.kwargs["gym_id"])
        return WorkoutSession.objects.filter(coach=coach).prefetch_related("sets", "sets__exercise")

    def get_serializer_class(self):
        return WorkoutSessionWriteSerializer if self.request.method in ("PUT", "PATCH") else WorkoutSessionSerializer


class PRListCreateView(generics.ListCreateAPIView):
    permission_classes = [IsAuthenticated, IsGymStaff, IsCoachOnly]
    serializer_class = PersonalRecordSerializer

    def get_coach(self):
        return ensure_coach(self.request.user, self.kwargs["gym_id"])

    def get_queryset(self):
        coach = self.get_coach()
        qs = PersonalRecord.objects.filter(coach=coach).select_related("exercise", "student")
        student_id = _int_param(self.request, "student_id")
        exercise_id = _int_param(self.request, "exercise_id")
        if student_id is not None:
            qs = qs.filter(student_id=student_id)
        if exercise_id is not None:
            qs = qs.filter(exercise_id=exercise_id)
        return qs

    def perform_create(self, serializer):
        coach = self.get_coach()
        _check_student_and_exercises(coach, serializer.validated_data)
        workout_set = serializer.validated_data.get("workout_set")
        if workout_set is not None and workout_set.session.coach_id != coach.id:
            raise ValidationError({"workout_set": "ست متعلق به شما نیست."})
        serializer.save(coach=coach, gym=coach.gym)


class PRDetailView(generics.RetrieveUpdateDestroyAPIView):
    permission_classes = [IsAuthenticated, IsGymStaff, IsCoachOnly]
    serializer_class = PersonalRecordSerializer

    def perform_update(self, serializer):
        coach = ensure_coach(self.request.user, self.kwargs["gym_id"])
        _check_student_and_exercises(coach, serializer.validated_data)
        workout_set = serializer.validated_data.get("workout_set")
        if workout_set is not None and workout_set.session.coach_id != coach.id:
            raise ValidationError({"workout_set": "ست متعلق به شما نیست."})
        serializer.save()

    def get_queryset(self):
        return PersonalRecord.objects.filter(
            coach=ensure_coach(self.request.user, self.kwargs["gym_id"])
        )


class ProgressPhotoListCreateView(generics.ListCreateAPIView):
    permission_classes = [IsAuthenticated, IsGymStaff, IsCoachOnly]
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    serializer_class = ProgressPhotoSerializer

    def get_coach(self):
        return ensure_coach(self.request.user, self.kwargs["gym_id"])

    def get_queryset(self):
        qs = ProgressPhoto.objects.filter(coach=self.get_coach())
        student_id = _int_param(self.request, "student_id")
        if student_id is not None:
            qs = qs.filter(student_id=student_id)
        return qs

    def perform_create(self, serializer):
        coach = self.get_coach()
        student = serializer.validated_data["student"]
        if student.coach_id != coach.id:
            raise PermissionDenied("شاگرد متعلق به شما نیست.")
        serializer.save(coach=coach, gym=coach.gym)


class ProgressPhotoDetailView(generics.RetrieveDestroyAPIView):
    permission_classes = [IsAuthenticated, IsGymStaff, IsCoachOnly]
    serializer_class = ProgressPhotoSerializer

    def get_queryset(self):
        return ProgressPhoto.objects.filter(
            coach=ensure_coach(self.request.user, self.kwargs["gym_id"])
        )


class ProgressChartView(views.APIView):
    permission_classes = [IsAuthenticated, IsGymStaff, IsCoachOnly]

    def get(self, request, gym_id):
        coach = ensure_coach(request.user, gym_id)
        student_id = _int_param(request, "student_id")
        days = min(max(_int_param(request, "days", 90), 1), 3650)
        since = timezone.now() - timedelta(days=days)
        sessions = WorkoutSession.objects.filter(coach=coach, performed_at__gte=since)
        if student_id:
            sessions = sessions.filter(student_id=student_id)
        volume_by_day = []
        for s in sessions.prefetch_related("sets"):
            vol = sum(float(st.weight_kg or 0) * (st.reps or 0) for st in s.sets.all())
            volume_by_day.append({
                "date": timezone.localtime(s.performed_at).date().isoformat(),
                "volume": round(vol, 2),
                "session_id": s.id,
            })
        prs = PersonalRecord.objects.filter(coach=coach, achieved_at__gte=timezone.localtime(since).date())
        if student_id:
            prs = prs.filter(student_id=student_id)
        pr_series = [
            {
                "date": p.achieved_at.isoformat(),
                "exercise_id": p.exercise_id,
                "exercise_name": p.exercise.name,
                "value": float(p.value),
                "unit": p.unit,
            }
            for p in prs.select_related("exercise")
        ]
        stats = StudentMonthlyStat.objects.filter(coach=coach)
        if student_id:
            stats = stats.filter(student_id=student_id)
        weight_series = [
            {
                "year": st.year,
                "month": st.month,
                "weight_kg": float(st.weight_kg) if st.weight_kg is not None else None,
                "body_fat_percent": float(st.body_fat_percent) if st.body_fat_percent is not None else None,
            }
            for st in stats.order_by("year", "month")
        ]
        return Response({
            "days": days,
            "workout_volume": volume_by_day,
            "personal_records": pr_series,
            "body_metrics": weight_series,
            "sessions_count": sessions.count(),
        })


class LeaderboardView(views.APIView):
    permission_classes = [IsAuthenticated, IsGymStaff, IsCoachOnly]

    def get(self, request, gym_id):
        coach = ensure_coach(request.user, gym_id)
        metric = request.query_params.get("metric", "workouts")
        exercise_id = _int_param(request, "exercise_id")
        limit = min(max(_int_param(request, "limit", 20), 1), 50)
        students = CoachStudent.objects.filter(coach=coach, is_active=True)
        if metric == "pr" and exercise_id:
            prs = (
                PersonalRecord.objects.filter(
                    coach=coach, exercise_id=exercise_id, student__in=students
                )
                .values("student_id", "student__full_name")
                .annotate(best=Max("value"))
                .order_by("-best")[:limit]
            )
            rows = [
                {
                    "rank": i + 1,
                    "student_id": r["student_id"],
                    "student_name": r["student__full_name"],
                    "value": float(r["best"]),
                    "metric": "pr",
                }
                for i, r in enumerate(prs)
            ]
        else:
            counts = (
                WorkoutSession.objects.filter(coach=coach, student__in=students)
                .values("student_id", "student__full_name")
                .annotate(total=Count("id"))
                .order_by("-total")[:limit]
            )
            rows = [
                {
                    "rank": i + 1,
                    "student_id": r["student_id"],
                    "student_name": r["student__full_name"],
                    "value": r["total"],
                    "metric": "workouts",
                }
                for i, r in enumerate(counts)
            ]
        return Response({"metric": metric, "leaderboard": rows})


class FeedListCreateView(generics.ListCreateAPIView):
    permission_classes = [IsAuthenticated, IsGymStaff, IsCoachOnly]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get_coach(self):
        return ensure_coach(self.request.user, self.kwargs["gym_id"])

    def get_queryset(self):
        return CoachPost.objects.filter(coach=self.get_coach()).select_related("student")

    def get_serializer_class(self):
        return CoachPostCreateSerializer if self.request.method == "POST" else CoachPostSerializer

    def list(self, request, *args, **kwargs):
        from django.db.models import Exists, OuterRef
        qs = self.get_queryset().annotate(
            n_likes=Count("likes", distinct=True), n_comments=Count("comments", distinct=True),
            mine=Exists(FeedLike.objects.filter(post=OuterRef("pk"), user=request.user)),
        )
        data = []
        for post in qs:
            item = CoachPostSerializer(post).data
            item["likes_count"] = post.n_likes
            item["comments_count"] = post.n_comments
            item["liked_by_me"] = post.mine
            data.append(item)
        return Response(data)

    def perform_create(self, serializer):
        coach = self.get_coach()
        student = serializer.validated_data.get("student")
        if student and student.coach_id != coach.id:
            raise ValidationError({"student": "شاگرد متعلق به شما نیست."})
        serializer.save(coach=coach)


class FeedDetailView(generics.RetrieveDestroyAPIView):
    permission_classes = [IsAuthenticated, IsGymStaff, IsCoachOnly]
    serializer_class = CoachPostSerializer

    def get_queryset(self):
        return CoachPost.objects.filter(
            coach=ensure_coach(self.request.user, self.kwargs["gym_id"])
        )


class FeedLikeToggleView(views.APIView):
    permission_classes = [IsAuthenticated, IsGymStaff, IsCoachOnly]

    def post(self, request, gym_id, post_id):
        coach = ensure_coach(request.user, gym_id)
        post = CoachPost.objects.filter(coach=coach, pk=post_id).first()
        if not post:
            return Response({"detail": "یافت نشد."}, status=404)
        like, created = FeedLike.objects.get_or_create(post=post, user=request.user)
        if not created:
            like.delete()
            return Response({"liked": False, "likes_count": post.likes.count()})
        return Response({"liked": True, "likes_count": post.likes.count()})


class FeedCommentListCreateView(generics.ListCreateAPIView):
    permission_classes = [IsAuthenticated, IsGymStaff, IsCoachOnly]
    serializer_class = FeedCommentSerializer

    def get_queryset(self):
        coach = ensure_coach(self.request.user, self.kwargs["gym_id"])
        return FeedComment.objects.filter(
            post_id=self.kwargs["post_id"], post__coach=coach
        ).select_related("user")

    def perform_create(self, serializer):
        coach = ensure_coach(self.request.user, self.kwargs["gym_id"])
        post = CoachPost.objects.filter(coach=coach, pk=self.kwargs["post_id"]).first()
        if not post:
            raise ValidationError({"post": "پست یافت نشد."})
        serializer.save(user=self.request.user, post=post)


class AnalyticsView(views.APIView):
    permission_classes = [IsAuthenticated, IsGymStaff, IsCoachOnly]

    def get(self, request, gym_id):
        coach = ensure_coach(request.user, gym_id)
        now = timezone.localtime()
        year = _int_param(request, "year", now.year)
        month = _int_param(request, "month", now.month)
        if not 1 <= month <= 12:
            raise ValidationError({"month": "ماه باید بین ۱ تا ۱۲ باشد."})
        students = CoachStudent.objects.filter(coach=coach)
        return Response({
            "year": year,
            "month": month,
            "total_students": students.count(),
            "active_students": students.filter(is_active=True).count(),
            "workouts": WorkoutSession.objects.filter(
                coach=coach, performed_at__year=year, performed_at__month=month
            ).count(),
            "prs": PersonalRecord.objects.filter(
                coach=coach, achieved_at__year=year, achieved_at__month=month
            ).count(),
            "posts": CoachPost.objects.filter(
                coach=coach, created_at__year=year, created_at__month=month
            ).count(),
        })


class CoachMyGymsView(views.APIView):
    """باشگاه‌هایی که کاربر در آن‌ها مربیِ فعال است (برای انتخاب باشگاه در اپ مربی)."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from gym.models import Gym, GymCoach
        from gym_panel.models import GymStaffAccess

        ids = set(GymCoach.objects.filter(user=request.user, is_active=True).values_list("gym_id", flat=True))
        ids |= set(GymStaffAccess.objects.filter(user=request.user, is_active=True, role="coach").values_list("gym_id", flat=True))
        gyms = Gym.objects.filter(id__in=ids).order_by("name")
        return Response([{"id": g.id, "name": g.name} for g in gyms])


# ── مدیریت مالی مربی ─────────────────────────────────────────────
def _check_finance_refs(coach, validated):
    student = validated.get("student")
    if student is not None and student.coach_id != coach.id:
        raise PermissionDenied("شاگرد متعلق به شما نیست.")
    fee = validated.get("fee")
    if fee is not None and fee.coach_id != coach.id:
        raise PermissionDenied("این بدهی متعلق به شما نیست.")


class _FinanceBase:
    permission_classes = [IsAuthenticated, IsGymStaff, IsCoachOnly]

    def get_coach(self):
        return ensure_coach(self.request.user, self.kwargs["gym_id"])

    def _filter_student(self, qs):
        sid = _int_param(self.request, "student_id")
        return qs.filter(student_id=sid) if sid is not None else qs

    def perform_create(self, serializer):
        coach = self.get_coach()
        _check_finance_refs(coach, serializer.validated_data)
        serializer.save(coach=coach, gym=coach.gym)

    def perform_update(self, serializer):
        _check_finance_refs(self.get_coach(), serializer.validated_data)
        serializer.save()


class FeeListCreateView(_FinanceBase, generics.ListCreateAPIView):
    serializer_class = CoachFeeSerializer

    def get_queryset(self):
        qs = CoachFee.objects.filter(coach=self.get_coach()).select_related("student").prefetch_related("payments")
        return self._filter_student(qs)


class FeeDetailView(_FinanceBase, generics.RetrieveUpdateDestroyAPIView):
    serializer_class = CoachFeeSerializer

    def get_queryset(self):
        return CoachFee.objects.filter(coach=self.get_coach()).select_related("student").prefetch_related("payments")


class PaymentListCreateView(_FinanceBase, generics.ListCreateAPIView):
    serializer_class = CoachPaymentSerializer

    def get_queryset(self):
        qs = CoachPayment.objects.filter(coach=self.get_coach()).select_related("student", "fee")
        return self._filter_student(qs)


class PaymentDetailView(_FinanceBase, generics.RetrieveUpdateDestroyAPIView):
    serializer_class = CoachPaymentSerializer

    def get_queryset(self):
        return CoachPayment.objects.filter(coach=self.get_coach()).select_related("student", "fee")


class FinanceSummaryView(views.APIView):
    """جمع کل و مانده به تفکیک شاگرد. مانده = بدهی − پرداختی (مثبت یعنی بدهکار)."""
    permission_classes = [IsAuthenticated, IsGymStaff, IsCoachOnly]

    def get(self, request, gym_id):
        from django.db.models import Sum
        coach = ensure_coach(request.user, gym_id)
        due = dict(CoachFee.objects.filter(coach=coach).values("student").annotate(s=Sum("amount")).values_list("student", "s"))
        paid = dict(CoachPayment.objects.filter(coach=coach).values("student").annotate(s=Sum("amount")).values_list("student", "s"))
        now = timezone.localdate()
        month_paid = CoachPayment.objects.filter(coach=coach, paid_at__year=now.year, paid_at__month=now.month).aggregate(s=Sum("amount"))["s"] or 0
        rows = []
        for st in CoachStudent.objects.filter(coach=coach).order_by("full_name"):
            d, p = int(due.get(st.id) or 0), int(paid.get(st.id) or 0)
            rows.append({"student": st.id, "student_name": st.full_name, "due": d, "paid": p, "balance": d - p})
        total_due, total_paid = sum(r["due"] for r in rows), sum(r["paid"] for r in rows)
        return Response({
            "total_due": total_due,
            "total_paid": total_paid,
            "outstanding": sum(max(r["balance"], 0) for r in rows),
            "month_paid": int(month_paid),
            "debtors": sum(1 for r in rows if r["balance"] > 0),
            "students": rows,
        })


# ── جلسات برنامه‌ریزی‌شده ─────────────────────────────────────────
class AppointmentListCreateView(_FinanceBase, generics.ListCreateAPIView):
    """?date=YYYY-MM-DD (روز محلی) یا ?from=&to= ؛ ?student_id="""
    serializer_class = CoachAppointmentSerializer
    pagination_class = None

    def get_queryset(self):
        qs = self._filter_student(CoachAppointment.objects.filter(coach=self.get_coach()).select_related("student"))
        day = parse_date(self.request.query_params.get("date") or "")
        if day:
            qs = qs.filter(starts_at__date=day)
        frm, to = parse_date(self.request.query_params.get("from") or ""), parse_date(self.request.query_params.get("to") or "")
        if frm:
            qs = qs.filter(starts_at__date__gte=frm)
        if to:
            qs = qs.filter(starts_at__date__lte=to)
        return qs


class AppointmentDetailView(_FinanceBase, generics.RetrieveUpdateDestroyAPIView):
    serializer_class = CoachAppointmentSerializer

    def get_queryset(self):
        return CoachAppointment.objects.filter(coach=self.get_coach()).select_related("student")



class FeedCommentDetailView(generics.UpdateAPIView, generics.DestroyAPIView):
    """Edit: author only. Delete: author, or the coach who owns the post."""
    permission_classes = [IsAuthenticated, IsGymStaff, IsCoachOnly]
    serializer_class = FeedCommentSerializer

    def get_queryset(self):
        coach = ensure_coach(self.request.user, self.kwargs["gym_id"])
        return FeedComment.objects.filter(post_id=self.kwargs["post_id"], post__coach=coach).select_related("user")

    def perform_update(self, serializer):
        if serializer.instance.user_id != self.request.user.id:
            raise PermissionDenied("فقط نویسندهٔ نظر می‌تواند آن را ویرایش کند.")
        serializer.save()


# ── اندازه‌گیری‌های بدن ───────────────────────────────────────────
class _Measurements(_FinanceBase):
    serializer_class = BodyMeasurementSerializer

    def _sync_weight(self, m):
        latest = BodyMeasurement.objects.filter(student=m.student, weight_kg__isnull=False).order_by("-measured_at", "-id").first()
        if latest and m.student.weight_kg != latest.weight_kg:
            m.student.weight_kg = latest.weight_kg
            m.student.save(update_fields=["weight_kg"])

    def perform_create(self, serializer):
        super().perform_create(serializer)
        self._sync_weight(serializer.instance)

    def perform_update(self, serializer):
        super().perform_update(serializer)
        self._sync_weight(serializer.instance)


class MeasurementListCreateView(_Measurements, generics.ListCreateAPIView):
    pagination_class = None

    def get_queryset(self):
        return self._filter_student(BodyMeasurement.objects.filter(coach=self.get_coach()))


class MeasurementDetailView(_Measurements, generics.RetrieveUpdateDestroyAPIView):
    def get_queryset(self):
        return BodyMeasurement.objects.filter(coach=self.get_coach())


# ── قالب‌های برنامه ──────────────────────────────────────────────
class TemplateListCreateView(_FinanceBase, generics.ListCreateAPIView):
    serializer_class = WorkoutTemplateSerializer
    pagination_class = None

    def get_queryset(self):
        return WorkoutTemplate.objects.filter(coach=self.get_coach()).prefetch_related("exercises")


class TemplateDetailView(_FinanceBase, generics.RetrieveUpdateDestroyAPIView):
    serializer_class = WorkoutTemplateSerializer

    def get_queryset(self):
        return WorkoutTemplate.objects.filter(coach=self.get_coach()).prefetch_related("exercises")


_PLAN_ROW = ("day_of_week", "exercise_id", "exercise_name", "sets", "reps", "weight_kg", "rest_seconds", "tempo", "notes", "order")


def _plan_target(coach, data):
    from gym_panel.coach_models import CoachStudent
    try:
        student = CoachStudent.objects.get(pk=int(data.get("student")), coach=coach)
        year, month = int(data.get("year")), int(data.get("month"))
    except (TypeError, ValueError, CoachStudent.DoesNotExist):
        raise ValidationError({"student": "شاگرد، سال و ماه را درست انتخاب کنید."})
    if not 1 <= month <= 12:
        raise ValidationError({"month": "ماه نامعتبر است."})
    return student, year, month


class TemplateApplyView(views.APIView):
    """POST {student, year, month, title?, status?} → a new TrainingProgram for that student."""
    permission_classes = [IsAuthenticated, IsGymStaff, IsCoachOnly]

    def post(self, request, gym_id, pk):
        from gym_panel.coach_models import TrainingProgram, TrainingExercise
        from gym_panel.coach_serializers import TrainingProgramSerializer
        coach = ensure_coach(request.user, gym_id)
        tpl = WorkoutTemplate.objects.filter(coach=coach, pk=pk).first()
        if not tpl:
            return Response({"detail": "قالب یافت نشد."}, status=404)
        student, year, month = _plan_target(coach, request.data)
        prog = TrainingProgram.objects.create(coach=coach, student=student, year=year, month=month,
                                              title=(request.data.get("title") or tpl.title)[:200], description=tpl.description,
                                              status=request.data.get("status") if request.data.get("status") in ("draft", "active") else "active")
        TrainingExercise.objects.bulk_create([TrainingExercise(program=prog, **{f: getattr(r, f) for f in _PLAN_ROW}) for r in tpl.exercises.all()])
        return Response(TrainingProgramSerializer(prog).data, status=201)


class ProgramDuplicateView(views.APIView):
    """POST {student, year, month, title?} copies a plan; POST {as_template: true, title?} saves it as a template."""
    permission_classes = [IsAuthenticated, IsGymStaff, IsCoachOnly]

    def post(self, request, gym_id, pk):
        from gym_panel.coach_models import TrainingProgram, TrainingExercise
        from gym_panel.coach_serializers import TrainingProgramSerializer
        coach = ensure_coach(request.user, gym_id)
        src = TrainingProgram.objects.filter(coach=coach, pk=pk).prefetch_related("exercises").first()
        if not src:
            return Response({"detail": "برنامه یافت نشد."}, status=404)
        rows = list(src.exercises.all())
        if request.data.get("as_template"):
            from .models import WorkoutTemplateExercise
            tpl = WorkoutTemplate.objects.create(coach=coach, gym=coach.gym, title=(request.data.get("title") or src.title)[:200], description=src.description)
            WorkoutTemplateExercise.objects.bulk_create([WorkoutTemplateExercise(template=tpl, **{f: getattr(r, f) for f in _PLAN_ROW}) for r in rows])
            return Response(WorkoutTemplateSerializer(tpl).data, status=201)
        student, year, month = _plan_target(coach, request.data)
        prog = TrainingProgram.objects.create(coach=coach, student=student, year=year, month=month,
                                              title=(request.data.get("title") or src.title)[:200], description=src.description, status="active")
        TrainingExercise.objects.bulk_create([TrainingExercise(program=prog, **{f: getattr(r, f) for f in _PLAN_ROW}) for r in rows])
        return Response(TrainingProgramSerializer(prog).data, status=201)


# ── گزارش عملکرد شاگرد ───────────────────────────────────────────
class StudentReportView(views.APIView):
    permission_classes = [IsAuthenticated, IsGymStaff, IsCoachOnly]

    def get(self, request, gym_id, pk):
        from gym_panel.coach_models import CoachStudent, TrainingProgram
        coach = ensure_coach(request.user, gym_id)
        st = CoachStudent.objects.filter(coach=coach, pk=pk).first()
        if not st:
            return Response({"detail": "شاگرد یافت نشد."}, status=404)
        today = timezone.localdate()
        since = today - timedelta(weeks=12)
        sessions = WorkoutSession.objects.filter(coach=coach, student=st)
        recent = sessions.filter(performed_at__date__gte=since).prefetch_related("sets")
        weekly = {}
        volume = []
        for s in recent.order_by("performed_at"):
            d = timezone.localtime(s.performed_at).date() if timezone.is_aware(s.performed_at) else s.performed_at.date()
            wk = (d - timedelta(days=(d.weekday() + 2) % 7)).isoformat()  # week starts Saturday
            weekly[wk] = weekly.get(wk, 0) + 1
            v = sum(float(x.weight_kg) * x.reps for x in s.sets.all() if x.weight_kg and x.reps)
            volume.append({"date": d.isoformat(), "volume": round(v, 1)})
        weeks = []
        start = today - timedelta(days=(today.weekday() + 2) % 7)
        for i in range(11, -1, -1):
            w = (start - timedelta(weeks=i)).isoformat()
            weeks.append({"week": w, "sessions": weekly.get(w, 0)})
        best = {}
        for pr in PersonalRecord.objects.filter(coach=coach, student=st).select_related("exercise").order_by("achieved_at"):
            key = (pr.exercise_id, pr.unit)
            if key not in best or float(pr.value) >= float(best[key]["value"]):
                best[key] = {"exercise": pr.exercise.name_fa or pr.exercise.name, "value": float(pr.value), "unit": pr.unit,
                             "achieved_at": pr.achieved_at.isoformat() if pr.achieved_at else None,
                             "history": (best.get(key, {}).get("history", []))}
            best[key].setdefault("history", []).append({"date": pr.achieved_at.isoformat() if pr.achieved_at else None, "value": float(pr.value)})
        appts = _Appt.objects.filter(coach=coach, student=st, starts_at__date__lte=today)
        meas = list(BodyMeasurement.objects.filter(coach=coach, student=st).order_by("measured_at").values(
            "measured_at", "weight_kg", "body_fat_percent", "muscle_mass_kg", "waist_cm"))
        first_w = next((m["weight_kg"] for m in meas if m["weight_kg"] is not None), None)
        last_w = next((m["weight_kg"] for m in reversed(meas) if m["weight_kg"] is not None), None)
        due = CoachFee.objects.filter(coach=coach, student=st).aggregate(s=Sum("amount"))["s"] or 0
        paid = CoachPayment.objects.filter(coach=coach, student=st).aggregate(s=Sum("amount"))["s"] or 0
        active = TrainingProgram.objects.filter(coach=coach, student=st, status="active").order_by("-year", "-month").first()
        return Response({
            "student": {"id": st.id, "full_name": st.full_name, "goal": st.get_goal_display() if st.goal else "",
                        "joined_at": st.joined_at.isoformat() if st.joined_at else None},
            "sessions_total": sessions.count(), "sessions_12w": recent.count(),
            "avg_per_week": round(recent.count() / 12, 1), "weekly_sessions": weeks, "volume": volume[-30:],
            "attendance": {"scheduled": appts.count(), "done": appts.filter(done=True).count()},
            "records": sorted(best.values(), key=lambda r: r["exercise"]),
            "measurements": [{**m, "measured_at": m["measured_at"].isoformat(),
                              **{k: float(m[k]) if m[k] is not None else None for k in ("weight_kg", "body_fat_percent", "muscle_mass_kg", "waist_cm")}} for m in meas],
            "weight_change": float(last_w - first_w) if first_w is not None and last_w is not None else None,
            "active_program": {"id": active.id, "title": active.title} if active else None,
            "finance": {"due": int(due), "paid": int(paid), "balance": int(due - paid)},
        })
