"""Settlement ledger shared by staff APIs and platform reports.

Monetary values are recorded on admission. Legacy gender and tariff data are
unknown; mutable profile/gym settings must never rewrite past financial facts.
"""
from datetime import timedelta
from django.db.models import Case, Count, DateTimeField, F, Q, Sum, When
from django.db.models.functions import Coalesce, TruncDate
from django.utils import timezone

GENDERS = ("male", "female", "unknown")
TARIFFS = ("normal", "off_peak", "unknown")


def week_start(day):
    return day - timedelta(days=(day.weekday() - 2) % 7)


def gender_key(value):
    return value if value in ("male", "female") else "unknown"


def tariff_key(value):
    return "normal" if value == 0 else ("off_peak" if value in (1, 2) else "unknown")


def bucket():
    return {"credits": 0, "amount": 0}


def gender_buckets():
    return {key: bucket() for key in GENDERS}


def add(bucket, count, amount):
    bucket["credits"] += count
    bucket["amount"] += amount


def token_visits(qs):
    # Existing settlements used created_at, including older visits where a
    # mutable check_in_at could be filled later. New entries snapshot the
    # actual admission instant, which can differ at a period boundary.
    return qs.filter(source="token").annotate(
        settlement_at=Case(
            When(settlement_gender__in=("male", "female"),
                 then=Coalesce("check_in_at", "created_at")),
            default=F("created_at"),
            output_field=DateTimeField(),
        ),
    )


def visits_by_date(qs):
    return qs.annotate(day=TruncDate("settlement_at")).values(
        "day", "settlement_gender", "pricing_window", "sport_id", "sport__name",
    ).annotate(count=Count("pk"), amount=Sum("price", default=0)).order_by()


def sport_buckets():
    return {key: {} for key in GENDERS}


def add_sport(sports, gender, sport_id, name, count, amount):
    key = str(sport_id) if sport_id else "unknown"
    entry = sports[gender].setdefault(key, {
        "sport_id": sport_id, "sport_name": name or "نامشخص", **bucket(),
    })
    add(entry, count, amount)


def summarize_sports(qs):
    result = sport_buckets()
    for row in qs.values("settlement_gender", "sport_id", "sport__name").annotate(
        count=Count("pk"), amount=Sum("price", default=0),
    ).order_by():
        add_sport(result, gender_key(row["settlement_gender"]),
                  row["sport_id"], row["sport__name"], row["count"], row["amount"])
    return result


def summarize_gender(qs):
    result = gender_buckets()
    for row in qs.values("settlement_gender").annotate(
        count=Count("pk"), amount=Sum("price", default=0),
    ).order_by():
        add(result[gender_key(row["settlement_gender"])], row["count"], row["amount"])
    return result


def confirmed_breakdown(record):
    if record.gender_breakdown is None:
        # Legacy settlement snapshots never had a gender split.
        result = gender_buckets()
        result["unknown"] = {"credits": record.visit_count, "amount": record.amount}
        return result
    return record.gender_breakdown


def sport_amounts(sports):
    """Compare snapshot figures and immutable sport keys, not labels."""
    return {gender: {key: (row["credits"], row["amount"])
                     for key, row in group.items()}
            for gender, group in sports.items()}


