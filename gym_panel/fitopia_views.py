"""Fitopia visits (PII-minimal) and weekly settlements (finance only)."""
from datetime import date

from django.db.models import Q
from rest_framework import serializers, views
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from drf_spectacular.utils import extend_schema, OpenApiParameter
from drf_spectacular.types import OpenApiTypes

from gym.models import Gym, GymPayout, GymWeeklySettlement, GymSportUnit, GymPayoutEvidence
from gym.payouts import payout_due, scheduled_day
from .payout_views import is_owner
from gym.sport_units import unit_visit_filter, user_has_unit_access
from gym.settlements import (
    aggregate_weeks, confirmed_breakdown, financial_summary, owner_counts, token_visits,
)
from .models import GymVisit
from .permissions import has_gym_access, user_has_perm


def page_number(request, key):
    value = int(request.query_params.get(key, "1"))
    if not 1 <= value <= 2**31 - 1:
        raise ValueError("invalid page")
    return value


def request_scope(request, gym_id):
    """Intersection of staff unit grants and an optional selected unit."""
    base = unit_visit_filter(request.user, gym_id)
    raw = request.query_params.get("unit_id")
    if not raw:
        return base
    try:
        unit_id = int(raw)
        if not 0 < unit_id <= 2**63 - 1:
            raise ValueError
    except (ValueError, TypeError):
        raise ValidationError({"unit_id": "شناسه بخش نامعتبر است."})
    unit = GymSportUnit.objects.filter(pk=unit_id, gym_id=gym_id, is_active=True).first()
    if unit is None or not user_has_unit_access(request.user, gym_id, unit.sport_id, unit.gender):
        raise PermissionDenied("به این بخش دسترسی ندارید.")
    exact = Q(sport_id=unit.sport_id, settlement_gender=unit.gender)
    return exact if base is None else base & exact


def ledger(gym_id, scope_filter):
    visits = token_visits(GymVisit.objects.filter(gym_id=gym_id))
    payouts = GymPayout.objects.filter(gym_id=gym_id)
    confirmed = {s.period_start: s for s in GymWeeklySettlement.objects.filter(
        gym_id=gym_id).select_related("payout")}
    weeks = aggregate_weeks(visits, confirmed)
    if scope_filter is not None:
        visits = visits.filter(scope_filter)
        scoped_weeks = aggregate_weeks(visits, {})
        for start, row in scoped_weeks.items():
            # A concurrent admission may have created the current period
            # between the aggregate queries. It is not a paid settlement.
            overall = weeks.get(start)
            row["status"] = overall["status"] if overall else "unsettled"
            row["settlement"] = None
        return visits, None, scoped_weeks, financial_summary(scoped_weeks, None)
    return visits, payouts, weeks, financial_summary(weeks, payouts)


class VisitRowSchema(serializers.Serializer):
    id = serializers.IntegerField()
    full_name = serializers.CharField()
    phone = serializers.CharField()
    visited_at = serializers.DateTimeField()


class FitopiaVisitsSchema(serializers.Serializer):
    scope = serializers.ChoiceField(choices=("gym", "units"))
    counts = serializers.DictField(child=serializers.IntegerField())
    summary = serializers.DictField()
    can_view_finance = serializers.BooleanField()
    can_view_attendance = serializers.BooleanField()
    results = VisitRowSchema(many=True)
    total = serializers.IntegerField()
    page = serializers.IntegerField()
    page_size = serializers.IntegerField()


class SettlementPayoutSchema(serializers.Serializer):
    amount = serializers.IntegerField()
    paid_at = serializers.DateTimeField()
    reference = serializers.CharField()
    has_receipt = serializers.BooleanField(required=False)


class SettlementPayoutRowSchema(SettlementPayoutSchema):
    id = serializers.IntegerField()
    period_start = serializers.DateField(allow_null=True)


class SettlementWeekSchema(serializers.Serializer):
    period_start = serializers.DateField()
    period_end = serializers.DateField()
    finished = serializers.BooleanField()
    due_date = serializers.DateField(required=False)
    status = serializers.ChoiceField(choices=("settled", "unsettled", "unreconciled"))
    count = serializers.IntegerField()
    amount = serializers.IntegerField()
    gender = serializers.DictField()
    sports = serializers.DictField()
    tariff = serializers.DictField()
    confirmed_gender = serializers.DictField(allow_null=True)
    payout = SettlementPayoutSchema(allow_null=True)


