"""Shared unit eligibility, settlement pricing and staff scope helpers."""
from dataclasses import dataclass
from django.db.models import Q
from gym.models import Gym, GymSportUnit


@dataclass(frozen=True)
class AdmissionTerms:
    allowed: bool
    reason: str | None = None
    price: int | None = None
    window: int | None = None
    unit_id: int | None = None


def explicit_unit_mode(gym):
    # Draft rows have no operational impact. After explicit activation, even
    # zero active rows must remain authoritative (never restore legacy prices).
    return bool(gym.sport_units_enabled)


def admission_terms(gym, sport_id, gender, at=None, lock=False):
    """Authoritative explicit units. Before configuration, honor the legacy gym terms."""
    if not gym.is_open:
        return AdmissionTerms(False, "gym_unavailable")
    if not gym.accepts_schedule_gender(gender):
        return AdmissionTerms(False, "gym_gender")
    raw = gym.sport_units.all()
    if lock:
        raw = raw.select_for_update()
    rows = list(raw) if explicit_unit_mode(gym) else []
    if not explicit_unit_mode(gym):
        # Legacy offerings have a restriction too, even without explicit units.
        from gym_panel.models import GymOffering
        offering = GymOffering.objects.filter(gym_id=gym.pk, sport_id=sport_id).first()
        if offering and (not offering.is_active or offering.gender_restriction not in ("all", gender)):
            return AdmissionTerms(False, "sport_not_in_plan")
        if gym.is_open_now(at=at, gender=gender) is False:
            return AdmissionTerms(False, "gym_closed")
        return AdmissionTerms(True, price=gym.settlement_price(at=at, gender=gender), window=gym.settlement_category(at=at, gender=gender))
    chosen = next((u for u in rows if u.sport_id == sport_id and u.gender == gender and u.is_active), None)
    if not chosen or chosen.visit_price is None:
        return AdmissionTerms(False, "unit_unavailable")
    if not chosen.is_open_at(at):
        return AdmissionTerms(False, "unit_closed")
    window = chosen.settlement_category(at)
    price = getattr(chosen, f"quiet_price_{window}") if window else chosen.visit_price
    if price is None:
        return AdmissionTerms(False, "unit_unavailable")
    return AdmissionTerms(True, price=price, window=window, unit_id=chosen.pk)


def access_is_unit_scoped(access):
    return bool(access and access.role != "owner" and (
        access.onboarding_unit_scope or Gym.objects.filter(pk=access.gym_id, sport_units_enabled=True).exists()
    ))


def scoped_units(user, gym_id):
    """None means owner/legacy unrestricted scope; empty queryset means no unit access."""
    from gym_panel.permissions import get_staff_access
    access = get_staff_access(user, gym_id)
    if not access:
        return GymSportUnit.objects.none()
    if not access_is_unit_scoped(access):
        return None
    if not Gym.objects.filter(pk=gym_id, sport_units_enabled=True).exists():
        return GymSportUnit.objects.none()
    return access.sport_units.filter(gym_id=gym_id, is_active=True)


def user_has_unit_access(user, gym_id, sport_id, gender):
    units = scoped_units(user, gym_id)
    return units is None or units.filter(sport_id=sport_id, gender=gender).exists()


def unit_visit_filter(user, gym_id):
    """Exact (sport_id, immutable settlement_gender) pairs; never infer historical gender."""
    units = scoped_units(user, gym_id)
    if units is None:
        return None
    scope = Q(pk__in=[])
    for sport_id, gender in units.values_list("sport_id", "gender"):
        scope |= Q(sport_id=sport_id, settlement_gender=gender)
    return scope


def public_units(gym, at=None, user=None, plan_id=None, credits=False):
    """No staff identity, internal negotiated amounts or inactive units in public output."""
    from subscriptions.sport_access import plan_allows
    if not explicit_unit_mode(gym):
        return []
    supported = gym.schedule_genders()
    result = []
    for u in gym.sport_units.all():
        if not u.is_active or u.gender not in supported:
            continue
        row = unit_payload(u, at=at)
        if user is not None:
            row["has_access"] = bool(plan_id and credits and getattr(user, "gender", None) == u.gender
                                      and plan_allows(plan_id, gym.pk, u.sport_id))
        result.append(row)
    return result


PUBLIC_FIELDS = ("work_days", "open_time", "close_time", "session_price", "monthly_price", "quarterly_price",
                 "yearly_price", "quiet_start_1", "quiet_end_1", "quiet_start_2", "quiet_end_2",
                 "day_overrides", "quiet_day_windows")


def unit_payload(u, *, at=None, staff=False, finance=False):
    row = {"id": u.pk, "sport_id": u.sport_id, "sport_name": u.sport.name, "gender": u.gender,
           "is_open_now": u.is_open_at(at)}
    row.update({name: getattr(u, name) for name in PUBLIC_FIELDS})
    # Strip unknown JSON keys including accidentally stored internal metadata.
    row["day_overrides"] = [{k: d.get(k) for k in ("weekday", "is_closed", "open_time", "close_time")} for d in u.day_overrides]
    row["quiet_day_windows"] = [{k: d.get(k) for k in ("weekday", "slot", "start_time", "end_time")} for d in u.quiet_day_windows]
    if staff:
        row.update(is_active=u.is_active, owner_setup_pending=u.owner_setup_pending,
                   manager_name=u.manager_name, manager_phone=u.manager_phone)
    if finance:
        row.update(visit_price=u.visit_price, quiet_price_1=u.quiet_price_1, quiet_price_2=u.quiet_price_2)
    return row
