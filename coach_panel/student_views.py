"""
دید شاگرد: برنامهٔ تمرینی، رژیم غذایی و مکملی که مربی برای او نوشته است (اپ کاربر).
فقط برنامه‌های شاگردانی که مربی آن‌ها را به همین کاربر فیتوپیا وصل کرده (CoachStudent.fitopia_user)
و فقط برنامه‌های منتشرشده (پیش‌نویس‌ها دیده نمی‌شوند). کاملاً فقط‌خواندنی.
"""
from drf_spectacular.utils import extend_schema
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from gym_panel.coach_models import DietProgram, SupplementProgram, TrainingProgram
from gym_panel.coach_serializers import DietProgramSerializer, SupplementProgramSerializer, TrainingProgramSerializer

PUBLISHED = ("active", "completed")


def _meta(p):
    return {
        "coach_name": getattr(p.coach, "full_name", "") or "",
        "gym_name": getattr(getattr(p.student, "gym", None), "name", "") or "",
    }


def _rows(qs, serializer, request=None):
    out = []
    for p in qs:
        d = dict(serializer(p, context={"request": request}).data)
        for private in ("coach", "student", "student_name"):
            d.pop(private, None)
        d.update(_meta(p))
        out.append(d)
    return out


class MyProgramsView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(summary="برنامه‌های تمرینی، غذایی و مکمل من (نوشتهٔ مربی)")
    def get(self, request):
        base = {"student__fitopia_user": request.user, "student__is_active": True, "status__in": PUBLISHED}
        rel = ("coach", "student__gym")
        training = TrainingProgram.objects.filter(**base).select_related(*rel).prefetch_related("exercises__exercise")
        diet = DietProgram.objects.filter(**base).select_related(*rel).prefetch_related("meals")
        supp = SupplementProgram.objects.filter(**base).select_related(*rel).prefetch_related("items")
        return Response({
            "training": _rows(training, TrainingProgramSerializer, request),
            "diet": _rows(diet, DietProgramSerializer, request),
            "supplements": _rows(supp, SupplementProgramSerializer, request),
        })
