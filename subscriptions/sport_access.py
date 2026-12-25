from django.db.models import Q

from gym.models import Gym, GymSportUnit, Sport
from gym_panel.models import GymOffering
from .models import PlanSport


def admission_sports(gym_id):
    units = GymSportUnit.objects.filter(gym_id=gym_id)
    if Gym.objects.filter(pk=gym_id, sport_units_enabled=True).exists():
        valid_genders = Q(gender="male", gym__gender__in=("men", "both")) | Q(gender="female", gym__gender__in=("women", "both"))
        return Sport.objects.filter(pk__in=units.filter(valid_genders, is_active=True).values("sport_id")).order_by("name", "pk")
    offerings = GymOffering.objects.filter(gym_id=gym_id)
    return Sport.objects.filter(
        Q(gyms=gym_id) | Q(pk__in=offerings.filter(is_active=True).values("sport_id"))
    ).exclude(pk__in=offerings.filter(is_active=False).values("sport_id")).distinct().order_by("name", "pk")


def plan_allows(plan_id, gym_id, sport_id):
    return PlanSport.objects.filter(
        plan_id=plan_id, plan__gyms=gym_id, gym_id=gym_id, sport_id=sport_id,
        sport__in=admission_sports(gym_id),
    ).exists()
