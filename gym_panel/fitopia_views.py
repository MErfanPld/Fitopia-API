"""Read-only Fitopia admission and weekly settlement data for gym staff."""
from collections import defaultdict
from datetime import date, timedelta

from django.utils import timezone
from rest_framework import status, views
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from gym.models import GymWeeklySettlement
from .models import GymVisit
from .permissions import has_gym_access, user_has_perm


def week_start(day):
    # Wednesday through Tuesday, matching platform_admin.gym_accounts.
    return day - timedelta(days=(day.weekday() - 2) % 7)


def local_day(value):
    return timezone.localtime(value).date()


class FitopiaVisitsView(views.APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, gym_id):
        if not has_gym_access(request.user, gym_id):
            return Response({"detail": "به این باشگاه دسترسی ندارید."}, status=status.HTTP_403_FORBIDDEN)
        can_attendance = user_has_perm(request.user, gym_id, "attendance.view")
        can_finance = user_has_perm(request.user, gym_id, "finance.view")
        if not (can_attendance or can_finance):
            return Response({"detail": "مجوز مشاهده مراجعات را ندارید."}, status=status.HTTP_403_FORBIDDEN)

        start_raw, end_raw = request.query_params.get("from"), request.query_params.get("to")
        try:
            start = date.fromisoformat(start_raw) if start_raw else None
            end = date.fromisoformat(end_raw) if end_raw else None
        except ValueError:
            return Response({"detail": "تاریخ باید به شکل YYYY-MM-DD باشد."}, status=400)
        if start and end and start > end:
            return Response({"detail": "تاریخ شروع از پایان بزرگ‌تر است."}, status=400)
        tariff = request.query_params.get("tariff", "")
        settlement_filter = request.query_params.get("settlement", "")
        if tariff not in ("", "normal", "off_peak") or settlement_filter not in ("", "settled", "unsettled", "unreconciled"):
            return Response({"detail": "فیلتر نامعتبر است."}, status=400)
        try:
            page = max(1, int(request.query_params.get("page", "1")))
        except (ValueError, TypeError):
            return Response({"detail": "صفحه نامعتبر است."}, status=400)

        rows = list(GymVisit.objects.filter(gym_id=gym_id, source="token")
                    .values_list("id", "created_at", "price", "pricing_window"))
        week_totals = defaultdict(lambda: {"count": 0, "amount": 0})
        for _, when, price, _ in rows:
            total = week_totals[week_start(local_day(when))]
            total["count"] += 1
            total["amount"] += price
        confirmed = {s.period_start: s for s in GymWeeklySettlement.objects.filter(gym_id=gym_id).select_related("payout")}

        def settlement_state(when):
            key = week_start(local_day(when))
            record = confirmed.get(key)
            if not record:
                return "unsettled"
            total = week_totals[key]
            return "settled" if (record.visit_count, record.amount, record.payout.amount) == (total["count"], total["amount"], total["amount"]) else "unreconciled"

        now = timezone.now()
        counts = {"last_7_days": 0, "last_30_days": 0}
        summary = {"credits_used": 0, "credits_unsettled": 0, "amount_settled": 0,
                   "amount_unsettled": 0, "amount_unreconciled": 0,
                   "normal": {"credits": 0, "amount": 0}, "off_peak": {"credits": 0, "amount": 0}}
        selected_ids = []
        for pk, when, price, window in rows:
            if when >= now - timedelta(days=7):
                counts["last_7_days"] += 1
            if when >= now - timedelta(days=30):
                counts["last_30_days"] += 1
            state = settlement_state(when)
            summary["credits_used"] += 1
            bucket = summary["normal" if window == 0 else "off_peak"]
            bucket["credits"] += 1
            bucket["amount"] += price
            if state == "settled":
                summary["amount_settled"] += price
            elif state == "unsettled":
                summary["credits_unsettled"] += 1
                summary["amount_unsettled"] += price
            else:
                summary["amount_unreconciled"] += price
            day = local_day(when)
            if (not start or day >= start) and (not end or day <= end) and (not tariff or ("normal" if window == 0 else "off_peak") == tariff) and (not settlement_filter or state == settlement_filter):
                selected_ids.append((pk, when))

        selected_ids.sort(key=lambda item: (item[1], item[0]), reverse=True)
        total_results = len(selected_ids)
        page_ids = [pk for pk, _ in selected_ids[(page - 1) * 30:page * 30]]
        visits = {v.pk: v for v in GymVisit.objects.filter(pk__in=page_ids).select_related("sport", "token__subscription__user")}
        result = []
        for pk in page_ids:
            visit = visits[pk]
            user = visit.token.subscription.user if visit.token_id and visit.token.subscription_id else None
            result.append({
                "id": pk, "full_name": (user.full_name or user.username) if user else (visit.guest_name or "نامشخص"),
                "phone": user.phone_number if user else (visit.guest_phone or ""),
                "visited_at": visit.check_in_at or visit.created_at,
                "sport_name": visit.sport.name if visit.sport_id else "—",
                "tariff": "normal" if visit.pricing_window == 0 else "off_peak",
                "pricing_window": visit.pricing_window,
                "tokens_used": 1,
                "amount": visit.price if can_finance else None,
                "settlement": settlement_state(visit.created_at) if can_finance else None,
            })

        current_start = week_start(timezone.localdate())
        current = week_totals[current_start]
        current_state = ("unsettled" if current_start not in confirmed else
                         "settled" if (confirmed[current_start].visit_count, confirmed[current_start].amount, confirmed[current_start].payout.amount) ==
                         (current["count"], current["amount"], current["amount"]) else "unreconciled")
        summary["week_receivable"] = current["amount"] if current_state == "unsettled" else (0 if current_state == "settled" else None)
        if not can_finance:
            summary = {"credits_used": summary["credits_used"], "normal": {"credits": summary["normal"]["credits"]},
                       "off_peak": {"credits": summary["off_peak"]["credits"]}}
        return Response({"counts": counts, "summary": summary, "can_view_finance": can_finance,
                         "results": result, "total": total_results, "page": page, "page_size": 30})
