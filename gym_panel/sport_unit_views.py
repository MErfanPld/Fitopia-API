"""Owner/staff operational management of individually scoped units."""
from copy import copy
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import serializers, status, views
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from drf_spectacular.utils import extend_schema
from gym.models import Gym, GymSportUnit
from gym.sport_units import explicit_unit_mode, scoped_units, unit_payload
from .permissions import get_staff_access, has_gym_access, user_has_perm

OPERATIONAL_FIELDS = (
    "work_days", "open_time", "close_time", "day_overrides", "manager_name", "manager_phone",
    "session_price", "monthly_price", "quarterly_price", "yearly_price",
)


class SportUnitOperationalSerializer(serializers.ModelSerializer):
    class Meta:
        model = GymSportUnit
        fields = OPERATIONAL_FIELDS

    def to_internal_value(self, data):
        extras = set(data) - set(self.fields)
        if extras:
            raise serializers.ValidationError({key: "این تنظیم فقط توسط ادمین فیتوپیا قابل تغییر است." for key in extras})
        return super().to_internal_value(data)

    def validate(self, attrs):
        candidate = copy(self.instance)
        for key, value in attrs.items():
            setattr(candidate, key, value)
        try:
            candidate.full_clean()
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.message_dict) from exc
        return attrs


class StaffSportUnitPayloadSerializer(serializers.ModelSerializer):
    sport_id = serializers.IntegerField(read_only=True)
    sport_name = serializers.CharField(source="sport.name", read_only=True)
    is_open_now = serializers.BooleanField(read_only=True)

    class Meta:
        model = GymSportUnit
        fields = ("id", "sport_id", "sport_name", "gender", "is_active", "owner_setup_pending", "is_open_now",
                  "work_days", "open_time", "close_time", "day_overrides", "manager_name", "manager_phone",
                  "session_price", "monthly_price", "quarterly_price", "yearly_price",
                  "visit_price", "quiet_start_1", "quiet_end_1", "quiet_price_1", "quiet_start_2", "quiet_end_2",
                  "quiet_price_2", "quiet_day_windows")
        extra_kwargs = {name: {"required": False} for name in
                        ("manager_name", "manager_phone", "visit_price", "quiet_price_1", "quiet_price_2")}


class StaffSportUnitListResponseSerializer(serializers.Serializer):
    explicit_mode = serializers.BooleanField()
    configured = serializers.BooleanField()
    can_manage = serializers.BooleanField()
    results = StaffSportUnitPayloadSerializer(many=True)


class GymSportUnitListView(views.APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(responses=StaffSportUnitListResponseSerializer, summary="بخش‌های ورزشی مجاز باشگاه‌دار")
    def get(self, request, gym_id):
        if not has_gym_access(request.user, gym_id):
            return Response({"detail": "به این مجموعه دسترسی ندارید."}, status=403)
        gym = get_object_or_404(Gym, pk=gym_id)
        access = get_staff_access(request.user, gym_id)
        scope = scoped_units(request.user, gym_id)
        if not explicit_unit_mode(gym) and access.role != "owner":
            return Response({"explicit_mode": False, "configured": False, "can_manage": False, "results": []})
        rows = (gym.sport_units.all() if scope is None else scope).select_related("sport", "gym")
        can_manage = user_has_perm(request.user, gym_id, "offering.manage", unit_scoped=True)
        can_finance = user_has_perm(request.user, gym_id, "finance.view", unit_scoped=True)
        can_attendance = any(user_has_perm(request.user, gym_id, code, unit_scoped=True)
                             for code in ("attendance.view", "attendance.create"))
        if not (can_manage or can_finance or can_attendance):
            return Response({"detail": "مجوز مشاهده بخش‌های ورزشی را ندارید."}, status=403)
        results = []
        for row in rows:
            payload = unit_payload(row, staff=True, finance=can_finance)
            if not can_manage:
                payload.pop("manager_name", None)
                payload.pop("manager_phone", None)
            results.append(payload)
        return Response({"explicit_mode": explicit_unit_mode(gym), "configured": bool(rows), "can_manage": can_manage,
                         "results": results})


class GymSportUnitDetailView(views.APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(request=SportUnitOperationalSerializer, responses=StaffSportUnitPayloadSerializer, summary="ویرایش تنظیمات عملیاتی بخش مجاز")
    def patch(self, request, gym_id, unit_id):
        if not user_has_perm(request.user, gym_id, "offering.manage", unit_scoped=True):
            return Response({"detail": "مجوز ویرایش این بخش را ندارید."}, status=403)
        with transaction.atomic():
            gym = get_object_or_404(Gym.objects.select_for_update(), pk=gym_id)
            access = get_staff_access(request.user, gym_id)
            if not access or (not explicit_unit_mode(gym) and access.role != "owner"):
                return Response({"detail": "فقط مالک می‌تواند بخش‌های در حال آماده‌سازی را تنظیم کند."}, status=403)
            scope = scoped_units(request.user, gym_id)
            rows = gym.sport_units.all() if scope is None else scope
            unit = get_object_or_404(rows.select_for_update().select_related("sport", "gym"), pk=unit_id)
            serializer = SportUnitOperationalSerializer(unit, data=request.data, partial=True)
            serializer.is_valid(raise_exception=True)
            unit = serializer.save()
            from .models import AuditLog
            AuditLog.objects.create(gym=gym, user=request.user, action="sport_unit.update",
                                    object_type="GymSportUnit", object_id=str(unit.pk),
                                    metadata={"fields": sorted(serializer.validated_data)})
        can_finance = user_has_perm(request.user, gym_id, "finance.view", unit_scoped=True)
        return Response(unit_payload(unit, staff=True, finance=can_finance))