class FitopiaSettlementsSchema(serializers.Serializer):
    scope = serializers.ChoiceField(choices=("gym", "units"))
    summary = serializers.DictField(help_text="Amounts in toman, gender/sport totals and period states; gym-wide payout balances null in unit scope.")
    weeks = SettlementWeekSchema(many=True)
    total = serializers.IntegerField()
    page = serializers.IntegerField()
    page_size = serializers.IntegerField()
    payouts = SettlementPayoutRowSchema(many=True)
    payouts_total = serializers.IntegerField()
    can_manage_bank = serializers.BooleanField(required=False)
    payout_weekday = serializers.IntegerField(required=False)
    payment_page = serializers.IntegerField()
    payment_page_size = serializers.IntegerField()


COMMON_FILTERS = [
    OpenApiParameter("from", OpenApiTypes.DATE, description="شروع بازه میلادی YYYY-MM-DD"),
    OpenApiParameter("to", OpenApiTypes.DATE, description="پایان بازه میلادی YYYY-MM-DD"),
    OpenApiParameter("page", OpenApiTypes.INT),
    OpenApiParameter("unit_id", OpenApiTypes.INT, description="بخش مجاز باشگاه (رشته + جنسیت)"),
]


class FitopiaVisitsView(views.APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["gym-mgmt-finance"], responses=FitopiaVisitsSchema,
                   parameters=COMMON_FILTERS+[OpenApiParameter("q", OpenApiTypes.STR)],
                   description="مراجعات فیتوپیا با حداقل اطلاعات فردی؛ مبالغ فقط برای دارای مجوز مالی.")
    def get(self, request, gym_id):
        if not has_gym_access(request.user, gym_id):
            return Response({"detail": "به این باشگاه دسترسی ندارید."}, status=403)
        attendance = user_has_perm(request.user, gym_id, "attendance.view", unit_scoped=True)
        finance = user_has_perm(request.user, gym_id, "finance.view", unit_scoped=True)
        if not (attendance or finance):
            return Response({"detail": "مجوز مشاهده مراجعات را ندارید."}, status=403)

        start_raw, end_raw = request.query_params.get("from"), request.query_params.get("to")
        try:
            start = date.fromisoformat(start_raw) if start_raw else None
            end = date.fromisoformat(end_raw) if end_raw else None
            page = page_number(request, "page")
        except (ValueError, TypeError):
            return Response({"detail": "تاریخ یا صفحه نامعتبر است."}, status=400)
        if start and end and start > end:
            return Response({"detail": "تاریخ شروع از پایان بزرگ‌تر است."}, status=400)
        # Financial filters must never enable attendance staff to infer money
        # or settlement states. Those filters belong to settlement data.
        if request.query_params.get("tariff") or request.query_params.get("settlement"):
            return Response({"detail": "برای فیلترهای مالی از بخش تسویه استفاده کنید."}, status=400)

        visits = token_visits(GymVisit.objects.filter(gym_id=gym_id))
        scope_filter = request_scope(request, gym_id)
        if scope_filter is not None:
            visits = visits.filter(scope_filter)
        counts = owner_counts(visits)
        if finance:
            _, _, _, summary = ledger(gym_id, scope_filter)
        else:
            summary = {"credits_used": visits.count()}
        rows = visits
        if start:
            rows = rows.filter(settlement_at__date__gte=start)
        if end:
            rows = rows.filter(settlement_at__date__lte=end)
        query = request.query_params.get("q", "").strip()[:100]
        if query and attendance:
            rows = rows.filter(
                Q(token__subscription__user__full_name__icontains=query)
                | Q(token__subscription__user__phone_number__icontains=query)
                | Q(guest_name__icontains=query) | Q(guest_phone__icontains=query)
            )
        # Finance-only staff must not receive attendee names/phones, even
        # through a financial page or a crafted customer-search request.
        count = rows.count() if attendance else 0
        data = []
        if attendance:
            page_rows = rows.select_related("token__subscription__user").order_by(
                "-settlement_at", "-pk",
            )[(page - 1) * 30:page * 30]
            for visit in page_rows:
                person = visit.token.subscription.user if visit.token_id else None
                data.append({
                    "id": visit.pk,
                    "full_name": (person.full_name or "نامشخص") if person else (visit.guest_name or "نامشخص"),
                    "phone": (person.phone_number or "") if person else (visit.guest_phone or ""),
                    "visited_at": visit.settlement_at,
                })
        return Response({"scope": "gym" if scope_filter is None else "units",
                         "counts": counts, "summary": summary, "can_view_finance": finance,
                         "can_view_attendance": attendance, "results": data,
                         "total": count, "page": page, "page_size": 30},
                        headers={"Cache-Control": "private, no-store"})