def aggregate_weeks(qs, confirmed):
    weeks = {}
    for row in visits_by_date(qs):
        start = week_start(row["day"])
        aggregate = weeks.setdefault(start, {
            "count": 0, "amount": 0, "gender": gender_buckets(),
            "tariff": {k: bucket() for k in TARIFFS}, "sports": sport_buckets(),
        })
        count, amount = row["count"], row["amount"]
        aggregate["count"] += count
        aggregate["amount"] += amount
        add(aggregate["gender"][gender_key(row["settlement_gender"])], count, amount)
        add(aggregate["tariff"][tariff_key(row["pricing_window"])], count, amount)
        add_sport(aggregate["sports"], gender_key(row["settlement_gender"]),
                  row["sport_id"], row["sport__name"], count, amount)
    today = timezone.localdate()
    for start in confirmed:
        weeks.setdefault(start, {"count": 0, "amount": 0, "gender": gender_buckets(),
                                 "tariff": {k: bucket() for k in TARIFFS}, "sports": sport_buckets()})
    for start, aggregate in weeks.items():
        record = confirmed.get(start)
        finished = start + timedelta(days=7) <= today
        if not record:
            state = "unsettled"
        elif (
            # A legacy record can be reconciled on aggregate totals only.
            record.payout.gym_id == record.gym_id
            and record.visit_count == aggregate["count"]
            and record.amount == aggregate["amount"] == record.payout.amount
            and (record.gender_breakdown is None or record.gender_breakdown == aggregate["gender"])
            and (record.sport_breakdown is None or sport_amounts(record.sport_breakdown) == sport_amounts(aggregate["sports"]))
            and finished
        ):
            state = "settled"
        else:
            state = "unreconciled"
        aggregate.update(period_start=start, period_end=start + timedelta(days=6),
                         finished=finished, status=state, settlement=record)
    return weeks


def financial_summary(weeks, payouts):
    """Distinguish verified period allocation from unallocated cash records."""
    summary = {"credits_used": 0, "credits_unsettled": 0,
               "amount_settled": 0, "amount_unsettled": 0, "amount_unreconciled": 0,
               **{k: bucket() for k in TARIFFS},
               "sports": sport_buckets(),
               "gender": {k: {**bucket(), "amount_settled": 0, "amount_unsettled": 0,
                              "amount_unreconciled": 0} for k in GENDERS}}
    for week in weeks.values():
        summary["credits_used"] += week["count"]
        state = week["status"]
        summary["amount_" + state] += week["amount"]
        if state == "unsettled":
            summary["credits_unsettled"] += week["count"]
        # For reconciled legacy settlement a known gender cannot be inferred
        # from current profiles; snapshot reconciliation guards new records.
        for key in GENDERS:
            amounts = week["gender"][key]
            add(summary["gender"][key], amounts["credits"], amounts["amount"])
            summary["gender"][key]["amount_" + state] += amounts["amount"]
        for key in GENDERS:
            for sport in week["sports"][key].values():
                add_sport(summary["sports"], key, sport["sport_id"], sport["sport_name"],
                          sport["credits"], sport["amount"])
                entry=summary["sports"][key][str(sport["sport_id"]) if sport["sport_id"] else "unknown"]
                for state_key in ("amount_settled","amount_unsettled","amount_unreconciled"):
                    entry.setdefault(state_key,0)
                entry["amount_"+state]+=sport["amount"]
        for key in TARIFFS:
            amounts = week["tariff"][key]
            add(summary[key], amounts["credits"], amounts["amount"])
    summary["earned_total"] = sum(summary["amount_" + state] for state in ("settled", "unsettled", "unreconciled"))
    if payouts is None:
        # Bank transfers belong to the whole gym. Do not invent a unit-level
        # paid balance from a transfer that has not been allocated to units.
        summary.update(paid_total=None, unallocated_paid=None, balance=None)
    else:
        amounts = payouts.aggregate(paid=Sum("amount", default=0),
                                    unallocated=Sum("amount", filter=Q(weekly_settlement__isnull=True), default=0))
        summary["paid_total"] = amounts["paid"]
        summary["unallocated_paid"] = amounts["unallocated"]
        summary["balance"] = summary["earned_total"] - summary["paid_total"]
    current = weeks.get(week_start(timezone.localdate()))
    summary["week_receivable"] = (None if current and current["status"] == "unreconciled"
                                  else current["amount"] if current and current["status"] == "unsettled"
                                  else 0)
    return summary


def owner_counts(qs, now=None):
    now = now or timezone.now()
    return qs.aggregate(last_7_days=Count("pk", filter=Q(settlement_at__gte=now - timedelta(days=7))),
                        last_30_days=Count("pk", filter=Q(settlement_at__gte=now - timedelta(days=30))))