class FitopiaSettlementsView(views.APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["gym-mgmt-finance"], responses=FitopiaSettlementsSchema,
                   parameters=COMMON_FILTERS+[
                       OpenApiParameter("payment_page", OpenApiTypes.INT),
                       OpenApiParameter("settlement", OpenApiTypes.STR,
                                        enum=["settled", "unsettled", "unreconciled"]),
                   ], description="تسویه هفتگی، تفکیک جنسیت و رشته و سوابق واریزی ثبت‌شده.")
    def get(self, request, gym_id):
        if not has_gym_access(request.user, gym_id) or not user_has_perm(request.user, gym_id, "finance.view", unit_scoped=True):
            return Response({"detail": "مجوز مشاهده تسویه‌ها را ندارید."}, status=403)
        try:
            page = page_number(request, "page")
            payment_page = page_number(request, "payment_page")
            start = date.fromisoformat(request.query_params["from"]) if request.query_params.get("from") else None
            end = date.fromisoformat(request.query_params["to"]) if request.query_params.get("to") else None
        except (ValueError, TypeError):
            return Response({"detail": "تاریخ یا صفحه نامعتبر است."}, status=400)
        state = request.query_params.get("settlement", "")
        if state not in ("", "settled", "unsettled", "unreconciled") or (start and end and start > end):
            return Response({"detail": "فیلتر نامعتبر است."}, status=400)
        scope_filter = request_scope(request, gym_id)
        _, payout_qs, weeks, summary = ledger(gym_id, scope_filter)
        selected = sorted((
            row for row in weeks.values()
            if (not start or row["period_end"] >= start)
            and (not end or row["period_start"] <= end)
            and (not state or row["status"] == state)
        ), key=lambda row: row["period_start"], reverse=True)
        gym=Gym.objects.get(pk=gym_id)
        weekday=scheduled_day(gym)
        owner=is_owner(request.user,gym_id)
        receipt_ids=set(GymPayoutEvidence.objects.filter(payout__gym_id=gym_id).values_list("payout_id",flat=True)) if owner else set()
        data = []
        for row in selected[(page - 1) * 30:page * 30]:
            settlement = row["settlement"]
            payout = settlement.payout if settlement else None
            item = {key: value for key, value in row.items() if key != "settlement"}
            item["payout"] = ({"amount": payout.amount, "paid_at": payout.paid_at,
                               "reference": payout.reference, "has_receipt":payout.pk in receipt_ids} if payout else None)
            item["due_date"]=payout_due(row["period_start"],weekday)
            item["confirmed_gender"] = confirmed_breakdown(settlement) if settlement else None
            data.append(item)

        scope = "gym" if payout_qs is not None else "units"
        payout_qs = (payout_qs.select_related("weekly_settlement").order_by("-paid_at", "-pk")
                     if payout_qs is not None else GymPayout.objects.none())
        payout_total = payout_qs.count()
        payouts = []
        for payout in payout_qs[(payment_page - 1) * 30:payment_page * 30]:
            record = getattr(payout, "weekly_settlement", None)
            payouts.append({"id": payout.pk, "amount": payout.amount, "paid_at": payout.paid_at,
                            "reference": payout.reference,"has_receipt":payout.pk in receipt_ids,
                            "period_start": record.period_start if record else None})
        return Response({"scope": scope,"can_manage_bank":owner,"payout_weekday":weekday, "summary": summary, "weeks": data, "total": len(selected),
                         "page": page, "page_size": 30, "payouts": payouts,
                         "payouts_total": payout_total, "payment_page": payment_page,
                         "payment_page_size": 30}, headers={"Cache-Control": "private, no-store"})
